"""初始化时移除曾经写入模板市场的条件组 / 汇聚 Demo。"""

from __future__ import annotations

from django.utils import timezone

from apps.core.logger import workflow_logger as logger
from apps.workflow.models import Workflow
from apps.workflow.services.builtin_workflows import builtin_engine_name

_DEMO_KEYS = (
    "condition_group_or_exits",
    "condition_groups_relation_or",
    "explicit_join_three",
    "branch_then_join",
)


def ensure_builtin_learning_workflows(
    *,
    team_id: int,
    username: str,
    domain: str = "domain.com",
    register_conductor: bool = True,
) -> list[Workflow]:
    """这些 Demo 不再投放。初始化时把已经写入的记录标为删除。"""
    del register_conductor
    if team_id <= 0:
        raise ValueError("team_id 非法")
    engine_names = [builtin_engine_name(team_id, key) for key in _DEMO_KEYS]
    retired = list(Workflow.all_objects.filter(engine_name__in=engine_names, deleted_at__isnull=True))
    if not retired:
        return []
    Workflow.all_objects.filter(pk__in=[item.pk for item in retired]).update(
        deleted_at=timezone.now(),
        enabled=False,
        updated_by=username,
        updated_by_domain=domain,
    )
    logger.info("已从模板市场移除条件组 / 汇聚 Demo 实例: team_id=%s count=%s", team_id, len(retired))
    return retired
