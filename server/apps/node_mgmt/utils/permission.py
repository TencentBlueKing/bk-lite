from django.db.models import Q

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.utils.current_team_scope import (
    _normalize_organization_ids,
    assert_unassigned_catalog_access,
    is_persisted_superuser,
    missing_organization_q,
    resolve_assignable_organization_ids,
    resolve_current_team_data_scope,
    scope_permission_queryset,
    validate_assignable_organizations,
)
from apps.core.utils.permission_utils import (
    get_instance_permission_map,
    get_permissions_rules,
    grant_team_permissions,
    union_grant_permissions,
)
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.web_utils import WebUtils
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models.sidecar import ChildConfig, CollectorConfiguration, Node, NodeOrganization
from apps.rpc.system_mgmt import SystemMgmt


def normalize_ids(values):
    if not values:
        return []
    if not isinstance(values, list):
        values = [values]
    return [str(value) for value in values if value is not None and str(value) != ""]


def normalize_orgs(values):
    if values is None:
        return set()
    try:
        return set(_normalize_organization_ids(values))
    except BaseAppException:
        return set()


def _normalize_region_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _merge_instance_row(instances, index, row):
    if not isinstance(row, dict):
        return
    node_id = row.get("id")
    if node_id in (None, "", -1, "-1", 0, "0"):
        return
    sid = str(node_id)
    existing = index.get(sid)
    if existing is None:
        stored = dict(row)
        instances.append(stored)
        index[sid] = stored
        return
    existing["permission"] = union_grant_permissions(existing.get("permission"), row.get("permission"))


def get_node_data_permission(user, current_team, include_children=False, organization_ids=None):
    """按配置页保存的 instance/云区域规则解析节点数据权限。"""
    module_result = get_permissions_rules(
        user,
        current_team,
        "node_mgmt",
        NodeConstants.INSTANCE_MODULE,
        include_children=include_children,
    )
    if not isinstance(module_result, dict) or module_result.get("result") is False:
        return {}

    data = module_result.get("data")
    if not isinstance(data, dict):
        return {}

    if "all" in data or not data:
        team = module_result.get("team") or []
        all_bucket = data.get("all")
        if isinstance(all_bucket, dict) and all_bucket.get("team"):
            team = all_bucket.get("team")
        return {"instance": [], "team": list(team)}

    instances = []
    index = {}
    region_team_grants = {}
    for region_key, bucket in data.items():
        if not isinstance(bucket, dict):
            continue
        for row in bucket.get("instance") or []:
            _merge_instance_row(instances, index, row)
        if bucket.get("team"):
            region_id = _normalize_region_id(region_key)
            if region_id is not None:
                region_team_grants[region_id] = bucket.get("team")

    if region_team_grants:
        queryset = Node.objects.filter(cloud_region_id__in=region_team_grants).prefetch_related("nodeorganization_set")
        org_ids = [org_id for org_id in (organization_ids or []) if org_id not in (None, "")]
        if org_ids:
            queryset = queryset.filter(nodeorganization__organization__in=org_ids).distinct()
        for node in queryset:
            team_permissions = grant_team_permissions(
                region_team_grants.get(node.cloud_region_id),
                get_node_organizations(node),
            )
            if not team_permissions:
                continue
            _merge_instance_row(
                instances,
                index,
                {"id": str(node.id), "permission": team_permissions},
            )

    return {"instance": instances, "team": []}


def get_node_permission(request):
    include_children = request.COOKIES.get("include_children", "0") == "1"
    current_team = get_current_team(request)
    user = get_request_user(request)

    if current_team in (None, "") or user is None:
        return {}

    try:
        current_team_int = next(iter(_normalize_organization_ids([current_team])))
    except BaseAppException:
        return {}

    scope_result = SystemMgmt(is_local_client=True).get_authorized_groups_scoped(
        {
            "username": getattr(user, "username", ""),
            "domain": getattr(user, "domain", "domain.com"),
            "current_team": current_team_int,
            "is_superuser": getattr(user, "is_superuser", False),
            "app": "node",
        },
        include_children=include_children,
    )
    if not isinstance(scope_result, dict) or not scope_result.get("result") or not isinstance(scope_result.get("data"), list):
        return {}

    try:
        authorized_groups = _normalize_organization_ids(scope_result["data"])
    except BaseAppException:
        return {}
    if not authorized_groups or current_team_int not in authorized_groups:
        return {}

    permission = get_node_data_permission(
        user,
        current_team_int,
        include_children=include_children,
        organization_ids=authorized_groups,
    )
    return permission if isinstance(permission, dict) else {}


def get_request_user(request):
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", True):
        return user
    return getattr(request, "_force_auth_user", user)


def get_authorized_node_queryset(request, permission=None):
    permission = permission or get_node_permission(request)
    scope = resolve_current_team_data_scope(request)
    return scope_permission_queryset(
        Node,
        permission,
        scope,
        team_key="nodeorganization__organization__in",
        id_key="id__in",
    )


def get_catalog_node_queryset(request, permission=None):
    permission = permission or get_node_permission(request)
    if assert_unassigned_catalog_access(request):
        return Node.objects.filter(missing_organization_q(NodeOrganization, fk_name="node_id"))
    return get_authorized_node_queryset(request, permission)


def get_authorized_collector_configuration_queryset(request, permission=None):
    permission = permission or get_node_permission(request)
    authorized_node_ids = list(get_authorized_node_queryset(request, permission).distinct().values_list("id", flat=True))
    username = getattr(get_request_user(request), "username", "")

    filters = Q()
    if authorized_node_ids:
        filters |= Q(nodes__id__in=authorized_node_ids)
    if username:
        filters |= Q(created_by=username, nodes__isnull=True)

    if not filters:
        return CollectorConfiguration.objects.none()

    return CollectorConfiguration.objects.filter(filters).distinct()


def get_authorized_child_config_queryset(request, permission=None):
    authorized_configs = get_authorized_collector_configuration_queryset(request, permission)
    return ChildConfig.objects.filter(collector_config__in=authorized_configs).distinct()


def get_mutable_collector_configuration_queryset(request, permission=None):
    authorized_configs = get_authorized_collector_configuration_queryset(request, permission)
    username = getattr(get_request_user(request), "username", "")

    writable_unbound_ids = []
    if username:
        writable_unbound_ids = list(authorized_configs.filter(created_by=username, nodes__isnull=True).values_list("id", flat=True))

    writable_bound_ids = []
    bound_config_ids = list(authorized_configs.filter(nodes__isnull=False).values_list("id", flat=True).distinct())
    if bound_config_ids:
        assignable_orgs = set(resolve_assignable_organization_ids(request))
        impacted_orgs_by_config = {config_id: set() for config_id in bound_config_ids}
        associated_nodes_by_config = {config_id: set() for config_id in bound_config_ids}
        assigned_nodes_by_config = {config_id: set() for config_id in bound_config_ids}
        for config_id, node_id, organization_id in CollectorConfiguration.objects.filter(id__in=bound_config_ids).values_list(
            "id", "nodes__id", "nodes__nodeorganization__organization"
        ):
            if node_id is None:
                continue
            associated_nodes_by_config[config_id].add(node_id)
            if organization_id is not None:
                assigned_nodes_by_config[config_id].add(node_id)
                impacted_orgs_by_config[config_id].add(organization_id)
        writable_bound_ids = [
            config_id
            for config_id, impacted_orgs in impacted_orgs_by_config.items()
            if associated_nodes_by_config[config_id]
            and associated_nodes_by_config[config_id] == assigned_nodes_by_config[config_id]
            and impacted_orgs.issubset(assignable_orgs)
        ]

    writable_ids = list(dict.fromkeys([*writable_unbound_ids, *writable_bound_ids]))
    if not writable_ids:
        return CollectorConfiguration.objects.none()

    return CollectorConfiguration.objects.filter(id__in=writable_ids).distinct()


def get_mutable_child_config_queryset(request, permission=None):
    writable_configs = get_mutable_collector_configuration_queryset(request, permission)
    return ChildConfig.objects.filter(collector_config__in=writable_configs).distinct()


def get_node_organizations(node):
    return {relation.organization for relation in node.nodeorganization_set.all()}


def get_node_permissions(node, permission):
    instance_permission_map = get_instance_permission_map(permission)
    node_id = str(node.id)
    team_permissions = grant_team_permissions(permission.get("team", []), get_node_organizations(node))
    named = instance_permission_map.get(node_id)
    if named is not None:
        return union_grant_permissions(team_permissions, named) or list(named)
    if team_permissions:
        return team_permissions

    return []


def add_node_permissions(permission, items):
    instance_permission_map = get_instance_permission_map(permission)
    for node_info in items:
        node_id = str(node_info["id"])
        team_permissions = grant_team_permissions(permission.get("team", []), node_info.get("organization") or [])
        named = instance_permission_map.get(node_id)
        if named is not None:
            node_info["permission"] = union_grant_permissions(team_permissions, named) or list(named)
            continue
        node_info["permission"] = team_permissions or NodeConstants.DEFAULT_PERMISSION


def authorize_node_ids(request, node_ids, required_permission="Operate"):
    normalized_ids = normalize_ids(node_ids)
    if not normalized_ids:
        return None, WebUtils.response_error(error_message="node_ids is required")

    existing_node_ids = set(Node.objects.filter(id__in=normalized_ids).values_list("id", flat=True))
    if any(node_id not in existing_node_ids for node_id in normalized_ids):
        return None, WebUtils.response_error(error_message="node does not exist")

    permission = get_node_permission(request)
    user = get_request_user(request)
    nodes = list(
        get_authorized_node_queryset(request, permission=permission).filter(id__in=normalized_ids).prefetch_related("nodeorganization_set").distinct()
    )
    node_map = {str(node.id): node for node in nodes}
    missing_ids = [node_id for node_id in normalized_ids if node_id not in node_map]
    if missing_ids and is_persisted_superuser(user):
        extra_nodes = list(
            Node.objects.filter(id__in=missing_ids)
            .filter(missing_organization_q(NodeOrganization, fk_name="node_id"))
            .prefetch_related("nodeorganization_set")
        )
        for node in extra_nodes:
            node_map[str(node.id)] = node
    if any(node_id not in node_map for node_id in normalized_ids):
        return None, WebUtils.response_403("User does not have permission to operate this node")

    unauthorized_ids = []
    for node_id in normalized_ids:
        node = node_map[node_id]
        if is_persisted_superuser(user) and not get_node_organizations(node):
            continue
        if required_permission not in get_node_permissions(node, permission):
            unauthorized_ids.append(node_id)
    if unauthorized_ids:
        return None, WebUtils.response_403("User does not have permission to operate this node")

    return [node_map[node_id] for node_id in normalized_ids], None


def authorize_collector_configuration_ids(request, config_ids, permission=None):
    normalized_ids = normalize_ids(config_ids)
    if not normalized_ids:
        return None, WebUtils.response_error(error_message="collector_configuration_ids is required")

    configurations = list(CollectorConfiguration.objects.filter(id__in=normalized_ids).distinct())
    configuration_map = {str(config.id): config for config in configurations}
    if any(config_id not in configuration_map for config_id in normalized_ids):
        return None, WebUtils.response_error(error_message="collector configuration does not exist")

    authorized_configurations = list(get_authorized_collector_configuration_queryset(request, permission).filter(id__in=normalized_ids).distinct())
    authorized_map = {str(config.id): config for config in authorized_configurations}
    unauthorized_ids = [config_id for config_id in normalized_ids if config_id not in authorized_map]
    if unauthorized_ids:
        return None, WebUtils.response_403("User does not have permission to operate this configuration")

    return [authorized_map[config_id] for config_id in normalized_ids], None


def authorize_mutable_collector_configuration_ids(request, config_ids, permission=None):
    normalized_ids = normalize_ids(config_ids)
    if not normalized_ids:
        return None, WebUtils.response_error(error_message="collector_configuration_ids is required")

    configurations = list(CollectorConfiguration.objects.filter(id__in=normalized_ids).distinct())
    configuration_map = {str(config.id): config for config in configurations}
    if any(config_id not in configuration_map for config_id in normalized_ids):
        return None, WebUtils.response_error(error_message="collector configuration does not exist")

    writable_configurations = list(get_mutable_collector_configuration_queryset(request, permission).filter(id__in=normalized_ids).distinct())
    writable_map = {str(config.id): config for config in writable_configurations}
    unauthorized_ids = [config_id for config_id in normalized_ids if config_id not in writable_map]
    if unauthorized_ids:
        return None, WebUtils.response_403("User does not have permission to modify this configuration")

    return [writable_map[config_id] for config_id in normalized_ids], None


def authorize_child_config_ids(request, child_config_ids, permission=None):
    normalized_ids = normalize_ids(child_config_ids)
    if not normalized_ids:
        return None, WebUtils.response_error(error_message="child_config_ids is required")

    child_configs = list(ChildConfig.objects.filter(id__in=normalized_ids).select_related("collector_config").distinct())
    child_config_map = {str(config.id): config for config in child_configs}
    if any(config_id not in child_config_map for config_id in normalized_ids):
        return None, WebUtils.response_error(error_message="child config does not exist")

    authorized_child_configs = list(get_authorized_child_config_queryset(request, permission).filter(id__in=normalized_ids).distinct())
    authorized_map = {str(config.id): config for config in authorized_child_configs}
    unauthorized_ids = [config_id for config_id in normalized_ids if config_id not in authorized_map]
    if unauthorized_ids:
        return None, WebUtils.response_403("User does not have permission to operate this child configuration")

    return [authorized_map[config_id] for config_id in normalized_ids], None


def authorize_mutable_child_config_ids(request, child_config_ids, permission=None):
    normalized_ids = normalize_ids(child_config_ids)
    if not normalized_ids:
        return None, WebUtils.response_error(error_message="child_config_ids is required")

    child_configs = list(ChildConfig.objects.filter(id__in=normalized_ids).select_related("collector_config").distinct())
    child_config_map = {str(config.id): config for config in child_configs}
    if any(config_id not in child_config_map for config_id in normalized_ids):
        return None, WebUtils.response_error(error_message="child config does not exist")

    writable_child_configs = list(get_mutable_child_config_queryset(request, permission).filter(id__in=normalized_ids).distinct())
    writable_map = {str(config.id): config for config in writable_child_configs}
    unauthorized_ids = [config_id for config_id in normalized_ids if config_id not in writable_map]
    if unauthorized_ids:
        return None, WebUtils.response_403("User does not have permission to modify this child configuration")

    return [writable_map[config_id] for config_id in normalized_ids], None


def authorize_target_organizations(request, node, organizations):
    if organizations is None:
        return None

    try:
        validate_assignable_organizations(request, organizations)
    except BaseAppException:
        return WebUtils.response_403("User does not have permission to assign nodes to these organizations")

    return None
