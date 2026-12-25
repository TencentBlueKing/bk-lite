"""读写节点共享团队解析和个人记忆目标，不改变输入中的目标顺序与重复项。"""

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.opspilot.memory.engines.base import MemoryEntity
from apps.opspilot.models.memory_mgmt import MemorySpace


def memory_users(space, user_id, flow_input):
    user_ids = flow_input.get("user_ids") if isinstance(flow_input, dict) else None
    if space.scope == MemorySpace.SCOPE_PERSONAL and user_ids:
        return list(user_ids)
    return [user_id]


def build_memory_entity(memory_space: MemorySpace, user_id: str, flow_input: dict = None) -> MemoryEntity:
    if memory_space.scope == MemorySpace.SCOPE_PERSONAL:
        return MemoryEntity(user_id=user_id)

    # 兼容旧版团队列表；缺省时沿用空间首个组织，显式值非法则交给节点处理。
    team = flow_input.get("team") if isinstance(flow_input, dict) else None
    if isinstance(team, (list, tuple)):
        team = team[0] if team else None
    if team is not None and str(team).strip():
        return MemoryEntity(organization_id=int(team))
    teams = memory_space.team or []
    return MemoryEntity(organization_id=teams[0] if teams else None)


def log_memory_failure(stage, node_id, space_id, error):
    logger.error(
        "event=workflow_memory_failed node_id=%s space_id=%s failed_stage=%s error_type=%s",
        safe_log_value(node_id),
        safe_log_value(space_id),
        stage,
        type(error).__name__,
        exc_info=safe_exception_info(error),
    )
