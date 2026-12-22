"""补丁目标对应的节点管理上下文。"""

from apps.core.constants import CONTAINER_NODE_TYPE
from apps.patch_mgmt.constants import PatchTargetSource
from apps.patch_mgmt.models import PatchTarget
from apps.patch_mgmt.services.target_execution_route import require_node_management


def _container_nodes():
    require_node_management()
    from apps.node_mgmt.models import Node

    return Node.objects.filter(node_type=CONTAINER_NODE_TYPE)


def is_container_target(target: PatchTarget) -> bool:
    """仅节点管理纳入且当前 Node 明确为 container 时返回 True。"""
    if target.source_type != PatchTargetSource.NODE_MGMT or not target.node_id:
        return False
    return _container_nodes().filter(pk=target.node_id).exists()


def container_target_ids(target_ids: list[int]) -> list[int]:
    """批量返回对应容器节点的补丁目标 ID，避免逐主机查询。"""
    targets = dict(
        PatchTarget.objects.filter(pk__in=target_ids, source_type=PatchTargetSource.NODE_MGMT)
        .exclude(node_id="")
        .values_list("id", "node_id")
    )
    if not targets:
        return []
    container_ids = set(_container_nodes().filter(pk__in=targets.values()).values_list("id", flat=True))
    return sorted(target_id for target_id, node_id in targets.items() if node_id in container_ids)
