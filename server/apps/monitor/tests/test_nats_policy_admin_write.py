"""策略写入 NATS：条件校验、确认一致、组规则不改频率和通知。"""

import logging
import traceback

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.monitor.models import Metric, MetricGroup, MonitorAlert, MonitorObject, MonitorPlugin, MonitorPolicy
from apps.monitor.nats import policy_admin_write as write
from apps.monitor.tests.test_nats_policy_admin import _CHILD_ORG, _ORG, _user, _world
from apps.system_mgmt.models import Menu, Role
from apps.system_mgmt.models import User as SystemUser

pytestmark = pytest.mark.django_db

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "monitor-policy-confirm-tests",
    }
}


@pytest.fixture(autouse=True)
def confirm_cache():
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture(autouse=True)
def authorized_editor(mocker):
    mocker.patch(
        "apps.monitor.nats.monitor.SystemMgmt.get_authorized_groups_scoped",
        side_effect=lambda actor_context, include_children=False: {
            "result": True,
            "data": [actor_context["current_team"]],
            "is_superuser": False,
        },
    )
    mocker.patch("apps.monitor.nats.policy_admin.get_permissions_rules", return_value={"data": {}})
    mocker.patch("apps.monitor.nats.monitor.get_permissions_rules", return_value={"data": {}})
    menus = [
        Menu.objects.create(name=name, app="monitor", display_name=name, url=f"/{name}")
        for name in ("strategy_list-Add", "strategy_list-Edit", "strategy_list-Delete")
    ]
    role = Role.objects.create(name="policy-editor", app="monitor", menu_list=[menu.id for menu in menus])
    SystemUser.objects.create(
        username="ops",
        domain="domain.com",
        display_name="ops",
        email="ops-policy@domain.com",
        password="x",
        role_list=[role.id],
    )


def _metric(world):
    metric = Metric.objects.get(monitor_object=world["object"], name="cpu_usage_total")
    metric.unit = "percent"
    metric.save(update_fields=["unit"])
    return metric


def _condition(world, **overrides):
    metric = _metric(world)
    payload = {
        "name": "手写CPU",
        "monitor_object_id": world["object"].id,
        "query_condition": {"type": "metric", "metric_id": metric.id, "filter": []},
        "threshold": [{"level": "critical", "method": ">", "value": 80}],
        "algorithm": "avg_over_time",
        "schedule": {"type": "min", "value": 5},
        "period": {"type": "min", "value": 5},
        "source": {"type": "instance", "values": [world["parent_instance"].id]},
        "metric_unit": "percent",
        "calculation_unit": "percent",
        "threshold_unit": "percent",
    }
    payload.update(overrides)
    return payload


def _confirm(action, payload, user_info=None):
    user_info = _user(_ORG) if user_info is None else user_info
    preview = write.preview_monitor_policy_change(action=action, payload=payload, user_info=user_info)
    assert preview["result"] is True, preview
    applied = write.apply_monitor_policy_change(
        action=action,
        payload=payload,
        confirm_token=preview["data"]["confirm_token"],
        user_info=user_info,
    )
    return preview, applied


def test_preview_does_not_save_and_apply_requires_the_same_body():
    world = _world()
    payload = _condition(world)
    before = MonitorPolicy.objects.count()
    preview = write.preview_monitor_policy_change(action="create_standalone", payload=payload, user_info=_user(_ORG))
    assert preview["result"] is True
    assert MonitorPolicy.objects.count() == before
    assert "手写CPU" in preview["data"]["summary"]

    missing = write.apply_monitor_policy_change(action="create_standalone", payload=payload, user_info=_user(_ORG))
    assert missing["result"] is False
    assert missing["message"] == "请先确认后再保存"

    changed = dict(payload)
    changed["threshold"] = [{"level": "warning", "method": ">", "value": 1}]
    mismatch = write.apply_monitor_policy_change(
        action="create_standalone",
        payload=changed,
        confirm_token=preview["data"]["confirm_token"],
        user_info=_user(_ORG),
    )
    assert mismatch["result"] is False
    assert mismatch["message"] == "确认内容和要保存的内容不一致"
    assert MonitorPolicy.objects.count() == before

    applied = write.apply_monitor_policy_change(
        action="create_standalone",
        payload=payload,
        confirm_token=preview["data"]["confirm_token"],
        user_info=_user(_ORG),
    )
    assert applied["result"] is True, applied
    saved = MonitorPolicy.objects.get(id=applied["data"]["id"])
    assert saved.threshold == payload["threshold"]
    assert saved.organizations == [_ORG]
    replay = write.apply_monitor_policy_change(
        action="create_standalone",
        payload=payload,
        confirm_token=preview["data"]["confirm_token"],
        user_info=_user(_ORG),
    )
    assert replay["result"] is False
    assert replay["message"] == "这次确认已经用过"


def test_raw_query_and_foreign_metric_are_rejected():
    world = _world()
    raw = _condition(world, query_condition={"type": "pmq", "query": "up"})
    rejected = write.preview_monitor_policy_change(action="create_standalone", payload=raw, user_info=_user(_ORG))
    assert rejected["result"] is False
    assert "查询语句" in rejected["message"]

    other = MonitorObject.objects.create(name="OtherHost", level="base")
    plugin = MonitorPlugin.objects.create(name="OtherPlugin", collector="Telegraf", collect_type="host")
    plugin.monitor_object.add(other)
    group = MetricGroup.objects.create(monitor_object=other, monitor_plugin=plugin, name="os")
    foreign = Metric.objects.create(
        monitor_object=other,
        monitor_plugin=plugin,
        metric_group=group,
        name="mem_used",
        display_name="内存",
        query="mem",
        unit="percent",
    )
    borrowed = _condition(world, query_condition={"type": "metric", "metric_id": foreign.id, "filter": []})
    denied = write.preview_monitor_policy_change(action="create_standalone", payload=borrowed, user_info=_user(_ORG))
    assert denied["result"] is False
    assert denied["message"] == "指标不属于该监控对象"


def test_threshold_change_closes_open_alerts_and_group_rule_keeps_schedule():
    world = _world()
    _preview, created = _confirm("create_standalone", _condition(world))
    assert created["result"] is True, created
    policy = MonitorPolicy.objects.get(id=created["data"]["id"])
    alert = MonitorAlert.objects.create(policy_id=policy.id, alert_type="alert", status="new", level="critical")
    updated = dict(_condition(world))
    updated["policy_id"] = policy.id
    updated["threshold"] = [{"level": "critical", "method": ">", "value": 95}]
    preview, applied = _confirm("update_standalone", updated)
    assert applied["result"] is True, applied
    assert preview["data"]["closes_alerts"] is True
    assert preview["data"]["open_alert_count"] == 1
    alert.refresh_from_db()
    assert alert.status != "new"
    policy.refresh_from_db()
    assert policy.threshold == updated["threshold"]

    rule = world["parent_group"].rules.select_related("policy").get()
    schedule = rule.policy.schedule
    notice = rule.policy.notice
    group_alert = MonitorAlert.objects.create(policy_id=rule.policy_id, alert_type="alert", status="new", level="warning")
    group_payload = {
        "group_id": world["parent_group"].id,
        "rule_id": rule.id,
        "threshold": [{"level": "warning", "method": ">", "value": 99}],
        "schedule": {"type": "hour", "value": 1},
        "notice": not notice,
    }
    group_preview, group_applied = _confirm("update_group_rule", group_payload)
    assert group_applied["result"] is True, group_applied
    assert group_preview["data"]["open_alert_count"] == 1
    rule.policy.refresh_from_db()
    assert rule.policy.schedule == schedule
    assert rule.policy.notice is notice
    assert rule.policy.threshold == group_payload["threshold"]
    group_alert.refresh_from_db()
    assert group_alert.status != "new"

    blocked = write.preview_monitor_policy_change(
        action="delete_standalone",
        payload={"policy_id": rule.policy_id},
        user_info=_user(_ORG),
    )
    assert blocked["result"] is False
    assert "策略组" in blocked["message"]


def test_child_org_missing_menu_and_missing_operate_cannot_write(mocker):
    world = _world()
    mocker.patch(
        "apps.monitor.nats.monitor.SystemMgmt.get_authorized_groups_scoped",
        side_effect=lambda actor_context, include_children=False: {
            "result": True,
            "data": [actor_context["current_team"], _CHILD_ORG] if include_children else [actor_context["current_team"]],
            "is_superuser": False,
        },
    )
    child = write.preview_monitor_policy_change(
        action="delete_group",
        payload={"group_id": world["child_group"].id},
        user_info=_user(_ORG, include_children=True),
    )
    assert child["result"] is False
    assert "只能查看" in child["message"]

    SystemUser.objects.filter(username="ops", domain="domain.com").delete()
    no_menu = write.preview_monitor_policy_change(
        action="create_group",
        payload={"name": "新组", "monitor_object_id": world["object"].id},
        user_info=_user(_ORG),
    )
    assert no_menu["result"] is False
    assert no_menu["message"] == "没有策略修改权限"

    role = Role.objects.get(name="policy-editor", app="monitor")
    SystemUser.objects.create(
        username="ops",
        domain="domain.com",
        display_name="ops",
        email="ops-policy-again@domain.com",
        password="x",
        role_list=[role.id],
    )
    mocker.patch("apps.monitor.nats.policy_admin_write.get_instance_permissions", return_value=["View"])
    no_operate = write.preview_monitor_policy_change(
        action="create_group",
        payload={"name": "新组", "monitor_object_id": world["object"].id},
        user_info=_user(_ORG),
    )
    assert no_operate["result"] is False
    assert no_operate["message"] == "没有策略修改权限"


def test_new_group_rule_uses_the_group_schedule_after_the_first_rule():
    world = _world()
    _preview, created = _confirm(
        "create_group",
        {"name": "新手写组", "monitor_object_id": world["object"].id},
    )
    assert created["result"] is True, created
    plugin_id = world["parent_group"].rules.get().plugin_id
    first = _condition(world, name="第一条", plugin_id=plugin_id, group_id=created["data"]["id"])
    first.pop("monitor_object_id")
    first.pop("source")
    _first_preview, first_applied = _confirm("create_group_rule", first)
    assert first_applied["result"] is True, first_applied
    first_policy = MonitorPolicy.objects.get(id=first_applied["data"]["policy_id"])
    assert first_policy.schedule == {"type": "min", "value": 5}
    assert first_policy.organizations == [_ORG]

    second = dict(first)
    second["name"] = "第二条"
    second["schedule"] = {"type": "hour", "value": 1}
    second["notice"] = True
    _second_preview, second_applied = _confirm("create_group_rule", second)
    assert second_applied["result"] is True, second_applied
    second_policy = MonitorPolicy.objects.get(id=second_applied["data"]["policy_id"])
    assert second_policy.schedule == first_policy.schedule
    assert second_policy.notice is first_policy.notice


def test_unexpected_failure_logs_stage_without_payload(caplog, mocker):
    mocker.patch(
        "apps.monitor.nats.policy_admin_write.MonitorObject.objects.filter",
        side_effect=RuntimeError("SENTINEL_POLICY_PAYLOAD"),
    )
    caplog.set_level(logging.ERROR, logger="monitor")
    out = write.preview_monitor_policy_change(
        action="create_group",
        payload={"name": "新组", "monitor_object_id": 1, "query_condition": {"query": "SENTINEL_POLICY_PAYLOAD"}},
        user_info=_user(_ORG),
    )
    assert out == {"result": False, "data": [], "message": "保存失败"}
    record = next(item for item in caplog.records if item.name == "monitor" and item.levelno == logging.ERROR)
    assert record.getMessage() == "event=policy_admin_write_failed failed_stage=preview_monitor_policy_change error_type=RuntimeError"
    rendered = record.getMessage()
    if record.exc_info:
        rendered += "".join(traceback.format_exception(*record.exc_info))
    assert "SENTINEL_POLICY_PAYLOAD" not in rendered
