"""
记忆读取节点 - 从记忆空间中检索相关记忆并注入上下文

使用方式：
1. 记忆内容会被设置到 variable_manager 的 "memory_context" 变量
2. 下游 agent 节点可以在 prompt 中使用 {{ memory_context }} 引用记忆内容
3. 记忆内容也会通过节点输出的 "memory_context" 字段传递

权限规则：
- 个人记忆空间（scope=personal）：只读取当前用户的记忆
- 团队记忆空间（scope=team）：读取组织的记忆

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


class MemoryReadNode(BaseNodeExecutor):
    """记忆读取节点"""

    def execute(self, node_id: str, node_config: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
        config = node_config["data"].get("config", {})
        input_key = config.get("inputParams", "last_message")
        output_key = config.get("outputParams", "last_message")
        # 支持两种字段名：memorySpace（前端表单）和 memory_space_id（旧格式）
        memory_space_id = config.get("memorySpace") or config.get("memory_space_id")
        top_k = config.get("top_k", 5)

        message = input_data.get(input_key, "")
        manager = getattr(self, "variable_manager", None)
        flow_input = manager.get_variable("flow_input") if manager else None
        user_id = flow_input.get("user_id", "") if isinstance(flow_input, dict) else ""
        memory_context = ""
        if memory_space_id:
            try:
                memory_space = MemorySpace.objects.get(id=memory_space_id)
                engine = MemoryEngineRegistry.get_engine(memory_space_id)
                context_parts = []
                memory_count = 0
                for target_user in memory_users(memory_space, user_id, flow_input):
                    entity = build_memory_entity(memory_space, target_user, flow_input)
                    result = engine.read(entity=entity, query=message, top_k=top_k)
                    if result.context:
                        context_parts.append(result.context)
                    memory_count += len(result.raw_memories)
                memory_context = "\n\n---\n\n".join(context_parts)
                logger.info("event=workflow_memory_read node_id=%s memory_count=%d", safe_log_value(node_id), memory_count)
            except Exception as error:
                log_memory_failure("read", node_id, memory_space_id, error)
        else:
            logger.warning("event=workflow_memory_read_skipped node_id=%s reason=no_space", safe_log_value(node_id))

        if manager:
            manager.set_variable("memory_context", memory_context)
        else:
            logger.warning("event=workflow_memory_context_skipped node_id=%s reason=no_variable_manager", safe_log_value(node_id))

        result = {output_key: message}
        if memory_context:
            result["memory_context"] = memory_context
        return result
