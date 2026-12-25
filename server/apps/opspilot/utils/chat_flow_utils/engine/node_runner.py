"""
节点执行 协作器 (NodeRunnerMixin)

F026: 从 ChatFlowEngine 拆出“同步执行模型”相关逻辑——节点链递归执行、
单节点执行、并行分支执行、执行器解析以及节点链结果校验。

F031: 单节点执行的结果构造改用类型化的 NodeResult（ok/output/error），
随后通过 to_dict() 还原为与历史完全一致的内部 dict 契约，
保证下游 (_check_chain_result / _record_execution_result / _get_next_nodes) 行为不变。
node_result 为引擎内部契约，绝不流式输出。

注意：节点执行明细的持久化 (_record_node_execution_result) 仍由宿主类
ChatFlowEngine 提供，以保留其对模块级 ORM 名称的引用（便于测试 patch）。
并发相关的 _state_lock / 执行顺序计数同样由宿主类维护。
"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.utils.db_cleanup import run_with_db_cleanup

from .core.base_executor import BaseNodeExecutor
from .core.enums import NodeStatus
from .core.models import NodeExecutionContext
from .core.node_result import NodeResult
from .node_registry import node_registry


class NodeRunnerMixin:
    """同步执行模型协作器（节点链 / 单节点 / 并行分支）。"""

    def _check_chain_result(self, chain_result: dict[str, Any]) -> tuple[bool, dict]:
        """先看当前节点，再按结果树中的分支顺序返回首个失败。"""
        if not isinstance(chain_result, dict):
            return True, {}

        for node in (chain_result, chain_result.get("current_node")):
            if isinstance(node, dict) and node.get("success") is False:
                return False, {
                    "node_id": node.get("node_id"),
                    "node_type": node.get("node_type"),
                    "error": node.get("error", "未知错误"),
                }

        children = chain_result.get("next_nodes")
        if isinstance(children, dict):
            for child in children.values():
                ok, error = self._check_chain_result(child)
                if not ok:
                    return False, error
        return True, {}

    def _execute_node_chain(self, node_id: str, input_data: dict[str, Any], remaining_timeout: float) -> dict[str, Any]:
        return self._execute_node_recursive(node_id, input_data, set(), remaining_timeout)

    def _execute_node_recursive(self, node_id: str, input_data: dict[str, Any], visited: set[str], remaining_timeout: float) -> dict[str, Any]:
        if remaining_timeout <= 0:
            raise TimeoutError(f"节点执行超时: {node_id}")
        if node_id in visited:
            logger.warning("Workflow cycle skipped execution_id=%s", self.execution_id)
            return {"success": True, "message": f"节点 {node_id} 已访问，跳过执行"}
        visited.add(node_id)

        result = self._execute_single_node(node_id, input_data)
        if not NodeResult.from_dict(result).ok:
            return result
        successors = self._get_next_nodes(node_id, result)
        if not successors:
            return result

        child_input = result.get("data", result)
        remaining = remaining_timeout - 1
        if len(successors) == 1:
            # 单路径没有兄弟分支，沿用当前访问集合。并行任务仍各自创建集合。
            child = successors[0]
            children = {child: self._execute_node_recursive(child, child_input, visited, remaining)}
        else:
            children = self._execute_parallel_nodes(successors, child_input, remaining)
        return {"success": True, "current_node": result, "next_nodes": children}

    def _node_input_value(self, input_key, input_data):
        """意图路由时前一节点的输出只消费一次，其他情况优先使用全局变量。"""
        previous = self.variable_manager.get_variable("intent_previous_output")
        if previous is not None:
            self.variable_manager.delete_variable("intent_previous_output")
            return previous
        value = self.variable_manager.get_variable(input_key)
        return input_data.get(input_key, "") if value is None else value

    def _log_execution_error(self, stage: str, error: Exception) -> None:
        logger.error(
            "Workflow failed execution_id=%s failed_stage=%s error_type=%s",
            self.execution_id,
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )

    def _finish_sync_node(self, node_id, context: NodeExecutionContext, *, output=None, error=None) -> None:
        """同步节点按完成顺序记账，后续写入失败时保留已有的部分输出。"""
        context.end_time = time.time()
        if error is None:
            context.status = NodeStatus.COMPLETED
        else:
            context.status = NodeStatus.FAILED
            context.error_message = str(error)
        if error is None or output is not None:
            context.output_data = output
        self._update_node_execution_order(node_id)
        self._record_node_execution_result(node_id, context)

    def _execute_single_node(self, node_id: str, input_data: dict[str, Any]) -> dict[str, Any]:
        node = self._get_node_by_id(node_id)
        if not node:
            return NodeResult(ok=False, error=f"节点不存在: {node_id}").to_dict()

        node_type = node.get("type", "")
        self._raise_if_interrupted(input_data, node_type)
        context = self._create_node_execution_context(node=node, input_data=input_data, status=NodeStatus.RUNNING)
        try:
            executor = self._get_node_executor(node_type)
            if not executor:
                raise ValueError(f"找不到节点类型 {node_type} 的执行器")

            config = node.get("data", {}).get("config", {})
            input_key = config.get("inputParams", "last_message")
            output_key = config.get("outputParams", "last_message")
            node_input = {input_key: self._node_input_value(input_key, input_data)}
            result = executor.execute(node_id, node, node_input)

            # 明确的业务失败必须终止同步链，并保留部分输出供历史记录使用。
            if isinstance(result, dict) and result.get("success") is False:
                message = result.get("error") or result.get(output_key) or "节点执行失败"
                self._finish_sync_node(node_id, context, output=result, error=message)
                logger.warning("Workflow node rejected execution_id=%s", getattr(self, "execution_id", None))
            else:
                if result and isinstance(result, dict):
                    value = result.get(output_key)
                    keep_previous = output_key == "last_message" and node_type in ("condition", "branch", "intent")
                    if value is not None and not keep_previous:
                        self.variable_manager.set_variable(output_key, value)
                self._finish_sync_node(node_id, context, output=result)
                self.variable_manager.set_variable(f"node_{node_id}_result", result)
        except Exception as error:
            self._finish_sync_node(node_id, context, error=error)
            self._log_execution_error("sync_node", error)

        return NodeResult(
            ok=context.status == NodeStatus.COMPLETED,
            node_id=node_id,
            node_type=node_type,
            output=context.output_data,
            error=context.error_message,
            execution_time=context.end_time - context.start_time,
        ).to_dict()

    def _execute_parallel_nodes(self, node_ids: List[str], input_data: Dict[str, Any], remaining_timeout: float) -> Dict[str, Any]:
        """并行执行多个节点

        Args:
            node_ids: 节点ID列表
            input_data: 输入数据
            remaining_timeout: 剩余超时时间

        Returns:
            并行执行结果（内部 dict 契约）
        """
        results = {}
        timeout_per_node = remaining_timeout / len(node_ids)

        def _run_parallel_branch(node_id: str):
            # 并行分支在独立线程访问 ORM；必须在该线程清理连接，
            # 外层 database_sync_to_async 的 close_old_connections 清不到这里。
            return run_with_db_cleanup(
                self._execute_node_recursive,
                node_id,
                input_data,
                set(),
                timeout_per_node,
            )

        with ThreadPoolExecutor(max_workers=min(len(node_ids), self.max_parallel_nodes)) as executor:
            # 提交任务
            futures = {}
            for node_id in node_ids:
                if self._check_interrupt_requested():
                    break
                future = executor.submit(_run_parallel_branch, node_id)  # 每个并行分支使用独立的访问集合
                futures[future] = node_id

            # 收集结果
            for future in as_completed(futures, timeout=remaining_timeout):
                node_id = futures[future]
                try:
                    results[node_id] = future.result()

                except Exception as e:
                    self._log_execution_error("parallel_node", e)
                    results[node_id] = NodeResult(ok=False, node_id=node_id, error=str(e)).to_dict()

        return results

    def _get_node_executor(self, node_type: str):
        """获取节点执行器

        Args:
            node_type: 节点类型

        Returns:
            节点执行器实例
        """
        # 优先使用自定义执行器
        if node_type in self.custom_node_executors:
            executor = self.custom_node_executors[node_type]
            # 如果是函数，需要包装成执行器类
            if callable(executor) and not hasattr(executor, "execute"):

                class FunctionExecutor(BaseNodeExecutor):
                    def __init__(self, func, variable_manager):
                        super().__init__(variable_manager)
                        self.func = func

                    def execute(self, node_id: str, node_config: Dict[str, Any], input_data: Dict[str, Any]) -> Any:
                        return self.func(node_id, node_config, input_data)

                return FunctionExecutor(executor, self.variable_manager)
            return executor

        # 使用注册表中的执行器
        executor_class = node_registry.get_executor(node_type)
        if executor_class:
            # 对于分支节点，需要传递起始节点ID
            if node_type in ["condition", "branch"]:
                return executor_class(self.variable_manager, self.start_node_id)
            else:
                return executor_class(self.variable_manager)

        return None
