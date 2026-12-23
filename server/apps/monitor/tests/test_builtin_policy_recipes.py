import json
import re
from pathlib import Path

import pytest

from apps.monitor.models import Metric, MetricGroup, MonitorObject, MonitorPlugin, PolicyTemplate
from apps.monitor.services.policy import PolicyService
from apps.monitor.services.policy_group import PolicyGroupService
from apps.monitor.tasks.services.policy_scan.metric_query import MetricQueryService

_ROOT = Path(__file__).resolve().parents[1] / "support-files" / "plugins"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _documents(path):
    data = _load(path)
    return data if isinstance(data, list) else [data]


def _collect_metrics(value, found):
    if isinstance(value, dict):
        if "name" in value and "query" in value:
            found[value["name"]] = value
        for item in value.values():
            _collect_metrics(item, found)
    elif isinstance(value, list):
        for item in value:
            _collect_metrics(item, found)
    return found


def _is_formula(template):
    return (template.get("query_condition") or {}).get("type") == "formula"


def _metric_names(template):
    if _is_formula(template):
        return [item["metric_name"] for item in template["query_condition"]["queries"]]
    return [template["metric_name"]] if template.get("metric_name") else []


def _templates():
    for path in sorted(_ROOT.rglob("policy.json")):
        for document in _documents(path):
            for template in document["templates"]:
                yield path, template


def test_every_builtin_template_uses_a_metric_the_plugin_collects():
    missing = []
    metrics_by_path = {}
    for path, template in _templates():
        if path not in metrics_by_path:
            metrics_by_path[path] = _collect_metrics(_load(path.with_name("metrics.json")), {})
        for name in _metric_names(template):
            if name not in metrics_by_path[path]:
                missing.append(f"{path.parent.relative_to(_ROOT)}: {template['name']} -> {name}")
    assert missing == []


def test_builtin_template_levels_do_not_share_one_threshold():
    duplicated = []
    for path, template in _templates():
        threshold = template.get("threshold")
        if not isinstance(threshold, list):
            continue
        lines = [(item["method"], item["value"]) for item in threshold]
        if len(lines) != len(set(lines)):
            duplicated.append(f"{path.parent.relative_to(_ROOT)}: {template['name']}")
    assert duplicated == []


def test_builtin_templates_group_by_full_instance_identity():
    """分组缺少身份键时，同一上级下有多个实例就无法归属，扫描会跳过。"""
    incomplete = []
    for path in sorted(_ROOT.rglob("policy.json")):
        catalog = _load(path.with_name("metrics.json"))
        for document in _documents(path):
            for template in document["templates"]:
                object_name = template.get("object") or document["object"]
                for monitor_object in catalog.get("objects") or [catalog]:
                    if monitor_object.get("name") not in (None, object_name):
                        continue
                    for metric in monitor_object.get("metrics", []):
                        if metric["name"] not in _metric_names(template):
                            continue
                        group_by = template.get("group_by") or ["instance_id", *(item["name"] for item in metric["dimensions"])]
                        if not set(metric["instance_id_keys"]) <= set(group_by):
                            incomplete.append(f"{path.parent.relative_to(_ROOT)}: {template.get('name')}")
    assert incomplete == []


def test_builtin_alert_names_only_use_readable_variables():
    """instance_id、resource_id 渲染出来是元组；写错的变量会原样留在告警名称里。"""
    unreadable = []
    for path, template in _templates():
        metrics = _collect_metrics(_load(path.with_name("metrics.json")), {})
        allowed = {"resource_name", "parent_resource_name", "metric_name", "value"}
        group_by = template.get("group_by") or [item["name"] for name in _metric_names(template) for item in metrics[name]["dimensions"]]
        for key in set(group_by) - {"instance_id"}:
            allowed |= {f"metric_{key}", f"metric__{key}"}
        for name in re.findall(r"\$\{([^}]+)\}", template.get("alert_name", "")):
            if name not in allowed:
                unreadable.append(f"{path.parent.relative_to(_ROOT)}: {template['name']} -> {name}")
    assert unreadable == []


def test_builtin_template_metrics_keep_instance_when_data_stops():
    """用 default 常数补缺时，数据消失后只剩不带实例标识的序列，扫描对不上实例。"""
    unlabeled = []
    for path, template in _templates():
        metrics = _collect_metrics(_load(path.with_name("metrics.json")), {})
        for name in _metric_names(template):
            if re.search(r"\bdefault\s+[\d.]", metrics[name]["query"]):
                unlabeled.append(f"{path.parent.relative_to(_ROOT)}: {template['name']} -> {name}")
    assert unlabeled == []


def _formula_paths():
    return sorted({path for path, template in _templates() if _is_formula(template)})


def _catalog(path):
    document = _documents(path)[0]
    monitor_object = MonitorObject.objects.create(name=document["object"], instance_id_keys=["instance_id"])
    plugin = MonitorPlugin.objects.create(name=document["plugin"], collector="Telegraf")
    plugin.monitor_object.add(monitor_object)
    metric_group = MetricGroup.objects.create(monitor_object=monitor_object, monitor_plugin=plugin, name="base")
    for item in _collect_metrics(_load(path.with_name("metrics.json")), {}).values():
        Metric.objects.create(
            monitor_object=monitor_object,
            monitor_plugin=plugin,
            metric_group=metric_group,
            name=item["name"],
            query=item["query"],
            data_type=item["data_type"],
            unit=item["unit"],
            dimensions=item["dimensions"],
            instance_id_keys=item["instance_id_keys"],
        )
    return document, monitor_object, plugin


@pytest.mark.django_db
@pytest.mark.parametrize("path", _formula_paths(), ids=lambda path: path.parent.name)
def test_formula_templates_issue_policies_that_compile(path):
    document, monitor_object, plugin = _catalog(path)
    PolicyService.sync_builtin_policy_templates([document])
    group = PolicyGroupService.create_from_templates(
        organization=1,
        monitor_object=monitor_object,
        name="默认策略",
        templates=list(PolicyTemplate.objects.filter(monitor_object=monitor_object, plugin=plugin)),
    )
    policies = {rule.name: rule.policy for rule in group.rules.select_related("policy")}
    assert set(policies) == {template["name"] for template in document["templates"]}

    for template in filter(_is_formula, document["templates"]):
        policy = policies[template["name"]]
        assert policy.threshold == template["threshold"]
        assert policy.algorithm == template["algorithm"]
        assert policy.group_by == template["group_by"]
        assert policy.metric_unit == template["metric_unit"]
        service = MetricQueryService(policy, {})
        service.set_monitor_obj_instance_key()
        query = service._build_policy_query(service.format_pmq(), "5m")
        assert query.startswith(template["algorithm"])
        assert "__$labels__" not in query
        for name in _metric_names(template):
            metric = Metric.objects.get(monitor_plugin=plugin, name=name)
            assert metric.query.split("{")[0] in query


@pytest.mark.django_db
def test_existing_group_keeps_old_values_after_templates_change():
    path = _ROOT / "Telegraf" / "database" / "redis" / "policy.json"
    document, monitor_object, plugin = _catalog(path)
    old_threshold = [{"level": "warning", "value": 1.2, "method": ">="}]
    changed = {**next(item for item in document["templates"] if item["name"] == "内存碎片过高"), "threshold": old_threshold}
    removed = {**changed, "name": "操作吞吐突增"}
    PolicyService.sync_builtin_policy_templates([{**document, "templates": [changed, removed]}])
    group = PolicyGroupService.create_from_templates(
        organization=1,
        monitor_object=monitor_object,
        name="默认策略",
        templates=list(PolicyTemplate.objects.filter(monitor_object=monitor_object, plugin=plugin)),
    )

    PolicyService.sync_builtin_policy_templates([document])

    assert not PolicyTemplate.objects.filter(plugin=plugin, name="操作吞吐突增").exists()
    policies = {rule.name: rule.policy for rule in group.rules.select_related("policy")}
    assert set(policies) == {"内存碎片过高", "操作吞吐突增"}
    assert all(policy.threshold == old_threshold for policy in policies.values())
