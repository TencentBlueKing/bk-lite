import datetime
import json
import os
import time
from datetime import date
from datetime import datetime as _datetime
from datetime import timezone as _timezone
from functools import reduce, wraps
from operator import or_
from types import SimpleNamespace
from typing import Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Count, Q
from django.db.models.functions import TruncDate, TruncHour, TruncMinute, TruncMonth
from django.utils import timezone

import nats_client
from apps.cmdb.constants.constants import (
    ENUM_SELECT_MODE_MULTIPLE,
    INSTANCE,
    OPERATE,
    PERMISSION_INSTANCES,
    PERMISSION_MODEL,
    PERMISSION_TASK,
    VIEW,
    CollectRunStatusType,
)
from apps.cmdb.display_field.cache import ExcludeFieldsCache
from apps.cmdb.display_field.constants import (
    DISPLAY_FIELD_TYPES,
    DISPLAY_SUFFIX,
    FIELD_TYPE_ENUM,
    FIELD_TYPE_ORGANIZATION,
    FIELD_TYPE_TABLE,
    FIELD_TYPE_TAG,
    FIELD_TYPE_USER,
    USER_DISPLAY_FORMAT,
)
from apps.cmdb.display_field.handler import DisplayFieldConverter, DisplayFieldHandler
from apps.cmdb.graph.drivers.graph_client import GraphClient
from apps.cmdb.models.change_record import CREATE_INST, DELETE_INST, OPERATE_TYPE_CHOICES, UPDATE_INST, ChangeRecord
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.models.config_file_version import ConfigFileVersion, ConfigFileVersionStatus
from apps.cmdb.services import rack_room
from apps.cmdb.services.application_system import build_application_system_row
from apps.cmdb.services.asset_overview_query import (
    AssetOverviewQueryError,
    build_classification_count_items,
    list_model_association_options,
    normalize_text_list,
    query_cloud_region_resource_counts,
)
from apps.cmdb.services.classification import ClassificationManage
from apps.cmdb.services.cloud_region_display import attach_cloud_region_display_to_instance, attach_cloud_region_display_to_mapping
from apps.cmdb.services.config_file_service import ConfigFileService
from apps.cmdb.services.context_permission import authorized_teams_for_identity
from apps.cmdb.services.context_permission import build_instance_count_permission as _build_nats_instance_count_permission
from apps.cmdb.services.context_permission import build_model_picker_permission_map as _build_nats_model_picker_permission_map
from apps.cmdb.services.context_permission import build_permission_map as _build_nats_permission_map
from apps.cmdb.services.context_permission import normalize_permission_user as _normalize_permission_user
from apps.cmdb.services.host_zombie_whitelist import ensure_host_zombie_whitelist_attr
from apps.cmdb.services.instance import InstanceManage
from apps.cmdb.services.model import ModelManage
from apps.cmdb.services.model_visibility import BusinessModelVisibility
from apps.cmdb.services.module_ingest import CmdbModuleIngestService
from apps.cmdb.services.rack_room import format_rack_location_label, parse_rack_location
from apps.cmdb.services.region_resource_overview import build_region_resource_items, extract_region_options
from apps.cmdb.services.service_tree import expand_systems_to_host_uuids_via_service_tree
from apps.cmdb.utils.base import get_default_group_id
from apps.cmdb.utils.config_file_path import validate_absolute_path
from apps.cmdb.utils.permission_util import CmdbRulesFormatUtil
from apps.core.logger import cmdb_logger as logger
from apps.core.module_push_contract import EVENT_LIFECYCLE
from apps.core.utils.projection import pick_attrs, pick_items
from apps.core.utils.time_util import parse_rfc3339_utc
from apps.core.utils.trend_granularity import resolve_trend_group_by_from_range
from apps.module_link.monitored_host import build_monitored_host_row
from apps.rpc.topology_limits import NETWORK_STATUS_TOPOLOGY_DEFAULT_NODES, NETWORK_STATUS_TOPOLOGY_MAX_NODES
from apps.system_mgmt.models import Group, User
from apps.system_mgmt.utils.group_utils import GroupUtils

_MANUAL_CONFIG_FILE_MODELS = frozenset({"host", "switch", "router", "firewall", "loadbalance"})
_MANUAL_CONFIG_FILE_MAX_ITEMS = 50
_MANUAL_CONFIG_FILE_MAX_CONTENTS = 5
_MANUAL_CONFIG_FILE_VERSION_GAP_SECONDS = 0.002

_CHANGE_TREND_MAX_SPAN_SECONDS = {
    "minute": int(os.getenv("CMDB_CHANGE_TREND_MAX_SPAN_MINUTE", str(7 * 24 * 3600))),
    "hour": int(os.getenv("CMDB_CHANGE_TREND_MAX_SPAN_HOUR", str(90 * 24 * 3600))),
    "day": int(os.getenv("CMDB_CHANGE_TREND_MAX_SPAN_DAY", str(730 * 24 * 3600))),
    "month": int(os.getenv("CMDB_CHANGE_TREND_MAX_SPAN_MONTH", str(10 * 365 * 24 * 3600))),
}

_RPC_TRANSPORT_KEYS = {"_timeout", "_raw"}


def _parse_collect_task_id(value):
    from apps.core.exceptions.base_app_exception import BaseAppException

    if isinstance(value, bool) or value is None:
        raise BaseAppException("invalid")
    if isinstance(value, int):
        task_id = value
    elif isinstance(value, str) and value.strip().isdigit():
        task_id = int(value.strip())
    else:
        raise BaseAppException("invalid")
    if task_id < 1:
        raise BaseAppException("invalid")
    return task_id


@nats_client.register
def cmdb_get_collect_task_hosts(query_data):
    """按采集任务返回 get_hosts 的字段名和列表。不记录主机列表。"""
    import apps.cmdb.node_configs  # noqa: F401
    from apps.cmdb.models.collect_model import CollectModels
    from apps.cmdb.node_configs.config_factory import NodeParamsFactory
    from apps.core.exceptions.base_app_exception import BaseAppException

    if not isinstance(query_data, dict):
        raise BaseAppException("invalid")
    task_id = _parse_collect_task_id(query_data.get("collect_task_id"))
    task = CollectModels.objects.filter(id=task_id).first()
    if task is None:
        raise BaseAppException("not_found")
    try:
        node_params = NodeParamsFactory.get_node_params(task, resolve_credentials=False)
        host_field, hosts = node_params.get_hosts()
    except Exception as error:
        logger.warning(
            "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=build_hosts error_type=%s",
            task_id,
            type(error).__name__,
        )
        raise BaseAppException("hosts_unavailable") from error
    if host_field not in {"hosts", "hostname", "host"}:
        raise BaseAppException("invalid_host_field")
    return {"host_field": host_field, "hosts": "" if hosts is None else str(hosts)}


@nats_client.register
def cmdb_get_custom_script(query_data):
    """按采集任务返回当前自定义脚本。不记录脚本正文。"""
    from apps.cmdb.constants.constants import CollectPluginTypes
    from apps.cmdb.models.collect_model import CollectModels
    from apps.cmdb.models.custom_collect_plugin import CustomCollectPlugin
    from apps.core.exceptions.base_app_exception import BaseAppException

    if not isinstance(query_data, dict):
        raise BaseAppException("invalid")
    task_id = query_data.get("collect_task_id")
    task = CollectModels.objects.filter(id=task_id, task_type=CollectPluginTypes.CUSTOM_SCRIPT).first()
    if task is None:
        raise BaseAppException("not_found")
    plugin = CustomCollectPlugin.objects.filter(id=(task.params or {}).get("custom_plugin_pk")).first()
    if plugin is None:
        raise BaseAppException("plugin_missing")
    return {
        **pick_attrs(plugin, "plugin_id", "content", "shell", "os_type", "version"),
        "checksum": plugin.content_checksum,
    }


@nats_client.register
def cmdb_count_credential_refs(credential_ids):
    """供系统管理删除/变更凭据前查询 CMDB 任务引用数。"""
    if not isinstance(credential_ids, list) or len(credential_ids) > 100 or any(not isinstance(value, str) or not value for value in credential_ids):
        return {"result": False, "message": "invalid"}
    counts = {
        credential_id: CollectModels.objects.filter(
            credential__contains=[{"credential_source": "vault", "vault_credential_id": credential_id}]
        ).count()
        for credential_id in dict.fromkeys(credential_ids)
    }
    return {"result": True, "data": {"counts": counts}}


def _accept_legacy_rpc_kwargs(func):
    """迁移期同时接收 params envelope 与旧版顶层 RPC kwargs。"""

    @wraps(func)
    def wrapper(params=None, **legacy_kwargs):
        legacy_kwargs = {key: value for key, value in legacy_kwargs.items() if key not in _RPC_TRANSPORT_KEYS}
        if params is None:
            normalized = legacy_kwargs
        elif isinstance(params, dict):
            conflicts = sorted(set(params).intersection(legacy_kwargs))
            if conflicts:
                raise ValueError(f"CMDB RPC params conflict: {conflicts}")
            normalized = {**params, **legacy_kwargs}
        elif legacy_kwargs:
            # list_instances 的业务查询条件也名为 params；旧顶层调用会绑定到该形参。
            normalized = {"params": params, **legacy_kwargs}
        else:
            raise ValueError("CMDB RPC params must be an object")
        return func(normalized)

    return wrapper


def _normalize_to_list(value):
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return [item for item in value if item not in (None, "")]
    return [value]


def _require_uuid_protocol(params):
    if str((params or {}).get("protocol_version") or "") != "2":
        raise ValueError("unsupported CMDB identity protocol version")


def _reject_legacy_numeric_locators(params, *keys):
    """Reject legacy graph/numeric identity keys with a clear error."""
    params = params or {}
    present = [key for key in keys if params.get(key) not in (None, "", [])]
    if present:
        raise ValueError(f"legacy numeric locators {present} are no longer supported; use UUID params")


def _build_nats_model_permission_map(user_info):
    permission_map = _build_nats_permission_map(user_info, permission_type=PERMISSION_MODEL)
    if permission_map is None:
        return None

    default_group_id = get_default_group_id()[0]
    current_team = int((user_info or {}).get("team") or 0)

    if default_group_id != current_team and default_group_id not in permission_map:
        permission_map[default_group_id] = {
            "permission_instances_map": {},
            "inst_names": [],
        }

    return permission_map


def _resolve_nats_cmdb_language(user_info=None):
    user_info = user_info or {}
    user = user_info.get("user")
    raw_language = user_info.get("locale") or user_info.get("language") or getattr(user, "locale", None) or user_info.get("LANGUAGE_CODE") or "zh-CN"
    return "en" if str(raw_language).lower().startswith("en") else "zh-Hans"


def _resolve_cmdb_catalog_language(language=None, locale=None, user_info=None):
    raw = language or locale
    if not raw and isinstance(user_info, dict):
        raw = user_info.get("locale") or user_info.get("language")
    if not raw:
        return "en"
    return "en" if str(raw).lower().startswith("en") else "zh-Hans"


def _get_collect_task_queryset(user_info):
    user_info = user_info or {}
    team = user_info.get("team")
    include_children = user_info.get("include_children", False)

    if team is None:
        return CollectModels.objects.none()

    current_team = int(team)
    team_ids = GroupUtils.get_group_with_descendants(current_team) if include_children else [current_team]
    team_queries = [Q(team__contains=[team_id]) | Q(team__contains=[str(team_id)]) for team_id in team_ids]
    if not team_queries:
        return CollectModels.objects.none()

    return CollectModels.objects.filter(is_system=False).filter(reduce(or_, team_queries)).distinct()


def _collect_task_instance_keys(user_info):
    keys = set()
    for instances in _get_collect_task_queryset(user_info).values_list("instances", flat=True):
        if not isinstance(instances, list):
            continue
        for item in instances:
            if not isinstance(item, dict):
                continue
            key = item.get("inst_uuid") if item.get("inst_uuid") not in (None, "") else item.get("_id")
            if key not in (None, ""):
                keys.add(str(key))
    return keys


def _collect_instance_alias_keys(entity):
    aliases = []
    for candidate in (entity.get("inst_uuid"), entity.get("_id"), entity.get("id")):
        if candidate in (None, ""):
            continue
        key = str(candidate)
        if key not in aliases:
            aliases.append(key)
    return aliases


def _find_collect_instance_alias(parent, key):
    parent.setdefault(key, key)
    root = key
    while parent[root] != root:
        root = parent[root]
    while key != root:
        parent[key], key = root, parent[key]
    return root


def _merge_collect_instance_aliases(parent, aliases):
    if not aliases:
        return
    root = _find_collect_instance_alias(parent, aliases[0])
    for alias in aliases[1:]:
        parent[_find_collect_instance_alias(parent, alias)] = root


def _nats_count_username(user_info):
    user = (user_info or {}).get("user")
    if hasattr(user, "username"):
        return user.username or ""
    return str(user or "")


def _model_inst_count_for_user(user_info, count_permission):
    return InstanceManage.model_inst_count(
        permissions_map=count_permission.permissions_map,
        creator=_nats_count_username(user_info),
        permission_by_model=count_permission.permission_by_model,
        fallback_permissions_map=count_permission.fallback_permissions_map,
    )


def _group_inst_count_for_user(user_info, count_permission, group_by_attr, params=None):
    return InstanceManage.group_inst_count(
        group_by_attr=group_by_attr,
        permissions_map=count_permission.permissions_map,
        params=params,
        creator=_nats_count_username(user_info),
        permission_by_model=count_permission.permission_by_model,
        fallback_permissions_map=count_permission.fallback_permissions_map,
    )


def _authorized_collect_instance_keys(task_keys, permissions_map, creator="", count_permission=None):
    """任务挂载钥匙与当前用户有权实例求交，排除已删/无权实例。同一实例的 uuid/_id 只计一次。"""
    if not task_keys:
        return set()

    uuid_keys = []
    id_keys = []
    for key in task_keys:
        if str(key).isdigit():
            id_keys.append(int(key))
        else:
            uuid_keys.append(str(key))

    query_batches = []
    if uuid_keys:
        query_batches.append([{"field": "inst_uuid", "type": "str[]", "value": uuid_keys}])
    if id_keys:
        query_batches.append([{"field": "id", "type": "id[]", "value": id_keys}])

    permission_by_model = getattr(count_permission, "permission_by_model", None) if count_permission is not None else None
    fallback_permissions_map = getattr(count_permission, "fallback_permissions_map", None) if count_permission is not None else None
    if count_permission is not None and permission_by_model is None:
        permissions_map = count_permission.permissions_map
    format_permission_dict = None if permission_by_model is not None else InstanceManage._build_format_permission_dict(permissions_map or {}, creator)

    parent = {}
    matched_keys = set()
    with GraphClient() as ag:
        for params in query_batches:
            if permission_by_model is not None:
                query_kwargs = {
                    "format_permission_dict": {},
                    "format_permission_by_model": {
                        str(model_id): InstanceManage._build_format_permission_dict(model_map or {}, creator)
                        for model_id, model_map in permission_by_model.items()
                    },
                    "fallback_format_permission_dict": InstanceManage._build_format_permission_dict(
                        fallback_permissions_map if fallback_permissions_map is not None else permissions_map,
                        creator,
                    ),
                }
            else:
                query_kwargs = {"format_permission_dict": format_permission_dict or {}}
            entities, _ = ag.query_entity(
                INSTANCE,
                params,
                **query_kwargs,
            )
            for entity in entities or []:
                aliases = _collect_instance_alias_keys(entity)
                if not aliases or not any(alias in task_keys for alias in aliases):
                    continue
                _merge_collect_instance_aliases(parent, aliases)
                matched_keys.update(aliases)

    return {_find_collect_instance_alias(parent, key) for key in matched_keys}


def _build_authoritative_maps(instances, attrs):
    org_ids = set()
    user_ids = set()
    enum_name_maps = {}

    for attr in attrs:
        if attr.get("is_display_field"):
            continue

        attr_id = attr.get("attr_id")
        attr_type = attr.get("attr_type")

        if attr_type == FIELD_TYPE_ENUM:
            enum_name_maps[attr_id] = {str(option.get("id")): option.get("name") for option in attr.get("option", []) if option}
            continue

        if attr_type not in {FIELD_TYPE_ORGANIZATION, FIELD_TYPE_USER}:
            continue

        for instance in instances:
            raw_value = instance.get(attr_id)
            values = _normalize_to_list(raw_value)
            if attr_type == FIELD_TYPE_ORGANIZATION:
                org_ids.update(values)
            else:
                user_ids.update(values)

    group_name_map = {group["id"]: group["name"] for group in Group.objects.filter(id__in=org_ids).values("id", "name")}
    user_info_map = {user["id"]: user for user in User.objects.filter(id__in=user_ids).values("id", "username", "display_name")}

    return group_name_map, user_info_map, enum_name_maps


def _format_user_value(user_id, user_info_map):
    user_info = user_info_map.get(user_id)
    if not user_info:
        return str(user_id)

    username = user_info.get("username", "")
    display_name = user_info.get("display_name", "")
    if display_name and str(display_name).strip():
        return USER_DISPLAY_FORMAT.format(display_name=display_name, username=username)
    return username or str(user_id)


def _format_instance_for_asset_query(instance, attrs, group_name_map, user_info_map, enum_name_maps):
    formatted = {}
    attr_map = {attr.get("attr_id"): attr for attr in attrs if attr.get("attr_id") and not attr.get("is_display_field")}

    for key, value in instance.items():
        if key.endswith(DISPLAY_SUFFIX):
            continue

        attr = attr_map.get(key)
        if not attr:
            formatted[key] = value
            continue

        attr_type = attr.get("attr_type")

        if attr_type == FIELD_TYPE_ORGANIZATION:
            values = _normalize_to_list(value)
            names = [str(group_name_map.get(org_id, org_id)) for org_id in values]
            formatted[key] = ", ".join(names) if names else ""
        elif attr_type == FIELD_TYPE_USER:
            values = _normalize_to_list(value)
            names = [_format_user_value(user_id, user_info_map) for user_id in values]
            formatted[key] = ", ".join([name for name in names if name]) if names else ""
        elif attr_type == FIELD_TYPE_ENUM:
            enum_name_map = enum_name_maps.get(key, {})
            if isinstance(value, list):
                formatted[key] = ", ".join([str(enum_name_map.get(str(item), item)) for item in value if item is not None])
            elif value in (None, ""):
                formatted[key] = ""
            else:
                formatted[key] = enum_name_map.get(str(value), value)
        elif attr_type == FIELD_TYPE_TAG:
            formatted[key] = DisplayFieldConverter.convert_tag(value)
        elif attr_type == FIELD_TYPE_TABLE:
            formatted[key] = DisplayFieldConverter.convert_table(value)
        else:
            formatted[key] = value

    return DisplayFieldHandler.remove_display_fields(formatted)


def _format_asset_instances_response(model_id, instances):
    if not instances:
        return []

    attrs = ExcludeFieldsCache.get_model_attrs(model_id)
    if not attrs:
        return [DisplayFieldHandler.remove_display_fields(dict(instance)) for instance in instances]

    group_name_map, user_info_map, enum_name_maps = _build_authoritative_maps(instances, attrs)

    return [_format_instance_for_asset_query(dict(instance), attrs, group_name_map, user_info_map, enum_name_maps) for instance in instances]


def _model_has_ip_addr(model_id):
    attrs = ExcludeFieldsCache.get_model_attrs(model_id) or []
    return any(isinstance(attr, dict) and str(attr.get("attr_id") or "") == "ip_addr" for attr in attrs)


def _picker_item(instance):
    identity = instance.get("inst_uuid")
    if identity in (None, ""):
        return None
    item = {
        "id": str(identity),
        "name": instance.get("inst_name") or "",
    }
    ip = instance.get("ip_addr")
    if ip not in (None, ""):
        text = str(ip).strip()
        if text:
            item["ip"] = text
    return item


def _listed_in_org(values, group_id) -> bool:
    if isinstance(values, (str, int)):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        return False
    target = str(group_id)
    return any(str(item) == target for item in values)


def _instance_page(model_id, group_id, page, page_size, permission_map, extra_params, condition_params=None, condition_logic="AND"):
    params = [{"field": "organization", "type": "list[]", "value": [int(group_id)]}, *extra_params]
    return InstanceManage.instance_list(
        model_id=model_id,
        params=params,
        page=page,
        page_size=page_size,
        order="",
        creator="",
        permission_map=permission_map,
        condition_params=condition_params,
        condition_logic=condition_logic,
    )


def _parse_picker_ids(ids):
    if ids in (None, ""):
        return []
    if isinstance(ids, (list, tuple, set)):
        values = ids
    else:
        values = str(ids).split(",")
    parsed = []
    seen = set()
    for item in values:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        parsed.append(text)
    return parsed


def _parse_module_query_list(query_list):
    if query_list in (None, ""):
        return []
    if isinstance(query_list, str):
        try:
            query_list = json.loads(query_list)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
    if isinstance(query_list, dict):
        query_list = [query_list]
    if not isinstance(query_list, list):
        return []
    return [item for item in query_list if isinstance(item, dict) and item.get("field") and item.get("type")]


def _search_instances(model_id, group_id, page, page_size, permission_map, query, ids=None, extra_filters=None):
    """Name search, plus IP only when the model has ip_addr.

    Name and IP are combined with OR in the graph query so paging and totals
    stay on the same filtered set. Selected ids are looked up by inst_uuid.
    """
    selected = _parse_picker_ids(ids)
    extra = list(extra_filters or [])
    if selected:
        extra.append({"field": "inst_uuid", "type": "str[]", "value": selected})
    needle = str(query or "").strip()
    if not needle:
        return _instance_page(model_id, group_id, page, page_size, permission_map, extra)
    name_filter = {"field": "inst_name", "type": "str*", "value": needle}
    if not _model_has_ip_addr(model_id):
        return _instance_page(model_id, group_id, page, page_size, permission_map, extra + [name_filter])
    return _instance_page(
        model_id,
        group_id,
        page,
        page_size,
        permission_map,
        extra,
        condition_params=[
            name_filter,
            {"field": "ip_addr", "type": "str*", "value": needle},
        ],
        condition_logic="OR",
    )


@nats_client.register
def get_cmdb_module_data(module, child_module, page, page_size, group_id, user_info=None, query="", ids="", query_list=None, need=""):
    """
    获取cmdb模块实例数据

    Args:
        module: 模块类型（PERMISSION_INSTANCES / PERMISSION_MODEL / PERMISSION_TASK）
        child_module: 子模块标识（PERMISSION_INSTANCES 分支下为 model_id）
        page: 页码
        page_size: 每页条目数
        group_id: 组织 ID，用于限定组织范围查询
        user_info: 用户上下文 { user: str, team: int, domain: str }，
                   由调用方（system_mgmt）注入；缺失时 PERMISSION_INSTANCES 分支返回空列表（安全兜底）
    """
    page = int(page)
    page_size = int(page_size)
    selected_ids = set(_parse_picker_ids(ids))
    if str(need or "") == "attrs" and module == PERMISSION_INSTANCES:
        language = _resolve_cmdb_catalog_language(user_info=user_info)
        attrs = ModelManage.search_model_attr(child_module, language)
        items = list(attrs or [])
        return {"count": len(items), "items": items}
    extra_filters = _parse_module_query_list(query_list)
    if module == PERMISSION_TASK:
        from apps.cmdb.services.collect_task_permission import filter_tasks_by_collect_object

        scoped = filter_tasks_by_collect_object(
            CollectModels.objects.filter(is_system=False, is_visible=True),
            child_module,
            team_ids=[group_id] if group_id not in (None, "") else None,
        )
        rows = [row for row in scoped.values("id", "name", "model_id", "team") if _listed_in_org(row.get("team"), group_id)]
        needle = str(query or "").strip().lower()
        if needle:
            rows = [
                row for row in rows if needle in str(row.get("name") or "").lower() or needle in f"{row.get('model_id')}_{row.get('name')}".lower()
            ]
        if selected_ids:
            rows = [row for row in rows if str(row.get("id")) in selected_ids]
        count = len(rows)
        start = (page - 1) * page_size
        end = page * page_size
        queryset = [{"id": str(i["id"]), "name": f"{i['model_id']}_{i['name']}"} for i in rows[start:end]]
    elif module == PERMISSION_INSTANCES:
        # 构建真实权限 map：根据调用方传入的 user_info 查询用户在目标模型上的权限范围
        # 当 user_info 缺失或用户无权限时返回空列表，避免越权泄露实例名称
        permission_map = _build_nats_permission_map(user_info, model_id=child_module)
        if permission_map is None:
            return {"count": 0, "items": []}
        instances, count = _search_instances(
            child_module,
            group_id,
            page,
            page_size,
            permission_map,
            query,
            ids=ids,
            extra_filters=extra_filters,
        )
        queryset = [item for item in (_picker_item(instance) for instance in instances) if item]
    elif module == PERMISSION_MODEL:
        # 模型按分类和模型归属组织过滤，不套用实例的 organization 字段。
        # 权限图只用操作人真实规则，不把默认组织的公共可查看模型扩成可授权模型。
        permission_map = _build_nats_model_picker_permission_map(user_info)
        if permission_map is None:
            return {"count": 0, "items": []}
        models = [
            model
            for model in ModelManage.search_model(
                language=_resolve_cmdb_catalog_language(user_info=user_info),
                permissions_map=permission_map,
                classification_ids=[str(child_module)],
            )
            if str(model.get("classification_id") or "") == str(child_module) and _listed_in_org(model.get("group"), group_id)
        ]
        needle = str(query or "").strip().lower()
        if needle:
            models = [model for model in models if needle in str(model.get("model_name") or "").lower()]
        if selected_ids:
            models = [model for model in models if str(model.get("model_id")) in selected_ids]
        count = len(models)
        # 页码超过最后一页时回到最后一页。否则总数还在，当前页却是空的。
        if count and (page - 1) * page_size >= count:
            page = (count + page_size - 1) // page_size
        start = (page - 1) * page_size
        queryset = [{"id": model["model_id"], "name": model["model_name"]} for model in models[start : start + page_size]]

    else:
        raise ValueError("Invalid module type")

    result = {"count": count, "items": list(queryset)}
    return result


@nats_client.register
def get_cmdb_module_list(language=None, locale=None, user_info=None, group_id=None, **_kwargs):
    """
    获取cmdb模块列表
    """
    catalog_language = _resolve_cmdb_catalog_language(language=language, locale=locale, user_info=user_info)
    classifications = ClassificationManage.search_model_classification(language=catalog_language)
    classification_list = []
    model_children = []
    for classification in classifications:
        model_children.append(
            {
                "name": classification["classification_id"],
                "display_name": classification["classification_name"],
            }
        )
        classification_list.append(
            {"name": classification["classification_id"], "display_name": classification["classification_name"], "children": []}
        )

    """
        根据模型分类id进行数据封装
    """
    models = ModelManage.search_model(language=catalog_language)
    model_map = {}
    for model in models:
        if model["classification_id"] not in model_map:
            model_map[model["classification_id"]] = []

        model_map[model["classification_id"]].append(
            {
                "name": model["model_id"],
                "display_name": model["model_name"],
            }
        )

    for _classification in classification_list:
        classification_id = _classification["name"]
        if classification_id in model_map:
            _classification["children"] = model_map[classification_id]

    from apps.cmdb.services.collect_task_permission import build_collect_task_permission_catalog

    team_ids = [group_id] if group_id not in (None, "") else None
    task_children = build_collect_task_permission_catalog(catalog_language, team_ids=team_ids)

    result = [
        {"name": PERMISSION_MODEL, "display_name": "Model", "children": model_children},
        {"name": PERMISSION_INSTANCES, "display_name": "Instance", "children": classification_list},
        {"name": PERMISSION_TASK, "display_name": "Task", "children": task_children},
    ]
    return result


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_instances(params):
    """
    根据参数查询实例
    """
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "_id", "inst_id", "ids")
    allowed_org_ids = set(_normalize_allowed_org_ids_for_scope(params.get("organization_ids")))
    if not allowed_org_ids:
        raise ValueError("organization_ids is required")
    model_id = params["model_id"]
    inst_name = params.get("inst_name", None)
    inst_uuid = params.get("inst_uuid")

    instances, _ = InstanceManage.search_inst(model_id=model_id, inst_name=inst_name, inst_uuid=inst_uuid)
    result = instances[0] if instances else {}
    if result and not allowed_org_ids.intersection(_normalize_allowed_org_ids_for_scope(result.get("organization"))):
        return {}
    return attach_cloud_region_display_to_instance(_serialize_instance_for_transport(result))


def _instance_org_ids(instance):
    org_ids = set()
    for org_id in (instance or {}).get("organization") or []:
        try:
            org_ids.add(int(org_id))
        except (TypeError, ValueError):
            continue
    return org_ids


def _select_instance_for_orgs(instances, allowed_org_ids):
    for instance in instances or []:
        if allowed_org_ids & _instance_org_ids(instance):
            return _serialize_instance_for_transport(instance)
    return None


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_instances_batch(params):
    """批量查询实例。

    带 model_id 时按 inst_uuids / inst_names 查该模型。
    不带 model_id 时，inst_uuids 按实例 UUID 查，monitor_ids 按实例属性 monitor_id 查。
    """
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "ids", "_id", "inst_ids")
    allowed_org_ids = set(_normalize_allowed_org_ids_for_scope(params.get("organization_ids")))
    if not allowed_org_ids:
        return {}
    model_id = params.get("model_id")
    inst_uuids = params.get("inst_uuids") or []
    monitor_ids = params.get("monitor_ids") or []
    if not model_id and monitor_ids and not inst_uuids:
        grouped = InstanceManage.search_inst_by_monitor_ids(monitor_ids)
        selected = {}
        for key, instances in grouped.items():
            chosen = _select_instance_for_orgs(instances, allowed_org_ids)
            if chosen:
                selected[key] = chosen
        return attach_cloud_region_display_to_mapping(selected)
    if not model_id and inst_uuids:
        from apps.cmdb.services.instance_identity import optional_inst_uuid

        valid = []
        seen = set()
        for value in inst_uuids:
            parsed = optional_inst_uuid(value)
            if parsed and parsed not in seen:
                seen.add(parsed)
                valid.append(parsed)
        instances = InstanceManage.query_entity_by_uuids(valid) if valid else []
        grouped = {}
        for instance in instances:
            key = optional_inst_uuid(instance.get("inst_uuid"))
            if key:
                grouped.setdefault(key, []).append(instance)
        selected = {}
        for key, matches in grouped.items():
            chosen = _select_instance_for_orgs(matches, allowed_org_ids)
            if chosen:
                selected[key] = chosen
        return attach_cloud_region_display_to_mapping(selected)
    result = InstanceManage.search_inst_batch(
        model_id=params["model_id"],
        inst_uuids=inst_uuids,
        inst_names=params.get("inst_names"),
    )
    filtered = {}
    for key, instance in result.items():
        if allowed_org_ids & _instance_org_ids(instance):
            filtered[key] = _serialize_instance_for_transport(instance)
    return attach_cloud_region_display_to_mapping(filtered)


def _normalize_allowed_org_ids_for_scope(raw_allowed):
    allowed_org_ids = _normalize_to_list(raw_allowed)
    normalized = []
    for org_id in allowed_org_ids:
        try:
            normalized.append(int(org_id))
        except (TypeError, ValueError) as exc:
            raise ValueError("allowed_org_ids must be an integer array") from exc
    return normalized


def _resolve_user_info_allowed_org_ids(user_info):
    user_info = user_info or {}
    if "allowed_org_ids" in user_info:
        return _normalize_allowed_org_ids_for_scope(user_info.get("allowed_org_ids"))

    team = user_info.get("team")
    user = user_info.get("user")
    domain = user_info.get("domain")
    include_children = user_info.get("include_children", False)
    if not user or team is None:
        return None

    user_obj = _normalize_permission_user(user, domain=domain)
    return authorized_teams_for_identity(user_obj, team, include_children)


def _resolve_allowed_org_ids(params):
    """解析实例写操作的 organization 范围上下文。

    HTTP 路径下该范围由 view 从请求 cookie（current_team/include_children）+ 用户组织树推导。
    NATS 写入口必须显式携带授权上下文，不能从 payload organization 反推权限范围。
    """
    if "allowed_org_ids" in params:
        return _normalize_allowed_org_ids_for_scope(params.get("allowed_org_ids"))

    for scope_key in ("service_scope", "scope"):
        scope = params.get(scope_key)
        if isinstance(scope, dict) and "allowed_org_ids" in scope:
            return _normalize_allowed_org_ids_for_scope(scope.get("allowed_org_ids"))

    allowed_from_user = _resolve_user_info_allowed_org_ids(params.get("user_info"))
    if allowed_from_user is not None:
        return allowed_from_user

    raise ValueError("authorization scope is required for CMDB NATS writes")


def _build_scope_user_groups(allowed_org_ids):
    return [{"id": org_id} for org_id in allowed_org_ids]


def _ensure_organization_in_scope(data, allowed_org_ids):
    org_value = (data or {}).get("organization")
    target_org_ids = _normalize_to_list(org_value)
    if not target_org_ids:
        return

    target_org_ids = _normalize_allowed_org_ids_for_scope(target_org_ids)
    invalid_org_ids = sorted(set(target_org_ids) - set(allowed_org_ids))
    if invalid_org_ids:
        raise ValueError(f"organization {invalid_org_ids} 不在授权范围内")


def _serialize_instance_for_transport(instance):
    return {key: value for key, value in dict(instance or {}).items() if key not in {"_id", "_labels", "permission"}}


# 属性定义存在模型节点的 attrs 上，全量目录带上后会超过 NATS 1MB。
_MODEL_LIST_SCHEMA_FIELDS = frozenset({"attrs", "unique_rules"})


def _serialize_model_list_item(model):
    """模型目录只保留标识字段。属性定义用 search_model_attrs，单模型节点用 get_model_info。"""
    item = _serialize_instance_for_transport(model)
    for key in _MODEL_LIST_SCHEMA_FIELDS:
        item.pop(key, None)
    return item


@nats_client.register
def update_instance(params):
    """
    修改实例属性

    params={
        "protocol_version": "2",
        "inst_uuid": "...",       # 实例 UUID，必填
        "update_attr": {...},      # 待更新的属性键值
        "operator": "admin",       # 操作人，用于变更记录
        "allowed_org_ids": [1, 2]  # 必填授权上下文之一；限制 organization 范围
    }
    -> 更新后的实例数据（不含图内部 _id）
    """
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "inst_id", "_id", "inst_ids")
    update_attr = params.get("update_attr") or {}
    if not update_attr:
        raise ValueError("update_attr is required")
    allowed_org_ids = _resolve_allowed_org_ids(params)
    _ensure_organization_in_scope(update_attr, allowed_org_ids)

    inst_uuid = params.get("inst_uuid")
    if not inst_uuid:
        raise ValueError("inst_uuid is required")

    result = InstanceManage.instance_update_by_uuid(
        user_groups=_build_scope_user_groups(allowed_org_ids),
        roles=[],
        inst_uuid=inst_uuid,
        update_attr=update_attr,
        operator=params.get("operator", ""),
        allowed_org_ids=allowed_org_ids,
        skip_permission_check=False,
        audit_source="接口调用",
    )
    return _serialize_instance_for_transport(result)


@nats_client.register
def create_instance(params):
    """
    创建实例

    params={
        "protocol_version": "2",
        "model_id": "host",        # 模型ID，必填
        "instance_info": {...},    # 实例属性键值，必填
        "operator": "admin",       # 操作人，用于变更记录
        "allowed_org_ids": [1, 2]  # 必填授权上下文之一；限制 organization 范围
    }
    -> 创建后的实例数据（不含图内部 _id）
    """
    _require_uuid_protocol(params)
    model_id = params.get("model_id")
    if not model_id:
        raise ValueError("model_id is required")

    instance_info = params.get("instance_info") or {}
    if not instance_info:
        raise ValueError("instance_info is required")
    allowed_org_ids = _resolve_allowed_org_ids(params)
    _ensure_organization_in_scope(instance_info, allowed_org_ids)

    return _serialize_instance_for_transport(
        InstanceManage.instance_create(
            model_id=model_id,
            instance_info=instance_info,
            operator=params.get("operator", ""),
            allowed_org_ids=allowed_org_ids,
            audit_source="接口调用",
        )
    )


@nats_client.register
def ingest_from_source(params):
    """跨模块推送写入 CMDB（host：node_id 优先 + ip/cloud 存量认领）。

    params 为 IngestEnvelope 扩展字段，另需授权上下文之一：
      allowed_org_ids / service_scope.allowed_org_ids / user_info
    """
    params = dict(params or {})
    event_type = str(params.get("event_type") or "")
    try:
        params["allowed_org_ids"] = _resolve_allowed_org_ids(params)
    except ValueError:
        if event_type != EVENT_LIFECYCLE:
            raise
        params["allowed_org_ids"] = []
    return CmdbModuleIngestService.ingest(params)


@nats_client.register
def delete_instance(params):
    """
    删除实例（支持单个或批量）

    params={
        "protocol_version": "2",
        "inst_uuids": ["..."],    # 实例 UUID 列表
        "inst_uuid": "...",       # 单个实例 UUID
        "operator": "admin",       # 操作人，用于变更记录
        "allowed_org_ids": [1, 2]  # 必填授权上下文之一；限制 organization 范围
    }
    -> {"result": True, "deleted": [<inst_uuids>]}
    """
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "inst_ids", "inst_id", "_id")
    allowed_org_ids = _resolve_allowed_org_ids(params)
    if not allowed_org_ids:
        raise ValueError("authorization scope is required for CMDB NATS writes")
    inst_uuids = _normalize_to_list(params.get("inst_uuids"))
    if not inst_uuids and params.get("inst_uuid"):
        inst_uuids = [params["inst_uuid"]]
    if not inst_uuids:
        raise ValueError("inst_uuids or inst_uuid is required")
    InstanceManage.instance_batch_delete_by_uuids(
        user_groups=_build_scope_user_groups(allowed_org_ids),
        roles=[],
        inst_uuids=inst_uuids,
        operator=params.get("operator", ""),
        audit_source="接口调用",
    )
    return {"result": True, "deleted": inst_uuids}


@nats_client.register
@_accept_legacy_rpc_kwargs
def list_instances(params):
    """
    查询单个模型下的实例列表（分页 + 过滤）

    params={
        "protocol_version": "2",
        "model_id": "host",          # 模型ID，必填
        "organization_ids": [1],     # 组织范围，必填
        "params": [...],             # 可选；查询条件，格式同 instance_list，如
                                     #   [{"field": "ip_addr", "type": "str*", "value": "10."}]
        "page": 1,                   # 页码，默认 1
        "page_size": 20,             # 每页条数，默认 20
        "order": "",                 # 排序字段，前缀 - 表示倒序
        "format": True               # 可选；True 时把 org/user/enum 等字段转为展示值，默认 True
    }
    -> {"count": <总数>, "items": [<实例>, ...]}
    """
    _require_uuid_protocol(params)
    model_id = params.get("model_id")
    if not model_id:
        raise ValueError("model_id is required")

    page = int(params.get("page") or 1)
    page_size = int(params.get("page_size") or 20)
    allowed_org_ids = _normalize_allowed_org_ids_for_scope(params.get("organization_ids"))
    if not allowed_org_ids:
        raise ValueError("organization_ids is required")
    query_params = [
        *(params.get("params") or []),
        {"field": "organization", "type": "list[]", "value": allowed_org_ids},
    ]
    from apps.cmdb.graph.attr_sort import list_order_args

    order, order_clause = list_order_args(model_id, params.get("order") or "")
    need_format = params.get("format", True)

    instances, count = InstanceManage.instance_list(
        model_id=model_id,
        params=list(query_params),
        page=page,
        page_size=page_size,
        order=order,
        order_clause=order_clause,
        creator="",
        permission_map={},
    )

    raw_items = _format_asset_instances_response(model_id, instances) if need_format else instances
    items = [_serialize_instance_for_transport(item) for item in raw_items]
    return {"count": count, "items": items}


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_model_attrs(params):
    """
    查询模型属性列表

    params={"model_id": "host"}  # 模型ID，必填
    -> [<属性定义>, ...]
    """
    model_id = (params or {}).get("model_id")
    if not model_id:
        raise ValueError("model_id is required")
    language = _resolve_nats_cmdb_language(params)
    return ModelManage.search_model_attr(model_id, language)


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_models(params=None):
    """查询可见模型目录。

    params={"classification_id": "host_mgmt"}  # 可选；按分类过滤
    -> [{model_id, model_name, classification_id, icn, ...}, ...]

    不含 attrs、unique_rules。属性定义用 search_model_attrs。
    """
    params = params or {}
    classification_id = params.get("classification_id")
    classification_ids = [classification_id] if classification_id else None
    models = ModelManage.search_model(
        classification_ids=classification_ids,
        include_hidden=False,
    )
    return [_serialize_model_list_item(item) for item in models]


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_classifications(params=None):
    """
    查询模型分类列表

    params={}
    -> [<分类定义>, ...]
    """
    return ClassificationManage.search_model_classification(include_hidden=False)


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_model_associations(params):
    """
    查询模型关联定义（作为源或目标的所有关联）

    params={"model_id": "host"}  # 模型ID，必填
    -> [<模型关联定义>, ...]
    """
    model_id = (params or {}).get("model_id")
    if not model_id:
        raise ValueError("model_id is required")
    return ModelManage.model_association_search(model_id, business_only=True)


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_instance_associations(params):
    """
    查询实例关联列表（某实例关联到的其它实例，按 model_asst_id 分组）

    params={
        "protocol_version": "2",
        "model_id": "host",   # 模型ID，必填
        "inst_uuid": "...",   # 实例 UUID，必填
        "organization_ids": [1]
    }
    -> [{"src_model_id":..,"dst_model_id":..,"model_asst_id":..,"asst_id":..,"inst_list":[..]}, ...]
    """
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "inst_id", "_id")
    allowed_org_ids = set(_normalize_allowed_org_ids_for_scope(params.get("organization_ids")))
    if not allowed_org_ids:
        raise ValueError("organization_ids is required")
    model_id = params.get("model_id")
    inst_uuid = params.get("inst_uuid")
    if not model_id or not inst_uuid:
        raise ValueError("model_id and inst_uuid are required")
    source = InstanceManage.query_entity_by_uuid(inst_uuid)
    if not source or not allowed_org_ids.intersection(_normalize_allowed_org_ids_for_scope(source.get("organization"))):
        return []
    groups = InstanceManage.instance_association_instance_list_by_uuid(
        model_id,
        inst_uuid,
        business_only=True,
    )
    for group in groups:
        group["inst_list"] = [
            _serialize_instance_for_transport(item)
            for item in group.get("inst_list", [])
            if allowed_org_ids.intersection(_normalize_allowed_org_ids_for_scope(item.get("organization")))
        ]
    return groups


@nats_client.register
@_accept_legacy_rpc_kwargs
def create_instance_association(params):
    """
    创建实例关联（写）

    params={
        "protocol_version": "2",
        "src_inst_uuid": "...",           # 源实例 UUID，必填
        "dst_inst_uuid": "...",           # 目标实例 UUID，必填
        "model_asst_id": "host_run_app",   # 模型关联ID，必填
        "operator": "admin"                # 操作人，用于变更记录
    }
    -> 创建后的关联边数据
    """
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "src_inst_id", "dst_inst_id", "asso_id", "_id")
    allowed_org_ids = set(_resolve_allowed_org_ids(params))
    src_inst_uuid = params.get("src_inst_uuid")
    dst_inst_uuid = params.get("dst_inst_uuid")
    model_asst_id = params.get("model_asst_id")
    if not src_inst_uuid or not dst_inst_uuid or not model_asst_id:
        raise ValueError("src_inst_uuid, dst_inst_uuid and model_asst_id are required")
    endpoints = InstanceManage.query_entity_by_uuids([src_inst_uuid, dst_inst_uuid])
    if len(endpoints) != 2 or any(
        not allowed_org_ids.intersection(_normalize_allowed_org_ids_for_scope(item.get("organization"))) for item in endpoints
    ):
        raise ValueError("association endpoint is outside authorization scope")
    return InstanceManage.instance_association_create_by_uuid(
        src_inst_uuid=src_inst_uuid,
        dst_inst_uuid=dst_inst_uuid,
        model_asst_id=model_asst_id,
        operator=params.get("operator", ""),
    )


@nats_client.register
@_accept_legacy_rpc_kwargs
def delete_instance_association(params):
    """
    删除实例关联（写）

    params={
        "protocol_version": "2",
        "src_inst_uuid": "...",
        "dst_inst_uuid": "...",
        "model_asst_id": "host_run_app",
        "operator": "admin"   # 操作人，用于变更记录
    }
    -> {"result": True, "deleted": <stable relation key>}
    """
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "asso_id", "inst_asst_id", "_id", "src_inst_id", "dst_inst_id")
    allowed_org_ids = set(_resolve_allowed_org_ids(params))
    required = ("src_inst_uuid", "dst_inst_uuid", "model_asst_id")
    if any(not params.get(key) for key in required):
        raise ValueError("src_inst_uuid, dst_inst_uuid and model_asst_id are required")
    endpoints = InstanceManage.query_entity_by_uuids([params["src_inst_uuid"], params["dst_inst_uuid"]])
    if len(endpoints) != 2 or any(
        not allowed_org_ids.intersection(_normalize_allowed_org_ids_for_scope(item.get("organization"))) for item in endpoints
    ):
        raise ValueError("association endpoint is outside authorization scope")
    deleted = InstanceManage.instance_association_delete_by_key(
        src_inst_uuid=params["src_inst_uuid"],
        dst_inst_uuid=params["dst_inst_uuid"],
        model_asst_id=params["model_asst_id"],
        operator=params.get("operator", ""),
    )
    return {"result": True, "deleted": deleted}


def _record_config_file_sync(payload: dict, result: dict) -> None:
    from apps.cmdb.models.collect_model import CollectModels
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    task_id = payload.get("collect_task_id") or payload.get("task_id")
    task = CollectModels.objects.filter(id=task_id, is_system=False).first()
    if task is None:
        return
    callback_status = str(payload.get("status") or "error").lower()
    collect_failed = callback_status != "success"
    written = callback_status == "success" and not str((result or {}).get("error") or "")
    ImmediateCollectionService.apply_direct_sync(
        task,
        written=written,
        collect_failed=collect_failed,
        instance_uuid=str(payload.get("instance_uuid") or ""),
    )


@nats_client.register
def receive_collection_progress(data: dict):
    """接收手动采集的阶段进度。周期采集不写运行记录。"""
    from apps.cmdb.models.collect_model import CollectModels
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    payload = data or {}
    task_id = payload.get("collect_task_id")
    task = CollectModels.objects.filter(id=task_id, is_system=False).first()
    if task is None:
        return {"result": True, "applied": False}
    ImmediateCollectionService.apply_progress(task, payload)
    logger.info(
        "event=collection_progress_applied task_id=%s stage=%s result=%s",
        task_id,
        str(payload.get("stage") or "-")[:32],
        str(payload.get("result") or "-")[:32],
    )
    return {"result": True, "applied": True}


@nats_client.register
def receive_config_file_result(data: dict):
    """接收 Stargazer 回传的配置文件采集结果并落库。"""
    result = ConfigFileService.process_collect_result(data)
    payload = ConfigFileService._normalize_collect_payload(data)
    _record_config_file_sync(payload, result)
    error_lines = str(result.get("error") or "").splitlines()
    error = (error_lines[0] if error_lines else "")[:500]
    response = {
        "result": True,
        "processed": not bool(error),
        "error": error,
        "changed": bool(result.get("changed", False)),
        "task_updated": bool(result.get("task_updated", False)),
    }
    callback_status = str(payload.get("status") or "error").lower()
    if callback_status not in ConfigFileService.STATUS_MAP:
        callback_status = "unknown"
    instance_uuid = str(payload.get("instance_uuid") or "-").replace("\r", "\\r").replace("\n", "\\n")[:64]
    callback_failed = callback_status != "success"
    log_terminal = logger.warning if error or callback_failed else logger.info
    log_terminal(
        "event=config_file_callback_finished task_id=%s instance_uuid=%s " "callback_status=%s processed=%s changed=%s task_updated=%s stale=%s",
        payload.get("collect_task_id") or payload.get("task_id") or "-",
        instance_uuid,
        callback_status,
        response["processed"],
        response["changed"],
        response["task_updated"],
        bool(result.get("stale", False)),
    )
    return response


def _manual_config_file_already_exists(instance_uuid, file_path) -> bool:
    return ConfigFileVersion.objects.filter(
        instance_uuid=instance_uuid,
        file_path=file_path,
        status=ConfigFileVersionStatus.SUCCESS,
    ).exists()


def _create_one_manual_config_file(item, allowed_org_ids: set[int]) -> dict:
    if not isinstance(item, dict):
        raise ValueError("item must be an object")
    _reject_legacy_numeric_locators(item, "instance_id", "inst_id", "_id")
    instance_uuid = str(item.get("instance_uuid") or "").strip()
    model_id = str(item.get("model_id") or "").strip()
    file_path = str(item.get("file_path") or "").strip()
    contents = item.get("contents")
    if not instance_uuid or not model_id or not file_path:
        raise ValueError("instance_uuid, model_id and file_path are required")
    if model_id not in _MANUAL_CONFIG_FILE_MODELS:
        raise ValueError(f"model_id {model_id} does not support config files")
    if not validate_absolute_path(file_path):
        raise ValueError("file_path must be an absolute file path")
    if not isinstance(contents, list) or not contents:
        raise ValueError("contents must be a non-empty list")
    if len(contents) > _MANUAL_CONFIG_FILE_MAX_CONTENTS:
        raise ValueError(f"contents exceeds max {_MANUAL_CONFIG_FILE_MAX_CONTENTS}")
    normalized_contents = []
    for content in contents:
        if not isinstance(content, str) or not content.strip():
            raise ValueError("contents items must be non-empty strings")
        normalized_contents.append(content)

    instance = InstanceManage.query_entity_by_uuid(instance_uuid) or {}
    graph_id = instance.get("_id")
    instance_org_ids = set(_normalize_allowed_org_ids_for_scope(instance.get("organization")))
    if not instance or graph_id in (None, "") or instance.get("model_id") != model_id:
        raise ValueError("instance is outside authorization scope")
    if not allowed_org_ids.intersection(instance_org_ids):
        raise ValueError("instance is outside authorization scope")
    if _manual_config_file_already_exists(instance_uuid, file_path):
        return {"status": "skipped", "created": 0}

    created = 0
    for index, content in enumerate(normalized_contents):
        if index:
            time.sleep(_MANUAL_CONFIG_FILE_VERSION_GAP_SECONDS)
        result = ConfigFileService.create_manual_version(
            instance_id=str(graph_id),
            model_id=model_id,
            file_path=file_path,
            content=content,
            instance_uuid=instance_uuid,
        )
        if not result.get("unchanged"):
            created += 1
    return {"status": "created", "created": created}


@nats_client.register
@_accept_legacy_rpc_kwargs
def create_manual_config_files(params):
    """批量手动写入配置文件版本（Demo / 运维灌数）。

    params={
        "protocol_version": "2",
        "allowed_org_ids": [1],
        "items": [
            {
                "instance_uuid": "...",
                "model_id": "host",
                "file_path": "/etc/ssh/sshd_config",
                "contents": ["v1", "v2", "v3"],
            }
        ],
    }

    同一 instance+file_path 已有成功版本时整文件跳过，避免重灌追加版本。
    """
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "instance_id", "inst_id", "_id", "inst_ids")
    allowed_org_ids = set(_resolve_allowed_org_ids(params))
    if not allowed_org_ids:
        raise ValueError("authorization scope is required for CMDB NATS writes")
    items = params.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("items is required")
    if len(items) > _MANUAL_CONFIG_FILE_MAX_ITEMS:
        raise ValueError(f"items exceeds max {_MANUAL_CONFIG_FILE_MAX_ITEMS}")

    created = 0
    versions = 0
    skipped = 0
    failed = 0
    errors = []
    for index, item in enumerate(items):
        try:
            result = _create_one_manual_config_file(item, allowed_org_ids)
        except ValueError as exc:
            failed += 1
            errors.append({"index": index, "error": str(exc)[:300]})
            continue
        except Exception as exc:
            logger.exception("create_manual_config_files item failed index=%s", index)
            failed += 1
            errors.append({"index": index, "error": str(exc)[:300]})
            continue
        if result.get("status") == "skipped":
            skipped += 1
        else:
            created += 1
            versions += int(result.get("created") or 0)
    return {
        "result": True,
        "created": created,
        "versions": versions,
        "skipped": skipped,
        "failed": failed,
        "errors": errors[:20],
    }


@nats_client.register
def receive_access_check_result(data: dict):
    """接收连通性测试终态，入队后立刻回复。落库在 Celery worker。"""
    from apps.cmdb.services.collect_access_check_service import public_access_check_payload
    from apps.cmdb.tasks.celery_tasks import apply_access_check_result

    if not isinstance(data, dict):
        raise ValueError("invalid_request")
    payload = public_access_check_payload(data)
    if not payload["check_id"] or not payload["collect_task_id"]:
        raise ValueError("invalid_request")
    apply_access_check_result.delay(payload)
    logger.info(
        "event=access_check_result_queued check_id=%s task_id=%s",
        payload["check_id"],
        payload["collect_task_id"],
    )
    return {"accepted": True, "check_id": payload["check_id"]}


@nats_client.register
def receive_scan_credential_result(data: dict):
    """接收扫描一枪的凭据结果；不属于 Stargazer 采集状态投影。"""
    from apps.cmdb.services.scan_credential_result_service import ScanCredentialResultService

    payload = data or {}
    if not isinstance(payload, dict):
        logger.warning(
            "Received invalid scan credential result event, type=%s",
            type(payload).__name__,
        )
        return ScanCredentialResultService.process_result(payload, parse_datetime=_parse_nats_datetime)

    result = ScanCredentialResultService.process_batch(payload, parse_datetime=_parse_nats_datetime)
    logger.info(
        "Processed scan credential result, result=%s task_id=%s host=%s",
        result.get("result", False),
        payload.get("collect_task_id") or result.get("task_id") or "",
        payload.get("host") or "",
    )
    return result


@nats_client.register
def sync_display_fields(organizations=None, users=None):
    """
    同步组织/用户的 _display 字段

    Args:
        organizations: 组织变更数据列表 [{"id": 1, "name": "新组织名"}]，可选
        users: 用户变更数据列表 [{"id": 1, "username": "admin", "display_name": "新显示名"}]，可选

    Returns:
        任务提交结果 {"task_id": "uuid", "status": "submitted"}
    """
    from apps.cmdb.display_field.sync import sync_display_fields_for_system_mgmt

    result = sync_display_fields_for_system_mgmt(
        organizations=organizations or [],
        users=users or [],
    )

    return result


@nats_client.register
def get_cmdb_statistics(user_info=None, **kwargs):
    """
    获取 CMDB 统计数据（模型总数、实例总数、分类总数）

    Args:
        user_info: { team: int, user: str } - 由 operation_analysis 自动注入

    Returns:
        {
            "result": True,
            "data": {
                "classification_count": 5,
                "model_count": 15,
                "instance_count": 1234,
                "model_with_instance_count": 12,
                "empty_model_count": 3,
                "model_coverage_rate": 80.0
            },
            "message": ""
        }
    """
    model_permissions_map = _build_nats_model_permission_map(user_info)
    count_permission = _build_nats_instance_count_permission(user_info)
    if model_permissions_map is None or count_permission is None:
        return {
            "result": True,
            "data": {
                "classification_count": 0,
                "model_count": 0,
                "instance_count": 0,
                "model_with_instance_count": 0,
                "empty_model_count": 0,
                "model_coverage_rate": 0,
                "collected_instance_count": 0,
                "collect_coverage_rate": 0,
            },
            "message": "",
        }

    classifications = ClassificationManage.search_model_classification()
    visible_models = ModelManage.search_model(permissions_map=model_permissions_map)
    model_counts = _model_inst_count_for_user(user_info, count_permission)
    instance_count = sum(model_counts.values())
    model_count = len(visible_models)
    classification_count = len(classifications)
    model_with_instance_count = sum(1 for model in visible_models if model_counts.get(model.get("model_id"), 0) > 0)
    empty_model_count = max(model_count - model_with_instance_count, 0)
    model_coverage_rate = round((model_with_instance_count / model_count) * 100, 1) if model_count else 0
    task_keys = _collect_task_instance_keys(user_info)
    collected_instance_count = len(
        _authorized_collect_instance_keys(
            task_keys,
            count_permission.permissions_map,
            creator=_nats_count_username(user_info),
            count_permission=count_permission,
        )
    )
    collect_coverage_rate = round((collected_instance_count / instance_count) * 100, 1) if instance_count else 0

    return {
        "result": True,
        "data": {
            "model_count": model_count,
            "instance_count": instance_count,
            "classification_count": classification_count,
            "model_with_instance_count": model_with_instance_count,
            "empty_model_count": empty_model_count,
            "model_coverage_rate": model_coverage_rate,
            "collected_instance_count": collected_instance_count,
            "collect_coverage_rate": collect_coverage_rate,
        },
        "message": "",
    }


def _room3d_error(message, code=400):
    return {"result": False, "data": {}, "message": message, "code": code}


def _parse_room3d_server_room_locator(value):
    if value in (None, ""):
        return None
    if str(value).isdigit():
        return "id", int(value)
    try:
        inst_uuid = UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None
    if inst_uuid.version != 4:
        return None
    return "uuid", str(inst_uuid)


def _format_room3d_location_label(row, col):
    return format_rack_location_label(row, col)


def _parse_room3d_rack_location(value):
    return parse_rack_location(value)


def _room3d_rack_identity(rack):
    rack_id = rack.get("inst_uuid")
    return str(rack_id or ""), rack.get("inst_name") or str(rack_id or "")


def _resolve_room3d_locale(user_info=None):
    user_info = user_info or {}
    user = user_info.get("user")
    locale = user_info.get("locale") or user_info.get("language") or getattr(user, "locale", None) or user_info.get("LANGUAGE_CODE") or "zh-CN"
    return str(locale).lower()


def _format_room3d_invalid_location_notice(invalid_racks, locale="zh-CN"):
    if not invalid_racks:
        return ""

    is_english = str(locale).lower().startswith("en")
    rack_descriptions = []
    for rack, location in invalid_racks:
        _, rack_name = _room3d_rack_identity(rack)
        if is_english:
            location_label = "location is empty" if location in (None, "") else f"location is {location}"
            rack_descriptions.append(f"{rack_name} ({location_label})")
        else:
            location_label = "位置为空" if location in (None, "") else f"位置为 {location}"
            rack_descriptions.append(f"{rack_name}（{location_label}）")

    if is_english:
        return f"{len(invalid_racks)} racks have invalid locations and are not shown: " f"{', '.join(rack_descriptions)}. Use the A3 / A03 format."

    return f"{len(invalid_racks)} 个机柜位置格式错误未展示：{'、'.join(rack_descriptions)}。请按 A3 / A03 格式填写。"


def _format_room3d_device(device):
    locator = _parse_room3d_server_room_locator(device.get("inst_uuid"))
    if not locator or locator[0] != "uuid":
        return None
    monitor_id = device.get("monitor_id")
    return {
        "device_id": locator[1],
        "device_name": device.get("inst_name") or "",
        "model_id": device.get("model_id"),
        "rack_u_start": device.get("rack_u_start"),
        "u_size": device.get("u_size"),
        "status": device.get("status"),
        "monitor_id": "" if monitor_id in (None, "") else str(monitor_id),
    }


def _get_room3d_rack_device_summary(
    rack_id,
    permission_map=None,
    user=None,
    permission_by_model=None,
    fallback_permissions_map=None,
):
    rack_layout = rack_room.get_rack_layout(
        rack_id,
        permission_map=permission_map,
        user=user,
        permission_by_model=permission_by_model,
        fallback_permissions_map=fallback_permissions_map,
    )
    placed_devices = rack_layout.get("placed") or []
    unplaced_devices = rack_layout.get("unplaced") or []
    formatted_placed = [formatted for device in placed_devices if (formatted := _format_room3d_device(device)) is not None]
    formatted_unplaced = [formatted for device in unplaced_devices if (formatted := _format_room3d_device(device)) is not None]
    return {
        "devices": formatted_placed,
        "device_count": len(formatted_placed) + len(formatted_unplaced),
        "unplaced_device_count": len(formatted_unplaced),
    }


def _empty_room3d_device_summary():
    return {"devices": [], "device_count": 0, "unplaced_device_count": 0}


def _room3d_rack_id_as_int(rack_id):
    try:
        return int(rack_id)
    except (TypeError, ValueError):
        return None


def _room3d_scalar(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _get_room3d_rack_enum_name_map(attr_id):
    from apps.cmdb.services.model import ModelManage

    attrs = ExcludeFieldsCache.get_model_attrs("rack") or []
    for attr in attrs:
        if attr.get("attr_id") != attr_id or attr.get("attr_type") != FIELD_TYPE_ENUM:
            continue
        options = ModelManage.resolve_runtime_enum_options(attr)
        if not isinstance(options, list):
            options = attr.get("option") or []
        return {str(option.get("id")): option.get("name") for option in options if isinstance(option, dict) and option.get("name")}
    return {}


def _get_room3d_rack_type_name_map():
    return _get_room3d_rack_enum_name_map("datacenter_type")


def _get_room3d_rack_state_name_map():
    return _get_room3d_rack_enum_name_map("datacenter_state")


def _room3d_enum_name(value, name_map):
    scalar = _room3d_scalar(value)
    if scalar in (None, ""):
        return None
    key = str(scalar)
    if key in name_map:
        return name_map[key]
    if key in set(name_map.values()):
        return key
    return None


@nats_client.register
def get_room3d_layout(server_room_id=None, user_info=None, **kwargs):
    """
    获取运营分析 room3D 图表使用的 CMDB 机房机柜布局数据。

    一个 room3D 组件只展示一个 server_room；机柜列表复用 rack_room.get_room_layout，
    因此机柜权限、U 位统计、位置解析和位置冲突口径与 CMDB 机房视图保持一致。
    """
    room_locator = _parse_room3d_server_room_locator(server_room_id)
    if room_locator is None:
        return _room3d_error("server_room_id 参数必填且必须为 UUIDv4")

    locator_type, locator = room_locator
    room = InstanceManage.query_entity_by_uuid(locator) if locator_type == "uuid" else InstanceManage.query_entity_by_id(locator)
    if not room:
        return _room3d_error("机房实例不存在", code=404)
    if room.get("model_id") != "server_room":
        return _room3d_error("server_room_id 必须指向 server_room 实例")
    room_uuid_locator = _parse_room3d_server_room_locator(room.get("inst_uuid"))
    if not room_uuid_locator or room_uuid_locator[0] != "uuid":
        return _room3d_error("机房实例缺少合法 inst_uuid", code=409)

    count_permission = _build_nats_instance_count_permission(user_info)
    if count_permission is None:
        return _room3d_error("无权限查看当前机房", code=403)

    user_context = user_info or {}
    user = _normalize_permission_user(user_context.get("user"), domain=user_context.get("domain"))
    permission_map = count_permission.permissions_map
    permission_by_model = count_permission.permission_by_model
    fallback_permissions_map = count_permission.fallback_permissions_map
    room_map = permission_map
    if permission_by_model is not None:
        room_map = CmdbRulesFormatUtil.permission_map_for_instance(
            room,
            permission_map,
            permission_by_model=permission_by_model,
            fallback_permissions_map=fallback_permissions_map,
        )
    if not InstanceManage._has_topology_view_permission(room, room_map, user=user):
        return _room3d_error("无权限查看当前机房", code=403)

    room_id = int(room["_id"])
    layout = rack_room.get_room_layout(
        room_id,
        permission_map=permission_map,
        user=user,
        permission_by_model=permission_by_model,
        fallback_permissions_map=fallback_permissions_map,
    )
    visible_layout_racks = (layout.get("racks") or []) + (layout.get("unplaced") or [])
    candidate_racks = []
    invalid_location_racks = []
    for rack in visible_layout_racks:
        rack_location = rack.get("location")
        parsed_location = _parse_room3d_rack_location(rack_location)
        if not parsed_location:
            invalid_location_racks.append((rack, rack_location))
            continue

        row, col = parsed_location
        rack_id, rack_name = _room3d_rack_identity(rack)
        candidate = {
            "rack": rack,
            "row": row,
            "col": col,
            "location": _format_room3d_location_label(row, col),
            "rack_id": rack_id,
            "rack_name": rack_name,
        }
        candidate_racks.append(candidate)

    rack_uuids = [item["rack_id"] for item in candidate_racks if item["rack_id"]]
    if hasattr(rack_room, "get_room3d_rack_device_summaries"):
        device_summaries = rack_room.get_room3d_rack_device_summaries(
            rack_uuids,
            permission_map=permission_map,
            user=user,
            permission_by_model=permission_by_model,
            fallback_permissions_map=fallback_permissions_map,
        )
    else:
        device_summaries = {}
        rack_instances = InstanceManage.query_entity_by_uuids(rack_uuids) if rack_uuids else []
        rack_id_by_uuid = {item.get("inst_uuid"): item.get("_id") for item in rack_instances}
        for rack_uuid in rack_uuids:
            rack_id = rack_id_by_uuid.get(rack_uuid)
            if rack_id is not None:
                device_summaries[rack_uuid] = _get_room3d_rack_device_summary(
                    rack_id,
                    permission_map=permission_map,
                    user=user,
                    permission_by_model=permission_by_model,
                    fallback_permissions_map=fallback_permissions_map,
                )

    rack_type_name_map = _get_room3d_rack_type_name_map()
    rack_state_name_map = _get_room3d_rack_state_name_map()
    racks = []
    for item in candidate_racks:
        rack = item["rack"]
        device_summary = device_summaries.get(item["rack_id"], _empty_room3d_device_summary())
        rack_type = _room3d_scalar(rack.get("datacenter_type"))
        rack_type_name = _room3d_enum_name(rack_type, rack_type_name_map)
        rack_state = _room3d_scalar(rack.get("datacenter_state"))
        rack_state_name = _room3d_enum_name(rack_state, rack_state_name_map)
        rack_payload = {
            **pick_items(item, "rack_id", "rack_name", "row", "col", "location"),
            "rack_type": rack_type,
            "rack_state": rack_state,
            "u_count": rack.get("u_count"),
            "used_u": rack.get("used_u"),
            "free_u": rack.get("free_u"),
            "device_count": device_summary["device_count"],
            "unplaced_device_count": device_summary["unplaced_device_count"],
            "devices": device_summary["devices"],
        }
        if rack_type_name:
            rack_payload["rack_type_name"] = rack_type_name
        if rack_state_name:
            rack_payload["rack_state_name"] = rack_state_name
        racks.append(rack_payload)

    data = {
        "room": {"id": room_uuid_locator[1], "name": room.get("inst_name") or ""},
        "racks": racks,
    }
    try:
        from apps.cmdb.services.room3d_device_alarms import enrich_room3d_devices_with_alarms

        enrich_room3d_devices_with_alarms(racks, user_info=user_info)
    except Exception as exc:
        from apps.cmdb.services.room3d_device_alarms import soft_fail_device_alarm_fields

        logger.exception(
            "room3d layout alarm enrich unexpected failure server_room_id=%s " "failed_stage=enrich error_type=%s",
            room_uuid_locator[1],
            type(exc).__name__,
        )
        # Soft-fail: strip any residual monitor_id and mark bound devices unavailable.
        for rack in racks:
            for device in rack.get("devices") or []:
                if isinstance(device, dict):
                    soft_fail_device_alarm_fields(device)
    notice = _format_room3d_invalid_location_notice(
        invalid_location_racks,
        _resolve_room3d_locale(user_info),
    )
    if notice:
        data["notice"] = notice

    return {
        "result": True,
        "data": data,
        "message": "",
    }


def _get_trunc_func_and_format(group_by):
    mapping = {
        "minute": (TruncMinute, "%Y-%m-%d %H:%M"),
        "hour": (TruncHour, "%Y-%m-%d %H:00"),
        "day": (TruncDate, "%Y-%m-%d"),
        "month": (TruncMonth, "%Y-%m"),
    }
    return mapping.get(group_by, (TruncDate, "%Y-%m-%d"))


def _resolve_target_timezone(timezone_name=None):
    if isinstance(timezone_name, str) and timezone_name:
        try:
            return ZoneInfo(timezone_name)
        except Exception:
            logger.warning("Invalid timezone provided for get_change_trend: %s", timezone_name)
    return timezone.get_current_timezone()


def _parse_client_datetime(value, target_tz):
    return parse_rfc3339_utc(value).astimezone(target_tz)


def _parse_nats_datetime(value):
    if value in (None, ""):
        return None

    text = str(value).strip()
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        parsed = datetime.datetime.strptime(text, "%Y-%m-%d %H:%M:%S")

    current_tz = timezone.get_current_timezone()
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, current_tz)
    return parsed.astimezone(current_tz)


def _format_period_value(value, target_tz):
    if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
        value = datetime.datetime.combine(value, datetime.time.min, tzinfo=target_tz)
    elif timezone.is_naive(value):
        value = timezone.make_aware(value, target_tz)
    else:
        value = value.astimezone(target_tz)

    return value.isoformat()


def _generate_time_periods(start_dt, end_dt, group_by, target_tz):
    if group_by == "minute":
        current, step = start_dt.replace(second=0, microsecond=0), datetime.timedelta(minutes=1)
    elif group_by == "hour":
        current, step = start_dt.replace(minute=0, second=0, microsecond=0), datetime.timedelta(hours=1)
    elif group_by in ("day", "month"):
        current = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        if group_by == "month":
            current = current.replace(day=1)
        step = datetime.timedelta(days=1)
    else:
        return []

    periods = []
    while current < end_dt:
        periods.append(_format_period_value(current, target_tz))
        if group_by == "month":
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1)
            else:
                current = current.replace(month=current.month + 1)
        else:
            current += step
    return periods


@nats_client.register
def get_room_list(user_info=None, **kwargs):
    """获取运营分析参数动态选项源用的机房列表。

    返回 CMDB 原始 server_room 字段（_id, inst_name, model_id, organization, ...），
    不做 _id→id / inst_name→name 等重命名。复用 ``InstanceManage.instance_list``
    的现成权限过滤自动按当前用户可见范围过滤。
    """
    count_permission = _build_nats_instance_count_permission(user_info)
    permission_map = {}
    if count_permission is not None:
        permission_map = count_permission.permissions_map or {}
        if count_permission.permission_by_model is not None:
            permission_map = (
                CmdbRulesFormatUtil.permission_map_for_instance(
                    {"model_id": "server_room"},
                    count_permission.permissions_map,
                    permission_by_model=count_permission.permission_by_model,
                    fallback_permissions_map=count_permission.fallback_permissions_map,
                )
                or {}
            )
    # 与 list_monitored_hosts 等选项源一致：data 是行列表。
    # 裸 {"items": ...} 没有 result，datasource_view._normalize_downstream_result 会判非标准。
    items = [item for item in rack_room.list_server_rooms(permission_map=permission_map, user_info=user_info) if item.get("inst_uuid")]
    return {"result": True, "data": items, "message": ""}


@nats_client.register
def get_monitor_ids_by_inst_uuids(inst_uuids=None, user_info=None, **kwargs):
    from apps.cmdb.services.instance_identity import normalize_inst_uuid

    raw = inst_uuids if inst_uuids is not None else kwargs.get("inst_uuids")
    if raw in (None, ""):
        raw = []
    if not isinstance(raw, list):
        return {"result": False, "data": {"items": []}, "message": "inst_uuids 必须是列表"}

    unique = []
    seen = set()
    for value in raw:
        if value in (None, ""):
            continue
        normalized = normalize_inst_uuid(value)
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append(normalized)

    if len(unique) > NETWORK_STATUS_TOPOLOGY_MAX_NODES:
        return {
            "result": False,
            "data": {"items": []},
            "message": f"inst_uuids 不能超过 {NETWORK_STATUS_TOPOLOGY_MAX_NODES}",
        }

    if not unique:
        return {"result": True, "data": {"items": [], "forbidden_inst_uuids": []}, "message": ""}

    permission_map = _build_nats_permission_map(user_info)
    # 没有可用权限上下文时不读取实例，避免带出名称。调用方已持有这些 uuid，
    # 统一记为无权，而不是把「查不到」说成已删除。
    if permission_map is None:
        return {"result": True, "data": {"items": [], "forbidden_inst_uuids": list(unique)}, "message": ""}
    user = _normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain"))
    entities = InstanceManage.query_entity_by_uuids(unique)
    items = []
    forbidden = []
    for entity in entities:
        inst_uuid = entity.get("inst_uuid")
        if not InstanceManage._has_topology_view_permission(entity, permission_map, user=user):
            if inst_uuid not in (None, ""):
                forbidden.append(inst_uuid)
            continue
        monitor_id = entity.get("monitor_id")
        inst_name = entity.get("inst_name")
        items.append(
            {
                "inst_uuid": inst_uuid,
                "model_id": entity.get("model_id"),
                "monitor_id": "" if monitor_id in (None, "") else str(monitor_id),
                "inst_name": "" if inst_name in (None, "") else str(inst_name),
            }
        )
    return {"result": True, "data": {"items": items, "forbidden_inst_uuids": forbidden}, "message": ""}


@nats_client.register
def list_monitored_hosts(user_info=None, **kwargs):
    """当前用户有权且已接入监控的 CMDB 主机选项源。"""
    ensure_host_zombie_whitelist_attr()

    permission_map = _build_nats_permission_map(user_info, model_id="host")
    if permission_map is None:
        return {"result": True, "data": [], "message": ""}

    instances, _count = InstanceManage.instance_list(
        model_id="host",
        params=[],
        page=1,
        page_size=5000,
        order="inst_name",
        permission_map=permission_map,
    )

    org_ids = set()
    for entity in instances or []:
        org_ids.update(_normalize_to_list(entity.get("organization")))
    org_names = {}
    if org_ids:
        org_names = {group["id"]: group["name"] for group in Group.objects.filter(id__in=org_ids).values("id", "name")}

    data = []
    for entity in instances or []:
        row = build_monitored_host_row(entity, org_names=org_names)
        if row is not None:
            data.append(row)
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def list_application_systems(user_info=None, **kwargs):
    """当前用户有权的 CMDB 应用系统选项源。"""
    permission_map = _build_nats_permission_map(user_info, model_id="system")
    if permission_map is None:
        return {"result": True, "data": [], "message": ""}

    instances, _count = InstanceManage.instance_list(
        model_id="system",
        params=[],
        page=1,
        page_size=5000,
        order="inst_name",
        permission_map=permission_map,
    )
    data = []
    for entity in instances or []:
        row = build_application_system_row(entity)
        if row is not None:
            data.append(row)
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def list_host_uuids_for_systems(system_uuids=None, user_info=None, **kwargs):
    """把有权的应用系统展开为去重后的主机 UUID。未选或无权则空成功。"""
    raw = system_uuids if system_uuids is not None else kwargs.get("system_uuids")
    unique_systems = _unique_system_uuid_list(raw)
    if unique_systems is None:
        return {"result": False, "data": [], "message": "system_uuids 必须是列表"}
    if not unique_systems:
        return {"result": True, "data": [], "message": ""}

    selected = _selected_authorized_systems(unique_systems, user_info)
    if not selected:
        return {"result": True, "data": [], "message": ""}

    host_uuids = expand_systems_to_host_uuids_via_service_tree(selected)
    return {"result": True, "data": [{"inst_uuid": item} for item in host_uuids], "message": ""}


def _unique_system_uuid_list(raw):
    if raw in (None, ""):
        raw = []
    if not isinstance(raw, list):
        return None
    unique = []
    seen = set()
    for item in raw:
        text = "" if item is None else str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        unique.append(text)
    return unique


def _selected_authorized_systems(unique_systems, user_info):
    permission_map = _build_nats_permission_map(user_info, model_id="system")
    if permission_map is None:
        return []
    instances, _count = InstanceManage.instance_list(
        model_id="system",
        params=[],
        page=1,
        page_size=5000,
        order="inst_name",
        permission_map=permission_map,
    )
    authorized = set()
    for entity in instances or []:
        row = build_application_system_row(entity)
        if row is not None:
            authorized.add(row["inst_uuid"])
    return [item for item in unique_systems if item in authorized]


def _org_names_for_cmdb_entities(entities):
    org_ids = set()
    for entity in entities or []:
        org_ids.update(_normalize_to_list(entity.get("organization")))
    if not org_ids:
        return {}
    return {group["id"]: group["name"] for group in Group.objects.filter(id__in=org_ids).values("id", "name")}


@nats_client.register
def list_monitored_hosts_for_systems(system_uuids=None, user_info=None, **kwargs):
    """一次返回应用系统下已监控主机行，避免 monitor 再串行三次 CMDB NATS。"""
    raw = system_uuids if system_uuids is not None else kwargs.get("system_uuids")
    unique_systems = _unique_system_uuid_list(raw)
    if unique_systems is None:
        return {"result": False, "data": {"items": [], "expanded_host_count": 0}, "message": "system_uuids 必须是列表"}
    if not unique_systems:
        return {"result": True, "data": {"items": [], "expanded_host_count": 0}, "message": ""}

    selected = _selected_authorized_systems(unique_systems, user_info)
    if not selected:
        return {"result": True, "data": {"items": [], "expanded_host_count": 0}, "message": ""}

    host_uuids = expand_systems_to_host_uuids_via_service_tree(selected)
    if not host_uuids:
        return {"result": True, "data": {"items": [], "expanded_host_count": 0}, "message": ""}

    ensure_host_zombie_whitelist_attr()
    permission_map = _build_nats_permission_map(user_info, model_id="host")
    if permission_map is None:
        return {"result": True, "data": {"items": [], "expanded_host_count": len(host_uuids)}, "message": ""}

    user = _normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain"))
    entities = InstanceManage.query_entity_by_uuids(host_uuids)
    by_uuid = {}
    for entity in entities or []:
        if not isinstance(entity, dict):
            continue
        if str(entity.get("model_id") or "") not in ("", "host"):
            continue
        if not InstanceManage._has_topology_view_permission(entity, permission_map, user=user):
            continue
        inst_uuid = str(entity.get("inst_uuid") or "").strip()
        if inst_uuid:
            by_uuid[inst_uuid] = entity
    ordered_entities = [by_uuid[item] for item in host_uuids if item in by_uuid]
    org_names = _org_names_for_cmdb_entities(ordered_entities)
    items = []
    for entity in ordered_entities:
        row = build_monitored_host_row(entity, org_names=org_names)
        if row is not None:
            items.append(row)
    return {
        "result": True,
        "data": {"items": items, "expanded_host_count": len(host_uuids)},
        "message": "",
    }


_NETWORK_TOPOLOGY_CLOSED_SET_ERROR = "设备列表包含无效或不允许的网络设备，请重新配置"


def _network_topology_closed_set_failure(message=_NETWORK_TOPOLOGY_CLOSED_SET_ERROR):
    return {"result": False, "data": {"nodes": [], "links": []}, "message": message}


@nats_client.register
def network_topology_among_uuids(inst_uuids=None, user_info=None, **kwargs):
    from apps.cmdb.services.instance_identity import normalize_inst_uuid
    from apps.core.exceptions.base_app_exception import BaseAppException

    raw = inst_uuids if inst_uuids is not None else kwargs.get("inst_uuids")
    if raw in (None, ""):
        raw = []
    if not isinstance(raw, list):
        return _network_topology_closed_set_failure("inst_uuids 必须是列表")

    unique = []
    seen = set()
    for value in raw:
        if value in (None, ""):
            return _network_topology_closed_set_failure()
        try:
            normalized = normalize_inst_uuid(value)
        except BaseAppException:
            return _network_topology_closed_set_failure()
        if normalized in seen:
            return _network_topology_closed_set_failure()
        seen.add(normalized)
        unique.append(normalized)

    if not unique or len(unique) > NETWORK_STATUS_TOPOLOGY_MAX_NODES:
        return _network_topology_closed_set_failure(
            _NETWORK_TOPOLOGY_CLOSED_SET_ERROR if not unique else f"inst_uuids 不能超过 {NETWORK_STATUS_TOPOLOGY_MAX_NODES}"
        )

    entities = InstanceManage.query_entity_by_uuids(unique)
    if len(entities) != len(unique):
        return _network_topology_closed_set_failure()

    permission_maps = {}
    for entity in entities:
        model_id = str(entity.get("model_id") or "")
        if model_id in permission_maps:
            continue
        permission_map = _build_nats_permission_map(user_info, model_id=model_id)
        if permission_map is None:
            return _network_topology_closed_set_failure()
        permission_maps[model_id] = permission_map

    try:
        topology = InstanceManage.network_topology_among_uuids(
            unique,
            permission_maps=permission_maps,
            user=_normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain")),
        )
    except BaseAppException:
        return _network_topology_closed_set_failure()

    return {
        "result": True,
        "message": "",
        "data": {
            "nodes": topology.get("nodes") or [],
            "links": topology.get("links") or [],
            "truncated": bool(topology.get("truncated")),
        },
    }


@nats_client.register
def incident_impact_topology(inst_uuids=None, user_info=None, **kwargs):
    """事故影响拓扑。基础图沿 run / connect，一层候选沿种子模型的全部关系。失败时不把图库异常正文带回调用方。"""
    from apps.cmdb.services.incident_impact_topology import query_incident_impact_topology
    from apps.core.logger import safe_exception_info

    raw = inst_uuids if inst_uuids is not None else kwargs.get("inst_uuids")
    if raw in (None, ""):
        raw = []
    if not isinstance(raw, list):
        return {"result": False, "message": "", "data": {"nodes": [], "links": [], "truncated": False}}
    try:
        data = query_incident_impact_topology(raw, user_info=user_info)
    except Exception as exc:
        logger.error(
            "event=incident_impact_topology_failed failed_stage=query error_type=%s seed_count=%s",
            type(exc).__name__,
            len(raw) if isinstance(raw, list) else 0,
            exc_info=safe_exception_info(exc),
        )
        return {"result": False, "message": "", "data": {"nodes": [], "links": [], "truncated": False}}
    return {"result": True, "message": "", "data": data}


@nats_client.register
def network_topology_by_uuid(inst_uuid=None, depth=1, node_limit=None, user_info=None, **kwargs):
    """单中心按跳数展开接口直连；嵌入固定 depth=1，调用方不传模型 ID。"""
    from apps.cmdb.services.instance_identity import normalize_inst_uuid
    from apps.cmdb.services.topology_theme import is_network_device_model
    from apps.core.exceptions.base_app_exception import BaseAppException

    raw = inst_uuid if inst_uuid is not None else kwargs.get("inst_uuid")
    try:
        normalized = normalize_inst_uuid(raw)
    except BaseAppException:
        return _topo_search_lite_failure("invalid_inst_uuid", "inst_uuid 必须是 UUIDv4")

    try:
        hop = int(1 if depth is None else depth)
    except (TypeError, ValueError):
        return {"result": False, "data": {"nodes": [], "links": []}, "message": "depth 仅支持 1"}
    if hop != 1:
        return {"result": False, "data": {"nodes": [], "links": []}, "message": "depth 仅支持 1"}

    raw_limit = NETWORK_STATUS_TOPOLOGY_DEFAULT_NODES if node_limit is None else node_limit
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return {"result": False, "data": {"nodes": [], "links": []}, "message": "node_limit 不合法"}
    if limit < 1 or limit > NETWORK_STATUS_TOPOLOGY_MAX_NODES:
        return {
            "result": False,
            "data": {"nodes": [], "links": []},
            "message": f"node_limit 必须在 1 到 {NETWORK_STATUS_TOPOLOGY_MAX_NODES} 之间",
        }

    instance = InstanceManage.query_entity_by_uuid(normalized)
    if not instance:
        return _topo_search_lite_failure("not_found", "实例不存在")

    model_id = str(instance.get("model_id") or "")
    if not is_network_device_model(model_id):
        return {"result": False, "data": {"nodes": [], "links": []}, "message": "仅网络设备支持一跳拓扑"}

    permission_map = _build_nats_permission_map(user_info, model_id=model_id)
    user = _normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain"))
    if permission_map is None or not InstanceManage._has_topology_view_permission(instance, permission_map, user=user):
        return _topo_search_lite_failure("permission_denied", "无权限查看该实例")

    try:
        topology = InstanceManage.network_topology_by_uuid(
            normalized,
            model_id,
            depth=1,
            permission_map=permission_map,
            user=user,
            node_limit=limit,
        )
    except BaseAppException:
        return _topo_search_lite_failure("not_found", "实例不存在")

    return {
        "result": True,
        "message": "",
        "data": {
            "center": topology.get("center") or {"id": normalized},
            "nodes": topology.get("nodes") or [],
            "links": topology.get("links") or [],
            "truncated": bool(topology.get("truncated")),
        },
    }


def _topo_search_lite_failure(code: str, message: str):
    return {"result": False, "data": {"code": code}, "message": message}


@nats_client.register
def topo_search_lite_by_uuid(inst_uuid=None, user_info=None, **kwargs):
    """按实例 UUID 返回资产详情同源的轻量关联拓扑（默认深度 3，含权限裁剪）。

    调用方不传模型 ID。圆心无权或不存在返回失败，空邻居返回成功空树。
    """
    from apps.cmdb.services.instance_identity import normalize_inst_uuid
    from apps.core.exceptions.base_app_exception import BaseAppException

    raw = inst_uuid if inst_uuid is not None else kwargs.get("inst_uuid")
    try:
        normalized = normalize_inst_uuid(raw)
    except BaseAppException:
        return _topo_search_lite_failure("invalid_inst_uuid", "inst_uuid 必须是 UUIDv4")

    instance = InstanceManage.query_entity_by_uuid(normalized)
    if not instance:
        return _topo_search_lite_failure("not_found", "实例不存在")

    permission_map = _build_nats_permission_map(user_info, model_id=str(instance.get("model_id") or ""))
    user = _normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain"))
    if permission_map is None or not InstanceManage._has_topology_view_permission(instance, permission_map, user=user):
        return _topo_search_lite_failure("permission_denied", "无权限查看该实例")

    try:
        result = InstanceManage.topo_search_lite_by_uuid(
            normalized,
            depth=3,
            permission_map=permission_map,
            user=user,
            language=_resolve_nats_cmdb_language(user_info),
        )
    except BaseAppException:
        return _topo_search_lite_failure("not_found", "实例不存在")

    return {"result": True, "data": result, "message": ""}


_APPLICATION_TOPOLOGY_MODELS = frozenset({"system"})
_APPLICATION_TOPOLOGY_DEFAULT_DEPTH = 3
_APPLICATION_TOPOLOGY_MAX_DEPTH = 5


@nats_client.register
def application_resource_topology_by_uuid(inst_uuid=None, depth=None, user_info=None, **kwargs):
    """按实例 UUID 返回应用拓扑五带结构。仅应用系统，不含告警叠色。"""
    from apps.cmdb.services.application_resource_overview import ApplicationResourceOverviewService
    from apps.cmdb.services.instance_identity import normalize_inst_uuid
    from apps.core.exceptions.base_app_exception import BaseAppException

    raw = inst_uuid if inst_uuid is not None else kwargs.get("inst_uuid")
    try:
        normalized = normalize_inst_uuid(raw)
    except BaseAppException:
        return _topo_search_lite_failure("invalid_inst_uuid", "inst_uuid 必须是 UUIDv4")

    raw_depth = depth if depth is not None else kwargs.get("depth")
    if raw_depth in (None, ""):
        resolved_depth = _APPLICATION_TOPOLOGY_DEFAULT_DEPTH
    else:
        try:
            resolved_depth = int(raw_depth)
        except (TypeError, ValueError):
            return _topo_search_lite_failure("invalid_depth", "depth 必须是 1 到 5 的整数")
        if resolved_depth < 1 or resolved_depth > _APPLICATION_TOPOLOGY_MAX_DEPTH:
            return _topo_search_lite_failure("invalid_depth", "depth 必须是 1 到 5 的整数")

    instance = InstanceManage.query_entity_by_uuid(normalized)
    if not instance:
        return _topo_search_lite_failure("not_found", "实例不存在")

    model_id = str(instance.get("model_id") or "")
    permission_map = _build_nats_permission_map(user_info, model_id=model_id)
    user = _normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain"))
    if permission_map is None or not InstanceManage._has_topology_view_permission(instance, permission_map, user=user):
        return _topo_search_lite_failure("permission_denied", "无权限查看该实例")
    if model_id not in _APPLICATION_TOPOLOGY_MODELS:
        return _topo_search_lite_failure("unsupported_model", "应用拓扑仅支持应用系统")

    try:
        topology = ApplicationResourceOverviewService.build_application_topology(
            instance["_id"],
            model_id,
            depth=resolved_depth,
            permission_map=permission_map,
            user=user,
            language=_resolve_nats_cmdb_language(user_info),
        )
    except BaseAppException:
        return _topo_search_lite_failure("not_found", "实例不存在")

    return {"result": True, "data": topology, "message": ""}


@nats_client.register
def get_change_trend(time=None, model_id=None, user_info=None, **kwargs):
    """
    获取 CMDB 变更趋势数据。

    聚合粒度按时间窗自动推导：
    ≤6h minute / ≤7d hour / ≤2y day / 更长 month。
    """
    kwargs.pop("group_by", None)
    if not time or len(time) != 2:
        return {"result": False, "data": {}, "message": "time parameter is required as [start_time, end_time]"}

    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.pop("timezone", None))
    start_time, end_time = time
    try:
        aware_start = _parse_client_datetime(start_time, target_tz)
        aware_end = _parse_client_datetime(end_time, target_tz)
    except ValueError:
        return {
            "result": False,
            "data": {},
            "message": "time values must be RFC3339 timestamps with an explicit timezone",
        }
    local_start = aware_start.astimezone(target_tz)
    local_end = aware_end.astimezone(target_tz)

    if aware_start >= aware_end:
        return {"result": False, "data": {}, "message": "start_time must be earlier than end_time"}

    group_by = resolve_trend_group_by_from_range(aware_start, aware_end)
    span_seconds = (aware_end - aware_start).total_seconds()
    max_span = _CHANGE_TREND_MAX_SPAN_SECONDS[group_by]
    if span_seconds > max_span:
        logger.warning(
            "get_change_trend range %.0f seconds exceeds %s limit %d seconds",
            span_seconds,
            group_by,
            max_span,
        )
        return {
            "result": False,
            "data": {},
            "message": (f"Time range exceeds the maximum limit for {group_by} grouping " f"({max_span} seconds). Use a shorter range."),
        }

    trunc_func, _ = _get_trunc_func_and_format(group_by)
    all_periods = _generate_time_periods(local_start, local_end, group_by, target_tz)

    base_queryset = ChangeRecord.objects.filter(created_at__gte=aware_start, created_at__lt=aware_end)
    if model_id:
        base_queryset = base_queryset.filter(model_id=model_id)

    # 一次按操作和时间分桶，三个系列使用同一份快照和时间轴。
    operations = {CREATE_INST: "创建", UPDATE_INST: "修改", DELETE_INST: "删除"}
    labels = dict(OPERATE_TYPE_CHOICES)
    rows = (
        base_queryset.filter(type__in=operations)
        .annotate(period=trunc_func("created_at", tzinfo=target_tz))
        .values("type", "period")
        .annotate(count=Count("id"))
        .order_by("period")
    )
    counts = {(row["type"], _format_period_value(row["period"], target_tz)): row["count"] for row in rows if row["period"]}
    result_data = {
        labels.get(operation, fallback): [[period, counts.get((operation, period), 0)] for period in all_periods]
        for operation, fallback in operations.items()
    }
    return {"result": True, "data": result_data, "message": ""}


@nats_client.register
def get_instance_group_by(model_id=None, field=None, user_info=None, **kwargs):
    """
    获取实例分组统计（饼状图用）

    Args:
        model_id: str - 模型 ID，如 "host"
        field: str - 分组字段，如 "os_type"
        user_info: { team: int, user: str }

    Returns:
        {
            "result": True,
            "data": [
                {"name": "Linux", "value": 100},
                {"name": "Windows", "value": 50}
            ],
            "message": ""
        }
    """
    if not model_id:
        return {"result": False, "data": [], "message": "model_id is required"}
    if not field:
        return {"result": False, "data": [], "message": "field is required"}

    params = [{"field": "model_id", "type": "str=", "value": model_id}]
    permission_map = _build_nats_permission_map(user_info, model_id=model_id)
    if permission_map is None:
        return {"result": True, "data": [], "message": ""}

    attrs = ModelManage.search_model_attr(model_id)
    field_attr = next((attr for attr in attrs if attr.get("attr_id") == field), None)
    group_by_attr = field
    if field_attr:
        attr_type = field_attr.get("attr_type")
        enum_select_mode = field_attr.get("enum_select_mode")
        if attr_type in DISPLAY_FIELD_TYPES and not (attr_type == FIELD_TYPE_ENUM and enum_select_mode != ENUM_SELECT_MODE_MULTIPLE):
            group_by_attr = f"{field}{DISPLAY_SUFFIX}"

    group_counts = InstanceManage.group_inst_count(
        group_by_attr=group_by_attr,
        permissions_map=permission_map,
        params=params,
    )

    enum_map = {}
    if field_attr and field_attr.get("attr_type") == FIELD_TYPE_ENUM and group_by_attr == field:
        options = field_attr.get("option", [])
        enum_map = {str(opt.get("id")): opt.get("name") for opt in options if opt}

    result_data = []
    for key, count in group_counts.items():
        if key in (None, ""):
            display_name = "unknown"
        else:
            normalized_key = str(key)
            display_name = enum_map.get(normalized_key, normalized_key) if enum_map else normalized_key
        result_data.append({"name": display_name, "value": count})

    result_data.sort(key=lambda x: x["value"], reverse=True)

    return {"result": True, "data": result_data, "message": ""}


_DIRECTORY_MAIL_SUMMARY_MODELS = (
    ("domain_controller_count", "ad_domain_controller"),
    ("site_count", "ad_site"),
    ("forest_count", "ad_exchange"),
    ("domain_count", "ad_domain"),
    ("trust_count", "ad_trust"),
    ("exchange_server_count", "exchange_server"),
    ("database_count", "exchange_database"),
    ("dag_count", "exchange_dag"),
    ("accepted_domain_count", "exchange_accepted_domain"),
    ("certificate_total", "exchange_certificate"),
)


def _parse_certificate_not_after(value):
    if value in (None, ""):
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = _datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_timezone.utc)
    return parsed


def _list_model_instances(model_id, user_info, page_size=5000):
    permission_map = _build_nats_permission_map(user_info, model_id=model_id)
    if permission_map is None:
        return []
    rows, _count = InstanceManage.instance_list(
        model_id=model_id,
        params=[],
        page=1,
        page_size=page_size,
        order="",
        permission_map=permission_map,
    )
    return rows or []


def _certificate_window_counts(user_info=None):
    now = timezone.now()
    expired = within_30 = between_30_90 = later = 0
    for row in _list_model_instances("exchange_certificate", user_info):
        not_after = _parse_certificate_not_after(row.get("not_after"))
        if not_after is None:
            continue
        if not_after < now:
            expired += 1
        elif not_after < now + datetime.timedelta(days=30):
            within_30 += 1
        elif not_after < now + datetime.timedelta(days=90):
            between_30_90 += 1
        else:
            later += 1
    return {
        "certificate_expired": expired,
        "certificate_within_30_days": within_30,
        "certificate_within_90_days": within_30 + between_30_90,
        "certificate_later": later,
        "expired": expired,
        "within_30": within_30,
        "within_90": within_30 + between_30_90,
        "later": later,
    }


@nats_client.register
def get_directory_mail_summary(user_info=None, **kwargs):
    """目录与邮件配置数量：仪表盘 KPI 单值字段。"""
    count_permission = _build_nats_instance_count_permission(user_info)
    empty = {key: 0 for key, _model in _DIRECTORY_MAIL_SUMMARY_MODELS}
    empty.update(
        {
            "dns_zone_count": 0,
            "forwarder_count": 0,
            "certificate_expired": 0,
            "certificate_within_90_days": 0,
        }
    )
    if count_permission is None:
        return {"result": True, "data": [empty], "message": ""}

    counts = _model_inst_count_for_user(user_info, count_permission)
    summary = {key: int(counts.get(model_id, 0) or 0) for key, model_id in _DIRECTORY_MAIL_SUMMARY_MODELS}
    window = _certificate_window_counts(user_info)
    summary["certificate_expired"] = window["certificate_expired"]
    summary["certificate_within_90_days"] = window["certificate_within_90_days"]
    summary["dns_zone_count"] = int(counts.get("ad_dns_zone", 0) or 0)
    summary["forwarder_count"] = int(counts.get("ad_dns_forwarder", 0) or 0)
    if summary["dns_zone_count"] == 0:
        summary["dns_zone_count"] = sum(
            len(str(row.get("dns_zones") or "").split(","))
            for row in _list_model_instances("ad_domain_controller", user_info)
            if str(row.get("dns_zones") or "").strip()
        )
    if summary["forwarder_count"] == 0:
        summary["forwarder_count"] = sum(
            len(str(row.get("dns_forwarders") or "").split(","))
            for row in _list_model_instances("ad_domain_controller", user_info)
            if str(row.get("dns_forwarders") or "").strip()
        )
    return {"result": True, "data": [summary], "message": ""}


@nats_client.register
def get_directory_mail_certificate_window(user_info=None, **kwargs):
    """证书到期窗口分布。"""
    window = _certificate_window_counts(user_info)
    data = [
        {"name": "已过期", "value": window["expired"]},
        {"name": "30天内", "value": window["within_30"]},
        {"name": "90天内", "value": window["within_90"]},
        {"name": "90天以上", "value": window["later"]},
    ]
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_directory_mail_runtime_gaps(scope=None, user_info=None, **kwargs):
    """目录/邮件/主机采集空态。无数据时返回可渲染的占位，避免查询失败。"""
    count_permission = _build_nats_instance_count_permission(user_info)
    counts = _model_inst_count_for_user(user_info, count_permission) if count_permission else {}
    scope = str(scope or "").strip().lower()
    if scope == "ad":
        models = ("ad_exchange", "ad_domain", "ad_domain_controller", "ad_site")
    elif scope == "exchange":
        models = ("exchange_server", "exchange_database", "exchange_dag", "exchange_certificate")
    else:
        models = ("exchange_server", "ad_domain_controller")
    missing = [model_id for model_id in models if int(counts.get(model_id, 0) or 0) == 0]
    if not missing:
        data = [{"name": "采集完整", "value": 1}]
    else:
        data = [{"name": f"{model_id} 无实例", "value": 1} for model_id in missing]
    return {"result": True, "data": data, "message": ""}


def _visible_classifications(models, language):
    ids = {model.get("classification_id") for model in models if model.get("classification_id")}
    return [item for item in ClassificationManage.search_model_classification(language=language) if item.get("classification_id") in ids]


@nats_client.register
def get_model_classification_options(user_info=None, **kwargs):
    """获取当前用户有权查看的可见模型分类，供数据源参数选项使用。"""
    language = _resolve_nats_cmdb_language(user_info)
    model_permissions = _build_nats_model_permission_map(user_info)
    if model_permissions is None:
        return {"result": True, "data": [], "message": ""}

    models = ModelManage.search_model(language=language, permissions_map=model_permissions)
    options = [
        {"classification_id": item["classification_id"], "classification_name": item["classification_name"]}
        for item in _visible_classifications(models, language)
    ]
    return {"result": True, "data": options, "message": ""}


@nats_client.register
def get_classification_model_instance_counts(
    classification_id=None,
    user_info=None,
    **kwargs,
):
    """按模型分类返回当前用户可见且实例数大于零的模型统计。"""
    # 与 get_room_list 一致：data 是行列表。
    # 裸 {"items": ...} 没有 result，datasource_view._normalize_downstream_result 会判非标准。
    classification_id = str(classification_id or "").strip()
    if not classification_id:
        return {"result": True, "data": [], "message": ""}

    language = _resolve_nats_cmdb_language(user_info)
    visible_classification_ids = {item.get("classification_id") for item in ClassificationManage.search_model_classification(language=language)}
    if classification_id not in visible_classification_ids:
        return {"result": True, "data": [], "message": ""}

    model_permissions = _build_nats_model_permission_map(user_info)
    count_permission = _build_nats_instance_count_permission(user_info)
    if model_permissions is None or count_permission is None:
        return {"result": True, "data": [], "message": ""}

    models = ModelManage.search_model(
        language=language,
        permissions_map=model_permissions,
        classification_ids=[classification_id],
    )
    counts = _model_inst_count_for_user(user_info, count_permission)
    items = [
        {
            "label": model.get("model_name", ""),
            "value": counts.get(model.get("model_id"), 0),
        }
        for model in models
    ]
    items = [item for item in items if item["value"] > 0]
    items.sort(key=lambda item: (-item["value"], item["label"]))
    return {"result": True, "data": items, "message": ""}


def _region_catalog(language, model_permissions):
    models = ModelManage.search_model(language=language, permissions_map=model_permissions)
    classifications = ClassificationManage.search_model_classification(language=language)
    visible_ids = {item.get("classification_id") for item in classifications if item.get("classification_id")}
    return models, classifications, extract_region_options(models, visible_ids)


@nats_client.register
def get_region_options(user_info=None, **kwargs):
    """Return region tag candidates visible to the current user."""
    language = _resolve_nats_cmdb_language(user_info)
    model_permissions = _build_nats_model_permission_map(user_info)
    if model_permissions is None:
        return {"result": True, "data": [], "message": ""}
    _, _, options = _region_catalog(language, model_permissions)
    return {"result": True, "data": options, "message": ""}


@nats_client.register
def get_region_resource_overview(region=None, user_info=None, **kwargs):
    """Return classification instance totals for one region value."""
    # 与 get_room_list 一致：data 是行列表。
    # 裸 {"items": ...} 没有 result，datasource_view._normalize_downstream_result 会判非标准。
    region = str(region or "").strip()
    if not region:
        return {"result": True, "data": [], "message": ""}
    language = _resolve_nats_cmdb_language(user_info)
    model_permissions = _build_nats_model_permission_map(user_info)
    count_permission = _build_nats_instance_count_permission(user_info)
    if model_permissions is None or count_permission is None:
        return {"result": True, "data": [], "message": ""}
    models, classifications, allowed_regions = _region_catalog(language, model_permissions)
    if region not in {item["value"] for item in allowed_regions}:
        return {"result": True, "data": [], "message": ""}
    counts = _group_inst_count_for_user(
        user_info,
        count_permission,
        group_by_attr="model_id",
        params=[{"field": "tag", "type": "list[]", "value": [f"region:{region}"]}],
    )
    return {"result": True, "data": build_region_resource_items(models, classifications, counts), "message": ""}


@nats_client.register
def get_cloud_region_options(user_info=None, **kwargs):
    """云区域选项。数据来自节点管理，值是云区域 ID。"""
    del user_info, kwargs
    from apps.rpc.node_mgmt import NodeMgmt

    items = []
    for item in NodeMgmt().cloud_region_list() or []:
        if not isinstance(item, dict) or item.get("id") is None or item.get("name") is None:
            continue
        items.append({"id": item["id"], "name": item["name"]})
    return {"result": True, "data": items, "message": ""}


@nats_client.register
def get_model_association_options(model_id=None, user_info=None, **kwargs):
    """返回一端为指定模型的业务关联。选项源把该模型固定为 host。"""
    del kwargs
    language = _resolve_nats_cmdb_language(user_info)
    return {"result": True, "data": list_model_association_options(language, model_id), "message": ""}


def _classification_all_visible(value):
    if value is True:
        return True
    if value is False or value is None:
        return False
    if isinstance(value, (int, float)) and value == 1:
        return True
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


@nats_client.register
def get_classification_instance_counts(classification_ids=None, user_info=None, all_visible=None, **kwargs):
    """按传入顺序返回所选分类的可见实例总数，包含 0。

    classification_ids 为空时，只有显式 all_visible 才返回当前可见的全部分类。
    显式传入的分类仍然优先，不会被 all_visible 扩成全量。
    """
    del kwargs
    selected = normalize_text_list(classification_ids)
    expand_visible = _classification_all_visible(all_visible)
    if not selected and not expand_visible:
        raise AssetOverviewQueryError("分类不能为空")

    language = _resolve_nats_cmdb_language(user_info)
    model_permissions = _build_nats_model_permission_map(user_info)
    if model_permissions is None:
        return {"result": True, "data": [], "message": ""}
    count_permission = _build_nats_instance_count_permission(user_info)
    if count_permission is None:
        return {"result": True, "data": [], "message": ""}

    models = ModelManage.search_model(language=language, permissions_map=model_permissions)
    visible_classifications = _visible_classifications(models, language)
    known = {item.get("classification_id") for item in visible_classifications}
    if not selected:
        selected = [item.get("classification_id") for item in visible_classifications if item.get("classification_id")]
    missing = [item for item in selected if item not in known]
    if missing:
        raise AssetOverviewQueryError(f"分类不存在或不可见: {', '.join(missing)}")

    counts = _model_inst_count_for_user(user_info, count_permission)
    return {
        "result": True,
        "data": build_classification_count_items(
            selected,
            visible_classifications,
            models,
            {str(key): value for key, value in counts.items()},
        ),
        "message": "",
    }


@nats_client.register
def get_cloud_region_resource_counts(
    cloud_region_ids=None,
    model_asst_ids=None,
    supplement_tag_key=None,
    supplement_tag_value=None,
    user_info=None,
    **kwargs,
):
    """云区域主机、指定主机关联和未挂主机的标签实例，按模型去重计数。"""
    del kwargs
    model_permissions = _build_nats_model_permission_map(user_info)
    if model_permissions is None:
        return {"result": True, "data": [], "message": ""}
    count_permission = _build_nats_instance_count_permission(user_info)
    if count_permission is None:
        return {"result": True, "data": [], "message": ""}
    language = _resolve_nats_cmdb_language(user_info)
    models = ModelManage.search_model(language=language, permissions_map=model_permissions)
    items = query_cloud_region_resource_counts(
        cloud_region_ids,
        model_asst_ids,
        supplement_tag_key,
        supplement_tag_value,
        instance_permission_map=count_permission.permissions_map,
        visible_models=models,
        permission_by_model=count_permission.permission_by_model,
        fallback_permissions_map=count_permission.fallback_permissions_map,
        creator=_nats_count_username(user_info),
    )
    return {"result": True, "data": items, "message": ""}


def _rank_model_counts(user_info, *, classification_id=None, group_by="model"):
    """统计表与 TOP 榜按相同的模型可见范围、实例授权和语言排序。"""
    language = _resolve_nats_cmdb_language(user_info)
    classifications = ClassificationManage.search_model_classification(language=language)
    names = {item["classification_id"]: item["classification_name"] for item in classifications}

    model_permissions = _build_nats_model_permission_map(user_info)
    count_permission = _build_nats_instance_count_permission(user_info)
    if model_permissions is None or count_permission is None:
        return []

    models = ModelManage.search_model(language=language, permissions_map=model_permissions)
    if classification_id:
        models = [model for model in models if model.get("classification_id") == classification_id]
    counts = _model_inst_count_for_user(user_info, count_permission)
    if group_by == "classification":
        totals = {}
        for model in models:
            key = model.get("classification_id")
            totals[key] = totals.get(key, 0) + counts.get(model.get("model_id"), 0)
        rows = [{"classification": names.get(key, key), "classification_id": key, "count": count} for key, count in totals.items()]
        return sorted(rows, key=lambda row: (-row["count"], row["classification"]))

    rows = []
    for model in models:
        key = model.get("classification_id")
        model_id = model.get("model_id")
        rows.append(
            {
                "model": model.get("model_name"),
                "model_id": model_id,
                "classification": names.get(key, key),
                "classification_id": key,
                "count": counts.get(model_id, 0),
            }
        )
    rows.sort(key=lambda row: (-row["count"], row["classification"], row["model"]))
    return rows


@nats_client.register
def get_model_inst_statistics(user_info=None, **kwargs):
    """实例统计表沿用原四列，分类 ID 只在排行榜返回。"""
    fields = ("classification", "model", "model_id", "count")
    rows = [{field: row[field] for field in fields} for row in _rank_model_counts(user_info)]
    return {"result": True, "data": rows, "message": ""}


@nats_client.register
def get_cmdb_model_instance_top(limit=5, classification_id=None, user_info=None, group_by="model", **kwargs):
    """获取实例数 TOP N：默认按模型排行，也可按分类汇总（group_by=classification）。"""
    try:
        limit = int(limit or 5)
    except (TypeError, ValueError):
        limit = 5
    if limit <= 0:
        limit = 5
    group_by = (group_by or kwargs.get("group_by") or "model").strip().lower()
    rows = _rank_model_counts(user_info, classification_id=classification_id, group_by=group_by)
    return {"result": True, "data": rows[:limit], "message": ""}


@nats_client.register
def get_cmdb_collect_statistics(user_info=None, **kwargs):
    """
    获取 CMDB 采集健康概览
    """
    task_queryset = _get_collect_task_queryset(user_info)
    status_counts = dict(task_queryset.values("exec_status").annotate(count=Count("id")).values_list("exec_status", "count"))

    task_count = task_queryset.count()
    interval_task_count = task_queryset.filter(is_interval=True).count()

    return {
        "result": True,
        "data": {
            "task_count": task_count,
            "interval_task_count": interval_task_count,
            "success_count": status_counts.get(CollectRunStatusType.SUCCESS, 0),
            "error_count": status_counts.get(CollectRunStatusType.ERROR, 0),
            "running_count": status_counts.get(CollectRunStatusType.RUNNING, 0),
            "timeout_count": status_counts.get(CollectRunStatusType.TIME_OUT, 0),
            "never_run_count": status_counts.get(CollectRunStatusType.NOT_START, 0),
            "partial_success_count": status_counts.get(CollectRunStatusType.PARTIAL_SUCCESS, 0),
        },
        "message": "",
    }


@nats_client.register
def model_inst_count(*args, **kwargs):
    """
    获取模型实例数量
    """
    result = InstanceManage.model_inst_count(permissions_map={}, creator="")
    return {"result": True, "message": "", "data": result}


@nats_client.register
def license_cmdb_instance_count(*args, **kwargs):
    """许可管理专用：原生自动发现的收费模型实例数量。"""
    result = InstanceManage.license_instance_count()
    labels = _license_cmdb_instance_labels(result, kwargs)
    return {"result": True, "message": "", "data": result, "labels": labels}


def _license_cmdb_instance_labels(result, kwargs):
    """与模型列表相同：语言包 MODEL，否则存储的 model_name。名称失败不改变数量。"""
    from apps.cmdb.language.service import SettingLanguage
    from apps.core.logger import safe_exception_info, safe_log_value

    if "language" in kwargs:
        language = kwargs.get("language")
    else:
        language = (kwargs.get("user_info") or {}).get("locale")
    try:
        lan = SettingLanguage(language)
    except Exception as exc:
        logger.warning(
            "event=license_cmdb_labels_skipped failed_stage=%s error_type=%s",
            "load_language",
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )
        return {}
    labels = {}
    for model_id in result:
        try:
            translated = lan.get_val("MODEL", model_id) or ""
        except Exception as exc:
            logger.warning(
                "event=license_cmdb_label_skipped model_id=%s failed_stage=%s error_type=%s",
                safe_log_value(model_id),
                "load_translation",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            continue
        if translated:
            labels[model_id] = translated
            continue
        try:
            stored = ModelManage.search_model_info(model_id).get("model_name") or ""
        except Exception as exc:
            logger.warning(
                "event=license_cmdb_label_skipped model_id=%s failed_stage=%s error_type=%s",
                safe_log_value(model_id),
                "search_model_info",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            continue
        if stored:
            labels[model_id] = stored
    return labels


# === 云资源成本分析 Report Responder ===
# 前端数据源通过 rest_api "cmdb/get_cloud_resource_cost_*" 路由到这里。
# 入参约定:user_info(由 GetNatsData 注入) + 过滤项 kwargs。
# 过滤项 department 映射到 bill 维度 user_department;billing_period 为 [start, end] 字符串列表。
#
# 注意:本段使用 stdlib 的 `date` / `_datetime` / `_timezone`(与模块顶部 Django
# `timezone` 工具区分),以及 `Optional`(typing)。调用 apps.cmdb.services.cloud_cost
# 下的业务聚合服务,数据走 CMDB 动态模型 resource_bill / transaction_log。

# Python date.max = 9999-12-31。超过该值 fromisoformat 会抛 OverflowError,在此统一收口。
_MAX_DATE = date(9999, 12, 31)


def _to_date(value) -> Optional[date]:
    """把单个原始值解析为 UTC 日历日。

    支持的输入(均为字符串):
      - ``"YYYY-MM-DD"``  纯 date
      - ``"YYYY-MM-DDTHH:mm:ss[.ffffff]"``  naive ISO datetime
      - ``"YYYY-MM-DDTHH:mm:ss[.ffffff]Z"``  UTC ISO datetime
      - ``"YYYY-MM-DDTHH:mm:ss[.ffffff]±HH:MM"``  带偏移 ISO datetime

    时区策略:**naive 输入视为 UTC;带时区输入先 astimezone(UTC) 再取 .date()**。
    这一约定对齐 ``transaction_log.billing_date`` 的存储层语义(纯 ``YYYY-MM-DD``,无时区)。

    非字符串、数字时间戳、无法解析的字符串、超过 ``date.max`` 的日期均返回 ``None``。
    """
    if not isinstance(value, str) or not value:
        return None

    # 1. 纯 date 路径:date.fromisoformat 拒绝任何时间部分。
    try:
        d = date.fromisoformat(value)
        return d if d <= _MAX_DATE else None
    except ValueError:
        pass

    # 2. ISO datetime 路径。把 'Z' 标准化为 '+00:00'(datetime.fromisoformat 在 3.11+ 才接受 Z,
    # 显式替换兼容 3.10 及以下)。
    candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = _datetime.fromisoformat(candidate)
    except ValueError:
        return None

    if dt.tzinfo is None:
        # naive 视为 UTC,与纯 date 路径保持同一日历语义。
        dt = dt.replace(tzinfo=_timezone.utc)
    else:
        dt = dt.astimezone(_timezone.utc)

    d = dt.date()
    return d if d <= _MAX_DATE else None


def _parse_billing_period(raw) -> Optional[tuple]:
    """[start, end] → (date, date)(UTC 日历日)。

    - 接受纯 date / naive ISO datetime / Z 后缀 / 带偏移量 4 种输入形态。
    - ``start > end`` 时自动 swap,允许前端 RangePicker 反向选区。
    - 数组长度不对、元素不是字符串、字符串无法解析时返回 ``None`` 并 ``logger.warning``。
    - 数字时间戳(秒级/毫秒级)**不支持** → ``None``(避免歧义)。

    时区策略:naive 当 UTC,带时区转 UTC → 与 ``transaction_log.billing_date``
    存储层语义对齐。详见 ``_to_date`` docstring。
    """
    if not raw or not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None

    start = _to_date(raw[0])
    end = _to_date(raw[1])
    if start is None or end is None:
        logger.warning(
            "billing_period 解析失败 raw=%r;要求每端为 'YYYY-MM-DD' 或 ISO datetime(naive 当 UTC)",
            raw,
        )
        return None

    if start > end:
        start, end = end, start
    return start, end


def _jsonable(value):
    """Decimal → str,便于 JSON 序列化。"""
    return str(value) if hasattr(value, "quantize") else value


@nats_client.register
def get_cloud_resource_cost_summary(user_info=None, **kwargs):
    """云资源成本 KPI 汇总卡。kwargs: department / applying_user / inst_type / billing_period。"""
    from apps.cmdb.services.cloud_cost.service import CloudCostService

    data = CloudCostService.summary(
        user_info or {},
        inst_type=kwargs.get("inst_type"),
        user_department=kwargs.get("department"),
        applying_user=kwargs.get("applying_user"),
        billing_period=_parse_billing_period(kwargs.get("billing_period")),
    )
    data = {k: _jsonable(v) for k, v in data.items()}
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_cloud_resource_cost_distribution(user_info=None, **kwargs):
    """云资源费用分布。kwargs: department / applying_user / inst_type / billing_period / group_by。"""
    from apps.cmdb.services.cloud_cost.service import CloudCostService

    data = CloudCostService.distribution(
        user_info or {},
        inst_type=kwargs.get("inst_type"),
        user_department=kwargs.get("department"),
        applying_user=kwargs.get("applying_user"),
        billing_period=_parse_billing_period(kwargs.get("billing_period")),
        group_by=kwargs.get("group_by", "instance_type"),
    )
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_cloud_resource_cost_bill_detail(user_info=None, **kwargs):
    """云资源账单明细。kwargs: department / applying_user / inst_type / billing_period / page / page_size / sort_by / order。"""
    from apps.cmdb.services.cloud_cost.service import CloudCostService

    data = CloudCostService.instance_list(
        user_info or {},
        inst_type=kwargs.get("inst_type"),
        user_department=kwargs.get("department"),
        applying_user=kwargs.get("applying_user"),
        billing_period=_parse_billing_period(kwargs.get("billing_period")),
        page=int(kwargs.get("page", 1)),
        page_size=int(kwargs.get("page_size", 20)),
        sort_by=kwargs.get("sort_by", "total_cost_incurred"),
        order=kwargs.get("order", "desc"),
    )
    data["items"] = [{k: _jsonable(v) for k, v in item.items()} for item in data["items"]]
    return {"result": True, "data": data, "message": ""}


def _llm_require_permission_context(params, model_id="", permission_type=PERMISSION_INSTANCES):
    params = params or {}
    user_info = params.get("user_info") or {}
    permission_map = _build_nats_permission_map(user_info, model_id=model_id, permission_type=permission_type)
    if permission_map is None:
        raise ValueError("insufficient CMDB permission")
    user = _normalize_permission_user(user_info.get("user"), domain=user_info.get("domain"))
    return user_info, permission_map, user


def _llm_has_instance_permission(instance, permission_map, user, operator):
    username = getattr(user, "username", "") or ""
    if instance.get("_creator") == username:
        return True
    return CmdbRulesFormatUtil.has_object_permission(
        obj_type=PERMISSION_INSTANCES,
        operator=operator,
        model_id=instance.get("model_id", ""),
        permission_instances_map=permission_map,
        instance=instance,
    )


def _llm_has_model_permission(model_info, permission_map, operator):
    return CmdbRulesFormatUtil.has_object_permission(
        obj_type=PERMISSION_MODEL,
        operator=operator,
        model_id=model_info.get("model_id", ""),
        permission_instances_map=permission_map,
        instance=model_info,
        default_group_id=get_default_group_id()[0],
    )


def _llm_require_instances_operate(params, instances, *, missing_error="instance not found"):
    if not instances:
        raise ValueError(missing_error)
    for instance in instances:
        model_id = str(instance.get("model_id") or "")
        if not model_id:
            raise ValueError(missing_error)
        _user_info, permission_map, user = _llm_require_permission_context(params, model_id=model_id)
        if not _llm_has_instance_permission(instance, permission_map, user, OPERATE):
            raise ValueError("insufficient instance permission")


def _llm_require_create_operate(params, model_id, instance_info):
    """创建走模型 OPERATE 或目标组织下实例 OPERATE（Add 的 CMDB 规则对应）。"""
    params = params or {}
    user_info = params.get("user_info") or {}
    if not user_info.get("user") or user_info.get("team") is None:
        raise ValueError("insufficient CMDB permission")

    user = _normalize_permission_user(user_info.get("user"), domain=user_info.get("domain"))
    instance_permission_map = _build_nats_permission_map(user_info, model_id=model_id)
    model_permission_map = _build_nats_permission_map(user_info, model_id=model_id, permission_type=PERMISSION_MODEL)
    if instance_permission_map is None and model_permission_map is None:
        raise ValueError("insufficient CMDB permission")

    model_info = ModelManage.search_model_info(model_id)
    if not model_info or not BusinessModelVisibility.is_visible(model_info):
        raise ValueError("model not found")

    if model_permission_map and _llm_has_model_permission(model_info, model_permission_map, OPERATE):
        return

    target_orgs = instance_info.get("organization")
    if not target_orgs:
        target_orgs = _resolve_allowed_org_ids(params)
    candidate = {
        "model_id": model_id,
        "organization": target_orgs,
        "inst_name": instance_info.get("inst_name"),
    }
    if instance_permission_map and _llm_has_instance_permission(candidate, instance_permission_map, user, OPERATE):
        return
    raise ValueError("insufficient instance permission")


def _llm_has_model_view(model_info, permission_map):
    return _llm_has_model_permission(model_info, permission_map, VIEW)


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_models_for_llm(params=None):
    """按调用方权限列出可见模型。

    权限过滤在进程内做，不把 organization list 条件推进图查询：
    共享 Cypher 的 list[] 使用 FalkorDB `typeof`，Neo4j 后端无法执行。
    """
    params = params or {}
    user_info = params.get("user_info") or {}
    permission_map = _build_nats_model_permission_map(user_info)
    if permission_map is None:
        raise ValueError("insufficient CMDB permission")
    default_group_id = get_default_group_id()[0]
    default_perm = dict(permission_map.get(default_group_id) or {"permission_instances_map": {}, "inst_names": []})
    default_perm["__default_model"] = [VIEW]
    permission_map = {**permission_map, default_group_id: default_perm}
    classification_id = params.get("classification_id")
    models = ModelManage.search_model(
        language=_resolve_nats_cmdb_language(user_info),
        include_hidden=False,
    )
    if classification_id:
        models = [item for item in models if item.get("classification_id") == classification_id]
    models = [item for item in models if _llm_has_model_view(item, permission_map)]
    return [_serialize_model_list_item(item) for item in models]


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_model_attrs_for_llm(params):
    """按调用方权限列出模型属性，隐藏展示字段。"""
    params = params or {}
    model_id = params.get("model_id")
    if not model_id:
        raise ValueError("model_id is required")
    user_info, permission_map, _user = _llm_require_permission_context(params, model_id=model_id, permission_type=PERMISSION_MODEL)
    model_info = ModelManage.search_model_info(model_id)
    if not model_info or not BusinessModelVisibility.is_visible(model_info):
        raise ValueError("model not found")
    if not _llm_has_model_view(model_info, permission_map):
        raise ValueError("insufficient model permission")
    attrs = ModelManage.search_model_attr(model_id, _resolve_nats_cmdb_language(user_info))
    return [attr for attr in attrs if not str(attr.get("attr_id") or "").endswith(DISPLAY_SUFFIX)]


@nats_client.register
@_accept_legacy_rpc_kwargs
def get_model_info(params):
    params = params or {}
    model_id = params.get("model_id")
    if not model_id:
        raise ValueError("model_id is required")
    _user_info, permission_map, _user = _llm_require_permission_context(params, model_id=model_id, permission_type=PERMISSION_MODEL)
    model_info = ModelManage.search_model_info(model_id)
    if not model_info or not BusinessModelVisibility.is_visible(model_info):
        raise ValueError("model not found")
    if not _llm_has_model_view(model_info, permission_map):
        raise ValueError("insufficient model permission")
    return _serialize_instance_for_transport(model_info)


@nats_client.register
@_accept_legacy_rpc_kwargs
def list_instances_for_llm(params):
    """按调用方权限分页查询模型实例。"""
    params = params or {}
    _require_uuid_protocol(params)
    model_id = params.get("model_id")
    if not model_id:
        raise ValueError("model_id is required")
    user_info, permission_map, user = _llm_require_permission_context(params, model_id=model_id)
    allowed_org_ids = _resolve_user_info_allowed_org_ids(user_info) or []
    if not allowed_org_ids:
        raise ValueError("insufficient CMDB permission")
    page = int(params.get("page") or 1)
    page_size = min(max(int(params.get("page_size") or 20), 1), 100)
    query_params = [
        *(params.get("params") or []),
        {"field": "organization", "type": "list[]", "value": allowed_org_ids},
    ]
    from apps.cmdb.graph.attr_sort import list_order_args

    order, order_clause = list_order_args(model_id, params.get("order") or "")
    instances, count = InstanceManage.instance_list(
        model_id=model_id,
        params=list(query_params),
        page=page,
        page_size=page_size,
        order=order,
        order_clause=order_clause,
        creator=getattr(user, "username", "") or "",
        permission_map=permission_map,
    )
    need_format = params.get("format", True)
    raw_items = _format_asset_instances_response(model_id, instances) if need_format else instances
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "items": [_serialize_instance_for_transport(item) for item in raw_items],
    }


@nats_client.register
@_accept_legacy_rpc_kwargs
def get_instance_by_uuid(params):
    """按 UUID 查询单实例，需 user_info 权限上下文。"""
    params = params or {}
    _require_uuid_protocol(params)
    inst_uuid = params.get("inst_uuid")
    if not inst_uuid:
        raise ValueError("inst_uuid is required")
    instance = InstanceManage.query_entity_by_uuid(inst_uuid)
    if not instance:
        raise ValueError("instance not found")
    _user_info, permission_map, user = _llm_require_permission_context(params, model_id=str(instance.get("model_id") or ""))
    if not _llm_has_instance_permission(instance, permission_map, user, VIEW):
        raise ValueError("insufficient instance permission")
    return _serialize_instance_for_transport(instance)


@nats_client.register
@_accept_legacy_rpc_kwargs
def search_instance_associations_for_llm(params):
    params = dict(params or {})
    allowed_org_ids = _resolve_user_info_allowed_org_ids(params.get("user_info"))
    if not allowed_org_ids:
        raise ValueError("insufficient CMDB permission")
    params["organization_ids"] = allowed_org_ids
    return search_instance_associations(params)


@nats_client.register
@_accept_legacy_rpc_kwargs
def batch_update_instances(params):
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "inst_ids", "inst_id", "_id")
    inst_uuids = _normalize_to_list(params.get("inst_uuids"))
    update_attr = params.get("update_attr") or {}
    if not inst_uuids:
        raise ValueError("inst_uuids is required")
    if not update_attr:
        raise ValueError("update_attr is required")
    allowed_org_ids = _resolve_allowed_org_ids(params)
    _ensure_organization_in_scope(update_attr, allowed_org_ids)
    instances = InstanceManage.query_entity_by_uuids(inst_uuids)
    if len(instances) != len(inst_uuids):
        raise ValueError("instance not found")
    _llm_require_instances_operate(params, instances)
    InstanceManage.batch_instance_update_by_uuids(
        _build_scope_user_groups(allowed_org_ids),
        [],
        inst_uuids,
        update_attr,
        params.get("operator", ""),
        allowed_org_ids=allowed_org_ids,
        audit_source="接口调用",
    )
    return {"result": True, "updated": inst_uuids}


@nats_client.register
@_accept_legacy_rpc_kwargs
def create_instance_for_llm(params):
    """LLM 创建实例：在通用 org 范围之上强制模型/实例 OPERATE。"""
    params = params or {}
    _require_uuid_protocol(params)
    model_id = params.get("model_id")
    if not model_id:
        raise ValueError("model_id is required")
    instance_info = params.get("instance_info") or {}
    if not instance_info:
        raise ValueError("instance_info is required")
    _llm_require_create_operate(params, model_id, instance_info)
    return create_instance(params)


@nats_client.register
@_accept_legacy_rpc_kwargs
def update_instance_for_llm(params):
    """LLM 更新实例：要求目标实例 OPERATE。"""
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "inst_id", "_id", "inst_ids")
    inst_uuid = params.get("inst_uuid")
    update_attr = params.get("update_attr") or {}
    if not inst_uuid:
        raise ValueError("inst_uuid is required")
    if not update_attr:
        raise ValueError("update_attr is required")
    instance = InstanceManage.query_entity_by_uuid(inst_uuid)
    if not instance:
        raise ValueError("instance not found")
    _llm_require_instances_operate(params, [instance])
    return update_instance(params)


@nats_client.register
@_accept_legacy_rpc_kwargs
def delete_instance_for_llm(params):
    """LLM 删除实例：逐条要求 OPERATE，缺权限或缺失实例均不落写。"""
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "inst_ids", "inst_id", "_id")
    inst_uuids = _normalize_to_list(params.get("inst_uuids"))
    if not inst_uuids and params.get("inst_uuid"):
        inst_uuids = [params["inst_uuid"]]
    if not inst_uuids:
        raise ValueError("inst_uuids or inst_uuid is required")
    instances = InstanceManage.query_entity_by_uuids(inst_uuids)
    if len(instances) != len(inst_uuids):
        raise ValueError("instance not found")
    _llm_require_instances_operate(params, instances)
    return delete_instance(params)


def _llm_require_association_endpoints_operate(params):
    params = params or {}
    _require_uuid_protocol(params)
    _reject_legacy_numeric_locators(params, "src_inst_id", "dst_inst_id", "asso_id", "_id", "inst_asst_id")
    src_inst_uuid = params.get("src_inst_uuid")
    dst_inst_uuid = params.get("dst_inst_uuid")
    model_asst_id = params.get("model_asst_id")
    if not src_inst_uuid or not dst_inst_uuid or not model_asst_id:
        raise ValueError("src_inst_uuid, dst_inst_uuid and model_asst_id are required")
    endpoints = InstanceManage.query_entity_by_uuids([src_inst_uuid, dst_inst_uuid])
    if len(endpoints) != 2:
        raise ValueError("association endpoint not found")
    _llm_require_instances_operate(params, endpoints, missing_error="association endpoint not found")
    return params


@nats_client.register
@_accept_legacy_rpc_kwargs
def create_instance_association_for_llm(params):
    """LLM 创建关联：源/目标实例均需 OPERATE。"""
    return create_instance_association(_llm_require_association_endpoints_operate(params))


@nats_client.register
@_accept_legacy_rpc_kwargs
def delete_instance_association_for_llm(params):
    """LLM 删除关联：源/目标实例均需 OPERATE。"""
    return delete_instance_association(_llm_require_association_endpoints_operate(params))


def _fulltext_options(params, *, by_model=False):
    params = params or {}
    search = str(params.get("search") or "").strip()
    if not search:
        raise ValueError("search is required")
    if by_model and not params.get("model_id"):
        raise ValueError("model_id is required")

    _user_info, permission_map, user = _llm_require_permission_context(params)
    options = {"search": search, "permission_map": permission_map}
    if by_model:
        options.update(
            model_id=params["model_id"],
            page=max(int(params.get("page") or 1), 1),
            page_size=min(max(int(params.get("page_size") or 10), 1), 100),
        )
    options["creator"] = getattr(user, "username", "") or ""
    options["case_sensitive"] = bool(params.get("case_sensitive"))
    return options


@nats_client.register
@_accept_legacy_rpc_kwargs
def fulltext_search(params):
    result = InstanceManage.fulltext_search(**_fulltext_options(params))
    return [_serialize_instance_for_transport(item) for item in result]


@nats_client.register
@_accept_legacy_rpc_kwargs
def fulltext_search_stats(params):
    return InstanceManage.fulltext_search_stats(**_fulltext_options(params))


@nats_client.register
@_accept_legacy_rpc_kwargs
def fulltext_search_by_model(params):
    result = InstanceManage.fulltext_search_by_model(**_fulltext_options(params, by_model=True))
    result = dict(result or {})
    result["data"] = [_serialize_instance_for_transport(item) for item in result.get("data") or []]
    return result


@nats_client.register
def topo_search_expand_by_uuid(inst_uuid=None, parent_uuids=None, depth=2, user_info=None, **kwargs):
    """从实例 UUID 展开拓扑，排除 parent_uuids。"""
    from apps.cmdb.services.instance_identity import normalize_inst_uuid
    from apps.core.exceptions.base_app_exception import BaseAppException

    raw = inst_uuid if inst_uuid is not None else kwargs.get("inst_uuid")
    try:
        normalized = normalize_inst_uuid(raw)
    except BaseAppException:
        return _topo_search_lite_failure("invalid_inst_uuid", "inst_uuid 必须是 UUIDv4")

    parents = parent_uuids if parent_uuids is not None else kwargs.get("parent_uuids") or []
    if not isinstance(parents, list):
        parents = [parents]
    try:
        depth = int(depth if depth is not None else kwargs.get("depth") or 2)
    except (TypeError, ValueError):
        depth = 2
    depth = min(max(depth, 1), 5)

    instance = InstanceManage.query_entity_by_uuid(normalized)
    if not instance:
        return _topo_search_lite_failure("not_found", "实例不存在")

    permission_map = _build_nats_permission_map(user_info, model_id=str(instance.get("model_id") or ""))
    user = _normalize_permission_user((user_info or {}).get("user"), domain=(user_info or {}).get("domain"))
    if permission_map is None or not _llm_has_instance_permission(instance, permission_map, user, VIEW):
        return _topo_search_lite_failure("permission_denied", "无权限查看该实例")

    try:
        result = InstanceManage.topo_search_expand_by_uuid(
            normalized,
            parents,
            depth=depth,
            permission_map=permission_map,
            user=user,
            language=_resolve_nats_cmdb_language(user_info),
        )
    except BaseAppException:
        return _topo_search_lite_failure("not_found", "实例不存在")

    return {"result": True, "data": result, "message": ""}


# 注册机房大屏统计。apps.py 只导入本模块，这里再把处理函数挂上。
from apps.cmdb.nats import room_screen_stats  # noqa: E402,F401
