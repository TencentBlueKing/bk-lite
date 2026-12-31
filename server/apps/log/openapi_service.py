"""日志只读查询。组织集合只接受网关注入。"""

import json
from datetime import timedelta

from django.core import signing
from django.db.models import Q
from django.utils.crypto import salted_hmac

from apps.core.openapi.serializers import aware_display_datetime
from apps.core.utils.time_util import format_rfc3339_utc
from apps.log.constants.victoriametrics import VictoriaLogsConstants
from apps.log.models.log_group import LogGroup, LogGroupOrganization
from apps.log.services.search import SearchService

LOG_SEARCH_WINDOW = timedelta(hours=1)
CURSOR_TTL_SECONDS = 900
MAX_SEARCH_ROWS = 10000
MESSAGE_LIMIT = 2048
FIELD_LIMIT = 512
MAX_FIELDS = 32
_SKIPPED_FIELDS = {"message", "_time", "_msg", "log_message", "raw_message", "trap_message"}


def team_ids(team):
    ids = []
    for item in team or []:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value > 0:
            ids.append(value)
    return ids


def list_groups(*, team, page, page_size, keyword):
    ids = team_ids(team)
    if not ids:
        return _page(LogGroup.objects.none(), page, page_size)
    owned = LogGroupOrganization.objects.filter(organization__in=ids).values("log_group_id")
    queryset = LogGroup.objects.filter(id__in=owned).order_by("name", "id")
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword))
    return _page(queryset, page, page_size)


def _event_marker(row):
    # 仅在游标中保存下一条记录的校验值，以发现迟到日志造成的翻页偏移。
    return salted_hmac("log.search.boundary", json.dumps(row, sort_keys=True), algorithm="sha256").hexdigest()


def search_logs(*, team, log_group_id, start, end, query="*", limit=20, cursor="", user_info=None, distinct_by=""):
    start, end = _aware(start), _aware(end)
    if end <= start:
        return {"result": False, "message": "开始时间必须早于结束时间"}
    if end - start > LOG_SEARCH_WINDOW:
        return {"result": False, "message": "查询时间范围不能超过 1 小时"}
    group = _owned_group(team, log_group_id)
    if group is None:
        return {"result": False, "message": "日志分组不存在"}
    start, end = format_rfc3339_utc(start), format_rfc3339_utc(end)
    if distinct_by:
        if cursor:
            return _rejected("去重按整个查询窗口计算，请省略分页游标")
        return _distinct_values(group, start, end, query, distinct_by)
    # 绑定完整查询和当前授权，游标本身不含查询、分组规则或日志内容。
    scope = json.dumps([user_info, sorted(team_ids(team)), group.id, group.rule, start, end, query, limit], sort_keys=True)
    salt = "log.search.page." + scope
    offset, marker = 0, None
    if cursor:
        try:
            offset, marker = signing.loads(cursor, salt=salt, max_age=CURSOR_TTL_SECONDS)
        except (signing.BadSignature, ValueError):
            return _rejected("游标已过期或与当前查询不匹配，请从首页重试")
    limit = min(limit, VictoriaLogsConstants.QUERY_LIMIT_MAX - 1, MAX_SEARCH_ROWS - offset)
    if limit < 1:
        return _rejected("日志存储单次查询上限不足以支持翻页")
    rows = _read_page(group, start, end, query, offset, limit, marker)
    if not isinstance(rows, list):
        return rows
    next_cursor = None
    if len(rows) > limit:
        if offset + limit >= MAX_SEARCH_ROWS:
            return _rejected(f"单个查询窗口最多读取 {MAX_SEARCH_ROWS} 条，请缩短窗口或增加过滤条件")
        next_cursor = signing.dumps([offset + limit, _event_marker(rows[limit])], salt=salt)
    return {"items": [_public_event(row) for row in rows[:limit]], "limit": limit, "has_more": bool(next_cursor), "next_cursor": next_cursor}


def _read_page(group, start, end, query, offset, limit, marker):
    try:
        rows = SearchService.search_logs(
            query or "*",
            start,
            end,
            limit + 1,
            [group.id],
            resolved_groups=[group],
            page_offset=offset,
        )
    except Exception:
        return _rejected("日志查询失败")
    if not isinstance(rows, list):
        return _rejected("日志查询失败")
    if marker and (not rows or _event_marker(rows[0]) != marker):
        return _rejected("日志结果已变化，请从首页重试")
    return rows


def _distinct_values(group, start, end, query, field):
    values = set()
    offset = missing = 0
    marker = None
    while offset < MAX_SEARCH_ROWS:
        size = min(VictoriaLogsConstants.QUERY_LIMIT_MAX - 1, MAX_SEARCH_ROWS - offset)
        if size < 1:
            return _rejected("日志存储单次查询上限不足以支持翻页")
        rows = _read_page(group, start, end, query, offset, size, marker)
        if not isinstance(rows, list):
            return rows
        for row in rows[:size]:
            value = row.get(field) if isinstance(row, dict) else None
            if field in _SKIPPED_FIELDS or not isinstance(value, (int, str, bool, float)) or value == "":
                missing += 1
            else:
                values.add((type(value), value))
        offset += min(size, len(rows))
        marker = _event_marker(rows[size]) if len(rows) > size else None
        if not marker:
            break
    counts = {"field": field, "rows": offset, "missing": missing, "unique": len(values), "complete": marker is None}
    return {"aggregation": counts, "items": [], "limit": MAX_SEARCH_ROWS, "has_more": False, "next_cursor": None}


def _owned_group(team, log_group_id):
    ids = team_ids(team)
    if not ids:
        return None
    return (
        LogGroup.objects.filter(
            id=log_group_id,
            loggrouporganization__organization__in=ids,
        )
        .distinct()
        .first()
    )


def _page(queryset, page, page_size):
    total = queryset.count()
    start = (page - 1) * page_size
    return {
        "count": total,
        "page": page,
        "page_size": page_size,
        "items": [{"id": row.id, "name": row.name} for row in queryset[start : start + page_size]],
    }


def _public_event(event):
    if not isinstance(event, dict):
        return {"message": "", "fields": {}, "truncated": False}
    message = event.get("message")
    text = message if isinstance(message, str) else ""
    truncated = len(text) > MESSAGE_LIMIT
    fields = {}
    for key, value in event.items():
        if key in _SKIPPED_FIELDS or not isinstance(key, str):
            continue
        if isinstance(value, (dict, list)) or value is None:
            truncated = True
            continue
        if not isinstance(value, (str, int, float, bool)):
            truncated = True
            continue
        rendered = value[:FIELD_LIMIT] if isinstance(value, str) else value
        if isinstance(value, str) and len(value) > FIELD_LIMIT:
            truncated = True
        fields[key[:64]] = rendered
        if len(fields) >= MAX_FIELDS:
            truncated = True
            break
    item = {"message": text[:MESSAGE_LIMIT], "fields": fields, "truncated": truncated}
    timestamp = event.get("_time")
    if isinstance(timestamp, (str, int, float)):
        item["time"] = timestamp if not isinstance(timestamp, str) else timestamp[:64]
    return item


def _aware(value):
    return aware_display_datetime(value)


def _rejected(message):
    return {"result": False, "message": message}


def _public_message(exc, fallback):
    text = str(exc)
    lowered = text.lower()
    if "http" in lowered or "token" in lowered or "password" in lowered or len(text) > 200:
        return fallback
    return text or fallback


def _run(action, fallback):
    from apps.core.exceptions.base_app_exception import BaseAppException

    try:
        return action()
    except BaseAppException as exc:
        return _rejected(_public_message(exc, fallback))
    except Exception:
        return _rejected(fallback)


def list_collect_types(*, team, page, page_size, keyword):
    from apps.log.models import CollectType

    if not team_ids(team):
        return _collect_type_page(CollectType.objects.none(), page, page_size)
    queryset = CollectType.objects.exclude(collector="Packetbeat", name="http").order_by("id")
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword) | Q(description__icontains=keyword))
    return _collect_type_page(queryset, page, page_size)


def create_collect_instances(*, team, collect_type_id, instances, configs=None):
    from apps.log.models import CollectType
    from apps.log.services.collect_type import CollectTypeService
    from apps.node_mgmt.models import NodeOrganization

    ids = team_ids(team)
    if not ids or not CollectType.objects.filter(id=collect_type_id).exists():
        return _rejected("采集类型不存在")
    node_ids = []
    prepared = []
    for instance in instances:
        raw_nodes = [str(node_id) for node_id in instance.get("node_ids") or [] if node_id not in (None, "")]
        if len(raw_nodes) != 1:
            return _rejected("每个采集实例必须关联一个节点")
        node_ids.append(raw_nodes[0])
        prepared.append({key: value for key, value in instance.items() if key != "group_ids"})
    owned = set(NodeOrganization.objects.filter(organization__in=ids, node_id__in=node_ids).values_list("node_id", flat=True))
    if set(node_ids) - owned:
        return _rejected("节点不存在")
    for instance in prepared:
        instance["group_ids"] = ids
    payload = {"collect_type_id": collect_type_id, "instances": prepared, "configs": configs or []}
    collect_type = CollectType.objects.filter(id=collect_type_id).first()
    payload["collector"] = collect_type.collector
    payload["collect_type"] = collect_type.name

    def action():
        CollectTypeService.batch_create_collect_configs(payload)
        return {"instance_ids": [instance.get("instance_id") for instance in prepared]}

    return _run(action, "日志采集创建失败")


def update_collect_config(*, team, instance_id, collect_type_id, child=None, base=None):
    from apps.log.models import CollectConfig
    from apps.log.services.collect_type import CollectTypeService

    ids = team_ids(team)
    instance = _owned_collect_instance(instance_id, ids)
    if instance is None or instance.collect_type_id != collect_type_id:
        return _rejected("采集实例不存在")
    for config in (child, base):
        if not config or not config.get("id"):
            continue
        row = CollectConfig.objects.filter(id=config["id"], collect_instance_id=instance.id).first()
        if row is None:
            return _rejected("采集配置不存在")

    def action():
        CollectTypeService.update_instance_config_v2(child, base, instance.id, collect_type_id)
        return {"instance_id": instance.id}

    return _run(action, "日志采集配置更新失败")


def delete_collect_instances(*, team, instance_ids):
    from django.db import transaction

    from apps.log.models import CollectConfig, CollectInstance, LogExtractor
    from apps.log.services.log_extractor.publication import mark_dirty
    from apps.rpc.node_mgmt import NodeMgmt

    ids = team_ids(team)
    requested = list(dict.fromkeys(instance_ids))
    owned = list(CollectInstance.objects.filter(id__in=requested, collectinstanceorganization__organization__in=ids).distinct())
    if len(owned) != len(requested):
        return _rejected("采集实例不存在")
    owned_ids = [instance.id for instance in owned]

    def action():
        config_objs = list(CollectConfig.objects.filter(collect_instance_id__in=owned_ids))
        child_configs = [config.id for config in config_objs if config.is_child]
        configs = [config.id for config in config_objs if not config.is_child]
        if child_configs:
            NodeMgmt().delete_child_configs(child_configs)
        if configs:
            NodeMgmt().delete_configs(configs)
        with transaction.atomic():
            list(CollectInstance.objects.select_for_update().filter(id__in=owned_ids).order_by("id").values_list("id", flat=True))
            has_extractors = LogExtractor.objects.filter(collect_instance_id__in=owned_ids).exists()
            CollectConfig.objects.filter(collect_instance_id__in=owned_ids).delete()
            CollectInstance.objects.filter(id__in=owned_ids).delete()
            if has_extractors:
                mark_dirty()
        return {"instance_ids": owned_ids}

    return _run(action, "日志采集实例移除失败")


def create_k8s_collector(*, team, collect_type_id, name, instance_id=None):
    from apps.log.services.k8s_collect import K8sLogCollectService

    ids = team_ids(team)
    if not ids:
        return _rejected("采集类型不存在")

    def action():
        return K8sLogCollectService.create_k8s_collect_instance(
            {
                "collect_type_id": collect_type_id,
                "name": name,
                "id": instance_id or name,
                "organizations": ids,
            }
        )

    return _run(action, "日志 Kubernetes 采集实例创建失败")


def save_k8s_setting(*, team, instance_id, **setting):
    from apps.log.services.k8s_collect import K8sLogCollectService

    if _owned_collect_instance(instance_id, team_ids(team)) is None:
        return _rejected("采集实例不存在")

    def action():
        saved = K8sLogCollectService.save_setting(instance_id, setting)
        return {key: value for key, value in saved.items() if key != "command"}

    return _run(action, "日志采集范围保存失败")


def k8s_install_command(*, team, instance_id, cloud_region_id, image_registry_prefix=None, tolerations=None):
    from apps.core.utils.k8s_daemonset_tolerations import TOLERATIONS_UNSET
    from apps.log.services.k8s_collect import K8sLogCollectService

    instance = _owned_collect_instance(instance_id, team_ids(team))
    if instance is None:
        return _rejected("采集实例不存在")

    def action():
        if tolerations is not None and tolerations is not TOLERATIONS_UNSET:
            K8sLogCollectService.persist_tolerations(instance.id, tolerations)
        command = K8sLogCollectService.generate_install_command(instance.id, cloud_region_id, image_registry_prefix)
        return {"install_command": command}

    return _run(action, "安装命令生成失败")


def k8s_status(*, team, instance_id):
    from apps.log.services.k8s_collect import K8sLogCollectService

    instance = _owned_collect_instance(instance_id, team_ids(team))
    if instance is None:
        return _rejected("采集实例不存在")

    def action():
        reported = K8sLogCollectService.check_collect_status(instance.id)
        return {"status": "success" if reported else "pending"}

    return _run(action, "采集状态查询失败")


def _owned_collect_instance(instance_id, ids):
    from apps.log.models import CollectInstance

    if not ids:
        return None
    return CollectInstance.objects.filter(id=instance_id, collectinstanceorganization__organization__in=ids).distinct().first()


def _collect_type_page(queryset, page, page_size):
    total = queryset.count()
    start = (page - 1) * page_size
    return {
        "count": total,
        "page": page,
        "page_size": page_size,
        "items": [_collect_type_item(row) for row in queryset[start : start + page_size]],
    }


def _collect_type_item(row):
    return {
        "id": row.id,
        "name": row.name,
        "collector": row.collector,
        "description": row.description or "",
        "display_category": row.display_category,
        "fields": row.attrs or [],
    }
