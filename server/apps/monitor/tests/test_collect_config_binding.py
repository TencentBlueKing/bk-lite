"""采集更新只找回归属明确的节点配置，不扩大到其他实例。"""

from types import SimpleNamespace

import pytest

from apps.monitor.models import CollectConfig, MonitorInstance, MonitorObject, MonitorPlugin, MonitorPluginConfigTemplate
from apps.monitor.services.collect_config_update import CollectConfigUpdateService as Update
from apps.node_mgmt.models import ChildConfig, CloudRegion, Collector, CollectorConfiguration, Node, NodeCollectorConfiguration

pytestmark = pytest.mark.django_db


@pytest.fixture
def instance():
    obj = MonitorObject.objects.create(name="Host", display_name="主机", instance_id_keys=["instance_id"], default_metric="up")
    return MonitorInstance.objects.create(id="instance-1", name="test", monitor_object=obj)


@pytest.fixture
def base():
    region = CloudRegion.objects.create(name="test")
    collector = Collector.objects.create(id="agent", name="Telegraf", node_operating_system="linux", cpu_architecture="x86_64")
    return CollectorConfiguration.objects.create(id="base", name="base", collector=collector, cloud_region=region)


def bind(base, node_id):
    node = Node.objects.create(id=node_id, name=node_id, ip="192.0.2.1", operating_system="linux", cloud_region=base.cloud_region)
    NodeCollectorConfiguration.objects.create(node=node, collector_config=base)


def child(base, child_id, tagged_id):
    return ChildConfig.objects.create(
        id=child_id, collector_config=base, config_type="cpu", collect_type="metric", content=f'instance_id = "{tagged_id}"'
    )


def test_first_bound_node_respects_config_and_binding_order(instance, base):
    other = CollectorConfiguration.objects.create(id="other", name="other", collector=base.collector, cloud_region=base.cloud_region)
    bind(other, "older")
    bind(base, "z")
    bind(base, "a")
    child(base, "child", instance.id)
    configs = [
        SimpleNamespace(id="missing", is_child=True, monitor_instance=instance),
        SimpleNamespace(id="child", is_child=True),
        SimpleNamespace(id=other.id, is_child=False),
    ]

    assert Update._node_id_for_configs(configs) == "z"
    assert Update._node_id_for_configs(configs[2:]) == "older"
    assert Update._node_id_for_configs(configs[:1]) == ""
    instance.node_id = "direct"
    assert Update._node_id_for_configs(configs) == "direct"


def test_instance_nodes_include_bindings_but_require_exact_tags_for_unowned_rows(instance, base):
    instance.node_id = "direct"
    bind(base, "assigned")
    other = CollectorConfiguration.objects.create(id="other", name="other", collector=base.collector, cloud_region=base.cloud_region)
    bind(other, "tagged")
    child(base, "bound", "unused")
    CollectConfig.objects.create(id="bound", monitor_instance=instance, is_child=True)
    child(other, "partial", instance.id + "23")

    assert set(Update._instance_node_ids(instance.id, instance)) == {"direct", "assigned"}
    child(other, "exact", instance.id)
    assert set(Update._instance_node_ids(instance.id, instance)) == {"direct", "assigned", "tagged"}


def test_tagged_plugin_lookup_reads_children_once_per_call_and_sees_later_changes(instance, base, monkeypatch):
    from apps.module_link import collect_config_bindings

    plugin = MonitorPlugin.objects.create(name="cpu", collector=base.collector.name, collect_type="metric")
    MonitorPluginConfigTemplate.objects.create(plugin=plugin, type="cpu", config_type="child")
    bind(base, "bound")
    candidate_rows = collect_config_bindings.child_template_candidates
    calls = []

    def counted_candidates(marker):
        calls.append(marker)
        return candidate_rows(marker)

    monkeypatch.setattr(collect_config_bindings, "child_template_candidates", counted_candidates)
    assert Update._plugins_tagged_on_instances([instance.id]) == []
    child(base, "tagged", instance.id)
    assert Update._plugins_tagged_on_instances([instance.id]) == [plugin]
    assert calls == [instance.id, instance.id]


def test_recover_only_unowned_child_and_base_once(instance, base):
    plugin = MonitorPlugin.objects.create(name="cpu", collector=base.collector.name, collect_type="metric")
    MonitorPluginConfigTemplate.objects.create(plugin=plugin, type="cpu", config_type="child", file_type="toml")
    MonitorPluginConfigTemplate.objects.create(plugin=plugin, type="agent", config_type="base", file_type="yaml")
    base.config_template = f'instance_id = "{instance.id}"'
    base.save()
    child(base, "partial", instance.id + "23")
    child(base, "child", instance.id)
    child(base, "taken", instance.id)
    other = MonitorInstance.objects.create(id="owner", name="owner", monitor_object=instance.monitor_object)
    CollectConfig.objects.create(id="taken", monitor_instance=other, is_child=True, content_hand_edited=True)

    assert Update._plugins_tagged_on_instances([instance.id]) == [plugin]
    rows = Update._adopt_tagged_rows(instance.id, plugin)
    assert [(row.id, row.collector, row.is_child, row.config_type, row.file_type) for row in rows] == [
        ("child", "Telegraf", True, "cpu", "toml"),
        ("base", "Telegraf", False, "agent", "yaml"),
    ]
    assert all(row.monitor_plugin == plugin and row.monitor_instance == instance and not row.content_hand_edited for row in rows)
    assert Update._adopt_tagged_rows(instance.id, plugin) == []
    assert Update._plugins_tagged_on_instances([instance.id]) == []
    assert CollectConfig.objects.filter(id="taken", monitor_instance=other, content_hand_edited=True).exists()
    assert not CollectConfig.objects.filter(id="partial").exists()


def test_recover_process_before_tagged_bases_and_skip_overlapping_evidence(instance, base):
    plugin = MonitorPlugin.objects.create(name="cpu", collector=base.collector.name, collect_type="metric")
    MonitorPluginConfigTemplate.objects.create(plugin=plugin, type="agent", config_type="base", file_type="yaml")
    instance.ip = "192.0.2.8"
    instance.node_id = "bound"
    instance.save()
    bind(base, instance.node_id)
    base.env_config = {"HOST": instance.ip}
    base.config_template = f'instance_id = "{instance.id}"'
    base.save()
    alternate = Collector.objects.create(id="alternate", name=plugin.name, node_operating_system="linux", cpu_architecture="x86_64")
    CollectorConfiguration.objects.create(
        id="extra", name="extra", collector=alternate, cloud_region=base.cloud_region, config_template=base.config_template
    )
    CollectorConfiguration.objects.create(
        id="partial", name="partial", collector=base.collector, cloud_region=base.cloud_region, config_template=f'instance_id = "{instance.id}2"'
    )

    assert Update._plugins_tagged_on_instances([instance.id]) == [plugin]
    rows = Update._adopt_tagged_rows(instance.id, plugin)
    assert [row.id for row in rows] == ["base", "extra"]
    assert all(row.monitor_instance == instance and not row.is_child for row in rows)


def test_recovery_ignores_ambiguous_plugins_and_base_templates(instance, base):
    plugin = MonitorPlugin.objects.create(name="cpu", collector=base.collector.name, collect_type="metric")
    other = MonitorPlugin.objects.create(name="other", collector=base.collector.name, collect_type="metric")
    for candidate in (plugin, other):
        MonitorPluginConfigTemplate.objects.create(plugin=candidate, type="cpu", config_type="child")
    for name in ("main", "alternate"):
        MonitorPluginConfigTemplate.objects.create(plugin=plugin, type=name, config_type="base")
    child(base, "child", instance.id)
    base.config_template = f'instance_id = "{instance.id}"'
    base.save()

    assert Update._plugins_tagged_on_instances([instance.id]) == []
    assert Update._adopt_tagged_rows(instance.id, plugin) == []
    assert not CollectConfig.objects.filter(monitor_instance=instance).exists()


@pytest.fixture
def source(instance, base):
    base.collector.execute_parameters = "--host=$HOST --port=$PORT"
    base.collector.save()
    base.env_config = {"HOST": "192.0.2.8", "PORT": "9200"}
    base.save()
    bind(base, "bound")
    plugin = MonitorPlugin.objects.create(name="cpu", collector=base.collector.name, collect_type="metric")
    MonitorPluginConfigTemplate.objects.create(plugin=plugin, type="cpu", config_type="child")
    return SimpleNamespace(monitor_instance=instance, monitor_plugin=plugin, monitor_plugin_id=plugin.pk, collect_type="metric")


def process_ids(source, env=None, nodes=("bound",)):
    from apps.monitor.services.collect_config_rerender import match_process_configurations

    targets = match_process_configurations(source, nodes, [" Telegraf "], [("sample", env or {})])
    return [target["id"] for target in targets]


def test_redispatch_matches_only_unambiguous_process_on_selected_nodes(source, base):
    assert process_ids(source, base.env_config, nodes=[]) == []
    assert process_ids(source, base.env_config, nodes=["other"]) == []
    assert process_ids(source, {"HOST": "192.0.2.8"}) == []
    assert process_ids(source, {"ENV_PORT__sample": 9200}) == [base.id]
    child(base, "other", source.monitor_instance.id + "23")
    assert process_ids(source, base.env_config) == []
    child(base, "mine", source.monitor_instance.id)
    assert process_ids(source, base.env_config) == []

    CollectConfig.objects.create(id=base.id, monitor_instance=source.monitor_instance, monitor_plugin=source.monitor_plugin, is_child=False)
    assert process_ids(source, {"PORT": "conflicting"}) == [base.id]


def test_foreign_children_reserve_process_only_for_the_same_plugin_type(source, base):
    alternate = Collector.objects.create(id="receiver", name="Other", node_operating_system="linux", cpu_architecture="x86_64")
    other = CollectorConfiguration.objects.create(id="other", name="other", collector=alternate, cloud_region=base.cloud_region)
    other.nodes.add(Node.objects.get(pk="bound"))
    row = child(other, "foreign", "elsewhere")
    row.env_config = {"PORT": 9200}
    row.save()
    assert process_ids(source, base.env_config) == []
    row.config_type = "different"
    row.save()
    assert process_ids(source, base.env_config) == [base.id]


def test_missing_child_preserves_ownership_even_when_tag_matches(source, base):
    template = MonitorPluginConfigTemplate.objects.get(plugin=source.monitor_plugin)
    child(base, "restored", source.monitor_instance.id)
    assert Update._resolve_missing_child_id(source, template, "bound") == ("restored", "adopt")
    other = MonitorInstance.objects.create(id="other", name="owner", monitor_object=source.monitor_instance.monitor_object)
    CollectConfig.objects.create(id="restored", monitor_instance=other, monitor_plugin=source.monitor_plugin, is_child=True)
    assert Update._resolve_missing_child_id(source, template, "bound") == (None, "blocked")
    assert Update._resolve_missing_child_id(source, template, "") == (None, "blocked")


def test_launch_arguments_follow_template_identifier_order_and_escaping():
    from apps.monitor.services.collect_config_rerender import parse_execute_placeholders

    args = "cmd --host=$HOST --port=${PORT} $HOST $$IGNORE $$$include $1bad ${bad.name} ${_a0}"
    assert parse_execute_placeholders(args) == ["HOST", "PORT", "include", "_a0"]
    assert parse_execute_placeholders(None) == []
