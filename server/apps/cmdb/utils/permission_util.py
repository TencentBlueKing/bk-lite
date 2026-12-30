import uuid
from typing import NamedTuple

from apps.cmdb.constants.constants import APP_NAME, OPERATE, PERMISSION_INSTANCES, PERMISSION_MODEL, VIEW
from apps.cmdb.utils.base import get_current_team_from_request
from apps.cmdb.utils.condition_match import instance_matches_query_list
from apps.core.utils.permission_utils import get_permission_rules, get_permissions_rules
from apps.system_mgmt.utils.group_utils import GroupUtils

DENY_PERMISSION_PLACEHOLDER = "__cmdb_no_permission__"


class InstanceCountPermission(NamedTuple):
    permissions_map: dict
    permission_by_model: dict | None = None
    fallback_permissions_map: dict | None = None


class CmdbRulesFormatUtil:
    @staticmethod
    def _normalize_user_group_ids(group_list):
        group_list = group_list or []
        result = []
        for item in group_list:
            group_id = item.get("id") if isinstance(item, dict) else item
            if group_id is None:
                continue
            result.append(int(group_id))
        return result

    @staticmethod
    def _normalize_team_rule_ids(team_rules):
        result = set()
        for item in team_rules or []:
            team_id = item.get("id") if isinstance(item, dict) else item
            if team_id is None:
                continue
            try:
                result.add(int(team_id))
            except (TypeError, ValueError):
                continue
        return result

    @staticmethod
    def get_authorized_team_ids(user, current_team, include_children):
        current_team = int(current_team)
        from apps.core.utils.module_scope import effective_module_privilege

        if getattr(user, "is_superuser", False) or effective_module_privilege(user, "cmdb"):
            return GroupUtils.get_group_with_descendants(current_team) if include_children else [current_team]

        user_group_ids = CmdbRulesFormatUtil._normalize_user_group_ids(getattr(user, "group_list", []))
        if not user_group_ids:
            return []

        return GroupUtils.get_user_authorized_child_groups(
            user_group_list=user_group_ids,
            target_group_id=current_team,
            include_children=include_children,
        )

    @staticmethod
    def build_deny_permission_data():
        deny_value = f"{DENY_PERMISSION_PLACEHOLDER}:{uuid.uuid4().hex}"
        return {
            "permission_instances_map": {deny_value: []},
            "inst_names": [deny_value],
        }

    @staticmethod
    def build_permission_rule_map(user_teams, permission_rules, fallback_team_id=None):
        from apps.core.utils.permission_utils import iter_grant_teams

        team_permissions = {org_id: permissions for org_id, permissions in iter_grant_teams(permission_rules.get("team", []))}
        instance = permission_rules.get("instance", [])
        condition_grants = [row for row in permission_rules.get("condition") or [] if isinstance(row, dict)]
        permission_instances_map = CmdbRulesFormatUtil.format_permission_instances_list(instances=instance)
        inst_names = list(permission_instances_map.keys())

        permission_rule_map = {}
        for team in user_teams:
            team = int(team)
            if team in team_permissions:
                # 组织已有全部实例授权时，列表按组织放开。点名实例只留给后面叠加权限，
                # 不能再写进 inst_names，否则查询会把结果收成这些名字。
                permission_rule_map[team] = {
                    "permission_instances_map": permission_instances_map,
                    "inst_names": [],
                    "team_permission": list(team_permissions[team]),
                    "condition_grants": condition_grants,
                }
                continue

            if permission_instances_map or condition_grants:
                permission_rule_map[team] = {
                    "permission_instances_map": permission_instances_map,
                    "inst_names": inst_names,
                    "condition_grants": condition_grants,
                }
                continue

            permission_rule_map[team] = CmdbRulesFormatUtil.build_deny_permission_data()

        if not permission_rule_map and fallback_team_id is not None:
            permission_rule_map[int(fallback_team_id)] = CmdbRulesFormatUtil.build_deny_permission_data()

        return permission_rule_map

    @staticmethod
    def has_object_permission(obj_type, operator, model_id, permission_instances_map, instance, team_id=None, default_group_id=None):
        """
        检查用户是否有权限操作对象
        :param model_id: 模型id
        :param obj_type: 对象类型，例如 "model" 或 "instance"
        :param operator: 操作类型
        :param permission_instances_map: 实例权限映射
            # {4: {'inst_names': [], 'permission_instances_map': {}, 'team': []},
            # 6: {'inst_names': [], 'permission_instances_map': {}, 'team': []}}
        :param instance: 实例
            {'organization': [1], 'inst_name': 'VMware vCenter Server222', 'ip_addr': '10.10.41.149',
            'model_id': 'vmware_vc', '_creator': 'admin', '_id': 1132, '_labels': 'instance'}
        :param default_group_id: 默认组织ID
        :return: 是否有权限
        """
        organizations_instances_map = CmdbRulesFormatUtil.format_organizations_instances_map(permission_instances_map)

        if obj_type == "model":
            groups = instance.get("group", [])
            if default_group_id in groups and operator == VIEW:
                return True

            for group in groups:
                if group in organizations_instances_map and operator in organizations_instances_map[group]["permission"]:
                    return True

            permission_data = organizations_instances_map.get(model_id)
            if not permission_data:
                return False

            organization_permission_map = permission_data.get("organization_permission_map", {})
            for group in groups:
                if operator in organization_permission_map.get(group, set()):
                    return True

            return False

        elif obj_type == "instances":
            organizations = instance.get("organization", [])
            for organization in organizations:
                if organization in organizations_instances_map and operator in organizations_instances_map[organization]["permission"]:
                    return True

            inst_uuid = instance.get("inst_uuid")
            if inst_uuid not in (None, ""):
                permission_data = organizations_instances_map.get(str(inst_uuid))
                if permission_data:
                    organization_permission_map = permission_data.get("organization_permission_map", {})
                    for organization in organizations:
                        if operator in organization_permission_map.get(organization, set()):
                            return True

            for organization in organizations:
                org_data = permission_instances_map.get(organization)
                if org_data is None:
                    continue
                for row in org_data.get("condition_grants") or []:
                    if instance_matches_query_list(instance, row.get("query_list")) and operator in set(row.get("permission") or []):
                        return True

        return False

    @staticmethod
    def format_permission_instances_list(instances):
        """
        [{'id': '产研vc', 'name': '产研vc', 'permission': ['View']}]
        """
        result = {}
        for instance in instances:
            if instance.get("scope") == "condition" or str(instance.get("id") or "").startswith("condition:"):
                continue
            inst_name = instance["id"]
            if inst_name == "-1":
                continue
            permission = instance["permission"]
            result[inst_name] = permission
        return result

    @staticmethod
    def format_permission_instances_count_list(rules):
        result = {}
        for model_id, rule in rules.items():
            for instance in rule["instance"]:
                inst_name = instance["id"]
                if inst_name == "-1":
                    continue
                permission = instance["permission"]
                result[inst_name] = permission
        return result

    @staticmethod
    def format_search_query_list(default_group, query_list):
        """
        格式化搜索查询列表，将类型为 "str*" 的查询转换为 "str=" 查询
        :param query_list: 原始查询列表 检查是否带了 [{"field": "organization", "type": "list[]", "value": [1]}]
        :param default_group: 请求对象
        :return: 格式化后的查询列表
        """
        has_organization = any([query for query in query_list if query["field"] == "organization"])
        if not has_organization:
            query_list.append({"field": "organization", "type": "list[]", "value": [int(default_group)]})

        return query_list

    @staticmethod
    def pop_organization_query_list(query_list, permissions_map):
        """
        从查询列表中移除组织查询
        :param query_list: 查询列表
        :param permissions_map: 权限映射
        :return: 移除组织查询后的查询列表
        """
        new_query_list = []
        for query in query_list:
            if query["field"] != "organization":
                new_query_list.append(query)
        return new_query_list

    @staticmethod
    def search_organizations(query_list):
        """
        从查询列表中提取组织ID
        :param query_list: 查询列表
        :return: 组织ID列表
        """
        organization_ids = []
        for query in query_list:
            if query["field"] == "organization":
                organization_ids.extend(query["value"])
        return organization_ids

    @staticmethod
    def format_user_groups_permissions(request, model_id, permission_type=PERMISSION_INSTANCES):
        """
        格式化用户组权限映射
        :param request: 请求对象
        :param model_id: 模型ID
        :param permission_type: 权限类型
        :return: 格式化后的权限映射
        """

        current_team = get_current_team_from_request(request)
        include_children = request.COOKIES.get("include_children") == "1"
        return CmdbRulesFormatUtil.format_user_context_permissions(request.user, current_team, include_children, model_id, permission_type)

    @staticmethod
    def format_user_context_permissions(user, current_team, include_children, model_id, permission_type=PERMISSION_INSTANCES):
        from apps.core.utils.module_scope import effective_module_privilege

        privilege = effective_module_privilege(user, "cmdb")
        if privilege:
            teams = CmdbRulesFormatUtil.get_authorized_team_ids(user, current_team, include_children)
            if privilege == "admin":
                return {int(team): {"permission_instances_map": {}, "inst_names": []} for team in teams}
            return {int(team): {"__default_model": True, "permission_instances_map": {}, "inst_names": []} for team in teams}

        user_teams = CmdbRulesFormatUtil.get_authorized_team_ids(
            user=user,
            current_team=current_team,
            include_children=include_children,
        )
        if permission_type == PERMISSION_MODEL:
            return CmdbRulesFormatUtil.build_model_permission_map(
                user=user,
                current_team=current_team,
                include_children=include_children,
                user_teams=user_teams,
            )

        permission_key = f"{permission_type}.{model_id}" if model_id else permission_type
        permission_rules = get_permission_rules(
            user=user,
            current_team=current_team,
            app_name=APP_NAME,
            permission_key=permission_key,
            include_children=include_children,
        )
        if not isinstance(permission_rules, dict):
            permission_rules = {}

        return CmdbRulesFormatUtil.build_permission_rule_map(
            user_teams=user_teams,
            permission_rules=permission_rules,
            fallback_team_id=current_team,
        )

    @staticmethod
    def org_full_permission_map(user_teams):
        return {int(team): {"permission_instances_map": {}, "inst_names": []} for team in user_teams or []}

    @staticmethod
    def permission_map_for_instance(instance, permissions_map, permission_by_model=None, fallback_permissions_map=None):
        if not permission_by_model:
            return permissions_map
        model_id = str((instance or {}).get("model_id") or "")
        if model_id in permission_by_model:
            return permission_by_model[model_id]
        if fallback_permissions_map is not None:
            return fallback_permissions_map
        return permissions_map

    @staticmethod
    def count_permission_from_module_payload(payload, user_teams, fallback_team_id, shared_permissions_map):
        if not isinstance(payload, dict) or payload.get("result") is not True:
            deny_map = {int(fallback_team_id): CmdbRulesFormatUtil.build_deny_permission_data()} if fallback_team_id is not None else {}
            return InstanceCountPermission(permissions_map=deny_map)
        data = payload.get("data")
        if not isinstance(data, dict):
            deny_map = {int(fallback_team_id): CmdbRulesFormatUtil.build_deny_permission_data()} if fallback_team_id is not None else {}
            return InstanceCountPermission(permissions_map=deny_map)
        if not data or "all" in data:
            return InstanceCountPermission(permissions_map=shared_permissions_map or {})

        permission_by_model = {}
        for model_id, rules in data.items():
            if not model_id:
                continue
            permission_by_model[str(model_id)] = CmdbRulesFormatUtil.build_permission_rule_map(
                user_teams=user_teams,
                permission_rules=rules if isinstance(rules, dict) else {},
                fallback_team_id=fallback_team_id,
            )
        fallback_permissions_map = CmdbRulesFormatUtil.org_full_permission_map(user_teams)
        if not fallback_permissions_map and fallback_team_id is not None:
            fallback_permissions_map = {int(fallback_team_id): CmdbRulesFormatUtil.build_deny_permission_data()}
        return InstanceCountPermission(
            permissions_map=fallback_permissions_map,
            permission_by_model=permission_by_model,
            fallback_permissions_map=fallback_permissions_map,
        )

    @staticmethod
    def format_user_instance_count_permissions(request):
        from apps.core.utils.module_scope import effective_module_privilege

        shared_permissions_map = CmdbRulesFormatUtil.format_user_groups_permissions(request, model_id="")
        if effective_module_privilege(request.user, "cmdb"):
            return InstanceCountPermission(permissions_map=shared_permissions_map)

        current_team = get_current_team_from_request(request)
        include_children = request.COOKIES.get("include_children") == "1"
        user_teams = CmdbRulesFormatUtil.get_authorized_team_ids(
            user=request.user,
            current_team=current_team,
            include_children=include_children,
        )
        payload = get_permissions_rules(
            user=request.user,
            current_team=current_team,
            app_name=APP_NAME,
            permission_key=PERMISSION_INSTANCES,
            include_children=include_children,
        )
        return CmdbRulesFormatUtil.count_permission_from_module_payload(
            payload,
            user_teams=user_teams,
            fallback_team_id=current_team,
            shared_permissions_map=shared_permissions_map,
        )

    @staticmethod
    def _current_models_for_permission():
        from apps.cmdb.services.model import ModelManage

        return ModelManage.search_model(include_hidden=True) or []

    @staticmethod
    def _merge_model_permission(bucket, model_id, permissions):
        model_id = str(model_id)
        current = bucket.setdefault(model_id, [])
        for item in permissions or []:
            if item and item not in current:
                current.append(item)

    @staticmethod
    def build_model_permission_map(user, current_team, include_children, user_teams):
        raw = get_permissions_rules(
            user=user,
            current_team=current_team,
            app_name=APP_NAME,
            permission_key=PERMISSION_MODEL,
            include_children=include_children,
        )
        if not isinstance(raw, dict) or "data" not in raw:
            return CmdbRulesFormatUtil.build_permission_rule_map(
                user_teams=user_teams,
                permission_rules={},
                fallback_team_id=current_team,
            )

        data = raw.get("data") or {}
        if not data:
            return {int(team): {"permission_instances_map": {}, "inst_names": []} for team in user_teams} or {
                int(current_team): CmdbRulesFormatUtil.build_deny_permission_data()
            }

        if set(data) == {"all"}:
            return {int(team): {"permission_instances_map": {}, "inst_names": []} for team in user_teams}

        catalog = CmdbRulesFormatUtil._current_models_for_permission()
        grants = {int(team): {} for team in user_teams}
        for classification_id, leaf in data.items():
            if not isinstance(leaf, dict):
                continue
            named_rows = leaf.get("instance") or []
            team_rows = leaf.get("team") or []
            for team_grant in team_rows:
                try:
                    org_id = int(team_grant.get("id") if isinstance(team_grant, dict) else team_grant)
                except (TypeError, ValueError, AttributeError):
                    continue
                permissions = team_grant.get("permission") if isinstance(team_grant, dict) else [VIEW, OPERATE]
                if org_id not in grants:
                    continue
                for model in catalog:
                    if str(model.get("classification_id") or "") != str(classification_id):
                        continue
                    groups = model.get("group") or []
                    if org_id not in groups and str(org_id) not in {str(item) for item in groups}:
                        continue
                    CmdbRulesFormatUtil._merge_model_permission(grants[org_id], model.get("model_id"), permissions)
            for row in named_rows:
                if not isinstance(row, dict):
                    continue
                model_id = row.get("id")
                if model_id in (None, "", "-1", -1, "0", 0):
                    continue
                permissions = row.get("permission") or []
                model = next((item for item in catalog if str(item.get("model_id")) == str(model_id)), None)
                if model:
                    model_groups = {int(item) for item in (model.get("group") or []) if str(item).isdigit() or isinstance(item, int)}
                    target_teams = [team for team in grants if team in model_groups]
                else:
                    target_teams = list(grants)
                for team in target_teams:
                    CmdbRulesFormatUtil._merge_model_permission(grants[team], model_id, permissions)

        permission_rule_map = {}
        for team in user_teams:
            team = int(team)
            model_permissions = grants.get(team) or {}
            if not model_permissions:
                permission_rule_map[team] = CmdbRulesFormatUtil.build_deny_permission_data()
                continue
            permission_rule_map[team] = {
                "permission_instances_map": model_permissions,
                "inst_names": list(model_permissions),
            }
        if not permission_rule_map:
            permission_rule_map[int(current_team)] = CmdbRulesFormatUtil.build_deny_permission_data()
        return permission_rule_map

    @staticmethod
    def format_organizations_instances_map(permission_instances_map):
        """
        :param permission_instances_map: 权限数据
        {4: {'inst_names': ['VC-同名'], 'permission_instances_map': {'VC-同名': ['View']}, 'team': []},
        6: {'inst_names': ['VC3'], 'permission_instances_map': {'VC3': ['View', 'Operate']}, 'team': []}}
        """
        organizations_instances_map = {}
        for organizations_id, _permission_data in permission_instances_map.items():
            instances_map = _permission_data.get("permission_instances_map", {})
            condition_grants = _permission_data.get("condition_grants") or []
            if "__default_model" in _permission_data:
                organizations_instances_map[organizations_id] = {
                    "permission": {VIEW},
                    "organization": {organizations_id},
                    "organization_permission_map": {organizations_id: {VIEW}},
                }
                continue
            team_permission = _permission_data.get("team_permission")
            if not instances_map and not condition_grants:
                # 全部实例授权。没有 team_permission 时保持历史全权限。
                granted = set(team_permission or {VIEW, OPERATE})
                organizations_instances_map[organizations_id] = {
                    "permission": granted,
                    "organization": {organizations_id},
                    "organization_permission_map": {organizations_id: set(granted)},
                }
                continue
            if team_permission:
                organizations_instances_map[organizations_id] = {
                    "permission": set(team_permission),
                    "organization": {organizations_id},
                    "organization_permission_map": {organizations_id: set(team_permission)},
                }
            for inst_name, permission in instances_map.items():
                if inst_name not in organizations_instances_map:
                    organizations_instances_map[inst_name] = {
                        "permission": set(permission),
                        "organization": {organizations_id},
                        "organization_permission_map": {organizations_id: set(permission)},
                    }
                else:
                    organizations_instances_map[inst_name]["permission"].update(set(permission))
                    organizations_instances_map[inst_name]["organization"].add(organizations_id)
                    organizations_instances_map[inst_name].setdefault("organization_permission_map", {}).setdefault(organizations_id, set()).update(
                        set(permission)
                    )

        return organizations_instances_map
