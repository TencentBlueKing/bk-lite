import json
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
