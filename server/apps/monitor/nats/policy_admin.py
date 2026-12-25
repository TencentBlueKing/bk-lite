"""监控策略查询 NATS。

给智能体看策略组、单策略和可用来写条件的指标。
只读，不创建默认组，不补扫描任务。
子组织在范围内可见，read_only 为真。组内规则不出现在单策略列表。
"""

import copy
from functools import wraps
from types import SimpleNamespace

from django.db.models import Count, Q

import nats_client
from apps.core.logger import monitor_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.permission_utils import get_instance_permissions, get_permissions_rules
from apps.monitor.constants.language import LanguageConstants
from apps.monitor.constants.monitor_object import MonitorObjConstants
from apps.monitor.constants.permission import PermissionConstants
from apps.monitor.filters.monitor_policy import exclude_policy_group_rules
from apps.monitor.models import Metric, MonitorInstance, MonitorObject, PolicyGroup, PolicyGroupDefault, PolicyGroupMembership, PolicyGroupRule
from apps.monitor.services.policy_group import PolicyGroupService, group_detection_state

_PAGE_SIZE_DEFAULT = 20
_PAGE_SIZE_MAX = 50
_METRIC_LIMIT = 500
_INSTANCE_POLICY_LIMIT = 50
_NAME_MAX = 100
_OBJECT_SENTINEL = "__object__"
_CONDITION_FIELDS = (
    "alert_name",
    "collect_type",
    "query_condition",
    "period",
    "group_algorithm",
    "algorithm",
    "group_by",
    "threshold",
    "trigger_count",
    "recovery_condition",
    "recovery_threshold",
    "metric_unit",
    "calculation_unit",
    "threshold_unit",
    "compare_mode",
    "compare_value_kind",
    "compare_offset_hours",
    "compare_offset_days",
    "compare_baseline_weeks",
    "count_predicate",
    "forecast_target",
    "forecast_target_unit",
    "forecast_lookback",
    "no_data_period",
    "no_data_level",
    "no_data_alert_name",
    "no_data_recovery_period",
    "enable_alerts",
    "enable",
)


def _fail(message, data=None):
    return {"result": False, "data": [] if data is None else data, "message": message}


def _ok(data, message=""):
    return {"result": True, "data": data, "message": message}


def _query(stage):
    def decorate(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                logger.error(
                    "event=policy_admin_query_failed failed_stage=%s error_type=%s",
                    stage,
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
                return _fail("查询失败")

        return wrapped

    return decorate


def _positive_int(value, name, *, required):
    if value in (None, ""):
        if required:
            return None, f"{name} 必须是正整数"
        return None, None
    if isinstance(value, bool):
        return None, f"{name} 必须是正整数"
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            return None, f"{name} 必须是正整数"
        value = int(text)
    if isinstance(value, int) and value >= 1:
        return value, None
    return None, f"{name} 必须是正整数"


def _page_params(page, page_size, *, maximum=_PAGE_SIZE_MAX):
    resolved_page, page_error = _positive_int(1 if page in (None, "") else page, "page", required=True)
    if page_error:
        return None, None, page_error
    if page_size in (None, ""):
        return resolved_page, _PAGE_SIZE_DEFAULT, None
    resolved_size, size_error = _positive_int(page_size, "page_size", required=True)
    if size_error:
        return None, None, size_error
    if resolved_size > maximum:
        return None, None, f"page_size 必须是 1 到 {maximum} 的整数"
    return resolved_page, resolved_size, None


def _clean_name(name):
    if name in (None, ""):
        return "", None
    if not isinstance(name, str):
        return None, "name 必须是字符串"
    text = name.strip()
    if len(text) > _NAME_MAX:
        return None, "name 过长"
    return text, None


def _org_set(values):
    found = set()
    for item in values or []:
        if isinstance(item, bool):
            continue
        try:
            found.add(int(item))
        except (TypeError, ValueError):
            continue
    return found


def _copy_json(value):
    if isinstance(value, (dict, list)):
        return copy.deepcopy(value)
    return value


def _nats_monitor():
    from apps.monitor.nats import monitor as monitor_nats

    return monitor_nats


def _load_actor(user_info):
    user, current_team, include_children, scope_ids, is_superuser, error = _nats_monitor()._get_nats_actor_scope(user_info)
    if error:
        return None, error
    permissions_result = get_permissions_rules(
        user,
        current_team,
        "monitor",
        PermissionConstants.POLICY_MODULE,
        include_children=include_children,
    )
    if not isinstance(permissions_result, dict) or not isinstance(permissions_result.get("data"), dict):
        return None, _fail("获取对象权限失败")
    return (
        SimpleNamespace(
            user=user,
            current_team=int(current_team),
            include_children=include_children,
            scope_ids=scope_ids,
            is_superuser=is_superuser,
            permissions=permissions_result["data"],
            user_info=user_info if isinstance(user_info, dict) else {},
        ),
        None,
    )


def _object_visible(actor, monitor_object_id) -> bool:
    if actor.is_superuser:
        return True
    permissions = get_instance_permissions(
        str(monitor_object_id),
        _OBJECT_SENTINEL,
        set(actor.scope_ids),
        actor.permissions,
        list(actor.scope_ids),
    )
    return bool(permissions)


def _visible_group(actor, group_id):
    group = PolicyGroup.objects.filter(id=group_id, organization__in=list(actor.scope_ids)).select_related("monitor_object").first()
    if group is None or not _object_visible(actor, group.monitor_object_id):
        return None
    return group


def _policy_orgs(policy):
    stored = _org_set(policy.organizations)
    linked = _org_set(item.organization for item in policy.policyorganization_set.all())
    return stored | linked


def _read_only_org(actor, organization) -> bool:
    return int(organization) != actor.current_team


def _condition(policy):
    data = {}
    for field in _CONDITION_FIELDS:
        data[field] = _copy_json(getattr(policy, field))
    return data


def _rule_row(rule, metric_names, alert_counts):
    policy = rule.policy
    metric_ids = PolicyGroupService.metric_ids_for_policy(policy)
    plugin = rule.plugin
    return {
        "id": rule.id,
        "name": rule.name,
        "policy_id": rule.policy_id,
        "plugin_id": rule.plugin_id,
        "plugin_name": plugin.name if plugin is not None else "",
        "metric_names": [metric_names[item] for item in metric_ids if item in metric_names],
        "schedule": _copy_json(policy.schedule) or {},
        "open_alert_count": alert_counts.get(rule.policy_id, 0),
        **_condition(policy),
    }


def _notice(policies):
    if not policies:
        return {
            "notice": False,
            "notice_type": "",
            "notice_type_ids": [],
            "notice_users": [],
            "notice_uniform": True,
            "handlers": [],
            "handlers_uniform": True,
        }

    def snapshot(policy):
        return (
            bool(policy.notice),
            policy.notice_type or "",
            tuple(policy.notice_type_ids or []),
            tuple(str(item) for item in (policy.notice_users or [])),
            tuple(str(item) for item in (policy.handlers or [])),
        )

    first = policies[0]
    same_notice = all(snapshot(policy)[:4] == snapshot(first)[:4] for policy in policies)
    same_handlers = all(snapshot(policy)[4] == snapshot(first)[4] for policy in policies)
    if same_notice:
        notice = {
            "notice": bool(first.notice),
            "notice_type": first.notice_type or "",
            "notice_type_ids": list(first.notice_type_ids or []),
            "notice_users": list(first.notice_users or []),
            "notice_uniform": True,
        }
    else:
        notice = {
            "notice": False,
            "notice_type": "",
            "notice_type_ids": [],
            "notice_users": [],
            "notice_uniform": False,
        }
    notice["handlers"] = list(first.handlers or []) if same_handlers else []
    notice["handlers_uniform"] = same_handlers
    return notice


def _enable(policies):
    if not policies:
        return {"enable": True, "enable_uniform": True}
    flags = [bool(policy.enable) for policy in policies]
    if any(flag != flags[0] for flag in flags):
        return {"enable": False, "enable_uniform": False}
    return {"enable": flags[0], "enable_uniform": True}


def _group_summary(group, actor, default_ids):
    policies = [rule.policy for rule in group.rules.all()]
    return {
        "kind": "policy_group",
        "id": group.id,
        "name": group.name,
        "monitor_object_id": group.monitor_object_id,
        "monitor_object_name": group.monitor_object.name,
        "organization": group.organization,
        "read_only": _read_only_org(actor, group.organization),
        "is_default": group.id in default_ids,
        "origin": group.origin,
        "member_count": group.joined_member_count,
        "rule_count": group.rule_count,
        **_enable(policies),
    }


def _language(user_info):
    locale = (user_info or {}).get("locale") or "en"
    try:
        return LanguageLoader(app=LanguageConstants.APP, default_lang=locale)
    except Exception:
        return None


def _dimension_rows(dimensions):
    rows = []
    for item in dimensions or []:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            label = str(item.get("description") or "").strip() or name
        else:
            name = str(item or "").strip()
            label = name
        if name:
            rows.append({"name": name, "label": label})
    return rows


def _metric_row(metric, object_name, lan):
    display_name = metric.display_name or metric.name
    if lan is not None:
        key = f"{LanguageConstants.MONITOR_OBJECT_METRIC}.{object_name}.{metric.name}.name"
        try:
            display_name = lan.get(key) or display_name
        except Exception:
            display_name = metric.display_name or metric.name
    plugin = metric.monitor_plugin
    return {
        "id": metric.id,
        "name": metric.name,
        "display_name": display_name,
        "unit": metric.unit or "",
        "data_type": metric.data_type or "",
        "plugin_id": metric.monitor_plugin_id,
        "plugin_name": plugin.name if plugin is not None else "",
        "dimensions": _dimension_rows(metric.dimensions),
    }


@nats_client.register
@_query("list_monitor_policy_groups")
def list_monitor_policy_groups(monitor_object_id=None, name=None, page=1, page_size=_PAGE_SIZE_DEFAULT, user_info=None, **kwargs):
    """当前数据范围内的策略组。不含规则正文。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    object_id, object_error = _positive_int(monitor_object_id, "monitor_object_id", required=False)
    if object_error:
        return _fail(object_error)
    resolved_page, resolved_size, page_error = _page_params(page, page_size)
    if page_error:
        return _fail(page_error)
    cleaned_name, name_error = _clean_name(name)
    if name_error:
        return _fail(name_error)

    candidates = PolicyGroup.objects.filter(organization__in=list(actor.scope_ids))
    if object_id is not None:
        candidates = candidates.filter(monitor_object_id=object_id)
    visible_ids = [group_id for group_id, monitor_id in candidates.values_list("id", "monitor_object_id") if _object_visible(actor, monitor_id)]
    queryset = PolicyGroup.objects.filter(id__in=visible_ids).select_related("monitor_object")
    if cleaned_name:
        queryset = queryset.filter(name__icontains=cleaned_name)
    queryset = queryset.order_by("-id")
    count = queryset.count()
    start = min(count, (resolved_page - 1) * resolved_size)
    groups = list(
        queryset.annotate(
            joined_member_count=Count(
                "memberships",
                filter=Q(memberships__state=PolicyGroupMembership.STATE_MEMBER),
                distinct=True,
            ),
            rule_count=Count("rules", distinct=True),
        ).prefetch_related("rules__policy")[start : start + resolved_size]
    )
    default_ids = set(PolicyGroupDefault.objects.filter(policy_group_id__in=[group.id for group in groups]).values_list("policy_group_id", flat=True))
    return _ok(
        {
            "count": count,
            "page": resolved_page,
            "page_size": resolved_size,
            "items": [_group_summary(group, actor, default_ids) for group in groups],
        }
    )


@nats_client.register
@_query("get_monitor_policy_group")
def get_monitor_policy_group(group_id=None, user_info=None, **kwargs):
    """策略组详情：频率、通知、处理人，以及每条规则的告警条件。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    resolved_id, id_error = _positive_int(group_id, "group_id", required=True)
    if id_error:
        return _fail(id_error)
    group = _visible_group(actor, resolved_id)
    if group is None:
        return _fail("策略组不存在")
    rules = list(group.rules.select_related("plugin", "policy").order_by("id"))
    policies = [rule.policy for rule in rules]
    metric_names, _units = PolicyGroupService.metric_catalog_for_policies(policies)
    alert_counts = PolicyGroupService.open_alert_counts([policy.id for policy in policies])
    detection = group_detection_state(rules)
    is_default = PolicyGroupDefault.objects.filter(policy_group_id=group.id).exists()
    member_count = group.memberships.filter(state=PolicyGroupMembership.STATE_MEMBER).count()
    return _ok(
        {
            "kind": "policy_group",
            "id": group.id,
            "name": group.name,
            "monitor_object_id": group.monitor_object_id,
            "monitor_object_name": group.monitor_object.name,
            "organization": group.organization,
            "read_only": _read_only_org(actor, group.organization),
            "is_default": is_default,
            "origin": group.origin,
            "member_count": member_count,
            "schedule": detection["schedule"],
            "schedule_uniform": detection["schedule_uniform"],
            "no_data": detection["no_data"],
            "no_data_uniform": detection["no_data_uniform"],
            **_notice(policies),
            **_enable(policies),
            "rules": [_rule_row(rule, metric_names, alert_counts) for rule in rules],
        }
    )


@nats_client.register
@_query("list_monitor_policy_group_members")
def list_monitor_policy_group_members(group_id=None, page=1, page_size=_PAGE_SIZE_DEFAULT, user_info=None, **kwargs):
    """策略组里的机器。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    resolved_id, id_error = _positive_int(group_id, "group_id", required=True)
    if id_error:
        return _fail(id_error)
    resolved_page, resolved_size, page_error = _page_params(page, page_size)
    if page_error:
        return _fail(page_error)
    group = _visible_group(actor, resolved_id)
    if group is None:
        return _fail("策略组不存在")
    queryset = group.memberships.filter(state=PolicyGroupMembership.STATE_MEMBER).select_related("monitor_instance").order_by("id")
    count = queryset.count()
    start = (resolved_page - 1) * resolved_size
    items = [
        {
            "instance_id": membership.monitor_instance_id,
            "name": membership.monitor_instance.name,
            "ip": membership.monitor_instance.ip,
        }
        for membership in queryset[start : start + resolved_size]
    ]
    return _ok({"count": count, "page": resolved_page, "page_size": resolved_size, "items": items})


def _scoped_instance(actor, instance_id):
    if not isinstance(instance_id, str) or not instance_id.strip():
        return None, _fail("instance_id 不能为空")
    text = instance_id.strip()
    if len(text) > MonitorObjConstants.INSTANCE_ID_MAX_LENGTH:
        return None, _fail("实例不存在")
    instance = (
        MonitorInstance.objects.filter(id=text, is_deleted=False)
        .select_related("monitor_object")
        .prefetch_related("monitorinstanceorganization_set")
        .first()
    )
    if instance is None or not _object_visible(actor, instance.monitor_object_id):
        return None, _fail("实例不存在")
    organizations = _org_set(item.organization for item in instance.monitorinstanceorganization_set.all())
    if not organizations & set(actor.scope_ids):
        return None, _fail("实例不存在")
    return instance, None


def _covering_standalone_policies(policies, instance):
    """按实例覆盖关系过滤。source 是 JSON，SQLite 不能做包含查询，范围先收成这个对象。"""
    queryset = exclude_policy_group_rules(policies.filter(monitor_object_id=instance.monitor_object_id))
    queryset = queryset.prefetch_related("policyorganization_set").order_by("id")
    return [policy for policy in queryset if PolicyGroupService.source_covers_instance((policy.source or {}).get("values") or [], instance.id)]


def _standalone_summary(policy, actor):
    organizations = sorted(_policy_orgs(policy))
    return {
        "kind": "standalone",
        "id": policy.id,
        "name": policy.name,
        "monitor_object_id": policy.monitor_object_id,
        "enable": bool(policy.enable),
        "alert_name": policy.alert_name or "",
        "organizations": organizations,
        "read_only": actor.current_team not in organizations,
    }


@nats_client.register
@_query("get_monitor_instance_policy")
def get_monitor_instance_policy(instance_id=None, user_info=None, **kwargs):
    """某台机器所在的策略组，以及覆盖它的单策略。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    instance, instance_error = _scoped_instance(actor, instance_id)
    if instance_error:
        return instance_error
    organizations = _org_set(item.organization for item in instance.monitorinstanceorganization_set.all())
    membership = PolicyGroupMembership.objects.filter(monitor_instance=instance).select_related("policy_group").first()
    group = membership.policy_group if membership is not None and membership.policy_group_id else None
    if group is not None and int(group.organization) not in set(actor.scope_ids):
        group = None
    policies, policy_error = _nats_monitor()._get_nats_accessible_policy_queryset(actor.user_info)
    if policy_error:
        return policy_error
    standalone = _covering_standalone_policies(policies, instance)
    standalone_count = len(standalone)
    shown = standalone[:_INSTANCE_POLICY_LIMIT]
    message = ""
    if standalone_count > _INSTANCE_POLICY_LIMIT:
        message = f"单策略已截断至 {_INSTANCE_POLICY_LIMIT} 条"
    return _ok(
        {
            "instance_id": instance.id,
            "name": instance.name,
            "monitor_object_id": instance.monitor_object_id,
            "read_only": actor.current_team not in organizations,
            "state": membership.state if membership is not None else None,
            "group_id": group.id if group is not None else None,
            "group_name": group.name if group is not None else "",
            "group_organization": group.organization if group is not None else None,
            "standalone_policies": [_standalone_summary(policy, actor) for policy in shown],
        },
        message,
    )


@nats_client.register
@_query("list_standalone_monitor_policies")
def list_standalone_monitor_policies(
    monitor_object_id=None,
    name=None,
    instance_id=None,
    page=1,
    page_size=_PAGE_SIZE_DEFAULT,
    user_info=None,
    **kwargs,
):
    """单策略列表。组内规则不在这里。同名用 id 区分。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    object_id, object_error = _positive_int(monitor_object_id, "monitor_object_id", required=False)
    if object_error:
        return _fail(object_error)
    resolved_page, resolved_size, page_error = _page_params(page, page_size)
    if page_error:
        return _fail(page_error)
    cleaned_name, name_error = _clean_name(name)
    if name_error:
        return _fail(name_error)
    instance = None
    if instance_id not in (None, ""):
        instance, instance_error = _scoped_instance(actor, instance_id)
        if instance_error:
            return instance_error
    policies, policy_error = _nats_monitor()._get_nats_accessible_policy_queryset(actor.user_info)
    if policy_error:
        return policy_error
    if instance is not None:
        matched = _covering_standalone_policies(policies, instance)
        if object_id is not None:
            matched = [policy for policy in matched if policy.monitor_object_id == object_id]
        if cleaned_name:
            needle = cleaned_name.lower()
            matched = [policy for policy in matched if needle in (policy.name or "").lower()]
        count = len(matched)
        start = (resolved_page - 1) * resolved_size
        page_items = matched[start : start + resolved_size]
    else:
        queryset = exclude_policy_group_rules(policies)
        if object_id is not None:
            queryset = queryset.filter(monitor_object_id=object_id)
        if cleaned_name:
            queryset = queryset.filter(name__icontains=cleaned_name)
        queryset = queryset.prefetch_related("policyorganization_set").order_by("id")
        count = queryset.count()
        start = min(count, (resolved_page - 1) * resolved_size)
        page_items = list(queryset[start : start + resolved_size])
    items = [_standalone_summary(policy, actor) for policy in page_items]
    message = ""
    if cleaned_name and count > 1:
        message = f"同名策略共 {count} 条，请使用 id 操作"
    return _ok({"count": count, "page": resolved_page, "page_size": resolved_size, "items": items}, message)


@nats_client.register
@_query("get_standalone_monitor_policy")
def get_standalone_monitor_policy(policy_id=None, user_info=None, **kwargs):
    """单策略的告警条件。组内规则拒绝，并带回策略组编号。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    resolved_id, id_error = _positive_int(policy_id, "policy_id", required=True)
    if id_error:
        return _fail(id_error)
    policies, policy_error = _nats_monitor()._get_nats_accessible_policy_queryset(actor.user_info)
    if policy_error:
        return policy_error
    policy = policies.filter(id=resolved_id).prefetch_related("policyorganization_set").first()
    if policy is None or not _object_visible(actor, policy.monitor_object_id):
        return _fail("策略不存在")
    rule = PolicyGroupRule.objects.filter(policy_id=policy.id).only("id", "group_id").first()
    if rule is not None:
        return _fail(
            f"这是策略组里的规则，请查看策略组 {rule.group_id}",
            data={"kind": "policy_group", "group_id": rule.group_id, "rule_id": rule.id},
        )
    return _ok(
        {
            **_standalone_summary(policy, actor),
            "source": _copy_json(policy.source) or {},
            "schedule": _copy_json(policy.schedule) or {},
            "notice": bool(policy.notice),
            "notice_type": policy.notice_type or "",
            "notice_type_ids": list(policy.notice_type_ids or []),
            "notice_users": list(policy.notice_users or []),
            "handlers": list(policy.handlers or []),
            **_condition(policy),
        }
    )


@nats_client.register
@_query("list_monitor_condition_metrics")
def list_monitor_condition_metrics(monitor_object_id=None, user_info=None, page=None, page_size=None, **kwargs):
    """这个监控对象上已有的指标，用来编写告警条件。不返回查询语句。"""
    del kwargs
    actor, error = _load_actor(user_info)
    if error:
        return error
    object_id, object_error = _positive_int(monitor_object_id, "monitor_object_id", required=True)
    if object_error:
        return _fail(object_error)
    monitor_object = MonitorObject.objects.filter(id=object_id).only("id", "name").first()
    if monitor_object is None or not _object_visible(actor, monitor_object.id):
        return _fail("监控对象不存在或无权访问")
    legacy = page is None and page_size is None
    page, page_size, error = _page_params(page, _METRIC_LIMIT if legacy else page_size, maximum=_METRIC_LIMIT)
    if error:
        return _fail(error)
    queryset = Metric.objects.filter(monitor_object_id=monitor_object.id).select_related("monitor_plugin").order_by("id")
    count = queryset.count()
    lan = _language(actor.user_info)
    start = min(count, (page - 1) * page_size)
    items = [_metric_row(metric, monitor_object.name, lan) for metric in queryset[start : start + page_size]]
    message = ""
    if legacy and count > _METRIC_LIMIT:
        message = f"结果已截断至 {_METRIC_LIMIT} 条"
    return _ok({"count": count, "page": page, "page_size": page_size, "items": items}, message)
