"""监控策略保存后的派发、基准与告警状态维护。鉴权和输入校验由各入口负责。"""

import copy
import json
from datetime import datetime, timezone

from django.db import transaction
from django_celery_beat.models import CrontabSchedule, IntervalSchedule, PeriodicTask, PeriodicTasks

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.constants.alert_policy import AlertConstants
from apps.monitor.constants.database import DatabaseConstants
from apps.monitor.models import MonitorAlert, MonitorEvent, MonitorPolicy, PolicyOrganization
from apps.monitor.services.alert_lifecycle_events import record_lifecycle_events
from apps.monitor.services.alert_lifecycle_notify import NOTIFY_SCOPE_ALERT_CENTER_ONLY, NOTIFY_SCOPE_ALL_CONFIGURED, AlertLifecycleNotifier
from apps.monitor.services.policy_baseline import PolicyBaselineService
from apps.monitor.services.policy_methods import source_has_dispatch_targets


def initialize_policy(policy_id, schedule, organizations, *, enable_alerts):
    """在创建策略的事务中建立扫描任务、组织关系和无数据基准。"""
    update_or_create_task(policy_id, schedule)
    update_policy_organizations(policy_id, organizations)
    if is_no_data_alert_enabled(enable_alerts):
        update_policy_baselines(policy_id, enable_alerts)


def reconcile_policy_alerts(old_policy, old_state, policy, operator):
    if should_update_policy_baselines(old_policy, old_state, policy):
        update_policy_baselines(
            old_policy.id,
            policy.enable_alerts,
            operator=operator,
            reset_active_no_data_alerts=baseline_state_changed(old_state, policy),
        )
    close_active_threshold_alerts_for_policy_config_change(old_policy, old_state, policy, operator)


def delete_policy(policy, operator):
    policy_id = policy.id
    with transaction.atomic():
        PolicyBaselineService(policy).clear()
        alerts = list(MonitorAlert.objects.filter(policy_id=policy_id, status="new"))
        if alerts:
            # 删除路径按原始告警快照投递，通知在事务提交后发送。
            _close_in_transaction(alerts, operator, "policy_deleted")
            _notify_closed(policy, alerts, operator, "policy_deleted", NOTIFY_SCOPE_ALL_CONFIGURED)
        PeriodicTask.objects.filter(name=f"scan_policy_task_{policy_id}").delete()
        PolicyOrganization.objects.filter(policy_id=policy_id).delete()
        policy.delete()
    return policy_id


def mark_new_alerts_closed(alerts_to_close, operator, reason, *, now):
    """由调用方持有事务，只写入仍为 new 的告警和对应的终态事件。"""
    if not alerts_to_close:
        return []
    locked_alerts = list(
        MonitorAlert.objects.select_for_update().filter(id__in=[alert.id for alert in alerts_to_close], status="new").order_by("id")
    )
    if not locked_alerts:
        return []
    operation_log = {
        "action": "closed",
        "reason": reason,
        "operator": operator,
        "time": now.isoformat(),
    }
    for alert in locked_alerts:
        alert.status = "closed"
        alert.end_event_time = now
        alert.operator = operator
        alert.operation_logs = (alert.operation_logs or []) + [operation_log]
        alert.alert_center_notified = False
    MonitorAlert.objects.bulk_update(
        locked_alerts,
        fields=["status", "end_event_time", "operator", "operation_logs", "alert_center_notified"],
    )
    record_lifecycle_events(
        locked_alerts,
        MonitorEvent.Action.CLOSED,
        event_time=now,
        operator=operator,
        reason=reason,
    )
    return locked_alerts


def _close_in_transaction(alerts, operator, reason):
    now = datetime.now(timezone.utc)
    with transaction.atomic():
        return mark_new_alerts_closed(alerts, operator, reason, now=now)


def _notify_closed(policy, alerts, operator, reason, notify_scope):
    notifier = AlertLifecycleNotifier(policy)
    notifier.enqueue_alert_center_deliveries(alerts, "closed", operator=operator, reason=reason)
    transaction.on_commit(
        lambda snapshot=tuple(alerts): notifier.notify_alerts(
            snapshot, action="closed", operator=operator, reason=reason, notify_scope=notify_scope
        )
    )


def close_alerts(policy, alerts_to_close, operator, reason, notify_scope=NOTIFY_SCOPE_ALL_CONFIGURED):
    if not alerts_to_close:
        return
    locked_alerts = _close_in_transaction(alerts_to_close, operator, reason)
    if locked_alerts and policy and notify_scope:
        _notify_closed(policy, locked_alerts, operator, reason, notify_scope)


def is_no_data_alert_enabled(enable_alerts):
    return AlertConstants.NO_DATA in (enable_alerts or [])


def _normalize_baseline_source(source):
    normalized_source = copy.deepcopy(source) if source else {}
    if not isinstance(normalized_source, dict):
        return normalized_source

    source_values = normalized_source.get("values")
    if isinstance(source_values, list):
        normalized_source["values"] = sorted(
            source_values,
            key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False),
        )

    return normalized_source


def get_baseline_state(policy):
    if not policy:
        return {}
    return {
        "source": _normalize_baseline_source(policy.source),
        "group_by": copy.deepcopy(policy.group_by),
        "query_condition": copy.deepcopy(policy.query_condition),
        "monitor_object": policy.monitor_object_id,
        "collect_type": policy.collect_type,
    }


def baseline_state_changed(old_state, policy):
    if not old_state or not policy:
        return False
    return old_state != get_baseline_state(policy)


def should_update_policy_baselines(old_policy, old_state, policy):
    if not policy:
        return False

    old_no_data_enabled = is_no_data_alert_enabled(old_policy.enable_alerts if old_policy else None)
    new_no_data_enabled = is_no_data_alert_enabled(policy.enable_alerts)
    if not old_no_data_enabled and not new_no_data_enabled:
        return False
    if old_no_data_enabled != new_no_data_enabled:
        return True
    return baseline_state_changed(old_state, policy)


def get_policy_config_change_reason(old_state, policy):
    if not old_state or not policy:
        return ""

    new_state = get_baseline_state(policy)
    if old_state.get("source") != new_state.get("source"):
        return "policy_scope_changed"
    if old_state.get("group_by") != new_state.get("group_by"):
        return "policy_group_by_changed"
    if old_state.get("query_condition") != new_state.get("query_condition"):
        return "policy_query_condition_changed"
    if old_state.get("monitor_object") != new_state.get("monitor_object") or old_state.get("collect_type") != new_state.get("collect_type"):
        return "policy_monitor_target_changed"
    return ""


def close_active_threshold_alerts_for_policy_config_change(old_policy, old_state, policy, operator):
    reason = get_policy_config_change_reason(old_state, policy)
    if not reason or not old_policy or not policy:
        return

    alerts_to_close = list(
        MonitorAlert.objects.filter(
            policy_id=old_policy.id,
            alert_type="alert",
            status="new",
        )
    )
    close_alerts(
        policy,
        alerts_to_close,
        operator,
        reason,
        notify_scope=NOTIFY_SCOPE_ALERT_CENTER_ONLY,
    )


def update_policy_baselines(
    policy_id,
    enable_alerts,
    operator="system",
    reset_active_no_data_alerts=False,
):
    policy = MonitorPolicy.objects.filter(id=policy_id).first()
    if not policy:
        return

    baseline_service = PolicyBaselineService(policy)
    if AlertConstants.NO_DATA in enable_alerts:
        if reset_active_no_data_alerts:
            close_active_no_data_alerts(policy, operator, "policy_baseline_changed")
        baseline_service.refresh()
    else:
        close_active_no_data_alerts(policy, operator, "no_data_disabled")
        baseline_service.clear()


def close_active_no_data_alerts(policy, operator, reason):
    alerts_to_close = list(
        MonitorAlert.objects.filter(
            policy_id=policy.id,
            alert_type="no_data",
            status="new",
        )
    )
    close_alerts(policy, alerts_to_close, operator, reason)


def handle_policy_enable_change(policy_id, old_enable, new_enable):
    if old_enable == new_enable:
        return

    if old_enable and not new_enable:
        policy = MonitorPolicy.objects.filter(id=policy_id).first()
        alerts_to_close = list(MonitorAlert.objects.filter(policy_id=policy_id, status="new"))
        close_alerts(policy, alerts_to_close, "system", "policy_disabled")
    elif not old_enable and new_enable:
        MonitorPolicy.objects.filter(id=policy_id).update(last_run_time=datetime.now(timezone.utc))
    # 停用策略不再由 Beat 派发。范围为空的策略同样不派发，等覆盖恢复后再打开。
    policy = MonitorPolicy.objects.filter(id=policy_id).only("source").first()
    dispatch = bool(new_enable) and (policy is None or source_has_dispatch_targets(policy.source))
    PeriodicTask.objects.filter(name=f"scan_policy_task_{policy_id}").update(enabled=dispatch)
    PeriodicTasks.update_changed()


def format_crontab(schedule):
    """
    将 schedule 格式化为 CrontabSchedule 实例
    """
    from django.utils import timezone

    schedule_type = schedule.get("type")
    value = schedule.get("value")
    current_tz = timezone.get_current_timezone()

    if schedule_type == "min":
        fields = {"minute": f"*/{value}", "hour": "*", "day_of_month": "*"}
    elif schedule_type == "hour":
        fields = {"minute": "0", "hour": f"*/{value}", "day_of_month": "*"}
    elif schedule_type == "day":
        fields = {"minute": "0", "hour": "0", "day_of_month": f"*/{value}"}
    else:
        raise BaseAppException("Invalid schedule type")
    fields.update(month_of_year="*", day_of_week="*", timezone=current_tz)
    # CrontabSchedule 没有唯一约束，库里可能已有同值重复行，get_or_create 会抛 MultipleObjectsReturned。
    return CrontabSchedule.objects.filter(**fields).order_by("id").first() or CrontabSchedule.objects.create(**fields)


def format_interval(schedule):
    """秒级检测走间隔调度。IntervalSchedule 同样没有唯一约束，重复行取最早一条。"""
    every = schedule.get("value")
    period = IntervalSchedule.SECONDS
    return IntervalSchedule.objects.filter(every=every, period=period).order_by("id").first() or IntervalSchedule.objects.create(
        every=every, period=period
    )


def scan_task_fields(policy_id, schedule, *, enabled, cache=None):
    """单条和批量创建使用相同的 Beat 任务定义，批量调用按周期复用调度记录。"""
    kind = (schedule or {}).get("type")
    if kind == "sec":
        field, resolve = "interval", format_interval
    else:
        field, resolve = "crontab", format_crontab
    if cache is None:
        timing = resolve(schedule)
    else:
        key = (kind, schedule.get("value"))
        if key not in cache:
            cache[key] = resolve(schedule)
        timing = cache[key]
    return {
        "name": f"scan_policy_task_{policy_id}",
        "task": "apps.monitor.tasks.monitor_policy.scan_policy_task",
        "args": json.dumps([policy_id]),
        "enabled": enabled,
        field: timing,
    }


def update_or_create_task(policy_id, schedule):
    # 秒级和分钟级切换时只能保留一种调度。
    PeriodicTask.objects.filter(name=f"scan_policy_task_{policy_id}").delete()
    enabled = MonitorPolicy.objects.filter(id=policy_id).values_list("enable", flat=True).first()
    fields = scan_task_fields(policy_id, schedule, enabled=True if enabled is None else bool(enabled))
    PeriodicTask.objects.create(**fields)


def update_policy_organizations(policy_id, organizations):
    """更新策略的组织"""
    old_organizations = PolicyOrganization.objects.filter(policy_id=policy_id)
    old_set = {org.organization for org in old_organizations}
    new_set = set(organizations)
    # 删除不存在的组织
    delete_set = old_set - new_set
    PolicyOrganization.objects.filter(policy_id=policy_id, organization__in=delete_set).delete()
    # 添加新的组织
    create_set = new_set - old_set
    create_objs = [PolicyOrganization(policy_id=policy_id, organization=org_id) for org_id in create_set]
    PolicyOrganization.objects.bulk_create(create_objs, batch_size=DatabaseConstants.BULK_CREATE_BATCH_SIZE)
