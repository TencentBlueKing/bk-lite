"""目标表格导入的组织可见范围、可写范围和菜单权限。"""

from collections import defaultdict
from dataclasses import dataclass

from apps.core.utils.platform_scope import bypasses_write_guard, is_readonly_scope
from apps.core.utils.viewset_utils import user_group_id_set
from apps.system_mgmt.utils.group_utils import GroupUtils


def _visible_organizations(user, client_id):
    if bypasses_write_guard(user, client_id):
        return list(GroupUtils.active_queryset().values("id", "name"))
    named = []

    def walk(nodes):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            org_id = node.get("id")
            try:
                org_id = int(org_id)
            except (TypeError, ValueError):
                org_id = None
            name = node.get("name")
            if org_id and isinstance(name, str) and name.strip():
                named.append({"id": org_id, "name": name.strip()})
            walk(node.get("subGroups") or node.get("children") or [])

    walk(getattr(user, "group_tree", None) or [])
    if named:
        active_ids = set(GroupUtils.active_queryset(id__in=[item["id"] for item in named]).values_list("id", flat=True))
        return [item for item in named if item["id"] in active_ids]
    fallback = []
    bare_ids = []
    for group in getattr(user, "group_list", None) or []:
        if isinstance(group, dict):
            org_id = group.get("id")
            name = group.get("name")
        else:
            org_id, name = group, None
        try:
            org_id = int(org_id)
        except (TypeError, ValueError):
            continue
        if isinstance(name, str) and name.strip():
            fallback.append({"id": org_id, "name": name.strip()})
        else:
            bare_ids.append(org_id)
    if bare_ids:
        fallback.extend(GroupUtils.active_queryset(id__in=bare_ids).values("id", "name"))
    return fallback


@dataclass(frozen=True)
class TargetImportScope:
    user: object
    client_id: str

    def organization_index(self) -> dict[str, list[int]]:
        grouped = defaultdict(list)
        for item in _visible_organizations(self.user, self.client_id):
            name = str(item.get("name") or "").strip()
            if name:
                grouped[name].append(item["id"])
        return grouped

    def writable_org_ids(self) -> set[int] | None:
        if bypasses_write_guard(self.user, self.client_id):
            return None
        if is_readonly_scope(self.user, self.client_id):
            return set()
        return user_group_id_set(self.user)

    def can(self, permission: str) -> bool:
        if bypasses_write_guard(self.user, self.client_id):
            return True
        if is_readonly_scope(self.user, self.client_id):
            return False
        permissions = getattr(self.user, "permission", None) or set()
        if isinstance(permissions, dict):
            permissions = permissions.get(self.client_id, set())
        return permission in permissions
