"""监控策略写入 NATS。

先预览再确认。确认令牌绑住调用方、动作和正文，用过即失效。
单策略和策略组规则都可以按已有指标编写告警条件。
不接受直接填写查询语句。组内规则不能改组织、实例范围、频率和通知。
"""

import copy
import hashlib
import hmac
import json
import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from rest_framework import serializers

import nats_client
from apps.core.exceptions.base_app_exception import BaseAppException, ValidationAppException
from apps.core.logger import monitor_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.utils.permission_utils import get_instance_permissions
from apps.monitor.models import (
    Metric,
    MonitorAlert,
    MonitorInstance,
    MonitorInstanceOrganization,
    MonitorObject,
    MonitorPlugin,
    PolicyGroup,
    PolicyGroupRule,
)
from apps.monitor.nats.policy_admin import (
    _OBJECT_SENTINEL,
    _fail,
    _load_actor,
    _nats_monitor,
    _object_visible,
    _ok,
    _positive_int,
    _read_only_org,
    _visible_group,
)
from apps.monitor.serializers.monitor_policy import MonitorPolicySerializer
from apps.monitor.services.policy_group import PolicyGroupService
from apps.monitor.tasks.utils.policy_multi import query_metric_items
from apps.system_mgmt.models import Menu, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.services.platform_roles import is_platform_admin, is_platform_auditor
from apps.system_mgmt.utils.operation_log_utils import persist_operation_log

_CONFIRM_TTL = 600
_MENU_APP = "monitor"
_MENU_BY_ACTION = {
    "create_standalone": "strategy_list-Add",
    "update_standalone": "strategy_list-Edit",
    "delete_standalone": "strategy_list-Delete",
    "create_group": "strategy_list-Edit",
    "create_group_rule": "strategy_list-Edit",
    "update_group_rule": "strategy_list-Edit",
    "update_group_detection": "strategy_list-Edit",
    "update_group_notice": "strategy_list-Edit",
    "update_group_enable": "strategy_list-Edit",
    "join_group": "strategy_list-Edit",
    "leave_group": "strategy_list-Edit",
    "delete_group": "strategy_list-Edit",
}
_RULE_KEYS = (
    "name",
    "alert_name",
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
)
_CLOSE_KEYS = tuple(field for field in _RULE_KEYS if field != "alert_name")


class PolicyWriteError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _mutate(stage):
    def decorate(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except PolicyWriteError as exc:
                return _fail(exc.message)
            except (serializers.ValidationError, ValidationAppException, BaseAppException, ValueError) as exc:
                return _fail(_nats_monitor()._build_validation_message(exc))
            except Exception as exc:
                logger.error(
                    "event=policy_admin_write_failed failed_stage=%s error_type=%s",
                    stage,
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
                return _fail("保存失败")

        return wrapped

    return decorate


def _canonical(actor, action, payload, exp):
    body = {
        "username": actor.user.username,
        "domain": actor.user.domain,
        "team": actor.current_team,
        "action": action,
        "payload": payload,
        "exp": exp,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)


def _secret():
    secret = getattr(settings, "SECRET_KEY", "") or ""
    if not isinstance(secret, str) or not secret:
        raise PolicyWriteError("确认不可用")
    return secret.encode()


def _issue_token(actor, action, payload):
    exp = int(time.time()) + _CONFIRM_TTL
    digest = hmac.new(_secret(), _canonical(actor, action, payload, exp).encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{digest}"


def _consume_token(actor, action, payload, token):
    if not isinstance(token, str) or token.count(".") != 1:
        raise PolicyWriteError("请先确认后再保存")
    exp_text, digest = token.split(".", 1)
    try:
        exp = int(exp_text)
    except ValueError as exc:
        raise PolicyWriteError("请先确认后再保存") from exc
    if exp < int(time.time()):
        raise PolicyWriteError("确认已过期，请重新预览")
    expected = hmac.new(_secret(), _canonical(actor, action, payload, exp).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, digest):
        raise PolicyWriteError("确认内容和要保存的内容不一致")
    remaining = max(exp - int(time.time()), 1)
    key = f"monitor-policy-confirm:{expected}"
    try:
        stored = cache.add(key, "1", timeout=remaining)
        remembered = cache.get(key) == "1"
    except Exception as exc:
        logger.error(
            "event=policy_admin_confirm_failed failed_stage=consume_token error_type=%s",
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )
        raise PolicyWriteError("确认不可用") from exc
    if not remembered:
        raise PolicyWriteError("确认不可用")
    if not stored:
        raise PolicyWriteError("这次确认已经用过")


def _menu_names(actor):
    if actor.is_superuser:
        return None
    user = SystemUser.objects.filter(username=actor.user.username, domain=actor.user.domain, disabled=False).first()
    if user is None:
        raise PolicyWriteError("没有策略修改权限")
    role_ids = [item for item in (user.role_list or []) if isinstance(item, int) and not isinstance(item, bool)]
    roles = list(Role.objects.filter(id__in=role_ids))
    role_names = [f"{role.app}--{role.name}" if role.app else role.name for role in roles]
    if is_platform_admin(role_names):
        return None
    if is_platform_auditor(role_names):
        raise PolicyWriteError("没有策略修改权限")
    menu_ids = []
    for role in roles:
        menu_ids.extend(item for item in (role.menu_list or []) if isinstance(item, int) and not isinstance(item, bool))
    names = set(Menu.objects.filter(id__in=menu_ids, app=_MENU_APP).values_list("name", flat=True))
    return names


def _require_menu(actor, action):
    needed = _MENU_BY_ACTION[action]
    names = _menu_names(actor)
    if names is None:
        return
    if needed not in names:
        raise PolicyWriteError("没有策略修改权限")


def _require_operate(actor, monitor_object_id):
    if actor.is_superuser:
        return
    if not _object_visible(actor, monitor_object_id):
        raise PolicyWriteError("监控对象不存在或无权访问")
    permissions = get_instance_permissions(
        str(monitor_object_id),
        _OBJECT_SENTINEL,
        {actor.current_team},
        actor.permissions,
        [actor.current_team],
    )
    if "Operate" not in permissions:
        raise PolicyWriteError("没有策略修改权限")


def _payload(value):
    if not isinstance(value, dict):
        raise PolicyWriteError("内容必须是对象")
    try:
        json.dumps(value, sort_keys=True, default=str)
    except TypeError as exc:
        raise PolicyWriteError("内容无法确认") from exc
    return value


def _operator(actor):
    return actor.user.username


def _reject_raw_query(query):
    if not isinstance(query, dict):
        raise PolicyWriteError("告警条件必须是对象")
    if query.get("type") == "pmq" or query.get("query"):
        raise PolicyWriteError("请选择已有指标编写条件，不能直接写查询语句")


def _ensure_metrics(monitor_object_id, query):
    _reject_raw_query(query)
    metric_ids = []
    for item in query_metric_items(query):
        raw = item.get("metric_id")
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
            raise PolicyWriteError("请选择已有指标")
        metric_ids.append(raw)
    if not metric_ids:
        raise PolicyWriteError("请选择已有指标")
    found = set(Metric.objects.filter(id__in=metric_ids, monitor_object_id=monitor_object_id).values_list("id", flat=True))
    if set(metric_ids) - found:
        raise PolicyWriteError("指标不属于该监控对象")
    return Metric.objects.filter(id=metric_ids[0], monitor_object_id=monitor_object_id).first()


def _open_alert_count(policy_id):
    return MonitorAlert.objects.filter(policy_id=policy_id, status="new").count()


def _fill_units(data, metric):
    unit = (metric.unit if metric is not None else "") or ""
    for field in ("metric_unit", "calculation_unit", "threshold_unit"):
        if not data.get(field):
            data[field] = unit
    return data


def _writable_instances(actor, monitor_object_id, values):
    if not isinstance(values, list) or not values:
        raise PolicyWriteError("请指定实例")
    if len(values) > 100:
        raise PolicyWriteError("一次最多 100 个实例")
    wanted = []
    for item in values:
        if not isinstance(item, str) or not item.strip():
            raise PolicyWriteError("实例不存在")
        wanted.append(item.strip())
    found = {
        instance.id: instance for instance in MonitorInstance.objects.filter(id__in=wanted, monitor_object_id=monitor_object_id, is_deleted=False)
    }
    allowed = set(
        MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=list(found), organization=actor.current_team).values_list(
            "monitor_instance_id",
            flat=True,
        )
    )
    if set(wanted) - allowed or any(item not in found for item in wanted):
        raise PolicyWriteError("实例不存在")
    return wanted


def _source_for_actor(actor, monitor_object_id, source):
    if not isinstance(source, dict):
        raise PolicyWriteError("请指定策略覆盖的实例或组织")
    source_type = source.get("type")
    values = source.get("values")
    if source_type == "instance":
        return {"type": "instance", "values": _writable_instances(actor, monitor_object_id, values)}
    if source_type == "organization":
        if values != [actor.current_team]:
            raise PolicyWriteError("组织范围只能是当前组织")
        return {"type": "organization", "values": [actor.current_team]}
    raise PolicyWriteError("请指定策略覆盖的实例或组织")


def _condition_data(payload, monitor_object_id, *, schedule, source, organizations, notice):
    query = payload.get("query_condition")
    metric = _ensure_metrics(monitor_object_id, query)
    if not isinstance(payload.get("name"), str) or not payload.get("name").strip():
        raise PolicyWriteError("请填写名称")
    if not isinstance(payload.get("algorithm"), str) or not payload.get("algorithm").strip():
        raise PolicyWriteError("请填写聚合算法")
    if not isinstance(payload.get("threshold"), list):
        raise PolicyWriteError("请填写阈值")
    data = {
        "name": payload["name"].strip()[:100],
        "alert_name": payload.get("alert_name") or payload["name"].strip(),
        "monitor_object": monitor_object_id,
        "query_condition": query,
        "threshold": payload["threshold"],
        "algorithm": payload["algorithm"],
        "schedule": schedule,
        "period": payload.get("period") or schedule,
        "group_algorithm": payload.get("group_algorithm") or "avg",
        "group_by": payload.get("group_by") or ["instance_id"],
        "source": source,
        "organizations": organizations,
        "enable": True if "enable" not in payload else bool(payload.get("enable")),
        "enable_alerts": payload.get("enable_alerts") or ["threshold"],
        "notice": notice["notice"],
        "notice_type": notice["notice_type"],
        "notice_type_ids": notice["notice_type_ids"],
        "notice_users": notice["notice_users"],
        "handlers": notice["handlers"],
    }
    for field in _RULE_KEYS:
        if field in payload and field not in data:
            data[field] = payload[field]
    return _fill_units(data, metric)


def _validate_policy(data, instance=None):
    serializer = MonitorPolicySerializer(instance=instance, data=data)
    if not serializer.is_valid():
        raise serializers.ValidationError(serializer.errors)
    return serializer


def _save_new_policy(actor, data):
    data = dict(data)
    data["created_by"] = _operator(actor)
    data["updated_by"] = _operator(actor)
    data["domain"] = actor.user.domain
    data["updated_by_domain"] = actor.user.domain
    serializer = _validate_policy(data)
    view = _nats_monitor()._get_monitor_policy_viewset()
    with transaction.atomic():
        policy = serializer.save()
        view.update_or_create_task(policy.id, data.get("schedule"))
        view.update_policy_organizations(policy.id, data.get("organizations") or [])
        if view.is_no_data_alert_enabled(policy):
            view.update_policy_baselines(policy.id, policy.enable_alerts)
    return policy


def _summary(text, *, closes_alerts=False, open_alert_count=0):
    return {"summary": text, "closes_alerts": closes_alerts, "open_alert_count": open_alert_count}


def _writable_group(actor, group_id):
    resolved, error = _positive_int(group_id, "group_id", required=True)
    if error:
        raise PolicyWriteError(error)
    group = _visible_group(actor, resolved)
    if group is None:
        raise PolicyWriteError("策略组不存在")
    if _read_only_org(actor, group.organization):
        raise PolicyWriteError("这是其他组织的策略组，只能查看")
    _require_operate(actor, group.monitor_object_id)
    return group


def _writable_policy(actor, policy_id):
    resolved, error = _positive_int(policy_id, "policy_id", required=True)
    if error:
        raise PolicyWriteError(error)
    policies, policy_error = _nats_monitor()._get_nats_accessible_policy_queryset(actor.user_info)
    if policy_error:
        raise PolicyWriteError(policy_error.get("message") or "策略不存在")
    policy = policies.filter(id=resolved).prefetch_related("policyorganization_set").first()
    if policy is None:
        raise PolicyWriteError("策略不存在")
    _require_operate(actor, policy.monitor_object_id)
    organizations = {item.organization for item in policy.policyorganization_set.all()}
    organizations.update(item for item in (policy.organizations or []) if isinstance(item, int))
    if actor.current_team not in organizations:
        raise PolicyWriteError("这是其他组织的策略，只能查看")
    return policy


def _notice_from_policy(policy):
    if policy is None:
        return {"notice": False, "notice_type": "", "notice_type_ids": [], "notice_users": [], "handlers": []}
    return {
        "notice": bool(policy.notice),
        "notice_type": policy.notice_type or "",
        "notice_type_ids": list(policy.notice_type_ids or []),
        "notice_users": list(policy.notice_users or []),
        "handlers": list(policy.handlers or []),
    }


def _notice_from_payload(payload):
    if not payload.get("notice"):
        return _notice_from_policy(None)
    ids = payload.get("notice_type_ids") or []
    if not isinstance(ids, list) or not ids:
        raise PolicyWriteError("请选择通知方式")
    users = payload.get("notice_users") or []
    if not isinstance(users, list):
        raise PolicyWriteError("通知接收人不正确")
    return {
        "notice": True,
        "notice_type": str(payload.get("notice_type") or "")[:50],
        "notice_type_ids": ids,
        "notice_users": [str(item) for item in users if str(item) != ""],
        "handlers": payload.get("handlers") if isinstance(payload.get("handlers"), list) else [],
    }


def _plugin(monitor_object_id, plugin_id):
    resolved, error = _positive_int(plugin_id, "plugin_id", required=True)
    if error:
        raise PolicyWriteError(error)
    plugin = MonitorPlugin.objects.filter(id=resolved, monitor_object=monitor_object_id).first()
    if plugin is None:
        raise PolicyWriteError("采集插件不属于该监控对象")
    return plugin


def _audit(actor, action_type, summary, target_type, target_id):
    try:
        persist_operation_log(
            username=_operator(actor),
            source_ip="nats",
            app="monitor",
            action_type=action_type,
            summary=summary,
            domain=actor.user.domain,
            target_type=target_type,
            target_id=target_id,
            detail={"action": summary},
        )
    except Exception as exc:
        logger.error(
            "event=policy_admin_audit_failed failed_stage=persist_operation_log error_type=%s",
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )


def _preview_create_standalone(actor, payload):
    object_id, error = _positive_int(payload.get("monitor_object_id"), "monitor_object_id", required=True)
    if error:
        raise PolicyWriteError(error)
    if MonitorObject.objects.filter(id=object_id).first() is None:
        raise PolicyWriteError("监控对象不存在或无权访问")
    _require_operate(actor, object_id)
    schedule = payload.get("schedule")
    if not isinstance(schedule, dict):
        raise PolicyWriteError("请设置检测频率")
    source = _source_for_actor(actor, object_id, payload.get("source"))
    data = _condition_data(
        payload,
        object_id,
        schedule=schedule,
        source=source,
        organizations=[actor.current_team],
        notice=_notice_from_payload(payload),
    )
    _validate_policy(data)
    return _summary(f"将新建单策略 {data['name']}")


def _apply_create_standalone(actor, payload):
    _preview_create_standalone(actor, payload)
    object_id = int(payload["monitor_object_id"])
    data = _condition_data(
        payload,
        object_id,
        schedule=payload["schedule"],
        source=_source_for_actor(actor, object_id, payload.get("source")),
        organizations=[actor.current_team],
        notice=_notice_from_payload(payload),
    )
    policy = _save_new_policy(actor, data)
    _audit(actor, "create", "新建单策略", "monitor_policy", policy.id)
    return {"id": policy.id, "kind": "standalone"}


def _changed_close_fields(policy, payload):
    changed = []
    for field in _CLOSE_KEYS:
        if field not in payload:
            continue
        if payload[field] != getattr(policy, field):
            changed.append(field)
    return changed


def _preview_update_standalone(actor, payload):
    policy = _writable_policy(actor, payload.get("policy_id"))
    if PolicyGroupRule.objects.filter(policy_id=policy.id).exists():
        raise PolicyWriteError("这是策略组里的规则，请修改所属策略组")
    if "query_condition" in payload:
        _ensure_metrics(policy.monitor_object_id, payload["query_condition"])
    changed = _changed_close_fields(policy, payload)
    count = _open_alert_count(policy.id) if changed else 0
    text = f"将修改单策略 {policy.id} {policy.name}"
    if count:
        text += f"，{count} 条未恢复告警会结束"
    return _summary(text, closes_alerts=bool(count), open_alert_count=count)


def _apply_update_standalone(actor, payload):
    policy = _writable_policy(actor, payload.get("policy_id"))
    if PolicyGroupRule.objects.filter(policy_id=policy.id).exists():
        raise PolicyWriteError("这是策略组里的规则，请修改所属策略组")
    data = {
        "name": policy.name,
        "alert_name": policy.alert_name,
        "monitor_object": policy.monitor_object_id,
        "query_condition": policy.query_condition,
        "threshold": policy.threshold,
        "algorithm": policy.algorithm,
        "schedule": policy.schedule,
        "period": policy.period,
        "group_algorithm": policy.group_algorithm,
        "group_by": policy.group_by,
        "source": policy.source,
        "organizations": [actor.current_team],
        "enable": policy.enable,
        "enable_alerts": policy.enable_alerts,
        "notice": policy.notice,
        "notice_type": policy.notice_type,
        "notice_type_ids": policy.notice_type_ids,
        "notice_users": policy.notice_users,
        "handlers": policy.handlers,
        "metric_unit": policy.metric_unit,
        "calculation_unit": policy.calculation_unit,
        "threshold_unit": policy.threshold_unit,
        "updated_by": _operator(actor),
    }
    for field in _RULE_KEYS:
        if field in payload:
            data[field] = payload[field]
    if "schedule" in payload:
        data["schedule"] = payload["schedule"]
    if "source" in payload:
        data["source"] = _source_for_actor(actor, policy.monitor_object_id, payload["source"])
    if "name" in payload:
        data["name"] = payload["name"]
    if "enable" in payload:
        data["enable"] = bool(payload["enable"])
    if "notice" in payload:
        notice = _notice_from_payload(payload)
        data.update(notice)
    if "query_condition" in data:
        _ensure_metrics(policy.monitor_object_id, data["query_condition"])
    changed = _changed_close_fields(policy, payload)
    view = _nats_monitor()._get_monitor_policy_viewset()
    old_enable = policy.enable
    old_state = view.get_baseline_state(policy)
    serializer = _validate_policy(data, instance=policy)
    with transaction.atomic():
        updated = serializer.save()
        if data.get("schedule"):
            view.update_or_create_task(updated.id, data["schedule"])
        view.update_policy_organizations(updated.id, [actor.current_team])
        if view.should_update_policy_baselines(policy, old_state, updated):
            view.update_policy_baselines(
                updated.id,
                updated.enable_alerts,
                operator=_operator(actor),
                reset_active_no_data_alerts=view.baseline_state_changed(old_state, updated),
            )
        view.close_active_threshold_alerts_for_policy_config_change(policy, old_state, updated, _operator(actor))
        if changed:
            alerts = list(MonitorAlert.objects.filter(policy_id=updated.id, alert_type="alert", status="new"))
            if alerts:
                from apps.monitor.services.alert_lifecycle_notify import NOTIFY_SCOPE_ALERT_CENTER_ONLY

                view.close_alerts(
                    updated,
                    alerts,
                    _operator(actor),
                    "policy_condition_changed",
                    notify_scope=NOTIFY_SCOPE_ALERT_CENTER_ONLY,
                )
        if "enable" in payload:
            view.handle_policy_enable_change(updated.id, old_enable, updated.enable)
    _audit(actor, "update", "修改单策略", "monitor_policy", updated.id)
    return {"id": updated.id, "kind": "standalone"}


def _preview_delete_standalone(actor, payload):
    policy = _writable_policy(actor, payload.get("policy_id"))
    if PolicyGroupRule.objects.filter(policy_id=policy.id).exists():
        raise PolicyWriteError("这是策略组里的规则，请删除所属策略组或调整组内规则")
    count = _open_alert_count(policy.id)
    text = f"将删除单策略 {policy.id} {policy.name}"
    if count:
        text += f"，{count} 条未恢复告警会结束"
    return _summary(text, closes_alerts=bool(count), open_alert_count=count)


def _apply_delete_standalone(actor, payload):
    policy = _writable_policy(actor, payload.get("policy_id"))
    if PolicyGroupRule.objects.filter(policy_id=policy.id).exists():
        raise PolicyWriteError("这是策略组里的规则，请删除所属策略组或调整组内规则")
    policy_id = policy.id
    _nats_monitor()._get_monitor_policy_viewset()._destroy_policy(policy, _operator(actor))
    _audit(actor, "delete", "删除单策略", "monitor_policy", policy_id)
    return {"id": policy_id, "kind": "standalone"}


def _preview_create_group(actor, payload):
    object_id, error = _positive_int(payload.get("monitor_object_id"), "monitor_object_id", required=True)
    if error:
        raise PolicyWriteError(error)
    if MonitorObject.objects.filter(id=object_id).first() is None:
        raise PolicyWriteError("监控对象不存在或无权访问")
    _require_operate(actor, object_id)
    if not isinstance(payload.get("name"), str) or not payload.get("name").strip():
        raise PolicyWriteError("请填写名称")
    return _summary(f"将新建策略组 {payload['name'].strip()}")


def _apply_create_group(actor, payload):
    _preview_create_group(actor, payload)
    group = PolicyGroup.objects.create(
        organization=actor.current_team,
        monitor_object_id=int(payload["monitor_object_id"]),
        name=payload["name"].strip()[:100],
        origin=PolicyGroup.ORIGIN_CUSTOM,
        created_by=_operator(actor),
        updated_by=_operator(actor),
    )
    _audit(actor, "create", "新建策略组", "policy_group", group.id)
    return {"id": group.id, "kind": "policy_group"}


def _group_rule_data(actor, group, payload):
    plugin = _plugin(group.monitor_object_id, payload.get("plugin_id"))
    sibling = group.rules.select_related("policy").order_by("id").first()
    if sibling is None:
        schedule = payload.get("schedule")
        if not isinstance(schedule, dict):
            raise PolicyWriteError("请设置检测频率")
        notice = _notice_from_policy(None)
    else:
        schedule = sibling.policy.schedule
        notice = _notice_from_policy(sibling.policy)
    source = {"type": "instance", "values": []}
    data = _condition_data(
        payload,
        group.monitor_object_id,
        schedule=schedule,
        source=source,
        organizations=[group.organization],
        notice=notice,
    )
    data["collect_type"] = plugin.collect_type or ""
    _validate_policy(data)
    return data, plugin


def _preview_create_group_rule(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    data, _plugin_row = _group_rule_data(actor, group, payload)
    return _summary(f"将在策略组 {group.id} 新增规则 {data['name']}")


def _apply_create_group_rule(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    data, plugin = _group_rule_data(actor, group, payload)
    policy = _save_new_policy(actor, data)
    rule = PolicyGroupRule.objects.create(
        group=group,
        plugin=plugin,
        policy=policy,
        name=data["name"],
        created_by=_operator(actor),
        updated_by=_operator(actor),
    )
    PolicyGroupService.sync_coverage(group)
    _audit(actor, "create", "新增策略组规则", "policy_group", group.id)
    return {"id": rule.id, "policy_id": policy.id, "group_id": group.id, "kind": "policy_group"}


def _preview_update_group_rule(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    rule_id, error = _positive_int(payload.get("rule_id"), "rule_id", required=True)
    if error:
        raise PolicyWriteError(error)
    rule = group.rules.select_related("policy").filter(id=rule_id).first()
    if rule is None:
        raise PolicyWriteError("规则不存在")
    if "query_condition" in payload:
        _ensure_metrics(group.monitor_object_id, payload["query_condition"])
    changed = _changed_close_fields(rule.policy, payload)
    count = _open_alert_count(rule.policy_id) if changed else 0
    text = f"将修改策略组 {group.id} 的规则 {rule.id}"
    if "schedule" in payload or "notice" in payload or "source" in payload:
        text += "。频率、通知和实例范围仍由策略组决定"
    if count:
        text += f"，{count} 条未恢复告警会结束"
    return _summary(text, closes_alerts=bool(count), open_alert_count=count)


def _apply_update_group_rule(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    rule_id, error = _positive_int(payload.get("rule_id"), "rule_id", required=True)
    if error:
        raise PolicyWriteError(error)
    rule = group.rules.select_related("policy").filter(id=rule_id).first()
    if rule is None:
        raise PolicyWriteError("规则不存在")
    editor = {key: payload[key] for key in ("name", *_RULE_KEYS) if key in payload}
    if "query_condition" in editor:
        _ensure_metrics(group.monitor_object_id, editor["query_condition"])
    policy = rule.policy
    merged = {
        "name": editor.get("name", policy.name),
        "monitor_object": policy.monitor_object_id,
        "query_condition": editor.get("query_condition", policy.query_condition),
        "threshold": editor.get("threshold", policy.threshold),
        "algorithm": editor.get("algorithm", policy.algorithm),
        "schedule": policy.schedule,
        "period": editor.get("period", policy.period),
        "group_algorithm": editor.get("group_algorithm", policy.group_algorithm),
        "group_by": editor.get("group_by", policy.group_by),
        "source": policy.source,
        "organizations": [group.organization],
        "enable": policy.enable,
        "enable_alerts": editor.get("enable_alerts", policy.enable_alerts),
        "notice": policy.notice,
        "notice_type": policy.notice_type,
        "notice_type_ids": policy.notice_type_ids,
        "notice_users": policy.notice_users,
        "handlers": policy.handlers,
        "metric_unit": editor.get("metric_unit", policy.metric_unit),
        "calculation_unit": editor.get("calculation_unit", policy.calculation_unit),
        "threshold_unit": editor.get("threshold_unit", policy.threshold_unit),
    }
    _validate_policy(merged, instance=policy)
    before_schedule = copy.deepcopy(policy.schedule)
    before_notice = policy.notice
    result = PolicyGroupService.apply_rule_editor(rule, editor, operator=_operator(actor))
    rule.policy.refresh_from_db()
    if rule.policy.schedule != before_schedule or rule.policy.notice != before_notice:
        raise PolicyWriteError("保存失败")
    _audit(actor, "update", "修改策略组规则", "policy_group", group.id)
    return {"id": rule.id, "group_id": group.id, "closes_alerts": bool(result.get("closes_alerts")), "kind": "policy_group"}


def _preview_delete_group(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    policy_ids = list(group.rules.values_list("policy_id", flat=True))
    count = MonitorAlert.objects.filter(policy_id__in=policy_ids, status="new").count()
    text = f"将删除策略组 {group.id} {group.name} 及其 {len(policy_ids)} 条规则"
    if count:
        text += f"，{count} 条未恢复告警会结束"
    return _summary(text, closes_alerts=bool(count), open_alert_count=count)


def _apply_delete_group(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    group_id = group.id
    PolicyGroupService.delete_group(group, operator=_operator(actor))
    _audit(actor, "delete", "删除策略组", "policy_group", group_id)
    return {"id": group_id, "kind": "policy_group"}


def _preview_group_setting(actor, payload, text):
    _writable_group(actor, payload.get("group_id"))
    return _summary(text)


def _apply_update_group_detection(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    PolicyGroupService.update_detection(
        group,
        schedule=payload.get("schedule") if "schedule" in payload else None,
        no_data=payload.get("no_data") if "no_data" in payload else None,
        operator=_operator(actor),
    )
    _audit(actor, "update", "修改策略组检测配置", "policy_group", group.id)
    return {"id": group.id, "kind": "policy_group"}


def _apply_update_group_notice(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    PolicyGroupService.update_notice(
        group,
        notice=bool(payload.get("notice")),
        notice_type=str(payload.get("notice_type") or ""),
        notice_type_ids=payload.get("notice_type_ids") or [],
        notice_users=payload.get("notice_users") or [],
        handlers=payload.get("handlers") if "handlers" in payload else None,
        operator=_operator(actor),
    )
    _audit(actor, "update", "修改策略组通知", "policy_group", group.id)
    return {"id": group.id, "kind": "policy_group"}


def _apply_update_group_enable(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    if not isinstance(payload.get("enable"), bool):
        raise PolicyWriteError("请指定是否生效")
    PolicyGroupService.update_enable(group, enable=payload["enable"], operator=_operator(actor))
    _audit(actor, "update", "策略组生效" if payload["enable"] else "策略组停用", "policy_group", group.id)
    return {"id": group.id, "kind": "policy_group"}


def _members(actor, payload):
    group = _writable_group(actor, payload.get("group_id"))
    values = _writable_instances(actor, group.monitor_object_id, payload.get("instance_ids"))
    instances = list(MonitorInstance.objects.filter(id__in=values, monitor_object_id=group.monitor_object_id))
    return group, instances


def _apply_join_group(actor, payload):
    group, instances = _members(actor, payload)
    for instance in instances:
        PolicyGroupService.join(instance=instance, group=group, operator=_operator(actor))
    _audit(actor, "update", "实例加入策略组", "policy_group", group.id)
    return {"id": group.id, "count": len(instances), "kind": "policy_group"}


def _apply_leave_group(actor, payload):
    _writable_group(actor, payload.get("group_id"))
    values = payload.get("instance_ids")
    if not isinstance(values, list) or not values:
        raise PolicyWriteError("请指定实例")
    allowed = _writable_instances(actor, _writable_group(actor, payload.get("group_id")).monitor_object_id, values)
    count = 0
    for instance in MonitorInstance.objects.filter(id__in=allowed):
        PolicyGroupService.leave(instance=instance, operator=_operator(actor))
        count += 1
    _audit(actor, "update", "实例退出策略组", "policy_group", payload.get("group_id"))
    return {"count": count, "kind": "policy_group"}


_ACTIONS = {
    "create_standalone": (_preview_create_standalone, _apply_create_standalone),
    "update_standalone": (_preview_update_standalone, _apply_update_standalone),
    "delete_standalone": (_preview_delete_standalone, _apply_delete_standalone),
    "create_group": (_preview_create_group, _apply_create_group),
    "create_group_rule": (_preview_create_group_rule, _apply_create_group_rule),
    "update_group_rule": (_preview_update_group_rule, _apply_update_group_rule),
    "update_group_detection": (lambda actor, payload: _preview_group_setting(actor, payload, "将修改策略组的检测频率或无数据告警"), _apply_update_group_detection),
    "update_group_notice": (lambda actor, payload: _preview_group_setting(actor, payload, "将修改策略组的通知和处理人，已有告警的处理人不变"), _apply_update_group_notice),
    "update_group_enable": (lambda actor, payload: _preview_group_setting(actor, payload, "将修改策略组是否生效"), _apply_update_group_enable),
    "join_group": (lambda actor, payload: _preview_group_setting(actor, payload, "将把实例加入策略组。已在其他组的实例会先退出原组"), _apply_join_group),
    "leave_group": (lambda actor, payload: _preview_group_setting(actor, payload, "将让实例退出策略组，并结束不再覆盖的未恢复告警"), _apply_leave_group),
    "delete_group": (_preview_delete_group, _apply_delete_group),
}


def _prepare(user_info, action, payload):
    actor, error = _load_actor(user_info)
    if error:
        raise PolicyWriteError(error.get("message") or "缺少用户或组织信息")
    if action not in _ACTIONS:
        raise PolicyWriteError("不支持的操作")
    body = _payload(payload)
    _require_menu(actor, action)
    return actor, body


@nats_client.register
@_mutate("preview_monitor_policy_change")
def preview_monitor_policy_change(action=None, payload=None, user_info=None, **kwargs):
    """说明这次修改会发生什么，并给出一次性确认令牌。不落库。"""
    del kwargs
    actor, body = _prepare(user_info, action, payload)
    preview, _apply = _ACTIONS[action]
    result = preview(actor, body)
    result["confirm_token"] = _issue_token(actor, action, body)
    result["action"] = action
    return _ok(result)


@nats_client.register
@_mutate("apply_monitor_policy_change")
def apply_monitor_policy_change(action=None, payload=None, confirm_token=None, user_info=None, **kwargs):
    """用预览时的同一份内容落库。"""
    del kwargs
    actor, body = _prepare(user_info, action, payload)
    _consume_token(actor, action, body, confirm_token)
    _preview, apply = _ACTIONS[action]
    apply_result = apply(actor, body)
    logger.info("event=policy_admin_write_finished action=%s target_id=%s", action, apply_result.get("id"))
    return _ok(apply_result)
