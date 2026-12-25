import pytest

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.monitor.models import CollectConfig, MonitorInstance, MonitorObject, MonitorPlugin
from apps.monitor.services.host_deployment import HostDeploymentStatus
from apps.monitor.services.node_mgmt import InstanceConfigService
from apps.node_mgmt.models import ChildConfig, CloudRegion, Collector, CollectorConfiguration, Node
from apps.rpc.node_mgmt import NodeMgmt


class FakeNodeMgmt:
    def __init__(self, assignments, *, deleted=None):
        self.assignments = assignments
        self.calls = []
        self.deleted = deleted if deleted is not None else []

    def get_child_config_assignments(self, node_ids, collector, collect_type):
        self.calls.append((list(node_ids), collector, collect_type))
        allowed = set(node_ids)
        return [item for item in self.assignments if item["node_id"] in allowed]

    def delete_child_configs(self, ids):
        self.deleted.append(list(ids))


def _create_host_topology(child_id="host-deployment-child"):
    region = CloudRegion.objects.create(name="host-deployment-region")
    collector = Collector.objects.create(
        id="host-deployment-telegraf",
        name="Telegraf",
        service_type="svc",
        node_operating_system="linux",
        executable_path="/bin/telegraf",
        execute_parameters="-c",
    )
    node = Node.objects.create(
        id="host-deployment-node",
        name="host-deployment-node",
        ip="10.0.0.1",
        operating_system="linux",
        collector_configuration_directory="/etc/telegraf",
        cloud_region=region,
    )
    config = CollectorConfiguration.objects.create(
        name="host-deployment-config",
        collector=collector,
        cloud_region=region,
    )
    config.nodes.add(node)
    ChildConfig.objects.create(
        id=child_id,
        collect_type="host",
        config_type="cpu",
        content="[[inputs.cpu]]",
        collector_config=config,
    )
    return node, child_id


def _create_live_collect_config(child_id, *, object_name="Host", config_type="cpu", is_deleted=False, instance_id=None):
    monitor_object, _ = MonitorObject.objects.get_or_create(name=object_name, defaults={"level": "base"})
    instance = MonitorInstance.objects.create(
        id=instance_id or f"('{object_name.lower()}-deployment-instance',)",
        name=f"{object_name.lower()}-deployment-instance",
        monitor_object=monitor_object,
        is_deleted=is_deleted,
    )
    CollectConfig.objects.create(
        id=child_id,
        monitor_instance=instance,
        collector="Telegraf",
        collect_type="host",
        config_type=config_type,
        file_type="toml",
        is_child=True,
    )
    return instance


@pytest.mark.django_db
def test_registry_returns_configured_host_monitoring_nodes():
    live = _create_live_collect_config("child-2")
    node_mgmt = FakeNodeMgmt(
        [
            {"id": "child-2", "node_id": "node-2"},
            {"id": "child-2", "node_id": "node-2"},
            {"id": "orphan-1", "node_id": "node-1"},
        ]
    )
    deployment_status = HostDeploymentStatus(node_mgmt=node_mgmt)

    configured_node_ids = deployment_status.get_configured_node_ids(["node-2", "node-1", "node-1", ""])

    assert live.is_deleted is False
    assert configured_node_ids == {"node-2"}
    assert node_mgmt.calls == [(["node-2", "node-1"], "Telegraf", "host")]


@pytest.mark.django_db
def test_registry_uses_live_collect_config_as_deployment_fact():
    node, child_id = _create_host_topology()
    _create_live_collect_config(child_id)

    configured_node_ids = HostDeploymentStatus(node_mgmt=NodeMgmt(is_local_client=True)).get_configured_node_ids([node.id])

    assert configured_node_ids == {node.id}


@pytest.mark.django_db
def test_registry_ignores_orphan_child_config_without_collect_config():
    node, _child_id = _create_host_topology()

    configured_node_ids = HostDeploymentStatus(node_mgmt=NodeMgmt(is_local_client=True)).get_configured_node_ids([node.id])

    assert configured_node_ids == set()


@pytest.mark.django_db
def test_registry_ignores_child_config_when_monitor_instance_deleted():
    node, child_id = _create_host_topology()
    _create_live_collect_config(child_id, is_deleted=True)

    configured_node_ids = HostDeploymentStatus(node_mgmt=NodeMgmt(is_local_client=True)).get_configured_node_ids([node.id])

    assert configured_node_ids == set()


@pytest.mark.django_db
def test_release_unbound_child_configs_deletes_orphans_only():
    _create_live_collect_config("child-live")
    _create_live_collect_config(
        "child-process",
        object_name="Process",
        config_type="procstat",
        instance_id="('process-deployment-instance',)",
    )
    node_mgmt = FakeNodeMgmt(
        [
            {"id": "child-live", "node_id": "node-2"},
            {"id": "child-process", "node_id": "node-1"},
            {"id": "child-orphan", "node_id": "node-1"},
        ]
    )
    deployment_status = HostDeploymentStatus(node_mgmt=node_mgmt)

    released = deployment_status.release_unbound_child_configs(["node-1", "node-2"])

    assert released == ["child-orphan"]
    assert node_mgmt.deleted == [["child-orphan"]]
    assert deployment_status.get_configured_node_ids(["node-1", "node-2"]) == {"node-2"}


@pytest.mark.django_db
def test_release_unbound_keeps_child_of_soft_deleted_instance():
    _create_live_collect_config("child-retired", is_deleted=True, instance_id="('retired-host',)")
    node_mgmt = FakeNodeMgmt([{"id": "child-retired", "node_id": "node-1"}, {"id": "child-orphan", "node_id": "node-1"}])

    released = HostDeploymentStatus(node_mgmt=node_mgmt).release_unbound_child_configs(["node-1"])

    assert released == ["child-orphan"]
    assert node_mgmt.deleted == [["child-orphan"]]


@pytest.mark.django_db
def test_registry_ignores_process_host_child_config_on_same_node():
    node, child_id = _create_host_topology(child_id="host-process-procstat")
    _create_live_collect_config(
        child_id,
        object_name="Process",
        config_type="procstat",
        instance_id="('process-procstat-instance',)",
    )

    configured_node_ids = HostDeploymentStatus(node_mgmt=NodeMgmt(is_local_client=True)).get_configured_node_ids([node.id])

    assert configured_node_ids == set()


@pytest.mark.django_db
def test_host_onboarding_rejects_node_with_deployed_monitoring(mocker):
    host = MonitorObject.objects.create(name="Host", level="base")
    mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.get_configured_node_ids",
        return_value={"node-1"},
    )

    with pytest.raises(BaseAppException, match="已接入主机监控"):
        InstanceConfigService.create_monitor_instance_by_node_mgmt(
            {
                "monitor_object_id": host.id,
                "collector": "Telegraf",
                "collect_type": "host",
                "configs": [],
                "instances": [
                    {
                        "instance_id": "host-1",
                        "instance_name": "host-1",
                        "node_ids": ["node-1"],
                        "group_ids": [1],
                    }
                ],
            }
        )


@pytest.mark.django_db
def test_host_onboarding_rejects_existing_instance_with_different_metric_type(mocker):
    host = MonitorObject.objects.create(name="Host", level="base")
    instance = MonitorInstance.objects.create(id="('host-1',)", name="host-1", monitor_object=host)
    CollectConfig.objects.create(
        id="host-cpu-config",
        monitor_instance=instance,
        collector="Telegraf",
        collect_type="host",
        config_type="cpu",
        file_type="toml",
        is_child=True,
    )
    mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.get_configured_node_ids",
        return_value=set(),
    )
    mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.release_unbound_child_configs",
        return_value=[],
    )

    with pytest.raises(BaseAppException, match="已存在主机监控配置"):
        InstanceConfigService.create_monitor_instance_by_node_mgmt(
            {
                "monitor_object_id": host.id,
                "collector": "Telegraf",
                "collect_type": "host",
                "configs": [{"type": "gpu"}],
                "instances": [
                    {
                        "instance_id": "host-1",
                        "instance_name": "host-1",
                        "node_ids": ["node-1"],
                        "group_ids": [1],
                    }
                ],
            }
        )


@pytest.mark.django_db
def test_local_host_onboarding_persists_selected_node_ip_as_instance_fact(mocker):
    host = MonitorObject.objects.create(name="Host", level="base")
    plugin = MonitorPlugin.objects.create(
        name="Host Fact Contract",
        collector="Telegraf",
        collect_type="host",
        instance_fact_bindings=[
            {
                "fact": "asset.ip",
                "value_type": "ip",
                "resolver": "selected_node",
                "options": {"selection_field": "node_ids", "node_field": "ip", "required": True},
            }
        ],
    )
    plugin.monitor_object.add(host)
    node_mgmt = mocker.patch("apps.monitor.services.node_mgmt.NodeMgmt")
    node_mgmt.return_value.get_nodes_by_ids.return_value = [
        {
            "id": "node-1",
            "name": "fusion-collector",
            "ip": "10.0.41.149",
        }
    ]
    mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.get_configured_node_ids",
        return_value=set(),
    )
    release = mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.release_unbound_child_configs",
        return_value=[],
    )
    mocker.patch("apps.monitor.services.node_mgmt.Controller").return_value.controller.return_value = None

    InstanceConfigService.create_monitor_instance_by_node_mgmt(
        {
            "monitor_object_id": host.id,
            "monitor_plugin_id": plugin.id,
            "collector": "Telegraf",
            "collect_type": "host",
            "configs": [],
            "instances": [
                {
                    "instance_id": "host-1",
                    "instance_name": "fusion-collector",
                    "node_ids": ["node-1"],
                    "group_ids": [1],
                }
            ],
        }
    )

    instance = MonitorInstance.objects.get(id="('host-1',)")
    assert instance.summary_facts["asset.ip"] == "10.0.41.149"
    assert instance.summary_facts["_sources"]["asset.ip"] == {"Host Fact Contract": "10.0.41.149"}
    release.assert_called_once_with(["node-1"])


def _allow_node_org(monkeypatch, org_ids=(1,)):
    class _SystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            return {"result": True, "data": list(org_ids)}

    monkeypatch.setattr("apps.node_mgmt.services.node.SystemMgmt", _SystemMgmt)
    monkeypatch.setattr(
        "apps.node_mgmt.services.node.get_node_data_permission",
        lambda *args, **kwargs: {"team": list(org_ids), "instance": []},
    )


def _local_node_mgmt(monkeypatch):
    from apps.rpc.node_mgmt import NodeMgmt

    class _LocalNodeMgmt(NodeMgmt):
        def __init__(self, is_local_client=False):
            super().__init__(is_local_client=True)

    monkeypatch.setattr("apps.monitor.services.node_mgmt.NodeMgmt", _LocalNodeMgmt)


def _onboarding_actor(org_id=1):
    return {
        "username": "admin",
        "domain": "domain.com",
        "current_team": org_id,
        "include_children": False,
        "is_superuser": True,
        "data_team_ids": [org_id],
    }


def _mock_host_deployment_gate(mocker):
    mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.get_configured_node_ids",
        return_value=set(),
    )
    mocker.patch(
        "apps.monitor.services.node_mgmt.HostDeploymentStatus.release_unbound_child_configs",
        return_value=[],
    )


@pytest.mark.django_db
def test_host_onboarding_reattaches_same_ip_when_host_configs_are_removed(monkeypatch, mocker):
    from apps.node_mgmt.models import Node, NodeOrganization
    from apps.node_mgmt.models.sidecar import NodeCollectorConfiguration

    host = MonitorObject.objects.create(name="Host", level="base")
    old_node, child_id = _create_host_topology(child_id="parked-host-cpu")
    target = Node.objects.create(
        id="host-parked-target",
        name="host-parked-target",
        ip="10.0.0.2",
        operating_system="linux",
        collector_configuration_directory="/etc/telegraf",
        cloud_region=old_node.cloud_region,
    )
    NodeOrganization.objects.create(node=target, organization=1)
    instance = _create_live_collect_config(child_id, instance_id="('host-parked',)")
    CollectConfig.objects.filter(id=child_id).update(
        executor_node_removed=True,
        executor_node_id="old-node",
        executor_node_name="old-node",
    )
    _allow_node_org(monkeypatch)
    _local_node_mgmt(monkeypatch)
    _mock_host_deployment_gate(mocker)

    result = InstanceConfigService.create_monitor_instance_by_node_mgmt(
        {
            "monitor_object_id": host.id,
            "collector": "Telegraf",
            "collect_type": "host",
            "configs": [{"type": "cpu"}],
            "instances": [
                {
                    "instance_id": "host-parked",
                    "instance_name": "host-parked",
                    "node_ids": [target.id],
                    "group_ids": [1],
                }
            ],
        },
        actor_context=_onboarding_actor(),
    )

    instance.refresh_from_db()
    config = CollectConfig.objects.get(id=child_id)
    assert list(result) == ["('host-parked',)"]
    assert MonitorInstance.objects.filter(id=instance.id).count() == 1
    assert instance.is_deleted is False
    assert instance.node_id == target.id
    assert config.executor_node_removed is False
    assert config.executor_node_id == ""
    assert config.executor_node_name == ""
    assert NodeCollectorConfiguration.objects.filter(
        node_id=target.id,
        collector_config__childconfig__id=child_id,
    ).exists()


@pytest.mark.django_db
def test_host_onboarding_rejects_removed_host_on_node_outside_org(monkeypatch, mocker):
    from apps.node_mgmt.models import NodeOrganization

    host = MonitorObject.objects.create(name="Host", level="base")
    node, child_id = _create_host_topology(child_id="outside-host-cpu")
    NodeOrganization.objects.create(node=node, organization=2)
    instance = _create_live_collect_config(child_id, instance_id="('host-outside',)")
    CollectConfig.objects.filter(id=child_id).update(executor_node_removed=True, executor_node_id="old-node")
    _allow_node_org(monkeypatch, (1,))
    _local_node_mgmt(monkeypatch)
    _mock_host_deployment_gate(mocker)

    with pytest.raises(BaseAppException, match="无权限|采集节点不存在"):
        InstanceConfigService.create_monitor_instance_by_node_mgmt(
            {
                "monitor_object_id": host.id,
                "collector": "Telegraf",
                "collect_type": "host",
                "configs": [{"type": "cpu"}],
                "instances": [
                    {
                        "instance_id": "host-outside",
                        "instance_name": "host-outside",
                        "node_ids": [node.id],
                        "group_ids": [1],
                    }
                ],
            },
            actor_context=_onboarding_actor(1),
        )

    instance.refresh_from_db()
    config = CollectConfig.objects.get(id=child_id)
    assert instance.is_deleted is False
    assert config.executor_node_removed is True
    assert CollectConfig.objects.filter(id=child_id).count() == 1


@pytest.mark.django_db
def test_host_onboarding_still_rejects_when_only_some_host_configs_are_removed(mocker):
    host = MonitorObject.objects.create(name="Host", level="base")
    instance = MonitorInstance.objects.create(id="('host-partial',)", name="host-partial", monitor_object=host)
    CollectConfig.objects.create(
        id="partial-cpu",
        monitor_instance=instance,
        collector="Telegraf",
        collect_type="host",
        config_type="cpu",
        file_type="toml",
        is_child=True,
        executor_node_removed=True,
    )
    CollectConfig.objects.create(
        id="partial-mem",
        monitor_instance=instance,
        collector="Telegraf",
        collect_type="host",
        config_type="mem",
        file_type="toml",
        is_child=True,
        executor_node_removed=False,
    )
    _mock_host_deployment_gate(mocker)

    with pytest.raises(BaseAppException, match="已存在主机监控配置"):
        InstanceConfigService.create_monitor_instance_by_node_mgmt(
            {
                "monitor_object_id": host.id,
                "collector": "Telegraf",
                "collect_type": "host",
                "configs": [{"type": "gpu"}],
                "instances": [
                    {
                        "instance_id": "host-partial",
                        "instance_name": "host-partial",
                        "node_ids": ["node-1"],
                        "group_ids": [1],
                    }
                ],
            }
        )

    assert MonitorInstance.objects.filter(id=instance.id, is_deleted=False).exists()
    assert CollectConfig.objects.filter(id__in=["partial-cpu", "partial-mem"]).count() == 2


@pytest.mark.django_db
def test_host_uses_first_address_but_placeholder_requires_one_distinct_ip():
    from apps.monitor.services.monitor_instance import fill_missing_host_container_asset_ips, present_list_asset_ips

    node, child_id = _create_host_topology()
    instance = _create_live_collect_config(child_id)
    config = ChildConfig.objects.get(pk=child_id).collector_config
    extra = Node.objects.create(id="second", ip="10.0.0.2", cloud_region=node.cloud_region)
    config.nodes.add(extra)
    items = [
        {"instance_id": instance.pk, "summary_facts": {"os": "linux"}},
        {"instance_id": instance.pk, "summary_facts": {"asset.ip": "127.0.0.1"}},
    ]
    fill_missing_host_container_asset_ips(items, "Host")
    present_list_asset_ips(items, "Host")
    assert items[0]["summary_facts"] == {"os": "linux", "asset.ip": node.ip}
    assert items[1]["summary_facts"]["asset.ip"] == "127.0.0.1"

    Node.objects.filter(pk=extra.pk).update(ip=node.ip)
    present_list_asset_ips(items, "Host")
    assert items[1]["summary_facts"]["asset.ip"] == node.ip
    instance.refresh_from_db()
    assert not instance.summary_facts


@pytest.mark.django_db
def test_address_lookup_keeps_child_order():
    from apps.module_link.collector_addresses import instance_addresses

    node, child_id = _create_host_topology("shared")
    parent = ChildConfig.objects.get(pk=child_id).collector_config
    earlier = Node.objects.create(id="a", ip="10.0.0.2", cloud_region=node.cloud_region)
    parent.nodes.add(earlier)
    configs = [(child_id, "child", True)]

    assert list(instance_addresses(configs, ordered=True)) == [
        ("child", "10.0.0.2"),
        ("child", "10.0.0.1"),
    ]
    assert set(instance_addresses(configs)) == {
        ("child", "10.0.0.1"),
        ("child", "10.0.0.2"),
    }


@pytest.mark.django_db
def test_container_falls_back_to_proxy_for_missing_host_ip():
    from apps.monitor.services.monitor_instance import fill_missing_host_container_asset_ips

    node, child_id = _create_host_topology()
    instance = _create_live_collect_config(child_id)
    CloudRegion.objects.filter(pk=node.cloud_region_id).update(proxy_address="https://10.0.0.8:8443")
    Node.objects.filter(pk=node.id).update(node_type="container", ip="collector.internal")
    items = [{"instance_id": instance.pk}]
    fill_missing_host_container_asset_ips(items, "Mysql")
    assert "summary_facts" not in items[0]
    fill_missing_host_container_asset_ips(items, "Host")
    assert items[0]["summary_facts"] == {"asset.ip": "10.0.0.8"}


@pytest.mark.django_db
def test_jvm_template_supplies_display_ip_only_for_valid_addresses():
    from apps.monitor.services.monitor_instance import present_list_asset_ips

    _, child_id = _create_host_topology()
    config = ChildConfig.objects.get(pk=child_id).collector_config
    instance = _create_live_collect_config(config.pk, object_name="JVM")
    CollectConfig.objects.filter(pk=config.pk).update(is_child=False, file_type="yaml")
    for address, expected in (("10.0.0.9", "10.0.0.9"), ("domain", None)):
        CollectorConfiguration.objects.filter(pk=config.pk).update(config_template=f"jmxUrl: {address}:9090")
        items = [{"instance_id": instance.pk}]
        present_list_asset_ips(items, "JVM")
        assert items[0].get("summary_facts", {}).get("asset.ip") == expected


@pytest.mark.django_db
@pytest.mark.parametrize(("stored", "expected"), [(" Windows ", "windows"), ("LINUX", "linux"), ("other", "")])
def test_bound_node_os_matches_host_dashboard_and_template(stored, expected):
    from pathlib import Path

    from apps.monitor.services.monitor_object import MonitorObjectService
    from apps.monitor.utils.plugin_controller import Controller, operating_system_by_node_ids, resolve_operating_system

    node, _ = _create_host_topology()
    Node.objects.filter(pk=node.pk).update(operating_system=stored)
    assert operating_system_by_node_ids([node.pk, node.pk, "missing", None]) == ({node.pk: expected} if expected else {})
    assert resolve_operating_system({"node_id": node.pk}) == expected
    assert resolve_operating_system({"node_id": node.pk, "operating_system": " LINUX "}) == "linux"
    items = [{"node_id": node.pk}, {"node_id": node.pk, "operating_system": "linux"}, {"node_id": "missing"}]
    MonitorObjectService._attach_operating_system(items)
    assert [item["operating_system"] for item in items] == [expected, "linux", ""]

    template = Path(__file__).parents[1] / "support-files/plugins/Telegraf/host/os/mem.child.toml.j2"
    context = {"node_id": node.pk, "instance_id": "('host',)", "interval": "60", "instance_type": "host"}
    rendered = Controller({}).render_template(template.read_text(), context)
    assert "[[inputs.mem]]" in rendered
    assert ("[[processors.starlark]]" in rendered) == (expected == "windows")
