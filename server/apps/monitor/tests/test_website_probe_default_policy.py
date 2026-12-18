import json
from pathlib import Path

import pytest

from apps.monitor.models import Metric, MetricGroup, MonitorObject, MonitorPlugin, PolicyTemplate
from apps.monitor.services.policy import PolicyService
from apps.monitor.services.policy_group import PolicyGroupService

pytestmark = pytest.mark.django_db

_PLUGIN_DIR = Path(__file__).resolve().parents[1] / "support-files" / "plugins" / "Telegraf" / "web" / "web"
_METRIC_NAMES = (
    "http_response_result_code",
    "http_node_success_rate",
    "http_response_response_time",
    "http_response_http_response_code",
)
_ONE_MINUTE = {"type": "min", "value": 1}
_OLD_FAILURE_THRESHOLD = [
    {"level": "critical", "value": 95, "method": "<"},
    {"level": "error", "value": 98, "method": "<"},
    {"level": "warning", "value": 99, "method": "<"},
]
_EXPECTED_POLICIES = {
    "拨测连续失败": {
        "threshold": [{"level": "critical", "method": "!=", "value": 0}],
        "group_algorithm": "max",
    },
    "HTTP 响应时间过长": {
        "threshold": [
            {"level": "error", "method": ">", "value": 4},
            {"level": "warning", "method": ">", "value": 3},
        ],
        "group_algorithm": "avg",
    },
    "HTTP 状态码异常": {
        "threshold": [{"level": "critical", "method": ">=", "value": 400}],
        "group_algorithm": "max",
    },
}


def _read_json(name):
    return json.loads((_PLUGIN_DIR / name).read_text(encoding="utf-8"))


def _catalog():
    monitor_object = MonitorObject.objects.create(name="Website")
    plugin = MonitorPlugin.objects.create(name="Website", collector="Telegraf")
    plugin.monitor_object.add(monitor_object)
    metric_group = MetricGroup.objects.create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="HTTP",
    )
    metrics = [item for item in _read_json("metrics.json")["metrics"] if item["name"] in _METRIC_NAMES]
    assert len(metrics) == len(_METRIC_NAMES)
    for item in metrics:
        assert any(dimension.get("name") == "agent_id" for dimension in item["dimensions"])
        Metric.objects.create(
            monitor_object=monitor_object,
            monitor_plugin=plugin,
            metric_group=metric_group,
            name=item["name"],
            data_type=item["data_type"],
            unit=item["unit"],
            dimensions=item["dimensions"],
        )
    return monitor_object, plugin


def _old_document():
    return {
        "object": "Website",
        "plugin": "Website",
        "templates": [
            {
                "name": "拨测成功率过低",
                "alert_name": "HTTP 拨测目标 ${resource_name} 成功率过低",
                "description": "通过HTTP拨测目标服务的成功率，若成功率显著降低将触发告警，提醒用户关注服务的实际可用性状态。",
                "metric_name": "http_node_success_rate",
                "algorithm": "last_over_time",
                "threshold": _OLD_FAILURE_THRESHOLD,
                "group_algorithm": "avg",
            }
        ],
    }


def test_synced_website_templates_create_three_one_minute_rules():
    monitor_object, plugin = _catalog()
    document = _read_json("policy.json")
    failure = next(item for item in document["templates"] if item["name"] == "拨测连续失败")
    assert PolicyService.build_builtin_key("Website", "Website", failure) == PolicyService.build_builtin_key(
        "Website",
        "Website",
        {"name": "拨测成功率过低"},
    )

    PolicyService.sync_builtin_policy_templates([document])
    templates = list(PolicyTemplate.objects.filter(monitor_object=monitor_object, plugin=plugin))
    group = PolicyGroupService.create_from_templates(
        organization=1,
        monitor_object=monitor_object,
        name="网站拨测",
        templates=templates,
    )

    policies = {rule.name: rule.policy for rule in group.rules.select_related("policy")}
    assert set(policies) == set(_EXPECTED_POLICIES)
    for name, expected in _EXPECTED_POLICIES.items():
        policy = policies[name]
        assert policy.threshold == expected["threshold"]
        assert policy.trigger_count == 3
        assert policy.recovery_condition == 1
        assert policy.period == _ONE_MINUTE
        assert policy.schedule == _ONE_MINUTE
        assert policy.group_by == ["instance_id", "agent_id"]
        assert policy.algorithm == "last_over_time"
        assert policy.group_algorithm == expected["group_algorithm"]


def test_renamed_failure_template_keeps_identity_and_existing_group_recipe():
    monitor_object, plugin = _catalog()
    PolicyService.sync_builtin_policy_templates([_old_document()])
    failure = PolicyTemplate.objects.get(monitor_object=monitor_object, plugin=plugin, name="拨测成功率过低")
    group = PolicyGroupService.create_from_templates(
        organization=1,
        monitor_object=monitor_object,
        name="网站拨测",
        templates=[failure],
    )
    rule = group.rules.get()
    assert rule.source_template_id == failure.id

    result = PolicyService.sync_builtin_policy_templates([_read_json("policy.json")])

    assert result["deleted_count"] == 0
    failure.refresh_from_db()
    rule.refresh_from_db()
    rule.policy.refresh_from_db()
    assert failure.id == rule.source_template_id
    assert failure.name == "拨测连续失败"
    assert rule.policy.threshold == _OLD_FAILURE_THRESHOLD
    assert rule.policy.trigger_count == 1
