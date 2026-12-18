"""策略查询 NATS：范围、只读和组规则隔离。"""

import logging
import traceback

import pytest

from apps.monitor.models import (
    Metric,
    MetricGroup,
    MonitorInstance,
    MonitorInstanceOrganization,
    MonitorObject,
    MonitorPlugin,
    MonitorPolicy,
    PolicyGroupMembership,
    PolicyOrganization,
    PolicyTemplate,
)
from apps.monitor.nats import policy_admin
from apps.monitor.services.policy_group import PolicyGroupService

pytestmark = pytest.mark.django_db

_SENTINEL_QUERY = "SENTINEL_PROMQL_SHOULD_NOT_LEAK"
_ORG = 11
_CHILD_ORG = 22


@pytest.fixture(autouse=True)
def authorized_scope(mocker):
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


def _user(team, include_children=False):
    return {"user": "ops", "domain": "domain.com", "team": team, "include_children": include_children}


def _object(name):
    return MonitorObject.objects.create(name=name, level="base")


def _plugin(monitor_object, name):
    plugin = MonitorPlugin.objects.create(name=name, collector="Telegraf", collect_type="host")
    plugin.monitor_object.add(monitor_object)
    return plugin


def _template(monitor_object, plugin, name):
    metric_group, _ = MetricGroup.objects.get_or_create(monitor_object=monitor_object, monitor_plugin=plugin, name="os")
    Metric.objects.get_or_create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="cpu_usage_total",
        defaults={"metric_group": metric_group, "query": _SENTINEL_QUERY, "unit": "%", "display_name": "CPU使用率"},
    )
    return PolicyTemplate.objects.create(
        key=f"builtin-{plugin.name}-{name}",
        scope_key="builtin",
        template_type=PolicyTemplate.TYPE_BUILTIN,
        organization=None,
        monitor_object=monitor_object,
        plugin=plugin,
        name=name,
        config={"metric_name": "cpu_usage_total", "threshold": [{"level": "warning", "value": 80, "method": ">="}]},
    )


def _instance(monitor_object, name, organization):
    instance = MonitorInstance.objects.create(id=name, name=name, monitor_object=monitor_object)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=organization)
    return instance


def _standalone(monitor_object, name, organization, instance):
    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name=name,
        algorithm="avg",
        enable=True,
        alert_name=name,
        organizations=[organization],
        source={"type": "instance", "values": [instance.id]},
        query_condition={"type": "metric", "metric_id": 1},
        threshold=[{"method": ">", "value": 90, "level": "warning"}],
    )
    PolicyOrganization.objects.create(policy=policy, organization=organization)
    return policy


def _world():
    monitor_object = _object("ScopeHost")
    plugin = _plugin(monitor_object, "ScopePlugin")
    template = _template(monitor_object, plugin, "CPU")
    parent_group = PolicyGroupService.create_from_templates(
        organization=_ORG,
        monitor_object=monitor_object,
        name="父组织默认告警",
        templates=[template],
    )
    child_group = PolicyGroupService.create_from_templates(
        organization=_CHILD_ORG,
        monitor_object=monitor_object,
        name="子组织默认告警",
        templates=[template],
    )
    parent_instance = _instance(monitor_object, "parent-host", _ORG)
    child_instance = _instance(monitor_object, "child-host", _CHILD_ORG)
    PolicyGroupService.join(instance=parent_instance, group=parent_group)
    PolicyGroupService.join(instance=child_instance, group=child_group)
    first = _standalone(monitor_object, "同名告警", _ORG, parent_instance)
    second = _standalone(monitor_object, "同名告警", _ORG, parent_instance)
    return {
        "object": monitor_object,
        "parent_group": parent_group,
        "child_group": child_group,
        "parent_instance": parent_instance,
        "child_instance": child_instance,
        "first": first,
        "second": second,
    }


def test_missing_identity_is_rejected():
    out = policy_admin.list_monitor_policy_groups()
    assert out["result"] is False
    assert out["message"] == "缺少用户或组织信息"


def test_page_size_over_limit_is_rejected():
    out = policy_admin.list_monitor_policy_groups(page_size=51, user_info=_user(_ORG))
    assert out["result"] is False
    assert "page_size" in out["message"]


def test_lists_current_org_groups_and_hides_child_until_scope_expands(mocker):
    world = _world()
    current = policy_admin.list_monitor_policy_groups(user_info=_user(_ORG))
    assert current["result"] is True
    assert [item["id"] for item in current["data"]["items"]] == [world["parent_group"].id]
    assert current["data"]["items"][0]["read_only"] is False
    assert current["data"]["items"][0]["kind"] == "policy_group"

    hidden = policy_admin.get_monitor_policy_group(world["child_group"].id, user_info=_user(_ORG))
    assert hidden["result"] is False
    assert hidden["message"] == "策略组不存在"

    mocker.patch(
        "apps.monitor.nats.monitor.SystemMgmt.get_authorized_groups_scoped",
        side_effect=lambda actor_context, include_children=False: {
            "result": True,
            "data": [actor_context["current_team"], _CHILD_ORG] if include_children else [actor_context["current_team"]],
            "is_superuser": False,
        },
    )
    visible = policy_admin.get_monitor_policy_group(world["child_group"].id, user_info=_user(_ORG, include_children=True))
    assert visible["result"] is True
    assert visible["data"]["read_only"] is True
    assert visible["data"]["rules"][0]["threshold"] == [{"level": "warning", "value": 80, "method": ">="}]
    assert "notice" in visible["data"]
    assert "query" not in visible["data"]["rules"][0]


def test_group_rule_stays_out_of_standalone_list_and_same_names_keep_both_ids():
    world = _world()
    listed = policy_admin.list_standalone_monitor_policies(name="同名告警", user_info=_user(_ORG))
    assert listed["result"] is True
    assert listed["data"]["count"] == 2
    assert {item["id"] for item in listed["data"]["items"]} == {world["first"].id, world["second"].id}
    assert "请使用 id" in listed["message"]

    group_policy_id = world["parent_group"].rules.get().policy_id
    assert group_policy_id not in {item["id"] for item in listed["data"]["items"]}
    denied = policy_admin.get_standalone_monitor_policy(group_policy_id, user_info=_user(_ORG))
    assert denied["result"] is False
    assert denied["data"]["group_id"] == world["parent_group"].id
    assert str(world["parent_group"].id) in denied["message"]

    detail = policy_admin.get_standalone_monitor_policy(world["first"].id, user_info=_user(_ORG))
    assert detail["result"] is True
    assert detail["data"]["kind"] == "standalone"
    assert detail["data"]["read_only"] is False
    assert detail["data"]["threshold"] == [{"method": ">", "value": 90, "level": "warning"}]


def test_instance_policy_follows_org_scope(mocker):
    world = _world()
    own = policy_admin.get_monitor_instance_policy(world["parent_instance"].id, user_info=_user(_ORG))
    assert own["result"] is True
    assert own["data"]["read_only"] is False
    assert own["data"]["group_id"] == world["parent_group"].id
    assert own["data"]["state"] == PolicyGroupMembership.STATE_MEMBER
    assert {item["id"] for item in own["data"]["standalone_policies"]} == {world["first"].id, world["second"].id}

    hidden = policy_admin.get_monitor_instance_policy(world["child_instance"].id, user_info=_user(_ORG))
    assert hidden["result"] is False
    assert hidden["message"] == "实例不存在"

    mocker.patch(
        "apps.monitor.nats.monitor.SystemMgmt.get_authorized_groups_scoped",
        side_effect=lambda actor_context, include_children=False: {
            "result": True,
            "data": [actor_context["current_team"], _CHILD_ORG] if include_children else [actor_context["current_team"]],
            "is_superuser": False,
        },
    )
    child = policy_admin.get_monitor_instance_policy(world["child_instance"].id, user_info=_user(_ORG, include_children=True))
    assert child["result"] is True
    assert child["data"]["read_only"] is True
    assert child["data"]["group_name"] == "子组织默认告警"

    members = policy_admin.list_monitor_policy_group_members(world["parent_group"].id, user_info=_user(_ORG))
    assert [item["instance_id"] for item in members["data"]["items"]] == [world["parent_instance"].id]


def test_condition_metrics_omit_query_text():
    world = _world()
    out = policy_admin.list_monitor_condition_metrics(world["object"].id, user_info=_user(_ORG))
    assert out["result"] is True
    assert out["data"]["items"]
    rendered = str(out)
    assert _SENTINEL_QUERY not in rendered
    assert "query" not in out["data"]["items"][0]
    assert out["data"]["items"][0]["name"] == "cpu_usage_total"
    assert out["data"]["items"][0]["unit"] == "%"


def test_object_permission_hides_groups_and_metrics(mocker):
    world = _world()
    denied = {"data": {str(world["object"].id): {"team": [], "instance": []}}}
    mocker.patch("apps.monitor.nats.policy_admin.get_permissions_rules", return_value=denied)
    mocker.patch("apps.monitor.nats.monitor.get_permissions_rules", return_value=denied)
    listed = policy_admin.list_monitor_policy_groups(user_info=_user(_ORG))
    assert listed["result"] is True
    assert listed["data"]["items"] == []
    missing = policy_admin.get_monitor_policy_group(world["parent_group"].id, user_info=_user(_ORG))
    assert missing["message"] == "策略组不存在"
    metrics = policy_admin.list_monitor_condition_metrics(world["object"].id, user_info=_user(_ORG))
    assert metrics["message"] == "监控对象不存在或无权访问"


def test_unexpected_failure_logs_stage_without_payload(mocker, caplog):
    mocker.patch("apps.monitor.nats.policy_admin.PolicyGroup.objects.filter", side_effect=RuntimeError("SENTINEL_POLICY_PAYLOAD"))
    caplog.set_level(logging.ERROR, logger="monitor")
    out = policy_admin.list_monitor_policy_groups(user_info=_user(_ORG))
    assert out == {"result": False, "data": [], "message": "查询失败"}
    record = next(item for item in caplog.records if item.name == "monitor" and item.levelno == logging.ERROR)
    assert record.getMessage() == "event=policy_admin_query_failed failed_stage=list_monitor_policy_groups error_type=RuntimeError"
    rendered = record.getMessage()
    if record.exc_info:
        rendered += "".join(traceback.format_exception(*record.exc_info))
    assert "SENTINEL_POLICY_PAYLOAD" not in rendered
