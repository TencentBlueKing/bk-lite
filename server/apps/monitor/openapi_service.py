"""监控 OpenAPI。组织集合只接受网关注入，不读请求里的组织字段。"""

from datetime import timedelta
from ipaddress import ip_address

from django.apps import apps
from django.db.models import Case, Count, F, Q, When

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.openapi.envelope import ErrorCode
from apps.core.openapi.serializers import aware_display_datetime
from apps.core.utils.k8s_daemonset_tolerations import TOLERATIONS_UNSET
from apps.core.utils.projection import pick_attrs
from apps.monitor.filters.monitor_policy import exclude_policy_group_rules
from apps.monitor.models import (
    Metric,
    MonitorInstance,
    MonitorInstanceOrganization,
    MonitorObject,
    MonitorPlugin,
    MonitorPluginUITemplate,
    MonitorPolicy,
    PolicyGroup,
    PolicyGroupDefault,
    PolicyGroupMembership,
    PolicyOrganization,
)
from apps.monitor.services.authorized_metric_query import AuthorizedMetricQueryError, _build_query
from apps.monitor.services.k3s_onboarding import K3SOnboardingService
from apps.monitor.services.manual_collect import ManualCollectService
from apps.monitor.services.metrics import Metrics, MetricsQueryBudgetExceeded
from apps.monitor.services.monitor_instance_removal import MonitorInstanceRemovalService
from apps.monitor.services.node_mgmt import InstanceConfigService

METRIC_RANGE_WINDOW = timedelta(hours=6)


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


def page_result(queryset, page, page_size, serialize, *, total=None):
    if total is None:
        total = queryset.count()
    start = min(total, (page - 1) * page_size)
    rows = list(queryset[start : start + page_size])
    return {
        "count": total,
        "page": page,
        "page_size": page_size,
        "items": [serialize(row) for row in rows],
    }


def list_objects(*, team, page, page_size, keyword):
    if not team_ids(team):
        return page_result(MonitorObject.objects.none(), page, page_size, _object_item)
    queryset = MonitorObject.objects.filter(is_visible=True).order_by("order", "id")
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword) | Q(display_name__icontains=keyword))
    return page_result(queryset, page, page_size, _object_item)


def list_instances(*, team, page, page_size, keyword, monitor_object_id=None):
    ids = team_ids(team)
    queryset = MonitorInstance.objects.filter(is_deleted=False, monitorinstanceorganization__organization__in=ids).distinct().order_by("id")
    if monitor_object_id:
        queryset = queryset.filter(monitor_object_id=monitor_object_id)
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword) | Q(ip__icontains=keyword))
    counts = list(
        queryset.order_by("monitor_object_id")
        .values("monitor_object_id", monitor_object_name=Case(When(monitor_object__is_visible=True, then=F("monitor_object__name"))))
        .annotate(count=Count("pk", distinct=True))
    )
    page_data = page_result(queryset, page, page_size, _instance_item, total=sum(row["count"] for row in counts))
    return {**page_data, "by_monitor_object": counts}


def list_policies(*, team, page, page_size, keyword, monitor_object_id=None):
    ids = team_ids(team)
    if not ids:
        return page_result(MonitorPolicy.objects.none(), page, page_size, _policy_item)
    owned = PolicyOrganization.objects.filter(organization__in=ids).values("policy_id")
    queryset = exclude_policy_group_rules(MonitorPolicy.objects.filter(id__in=owned)).order_by("id")
    if monitor_object_id:
        queryset = queryset.filter(monitor_object_id=monitor_object_id)
    if keyword:
        queryset = queryset.filter(name__icontains=keyword)
    return page_result(queryset, page, page_size, _policy_item)


def _object_item(obj):
    return {
        "id": obj.id,
        "name": obj.name,
        "display_name": obj.display_name,
        "type": obj.type_id,
        "level": obj.level,
        "parent_id": obj.parent_id,
        "description": obj.description,
    }


def _instance_item(obj):
    item = pick_attrs(obj, "id", "name", "monitor_object_id", "ip", "is_active", "node_id", "cmdb_id", "cloud_region_id")
    item["interval_seconds"] = obj.interval
    return item


def _policy_item(obj):
    return pick_attrs(obj, "id", "name", "monitor_object_id", "alert_name", "enable", "collect_type")


def list_metrics(*, team, page, page_size, keyword, monitor_object_id):
    if not team_ids(team):
        return page_result(Metric.objects.none(), page, page_size, _metric_item)
    if not MonitorObject.objects.filter(id=monitor_object_id, is_visible=True).exists():
        return {"result": False, "message": "监控对象不存在"}
    queryset = Metric.objects.filter(monitor_object_id=monitor_object_id).order_by("sort_order", "id")
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword) | Q(display_name__icontains=keyword))
    return page_result(queryset, page, page_size, _metric_item)


def query_metric_instant_by_name(*, team, instance_name, metric_name, object_name=""):
    prepared = _prepare_metric_query_by_name(team, instance_name=instance_name, metric_name=metric_name, object_name=object_name)
    if prepared.get("result") is False:
        return prepared
    result = query_metric_instant(team=team, instance_id=prepared["instance"].id, metric_id=prepared["metric"].id)
    return _attach_name_fields(result, prepared)


def query_metric_range_by_name(*, team, instance_name, metric_name, start, end, step="5m", object_name=""):
    start_at, end_at = _aware(start), _aware(end)
    if end_at <= start_at:
        return {"result": False, "message": "开始时间必须早于结束时间"}
    if end_at - start_at > METRIC_RANGE_WINDOW:
        return {"result": False, "message": "查询时间范围不能超过 6 小时"}
    prepared = _prepare_metric_query_by_name(team, instance_name=instance_name, metric_name=metric_name, object_name=object_name)
    if prepared.get("result") is False:
        return prepared
    result = query_metric_range(
        team=team,
        instance_id=prepared["instance"].id,
        metric_id=prepared["metric"].id,
        start=start,
        end=end,
        step=step,
    )
    return _attach_name_fields(result, prepared)


def query_metric_instant(*, team, instance_id, metric_id):
    prepared = _prepare_metric_query(team, instance_id, metric_id)
    if prepared.get("result") is False:
        return prepared
    try:
        query, _applied = Metrics.apply_card_series_limit(prepared["query"])
        payload = Metrics.get_metrics(query)
    except (AuthorizedMetricQueryError, MetricsQueryBudgetExceeded) as exc:
        return {"result": False, "message": str(exc)}
    except Exception:
        return {"result": False, "message": "指标查询失败"}
    projected = _project_metric_payload(payload, ranged=False)
    if projected.get("result") is False:
        return projected
    return {
        "metric_id": prepared["metric"].id,
        "instance_id": prepared["instance"].id,
        "unit": prepared["metric"].unit,
        **projected,
    }


def query_metric_range(*, team, metric_id, start, end, instance_id=None, step="5m", instance_ids=None):
    if instance_id and instance_ids:
        return {"result": False, "message": "instance_id 和 instance_ids 不能同时出现"}
    if not instance_id and not instance_ids:
        return {"result": False, "message": "instance_id 或 instance_ids 至少提供一个"}
    start, end = _aware(start), _aware(end)
    if end <= start:
        return {"result": False, "message": "开始时间必须早于结束时间"}
    if end - start > METRIC_RANGE_WINDOW:
        return {"result": False, "message": "查询时间范围不能超过 6 小时"}
    try:
        Metrics.parse_step_to_seconds(step)
    except ValueError:
        return {"result": False, "message": "查询步长无效"}
    window = {"metric_id": metric_id, "start": start.isoformat(), "end": end.isoformat()}
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    if instance_ids:
        items = []
        for item_id in instance_ids:
            row = _query_metric_series(team, item_id, metric_id, start_ms, end_ms, step)
            if row.get("result") is False:
                row["code"] = ErrorCode.BUSINESS_REJECTED
            items.append({"instance_id": item_id, "result": True, **row})
        return {**window, "items": items}
    result = _query_metric_series(team, instance_id, metric_id, start_ms, end_ms, step)
    if result.get("result") is False:
        return result
    return {**window, "instance_id": instance_id, **result}


def _query_metric_series(team, instance_id, metric_id, start_ms, end_ms, step):
    prepared = _prepare_metric_query(team, instance_id, metric_id)
    if prepared.get("result") is False:
        return prepared
    try:
        payload = Metrics.get_metrics_range(
            prepared["query"],
            start_ms,
            end_ms,
            step,
            card_budget=True,
        )
    except (AuthorizedMetricQueryError, MetricsQueryBudgetExceeded) as exc:
        return {"result": False, "message": str(exc)}
    except Exception:
        return {"result": False, "message": "指标查询失败"}
    projected = _project_metric_payload(payload, ranged=True)
    if projected.get("result") is False:
        return projected
    return {"unit": prepared["metric"].unit, "step": (payload.get("data") or {}).get("step", step), **projected}


def _attach_name_fields(result, prepared):
    if not isinstance(result, dict) or result.get("result") is False:
        return result
    result["object_name"] = prepared["instance"].monitor_object.name
    result["metric_name"] = prepared["metric"].name
    result["instance_name"] = prepared["instance"].name
    return result


def _prepare_metric_query_by_name(team, *, instance_name, metric_name, object_name=""):
    ids = team_ids(team)
    if not ids:
        return {"result": False, "message": "监控实例不存在"}
    obj = None
    object_name = (object_name or "").strip()
    if object_name:
        objects = list(MonitorObject.objects.filter(name=object_name, is_visible=True)[:2])
        if len(objects) == 0:
            return {"result": False, "message": "监控对象不存在"}
        if len(objects) > 1:
            return {"result": False, "message": "监控对象不唯一"}
        obj = objects[0]
    queryset = MonitorInstance.objects.filter(
        is_deleted=False,
        monitorinstanceorganization__organization__in=ids,
    )
    if obj is not None:
        queryset = queryset.filter(monitor_object_id=obj.id)
    queryset = queryset.distinct()
    name = (instance_name or "").strip()
    named = list(queryset.filter(name=name)[:2])
    if not named:
        named = list(queryset.filter(id=str((name,)))[:2])
    if len(named) == 0:
        return {"result": False, "message": "监控实例不存在"}
    if len(named) > 1:
        return {"result": False, "message": "监控实例不唯一，请传入 instance_name"}
    instance = named[0]
    if not instance.monitor_object.is_visible:
        return {"result": False, "message": "监控对象不存在"}
    metrics = list(Metric.objects.filter(monitor_object_id=instance.monitor_object_id, name=metric_name)[:2])
    if len(metrics) == 0:
        return {"result": False, "message": "监控指标不存在"}
    if len(metrics) > 1:
        return {"result": False, "message": "监控指标不唯一，请改用 metric_id"}
    return _prepare_metric_query(team, instance.id, metrics[0].id)


def _prepare_metric_query(team, instance_id, metric_id):
    ids = team_ids(team)
    instance = (
        MonitorInstance.objects.filter(
            id=instance_id,
            is_deleted=False,
            monitorinstanceorganization__organization__in=ids,
        )
        .distinct()
        .first()
        if ids
        else None
    )
    if instance is None:
        return {"result": False, "message": "监控实例不存在"}
    metric = Metric.objects.filter(id=metric_id, monitor_object_id=instance.monitor_object_id).first()
    if metric is None:
        return {"result": False, "message": "监控指标不存在"}
    try:
        query = _build_query(metric, (instance.id,), None, "AVG")
    except AuthorizedMetricQueryError as exc:
        return {"result": False, "message": str(exc)}
    return {"metric": metric, "instance": instance, "query": query}


def _project_metric_payload(payload, *, ranged):
    if not isinstance(payload, dict) or payload.get("status") not in (None, "success"):
        return {"result": False, "message": "指标查询失败"}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    series = []
    for item in data.get("result") or []:
        if not isinstance(item, dict):
            continue
        labels = item.get("metric") if isinstance(item.get("metric"), dict) else {}
        clean = {str(key): value for key, value in labels.items() if not str(key).startswith("__")}
        if ranged:
            points = [
                {"timestamp": pair[0], "value": pair[1]} for pair in item.get("values") or [] if isinstance(pair, (list, tuple)) and len(pair) >= 2
            ]
            series.append({"labels": clean, "points": points})
        else:
            value = item.get("value")
            point = None
            if isinstance(value, (list, tuple)) and len(value) >= 2:
                point = {"timestamp": value[0], "value": value[1]}
            series.append({"labels": clean, "point": point})
    budget = data.get("series_budget") if isinstance(data.get("series_budget"), dict) else {}
    return {"series": series, "truncated": bool(budget.get("truncated"))}


def _metric_item(obj):
    names = []
    for item in obj.dimensions or []:
        raw = item.get("name") if isinstance(item, dict) else item
        if raw not in (None, ""):
            names.append(str(raw))
    return {
        "id": obj.id,
        "name": obj.name,
        "display_name": obj.display_name,
        "unit": obj.unit,
        "dimensions": names,
        "description": obj.description or "",
    }


def _aware(value):
    return aware_display_datetime(value)


def _rejected(message):
    return {"result": False, "message": message}


def _public_message(exc, fallback):
    text = str(exc)
    lowered = text.lower()
    if "http" in lowered or "token" in lowered or "password" in lowered or "private_key" in lowered or len(text) > 200:
        return fallback
    return text or fallback


def _run(action, fallback):
    try:
        return action()
    except BaseAppException as exc:
        return _rejected(_public_message(exc, fallback))
    except Exception:
        return _rejected(fallback)


def _actor(team, user_info):
    ids = team_ids(team)
    if not ids:
        return None
    info = user_info or {}
    return {
        "username": info.get("user") or "",
        "domain": info.get("domain") or "domain.com",
        "current_team": ids[0] if len(ids) == 1 else None,
        "include_children": False,
        "is_superuser": False,
        "group_list": ids,
        "data_team_ids": ids,
    }


def _visible_object(object_id):
    return MonitorObject.objects.filter(id=object_id, is_visible=True).first()


def _owned_instance(instance_id, ids):
    return (
        MonitorInstance.objects.filter(
            id=instance_id,
            is_deleted=False,
            monitorinstanceorganization__organization__in=ids,
        )
        .distinct()
        .first()
    )


def list_plugins(*, team, page, page_size, keyword, monitor_object_id):
    if not team_ids(team):
        return page_result(MonitorPlugin.objects.none(), page, page_size, _plugin_item)
    if _visible_object(monitor_object_id) is None:
        return _rejected("监控对象不存在")
    queryset = MonitorPlugin.objects.filter(monitor_object__id=monitor_object_id).distinct().order_by("id")
    if keyword:
        queryset = queryset.filter(Q(name__icontains=keyword) | Q(display_name__icontains=keyword))
    return page_result(queryset, page, page_size, _plugin_item)


def get_plugin_form(*, team, plugin_id):
    if not team_ids(team):
        return _rejected("插件不存在")
    plugin = MonitorPlugin.objects.filter(id=plugin_id, monitor_object__is_visible=True).distinct().first()
    if plugin is None:
        return _rejected("插件不存在")
    template = MonitorPluginUITemplate.objects.filter(plugin=plugin).order_by("-id").first()
    form = template.content if template is not None and isinstance(template.content, dict) else {}
    return {
        "plugin_id": plugin.id,
        "name": plugin.name,
        "display_name": plugin.display_name,
        "collect_type": plugin.collect_type,
        "collector": plugin.collector,
        "form": form,
    }


def list_policy_groups(*, team, page, page_size, keyword, monitor_object_id, plugin_id=None):
    ids = team_ids(team)
    if not ids:
        return page_result(PolicyGroup.objects.none(), page, page_size, lambda row: row)
    if _visible_object(monitor_object_id) is None:
        return _rejected("监控对象不存在")
    queryset = (
        PolicyGroup.objects.filter(organization__in=ids, monitor_object_id=monitor_object_id)
        .annotate(member_count=Count("memberships", filter=Q(memberships__state=PolicyGroupMembership.STATE_MEMBER)))
        .prefetch_related("rules__plugin", "rules__policy")
        .order_by("id")
    )
    if keyword:
        queryset = queryset.filter(name__icontains=keyword)
    default_ids = set(
        PolicyGroupDefault.objects.filter(organization__in=ids, monitor_object_id=monitor_object_id).values_list("policy_group_id", flat=True)
    )

    def serialize(group):
        return _policy_group_item(group, default_ids, plugin_id)

    return page_result(queryset, page, page_size, serialize)


def create_integration(
    *,
    team,
    user_info,
    monitor_object_id,
    monitor_plugin_id,
    instances,
    configs=None,
    policy_group=None,
    credential=None,
    organization_id=None,
):
    actor = _actor(team, user_info)
    if actor is None or _visible_object(monitor_object_id) is None:
        return _rejected("监控对象不存在")
    from apps.core.openapi.team_choice import choose_active_team

    chosen_team = choose_active_team(actor["data_team_ids"], organization_id)
    if organization_id not in (None, "") and chosen_team is None:
        return _rejected("组织不存在")
    if chosen_team is not None:
        actor["current_team"] = chosen_team
    plugin = MonitorPlugin.objects.filter(id=monitor_plugin_id, monitor_object__id=monitor_object_id).first()
    if plugin is None:
        return _rejected("插件不存在")
    node_ids = []
    for instance in instances:
        for node_id in instance.get("node_ids") or []:
            if node_id not in (None, ""):
                node_ids.append(str(node_id))
    if not node_ids:
        return _rejected("实例缺少节点")
    if not apps.is_installed("apps.node_mgmt"):
        return _rejected("节点不存在")
    from apps.node_mgmt.models import NodeOrganization

    owned = set(NodeOrganization.objects.filter(organization__in=actor["data_team_ids"], node_id__in=node_ids).values_list("node_id", flat=True))
    if set(node_ids) - owned:
        return _rejected("节点不存在")
    choice = policy_group or {"join": False}
    if choice.get("join"):
        group = PolicyGroup.objects.filter(
            id=choice.get("group_id"),
            organization__in=actor["data_team_ids"],
            monitor_object_id=monitor_object_id,
        ).first()
        if group is None:
            return _rejected("策略组不存在")
    payload = {
        "monitor_object_id": monitor_object_id,
        "monitor_plugin_id": plugin.id,
        "collector": plugin.collector,
        "collect_type": plugin.collect_type,
        "instances": [{key: value for key, value in instance.items() if key != "group_ids"} for instance in instances],
        # 业务会弹掉凭据键。浅拷贝后 kwargs 里的 configs 仍供操作日志读取。
        "configs": [dict(item) if isinstance(item, dict) else item for item in (configs or [])],
        "policy_group": {"join": bool(choice.get("join")), "group_id": choice.get("group_id")},
    }
    if credential:
        payload["credential"] = credential

    def action():
        instance_ids = InstanceConfigService.create_monitor_instance_by_node_mgmt(payload, actor)
        return {
            "instance_ids": list(instance_ids or []),
            "policy_group_results": list(getattr(instance_ids, "policy_group_results", []) or []),
        }

    return _run(action, "监控接入失败")


def delete_integrations(*, team, user_info, instance_ids):
    ids = team_ids(team)
    requested = list(dict.fromkeys(str(item) for item in instance_ids))
    if not ids:
        return _rejected("监控实例不存在")
    owned_ids = set(
        MonitorInstance.objects.filter(
            id__in=requested,
            is_deleted=False,
            monitorinstanceorganization__organization__in=ids,
        )
        .distinct()
        .values_list("id", flat=True)
    )
    if owned_ids != set(requested):
        return _rejected("监控实例不存在")
    actor = _actor(team, user_info) or {}

    def action():
        result = MonitorInstanceRemovalService.remove(
            requested,
            operator=actor.get("username") or "system",
            reason="manual_instance_deleted",
        )
        return {"instance_ids": list(result.removed_ids)}

    return _run(action, "监控实例删除失败")


def create_cluster_collector(*, team, user_info, collector_type, monitor_object_id, name, instance_id, interval=None):
    actor = _actor(team, user_info)
    if actor is None:
        return _rejected("监控对象不存在")
    organizations = actor["data_team_ids"]

    def action():
        data = {
            "monitor_object_id": monitor_object_id,
            "name": name,
            "organizations": organizations,
        }
        if interval is not None:
            data["interval"] = interval
        if collector_type == "k3s":
            data["instance_id"] = instance_id
            return K3SOnboardingService.create_instance(**data, actor_context=actor)
        data["id"] = instance_id
        return ManualCollectService.create_manual_collect_instance(data, actor_context=actor)

    return _run(action, "集群采集实例创建失败")


def cluster_install_command(
    *,
    team,
    collector_type,
    instance_id,
    cloud_region_id,
    image_registry_prefix=None,
    tolerations=None,
):
    ids = team_ids(team)
    instance = _cluster_instance(instance_id, ids)
    if instance is None:
        return _rejected("采集实例不存在")
    if collector_type == "k3s":

        def k3s_action():
            commands = K3SOnboardingService.generate_install_commands(instance_id=instance.id, cloud_region_id=cloud_region_id)
            return {
                "install_command": commands.get("install_command", ""),
                "uninstall_command": commands.get("uninstall_command", ""),
            }

        return _run(k3s_action, "安装命令生成失败")

    def kubernetes_action():
        toleration_value = tolerations if tolerations is not None else TOLERATIONS_UNSET
        if tolerations is not None:
            ManualCollectService.persist_k8s_daemonset_tolerations(instance.id, tolerations)
        command = ManualCollectService.generate_install_command(
            instance.id,
            cloud_region_id,
            image_registry_prefix,
            toleration_value,
        )
        return {"install_command": command}

    return _run(kubernetes_action, "安装命令生成失败")


def cluster_status(*, team, collector_type, instance_id, monitor_object_id=None):
    ids = team_ids(team)
    if not ids:
        return _rejected("采集实例不存在")
    if collector_type == "k3s":

        def k3s_action():
            instance = K3SOnboardingService._get_cluster_instance(instance_id)
            if not MonitorInstanceOrganization.objects.filter(monitor_instance=instance, organization__in=ids).exists():
                return _rejected("采集实例不存在")
            result = K3SOnboardingService.verify_reporting(instance_id)
            signals = {name: {"status": item.get("status")} for name, item in (result.get("signals") or {}).items() if isinstance(item, dict)}
            return {"status": result.get("status"), "signals": signals}

        return _run(k3s_action, "采集状态查询失败")

    instance = _cluster_instance(instance_id, ids)
    if instance is None or instance.monitor_object_id != monitor_object_id:
        return _rejected("采集实例不存在")

    def kubernetes_action():
        reported = ManualCollectService.check_collect_status(monitor_object_id, instance.id)
        return {"status": "success" if reported else "pending"}

    return _run(kubernetes_action, "采集状态查询失败")


def _cluster_instance(instance_id, ids):
    direct = _owned_instance(instance_id, ids)
    if direct is not None:
        return direct
    stored = _owned_instance(str((str(instance_id),)), ids)
    return stored


def _plugin_item(plugin):
    return {
        **pick_attrs(plugin, "id", "name", "display_name", "collect_type", "collector"),
        "description": plugin.description or "",
    }


def _policy_group_item(group, default_ids, plugin_id):
    rules = []
    applicable = 0
    for rule in group.rules.all():
        matches = plugin_id is None or rule.plugin_id == plugin_id
        if plugin_id is not None and matches:
            applicable += 1
        item = {
            "id": rule.id,
            "name": rule.name,
            "plugin_id": rule.plugin_id,
            "plugin_name": rule.plugin.name if rule.plugin_id else "",
            "threshold": rule.policy.threshold if rule.policy_id else None,
        }
        if plugin_id is not None:
            item["applies_to_plugin"] = matches
        rules.append(item)
    payload = {
        "id": group.id,
        "name": group.name,
        "is_default": group.id in default_ids,
        "member_count": group.member_count,
        "rules": rules,
    }
    if plugin_id is not None:
        payload["has_applicable_rule"] = applicable > 0
    return payload


_CPU_METRIC_NAMES = {
    "cpu_usage",
    "cpu_usage_total",
    "cpu_usage_active",
    "cpu_usage_percent",
    "cpu_usage_average_gauge",
    "node_cpu_utilization",
    "cpu_used_percent",
    "cpu_ratio",
}
_CPU_PART_SKIP = ("idle", "iowait", "irq", "softirq", "steal", "guest", "nice")
_HOST_OBJECT_NAMES = {"os", "host", "linux", "node"}


def _metric_score(metric, requested):
    display = (metric.display_name or "").strip()
    name = (metric.name or "").strip().lower()
    asked = (requested or "").strip()
    if asked and display == asked:
        return 100
    if asked and asked in display:
        return 90
    cpu_request = asked.lower() in {"cpu使用率", "cpu usage", "cpu"} or "cpu" in asked.lower()
    if not cpu_request:
        return 0
    if any(part in name for part in _CPU_PART_SKIP):
        return 0
    if name in _CPU_METRIC_NAMES:
        return 80
    if "cpu" in name and "usage" in name:
        return 60
    return 0


def _host_instances(team_id, host):
    base = (
        MonitorInstance.objects.filter(is_deleted=False, monitorinstanceorganization__organization=team_id)
        .select_related("monitor_object")
        .distinct()
    )
    try:
        ip_address(host)
    except ValueError:
        exact = []
    else:
        exact = list(base.filter(ip=host))
    if exact:
        return exact
    return list(base.filter(Q(ip__icontains=host) | Q(name__icontains=host)))


def _policy_covers(policy, instance_id, threshold):
    source = policy.source if isinstance(policy.source, dict) else {}
    values = {str(item) for item in source.get("values") or []}
    if str(instance_id) not in values:
        return False
    for item in policy.threshold or []:
        try:
            if float(item.get("value")) == float(threshold):
                return True
        except (TypeError, ValueError):
            continue
    return False


def create_standalone_policy(*, team, user_info, name, host, metric_name, threshold, organization_id=None):
    actor = _actor(team, user_info)
    if actor is None:
        return _rejected("需要当前组织")
    from apps.core.openapi.team_choice import choose_active_team

    chosen = choose_active_team(actor["data_team_ids"], organization_id)
    if chosen is None:
        return _rejected("需要当前组织")
    policy_name = str(name or "").strip()
    host_text = str(host or "").strip()
    if not policy_name or not host_text:
        return _rejected("请填写策略名称和主机")
    try:
        threshold_value = float(threshold)
    except (TypeError, ValueError):
        return _rejected("阈值必须是数字")
    instances = _host_instances(chosen, host_text)
    if not instances:
        return _rejected("当前组织没有这台主机的监控实例")
    ranked = []
    for instance in instances:
        metrics = Metric.objects.filter(monitor_object_id=instance.monitor_object_id)
        best = None
        best_score = 0
        for metric in metrics:
            score = _metric_score(metric, metric_name)
            if score > best_score:
                best = metric
                best_score = score
        if best is not None:
            ranked.append((best_score, instance, best))
    if not ranked:
        return _rejected("这台主机的监控对象上没有 CPU 使用率指标")
    ranked.sort(key=lambda item: (-item[0], item[1].monitor_object.name not in _HOST_OBJECT_NAMES, item[1].id))
    top_score = ranked[0][0]
    top = [item for item in ranked if item[0] == top_score]
    host_like = [item for item in top if (item[1].monitor_object.name or "").lower() in _HOST_OBJECT_NAMES]
    chosen_rows = host_like or top
    if len(chosen_rows) != 1:
        return _rejected("匹配到多台实例或多条 CPU 指标，没有创建策略")
    _score, instance, metric = chosen_rows[0]
    same_name = MonitorPolicy.objects.filter(name=policy_name)
    for policy in same_name:
        if _policy_covers(policy, instance.id, threshold_value):
            return {
                "id": policy.id,
                "created": False,
                "name": policy.name,
                "instance_id": instance.id,
                "metric_id": metric.id,
                "metric_name": metric.display_name or metric.name,
                "threshold": threshold_value,
            }
    if same_name.exists():
        return _rejected("同名单告警策略已存在")
    payload = {
        "name": policy_name,
        "monitor_object_id": instance.monitor_object_id,
        "query_condition": {"type": "metric", "metric_id": metric.id, "filter": []},
        "threshold": [{"level": "warning", "method": ">", "value": threshold_value}],
        "algorithm": "avg_over_time",
        "group_algorithm": "avg",
        "schedule": {"type": "min", "value": 5},
        "period": {"type": "min", "value": 5},
        "source": {"type": "instance", "values": [instance.id]},
        "trigger_count": 1,
        "recovery_condition": 5,
        "notice": False,
    }
    policy_user = {
        "user": actor["username"],
        "domain": actor["domain"] or "domain.com",
        "team": chosen,
        "include_children": False,
    }
    from apps.monitor.nats.policy_admin_write import apply_monitor_policy_change, preview_monitor_policy_change

    preview = preview_monitor_policy_change(action="create_standalone", payload=payload, user_info=policy_user)
    if not preview.get("result"):
        return _rejected(preview.get("message") or "不能创建策略")
    applied = apply_monitor_policy_change(
        action="create_standalone",
        payload=payload,
        confirm_token=(preview.get("data") or {}).get("confirm_token"),
        user_info=policy_user,
    )
    if not applied.get("result"):
        return _rejected(applied.get("message") or "不能创建策略")
    return {
        "id": (applied.get("data") or {}).get("id"),
        "created": True,
        "name": policy_name,
        "instance_id": instance.id,
        "metric_id": metric.id,
        "metric_name": metric.display_name or metric.name,
        "threshold": threshold_value,
    }


_STANDALONE_POLICY_ACTIONS = frozenset({"create_standalone", "update_standalone", "delete_standalone"})


def _nats_user_info(team, user_info, organization_id=None):
    actor = _actor(team, user_info)
    if actor is None:
        return None, _rejected("需要当前组织")
    from apps.core.openapi.team_choice import choose_active_team

    chosen = choose_active_team(actor["data_team_ids"], organization_id)
    if chosen is None:
        return None, _rejected("需要当前组织")
    username = str(actor["username"] or "").strip()
    if not username:
        return None, _rejected("缺少用户或组织信息")
    return {
        "user": username,
        "domain": actor["domain"] or "domain.com",
        "team": chosen,
        "include_children": False,
    }, None


def _unwrap_nats(result):
    if not isinstance(result, dict):
        return _rejected("策略接口返回异常")
    if result.get("result") is False:
        return _rejected(result.get("message") or "不能执行策略操作")
    data = result.get("data")
    message = result.get("message") or ""
    if isinstance(data, dict):
        payload = dict(data)
        if message:
            payload["message"] = message
        if "count" in result and "count" not in payload:
            payload["count"] = result["count"]
        return payload
    return {"items": data if data is not None else [], "count": result.get("count", 0), "message": message}


def list_standalone_policies(*, team, user_info, page, page_size, name, monitor_object_id, instance_id, organization_id=None):
    nats_user, error = _nats_user_info(team, user_info, organization_id)
    if error:
        return error
    from apps.monitor.nats.policy_admin import list_standalone_monitor_policies

    return _unwrap_nats(
        list_standalone_monitor_policies(
            monitor_object_id=monitor_object_id,
            name=name,
            instance_id=instance_id or None,
            page=page,
            page_size=page_size,
            user_info=nats_user,
        )
    )


def get_standalone_policy(*, team, user_info, policy_id, organization_id=None):
    nats_user, error = _nats_user_info(team, user_info, organization_id)
    if error:
        return error
    from apps.monitor.nats.policy_admin import get_standalone_monitor_policy

    return _unwrap_nats(get_standalone_monitor_policy(policy_id=policy_id, user_info=nats_user))


def search_policies(*, team, user_info, name, organization_id=None, page=None, page_size=None):
    nats_user, error = _nats_user_info(team, user_info, organization_id)
    if error:
        return error
    from apps.monitor.nats.monitor import search_monitor_policies

    result = search_monitor_policies(name=name, user_info=nats_user, page=page, page_size=page_size)
    data = _unwrap_nats(result)
    if data.get("result") is not False:
        data.update(page=result["page"], page_size=result["page_size"])
    return data


def list_condition_metrics(*, team, user_info, monitor_object_id, organization_id=None, page=None, page_size=None):
    nats_user, error = _nats_user_info(team, user_info, organization_id)
    if error:
        return error
    from apps.monitor.nats.policy_admin import list_monitor_condition_metrics

    return _unwrap_nats(list_monitor_condition_metrics(monitor_object_id=monitor_object_id, user_info=nats_user, page=page, page_size=page_size))


def preview_standalone_policy_change(*, team, user_info, action, payload, organization_id=None):
    if action not in _STANDALONE_POLICY_ACTIONS:
        return _rejected("不支持的操作")
    nats_user, error = _nats_user_info(team, user_info, organization_id)
    if error:
        return error
    from apps.monitor.nats.policy_admin_write import preview_monitor_policy_change

    return _unwrap_nats(preview_monitor_policy_change(action=action, payload=payload, user_info=nats_user))


def apply_standalone_policy_change(*, team, user_info, action, payload, confirm_token, organization_id=None):
    if action not in _STANDALONE_POLICY_ACTIONS:
        return _rejected("不支持的操作")
    nats_user, error = _nats_user_info(team, user_info, organization_id)
    if error:
        return error
    from apps.monitor.nats.policy_admin_write import apply_monitor_policy_change

    return _unwrap_nats(
        apply_monitor_policy_change(
            action=action,
            payload=payload,
            confirm_token=confirm_token,
            user_info=nats_user,
        )
    )
