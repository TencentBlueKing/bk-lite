"""
记忆写入节点 - 异步将内容写入记忆空间（透传输入）

作为支线节点存在，不影响主流程的输入输出。

记忆写入规则：
- 个人记忆：每个用户在每个记忆空间只有一条记忆，新内容与现有记忆合并
- 组织记忆：每个组织在每个记忆空间只有一条记忆，新内容与现有记忆合并

支持的存储引擎：
- local: 本地 PostgreSQL 存储
- mem0: Mem0 云服务
- zep: Zep 云服务
- custom: 自定义 API
"""
from typing import Any, Dict

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_log_value
from apps.opspilot.memory.engines.registry import MemoryEngineRegistry
from apps.opspilot.models.memory_mgmt import MemorySpace
from apps.opspilot.utils.chat_flow_utils.engine.core.base_executor import BaseNodeExecutor

from .context import build_memory_entity, log_memory_failure, memory_users


class MemoryWriteNode(BaseNodeExecutor):
    """记忆写入节点 - 触发异步写入任务，透传输入"""

    def execute(self, node_id: str, node_config: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
        config = node_config["data"].get("config", {})
        input_key = config.get("inputParams", "last_message")
        output_key = config.get("outputParams", "last_message")
        # 支持两种字段名：memorySpace（前端表单）和 memory_space_id（旧格式）
        memory_space_id = config.get("memorySpace") or config.get("memory_space_id")
        title = config.get("title", "")
        # 获取节点级别的模型配置（可选，覆盖记忆空间默认模型）
        model_id = config.get("llmModel")
        write_batch_size = config.get("writeBatchSize") or config.get("write_batch_size")

        message = input_data.get(input_key, "")

        if memory_space_id and message:
            try:
                # 获取记忆空间
                memory_space = MemorySpace.objects.get(id=memory_space_id)

                # 从 variable_manager 获取原始 flow_input，提取 user_id / user_ids
                flow_input = {}
                if hasattr(self, "variable_manager") and self.variable_manager:
                    flow_input = self.variable_manager.get_variable("flow_input", {}) or {}

                user_id = flow_input.get("user_id", "") or input_data.get("user_id", "")
                if not user_id:
                    user_id = "system"

                target_users = memory_users(memory_space, user_id, flow_input)
                engine = MemoryEngineRegistry.get_engine(memory_space_id)
                for target_user in target_users:
                    entity = build_memory_entity(memory_space, target_user, flow_input)
                    result = engine.write(
                        entity=entity,
                        content=message,
                        title=title or f"自动记忆-{node_id}",
                        metadata={
                            "workflow_id": self.variable_manager.get_variable("flow_id", "") if self.variable_manager else "",
                            "node_id": node_id,
                            "write_batch_size": write_batch_size,
                        },
                        model_id=model_id,
                    )
                    if not result.success:
                        logger.warning(
                            "event=workflow_memory_write_rejected node_id=%s space_id=%s",
                            safe_log_value(node_id),
                            safe_log_value(memory_space_id),
                        )
            except Exception as error:
                log_memory_failure("write", node_id, memory_space_id, error)
        else:
            logger.warning("event=workflow_memory_write_skipped node_id=%s message_empty=%s", safe_log_value(node_id), not message)

        return {output_key: message}
