from apps.core.utils.request_stages import stage
from apps.system_mgmt.models import Group


def split_group_ids_by_sync_source(group_ids, owner_source_id):
    """把组织 id 拆成该同步源、无同步源、其他同步源。未知 id 不出现在结果里。"""
    normalized = []
    seen = set()
    for raw_group_id in group_ids or []:
        try:
            group_id = int(raw_group_id)
        except (TypeError, ValueError):
            continue
        if group_id in seen:
            continue
        seen.add(group_id)
        normalized.append(group_id)
    if not normalized:
        return [], [], []

    source_by_id = dict(Group.objects.filter(id__in=normalized).values_list("id", "sync_source_id"))
    own_source_ids = []
    local_ids = []
    foreign_ids = []
    for group_id in normalized:
        if group_id not in source_by_id:
            continue
        sync_source_id = source_by_id[group_id]
        if sync_source_id is None:
            local_ids.append(group_id)
        elif owner_source_id is not None and sync_source_id == owner_source_id:
            own_source_ids.append(group_id)
        else:
            foreign_ids.append(group_id)
    return own_source_ids, local_ids, foreign_ids


def ancestor_ids(seed_ids, rows):
    """组织树需要完整的活动祖先链，角色继承开关仅在读取角色时判断。"""
    parents = {row[0]: row[1] for row in rows}
    result = set()
    for start in seed_ids:
        current = start
        while current in parents and current not in result:
            result.add(current)
            current = parents[current]
            if not current:
                break
    return result


def inherited_role_ids(seed_ids, groups):
    """直接组织的角色始终计入。仅当上级允许继承时，才继续沿该路径取角色。"""
    by_id = {group.id: group for group in groups}
    visited = set()
    roles = set()
    for start in seed_ids:
        group = by_id.get(start)
        while group and group.id not in visited:
            visited.add(group.id)
            roles.update(role.id for role in group.roles.all())
            group = by_id.get(group.parent_id) if group.parent_id else None
            if group and not group.allow_inherit_roles:
                break
    return roles


class GroupUtils:
    @staticmethod
    def active_queryset(**filters):
        """正常使用路径的活动组织查询：始终带 is_delete=False。"""
        return Group.objects.filter(is_delete=False, **filters)

    @staticmethod
    def builtin_root():
        """活动内置根组织：parent_id 为 0 且 is_builtin=True。没有则 None。"""
        return GroupUtils.active_queryset(parent_id=0, is_builtin=True).first()

    @staticmethod
    def _group_relation_queryset(include_deleted=False):
        """活动组织投影默认排除归档；归档生命周期显式传 include_deleted=True。"""
        if include_deleted:
            return Group.objects.all()
        return GroupUtils.active_queryset()

    @staticmethod
    def get_group_with_descendants(group_ids, include_deleted=False):
        """
        获取指定组织及其所有子孙组织的ID列表（内存递归，单次数据库查询）
        :param group_ids: 组织ID或组织ID列表
        :param include_deleted: 是否包含已归档组织；默认 False（活动投影）
        :return: 包含自身及所有子孙组织的ID列表
        """
        with stage("tree"):
            return GroupUtils.get_group_with_descendants_filtered(group_ids, include_deleted=include_deleted)

    @staticmethod
    def get_group_with_descendants_filtered(group_ids, group_list=None, include_deleted=False):
        """可穿过未授权的父节点，结果只包含有权限的节点。归档节点默认截断路径。"""
        if isinstance(group_ids, (int, str)):
            group_ids = [int(group_ids)]
        else:
            group_ids = [int(gid) for gid in group_ids]

        # 单次查询获取组织父子关系（默认仅活动组织）
        all_groups_list = list(GroupUtils._group_relation_queryset(include_deleted).values_list("id", "parent_id"))
        active_ids = {gid for gid, _pid in all_groups_list}

        children_map = {}
        for gid, pid in all_groups_list:
            if pid is not None:
                children_map.setdefault(pid, []).append(gid)

        # 将 group_list 转换为 set 以提高查找效率
        allowed_set = None
        if group_list is not None:
            # group_list 可能是 [{"id": 1}, {"id": 2}] 或 [1, 2] 格式
            if group_list and isinstance(group_list[0], dict):
                allowed_set = {item["id"] for item in group_list}
            else:
                allowed_set = set(group_list)

        def collect_descendants(gid, result_set):
            if gid not in active_ids:
                return
            # 如果有权限过滤，只添加有权限的组织
            if allowed_set is None or gid in allowed_set:
                result_set.add(gid)
            # 继续递归子组织（即使当前组织无权限，子组织可能有权限）
            for child_id in children_map.get(gid, []):
                collect_descendants(child_id, result_set)

        result = set()
        for gid in group_ids:
            collect_descendants(gid, result)

        return list(result)

    @staticmethod
    def get_all_child_groups(group_id, include_self=True, group_list=None, include_deleted=False):
        """
        递归获取指定组织的所有子组织ID（仅限用户有权限的组织）

        TODO: 此方法存在 N+1 查询问题，每层递归都会查询数据库。
              请使用 get_group_with_descendants() 或 get_group_with_descendants_filtered() 替代。

        :param group_id: 父组织ID
        :param include_self: 是否包含自身
        :param group_list: 用户有权限的组织ID列表，如果为None则不过滤
        :param include_deleted: 是否包含已归档组织；默认 False（活动投影）
        :return: 组织ID列表
        """
        group_ids = set()
        relation_qs = GroupUtils._group_relation_queryset(include_deleted)
        if include_self:
            if relation_qs.filter(id=group_id).exists():
                group_ids.add(group_id)
            elif not include_deleted:
                return []

        # 获取直接子组织
        child_groups = relation_qs.filter(parent_id=group_id).values_list("id", flat=True)

        # 如果提供了 group_list，只保留用户有权限的子组织
        if group_list is not None:
            child_groups = [cid for cid in child_groups if cid in group_list]

        # 递归获取子组织的子组织
        for child_id in child_groups:
            group_ids.update(GroupUtils.get_all_child_groups(child_id, include_self=True, group_list=group_list, include_deleted=include_deleted))

        return list(group_ids)

    @staticmethod
    def get_user_authorized_child_groups(user_group_list, target_group_id, include_children=False):
        """
        获取用户有权限的组织列表（支持级联查询）
        :param user_group_list: 用户所属的组织ID列表
        :param target_group_id: 目标组织ID（从cookies中获取的current_team）
        :param include_children: 是否包含子组织
        :return: 最终的组织ID列表，用于数据查询
        """
        # 如果目标组织不在用户权限列表中，返回空
        if target_group_id not in user_group_list:
            return []

        # 归档组织不得作为活动授权范围
        if not GroupUtils.active_queryset(id=target_group_id).exists():
            return []

        # 不包含子组织，仅返回当前组织
        if not include_children:
            return [target_group_id]

        return GroupUtils.get_group_with_descendants_filtered(target_group_id, group_list=user_group_list)

    @staticmethod
    def build_group_tree(groups, is_superuser=False, user_groups=None):
        """构建组的树状结构，只展示用户有权限的组及其父级组"""
        with stage("tree"):
            user_groups = [] if user_groups is None else user_groups
            nodes = GroupUtils._build_group_dict(groups, is_superuser, user_groups)
            if not is_superuser:
                visible = GroupUtils._get_visible_groups(nodes, user_groups)
                nodes = {gid: nodes[gid] for gid in visible if gid in nodes}
            return GroupUtils._assemble_tree(nodes)

    @staticmethod
    def _build_group_dict(groups, is_superuser=False, user_groups=None):
        """
        统一的组字典构建方法，包含角色信息
        :param groups: 组查询集
        :param is_superuser: 是否超级用户
        :param user_groups: 用户组列表
        :return: 组字典
        """
        if user_groups is None:
            user_groups = []

        group_dict = {}

        for group in groups:
            # 使用预加载的 roles 数据，避免 N+1 查询
            role_ids = [role.id for role in group.roles.all()]

            group_dict[group.id] = {
                "id": group.id,
                "name": group.name,
                "subGroupCount": 0,
                "subGroups": [],
                "hasAuth": is_superuser or group.id in user_groups,
                "role_ids": role_ids,
                "is_virtual": group.is_virtual,
                "is_builtin": group.is_builtin,
                "sync_source": group.sync_source_id,
            }

            if hasattr(group, "parent_id") and group.parent_id:
                group_dict[group.id]["parentId"] = group.parent_id

        return group_dict

    @staticmethod
    def _assemble_tree(group_dict):
        """
        将组字典组装成树结构
        :param group_dict: 组字典
        :return: 根节点列表（按ID正序排序）
        """
        roots = []
        # 按 ID 顺序挂接，根与同一父级下的子组织均保持升序。
        for group_id in sorted(group_dict):
            node = group_dict[group_id]
            parent = group_dict.get(node["parentId"]) if "parentId" in node else None
            if parent:
                parent["subGroups"].append(node)
                parent["subGroupCount"] += 1
            else:
                roots.append(node)
        return roots

    @staticmethod
    def _get_visible_groups(group_dict, user_groups):
        """展示授权组织及路径上的父级，不改变父级的 hasAuth。"""
        visible = set(user_groups)
        for start in user_groups:
            current = start
            while current in group_dict and "parentId" in group_dict[current]:
                current = group_dict[current]["parentId"]
                if current in visible:
                    break
                visible.add(current)
        return visible

    @staticmethod
    def build_group_paths(groups, user_groups):
        """按输入顺序返回各直属组的完整路径，保留重复项并跳过未知组。"""
        by_id = {group.id: (group.name, getattr(group, "parent_id", None)) for group in groups}
        paths = []
        for start in user_groups:
            if start not in by_id:
                continue
            parts = []
            current = start
            while current and current in by_id:
                name, current = by_id[current]
                parts.append(name)
            paths.append("/".join(reversed(parts)))
        return paths
