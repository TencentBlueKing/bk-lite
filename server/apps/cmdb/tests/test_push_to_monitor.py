"""CMDB → 监控显式推送：无级联、ID 归并、回声忽略。"""

import pytest

from apps.cmdb.services.module_push import CmdbToMonitorPushService
from apps.monitor.models import MonitorInstance, MonitorObject, MonitorPlugin, MonitorPluginConfigTemplate
from apps.monitor.services.module_ingest import DEFAULT_HOST_COLLECT_MODULES, MonitorModuleIngestService

INST_UUID = "63e4a531-b6bb-43cc-9eae-8eb8a09f795e"


@pytest.fixture
def host_object(db):
    return MonitorObject.objects.create(name="Host", display_name="主机", level="base")


@pytest.fixture
def host_plugin(host_object):
    plugin = MonitorPlugin.objects.create(
        name="Host",
        collector="Telegraf",
        collect_type="host",
    )
    plugin.monitor_object.add(host_object)
    for module in DEFAULT_HOST_COLLECT_MODULES:
        MonitorPluginConfigTemplate.objects.create(
            plugin=plugin,
            type=module,
            config_type="child",
            file_type="toml",
            content="# test",
        )
    return plugin


def _cmdb_instance(**overrides):
    base = {
        "_id": 42,
        "inst_uuid": INST_UUID,
        "model_id": "host",
        "inst_name": "host-from-cmdb",
        "ip_addr": "10.0.0.42",
        "cloud": 1,
        "organization": [1],
        "os_type": "linux",
        "node_id": None,
    }
    base.update(overrides)
    return base


@pytest.mark.django_db
def test_cmdb_ingest_create_hook_notifies_peers_without_creating_monitor_asset(mocker):
    """CMDB 主机创建钩子会通知监控，但无凭据时监控不得新建资产。"""
    monitor_ingest = mocker.patch("apps.cmdb.services.module_push.Monitor").return_value.ingest_from_source
    monitor_ingest.return_value = {
        "id": None,
        "created": False,
        "updated": False,
        "ignored": True,
    }
    node_ingest = mocker.patch("apps.node_mgmt.services.module_ingest.NodeModuleIngestService.ingest")
    node_ingest.return_value = {"id": "n1", "updated": True, "ignored": False}

    result = CmdbToMonitorPushService.best_effort_notify_on_host_create(
        {
            "_id": 88,
            "inst_uuid": INST_UUID,
            "model_id": "host",
            "inst_name": "h88",
            "ip_addr": "10.0.0.88",
            "cloud": 1,
            "organization": [1],
        },
        operator="alice",
        allowed_org_ids=[1],
    )
    assert monitor_ingest.call_count == 1
    envelope = monitor_ingest.call_args.kwargs
    assert envelope["link_ids"]["cmdb_id"] == INST_UUID
    assert envelope["link_ids"]["cmdb_id_aliases"] == ["88"]
    assert "credential" not in (envelope.get("raw") or {})
    assert node_ingest.call_count == 1
    assert result.get("node_id") == "n1"


@pytest.mark.django_db
def test_create_hook_probes_monitor_for_switch_without_notifying_node(mocker):
    monitor_ingest = mocker.patch("apps.cmdb.services.module_push.Monitor").return_value.ingest_from_source
    monitor_ingest.return_value = {"id": "('sw-1',)", "created": False, "ignored": False, "conflict": False}
    node_ingest = mocker.patch("apps.node_mgmt.services.module_ingest.NodeModuleIngestService.ingest")
    mocker.patch(
        "apps.cmdb.services.module_push.CmdbToMonitorPushService._backfill_monitor_id",
        side_effect=lambda instance, monitor_id, **kwargs: {**instance, "monitor_id": monitor_id},
    )

    result = CmdbToMonitorPushService.best_effort_notify_on_host_create(
        {
            "_id": 21,
            "inst_uuid": INST_UUID,
            "model_id": "switch",
            "inst_name": "sw-21",
            "ip_addr": "10.0.0.21",
            "organization": [1],
        },
        operator="alice",
        allowed_org_ids=[1],
    )
    assert node_ingest.call_count == 0
    assert monitor_ingest.call_count == 1
    assert monitor_ingest.call_args.kwargs["raw"]["model_id"] == "switch"
    assert result["monitor_id"] == "('sw-1',)"


@pytest.mark.django_db
def test_create_hook_skips_quietly_when_monitor_not_found(mocker):
    monitor_ingest = mocker.patch("apps.cmdb.services.module_push.Monitor").return_value.ingest_from_source
    monitor_ingest.return_value = {"id": None, "created": False, "ignored": True}
    node_ingest = mocker.patch("apps.node_mgmt.services.module_ingest.NodeModuleIngestService.ingest")
    backfill = mocker.patch("apps.cmdb.services.module_push.CmdbToMonitorPushService._backfill_monitor_id")

    result = CmdbToMonitorPushService.best_effort_notify_on_host_create(
        {
            "_id": 22,
            "inst_uuid": INST_UUID,
            "model_id": "mysql",
            "inst_name": "db-22",
            "ip_addr": "10.0.0.22",
            "organization": [1],
        },
        operator="alice",
        allowed_org_ids=[1],
    )
    assert node_ingest.call_count == 0
    assert monitor_ingest.call_count == 1
    backfill.assert_not_called()
    assert result.get("monitor_id") in (None, "")


@pytest.mark.django_db
@pytest.mark.parametrize("bound_cmdb_id", [None, "2ec535e2-88ae-4940-9ca7-12c88b07bf7c"], ids=["unbound", "other-ci"])
def test_explicit_push_with_node_id_merges_on_monitor(mocker, host_object, host_plugin, bound_cmdb_id):
    mocker.patch(
        "apps.cmdb.services.module_push.InstanceManage.query_entity_by_uuid",
        return_value=_cmdb_instance(node_id="n-shared"),
    )
    mocker.patch(
        "apps.cmdb.services.module_push.Monitor"
    ).return_value.ingest_from_source.side_effect = lambda **kwargs: MonitorModuleIngestService.ingest(kwargs)
    mocker.patch(
        "apps.monitor.services.node_mgmt.InstanceConfigService.create_monitor_instance_by_node_mgmt",
        return_value=None,
    )

    # 监控创建时会反向通知 CMDB。显式推送前是否已绑定，不能取决于外部图库的状态。
    mocker.patch(
        "apps.cmdb.services.module_ingest.CmdbModuleIngestService.ingest",
        return_value={"id": bound_cmdb_id, "ignored": bound_cmdb_id is None},
    )
    backfill = mocker.patch.object(
        CmdbToMonitorPushService,
        "_backfill_monitor_id",
        side_effect=lambda instance, monitor_id, **kwargs: {**instance, "monitor_id": monitor_id},
    )
    first = MonitorModuleIngestService.ingest(
        {
            "source_module": "node_mgmt",
            "source_id": "n-shared",
            "event_type": "upsert",
            "occurred_at": "2026-08-05T00:00:00Z",
            "raw": {
                "ip": "10.0.0.1",
                "name": "from-node",
                "cloud_region_id": 1,
                "organization_ids": [1],
            },
            "link_ids": {"node_id": "n-shared"},
            "allowed_org_ids": [1],
            "operator": "alice",
        }
    )

    assert first["created"] is True
    inst = MonitorInstance.objects.get(id=first["id"])
    assert inst.cmdb_id == bound_cmdb_id

    push = CmdbToMonitorPushService.push_instance(INST_UUID, actor_scope={"allowed_org_ids": [1], "operator": "alice"})
    monitor_result = push["monitor_result"]
    assert monitor_result["id"] == first["id"]
    assert MonitorInstance.objects.filter(is_deleted=False).count() == 1
    inst.refresh_from_db()
    assert inst.node_id == "n-shared"
    assert inst.name == "from-node"
    if bound_cmdb_id is not None:
        assert monitor_result["conflict"] == "link_conflict"
        assert monitor_result["claimed"] is False
        assert inst.cmdb_id == bound_cmdb_id
        backfill.assert_not_called()
        return
    assert monitor_result["claimed"] is True
    assert inst.cmdb_id == INST_UUID
    backfill.assert_called_once()
    assert backfill.call_args.args[1] == first["id"]


@pytest.mark.django_db
def test_explicit_push_without_node_id_uses_cmdb_id(mocker, host_object):
    """CMDB 无凭据推送：不新建资产；仅在已有 cmdb_id 关系时更新建链。"""
    mocker.patch(
        "apps.cmdb.services.module_push.InstanceManage.query_entity_by_uuid",
        return_value=_cmdb_instance(node_id=None),
    )
    mocker.patch(
        "apps.cmdb.services.module_push.Monitor"
    ).return_value.ingest_from_source.side_effect = lambda **kwargs: MonitorModuleIngestService.ingest(kwargs)

    # 无存量、无凭据 → 忽略创建
    first = CmdbToMonitorPushService.push_instance(INST_UUID, actor_scope={"allowed_org_ids": [1], "operator": "alice"})
    assert first["monitor_result"]["ignored"] is True
    assert first["monitor_result"]["id"] is None
    assert first["node_id"] is None
    assert first["link_status"] == "not_found"
    assert MonitorInstance.objects.filter(cmdb_id=INST_UUID).count() == 0

    # 先有同 IP+云区域的监控实例，再推 → 命中并认领 cmdb_id（无凭据不改名称）
    existing = MonitorInstance.objects.create(
        id="('cmdb-42',)",
        name="stock",
        monitor_object=host_object,
        ip="10.0.0.42",
        cloud_region_id=1,
    )
    second = CmdbToMonitorPushService.push_instance(INST_UUID, actor_scope={"allowed_org_ids": [1], "operator": "alice"})
    assert second["link_status"] == "ok"
    assert second["monitor_id"] == existing.id
    assert second["monitor_result"].get("claimed") is True
    assert second["monitor_result"]["id"] == existing.id
    assert MonitorInstance.objects.filter(cmdb_id=INST_UUID, is_deleted=False).count() == 1
    existing.refresh_from_db()
    assert existing.node_id is None
    assert existing.cmdb_id == INST_UUID
    assert existing.name == "stock"


@pytest.mark.django_db
def test_explicit_push_with_credential_creates(mocker, host_object):
    """特权入口 push_with_credential：经 Monitor.ingest_from_source 带凭据建远程资产。"""
    remote_plugin = MonitorPlugin.objects.create(
        name="Host Remote",
        collector="Telegraf",
        collect_type="http",
    )
    remote_plugin.monitor_object.add(host_object)
    MonitorPluginConfigTemplate.objects.create(
        plugin=remote_plugin,
        type="host",
        config_type="child",
        file_type="toml",
        content="# test",
    )
    node_mgmt = mocker.patch("apps.monitor.services.module_ingest.NodeMgmt")
    node_mgmt.return_value.node_list.return_value = {
        "count": 1,
        "nodes": [{"id": "container-1", "cloud_region_id": 1}],
    }

    def _fake_onboarding(payload, actor_context=None):
        MonitorInstance.objects.create(
            id="('1_os_10.0.0.42',)",
            name=payload["instances"][0]["instance_name"],
            monitor_object_id=payload["monitor_object_id"],
        )

    mocker.patch(
        "apps.monitor.services.node_mgmt.InstanceConfigService.create_monitor_instance_by_node_mgmt",
        side_effect=_fake_onboarding,
    )
    mocker.patch(
        "apps.monitor.services.module_ingest.MonitorModuleIngestService._best_effort_notify_peers_on_create",
        return_value=None,
    )
    mocker.patch(
        "apps.cmdb.services.module_push.Monitor"
    ).return_value.ingest_from_source.side_effect = lambda **kwargs: MonitorModuleIngestService.ingest(kwargs)
    backfill = mocker.patch(
        "apps.cmdb.services.module_push.CmdbToMonitorPushService._backfill_monitor_id",
        side_effect=lambda instance, monitor_id, **kwargs: {**instance, "monitor_id": monitor_id},
    )

    push = CmdbToMonitorPushService.push_with_credential(
        _cmdb_instance(),
        credential={"username": "root", "password": "s3cret"},
        actor_scope={"allowed_org_ids": [1], "operator": "alice"},
    )
    result = push["monitor_result"]
    assert result["created"] is True
    assert result["id"] == "('1_os_10.0.0.42',)"
    inst = MonitorInstance.objects.get(id="('1_os_10.0.0.42',)")
    assert inst.cmdb_id == INST_UUID
    backfill.assert_called_once()
    assert backfill.call_args.args[1] == "('1_os_10.0.0.42',)"


@pytest.mark.django_db
def test_push_envelope_carries_causation(mocker, host_object):
    mocker.patch(
        "apps.cmdb.services.module_push.InstanceManage.query_entity_by_uuid",
        return_value=_cmdb_instance(node_id="n1"),
    )
    ingest = mocker.patch("apps.cmdb.services.module_push.Monitor").return_value.ingest_from_source
    ingest.return_value = {"id": "m1", "created": True, "updated": False, "ignored": False}

    CmdbToMonitorPushService.push_instance(INST_UUID, actor_scope={"allowed_org_ids": [1], "operator": "alice"})

    kwargs = ingest.call_args.kwargs
    assert kwargs["source_module"] == "cmdb"
    assert kwargs["causation_id"] == f"cmdb:{INST_UUID}:monitor"
    assert kwargs["link_ids"]["cmdb_id"] == INST_UUID
    assert kwargs["link_ids"]["cmdb_id_aliases"] == ["42"]
    assert kwargs["link_ids"]["node_id"] == "n1"


@pytest.mark.django_db
def test_push_instance_backfills_monitor_id_on_link(mocker, host_object):
    mocker.patch(
        "apps.cmdb.services.module_push.InstanceManage.query_entity_by_uuid",
        return_value=_cmdb_instance(ip_addr="10.0.0.42", cloud=1),
    )
    MonitorInstance.objects.create(
        id="('m-42',)",
        name="already-monitored",
        monitor_object=host_object,
        ip="10.0.0.42",
        cloud_region_id=1,
    )
    mocker.patch(
        "apps.cmdb.services.module_push.Monitor"
    ).return_value.ingest_from_source.side_effect = lambda **kwargs: MonitorModuleIngestService.ingest(kwargs)
    backfill = mocker.patch(
        "apps.cmdb.services.module_push.CmdbToMonitorPushService._backfill_monitor_id",
        side_effect=lambda instance, monitor_id, **kwargs: {**instance, "monitor_id": monitor_id},
    )

    push = CmdbToMonitorPushService.push_instance(INST_UUID, actor_scope={"allowed_org_ids": [1], "operator": "alice"})
    assert push["link_status"] == "ok"
    assert push["monitor_id"] == "('m-42',)"
    backfill.assert_called_once()


@pytest.mark.django_db
def test_push_instance_not_found_does_not_backfill(mocker, host_object):
    mocker.patch(
        "apps.cmdb.services.module_push.InstanceManage.query_entity_by_uuid",
        return_value=_cmdb_instance(),
    )
    mocker.patch(
        "apps.cmdb.services.module_push.Monitor"
    ).return_value.ingest_from_source.side_effect = lambda **kwargs: MonitorModuleIngestService.ingest(kwargs)
    backfill = mocker.patch("apps.cmdb.services.module_push.CmdbToMonitorPushService._backfill_monitor_id")

    push = CmdbToMonitorPushService.push_instance(INST_UUID, actor_scope={"allowed_org_ids": [1], "operator": "alice"})
    assert push["link_status"] == "not_found"
    assert not push.get("monitor_id")
    backfill.assert_not_called()


@pytest.mark.django_db
def test_delete_notify_clears_monitor_cmdb_id_without_actor_orgs(host_object, mocker):
    """CMDB 单边删除：操作者组织为空时仍按实例组织通知监控清 cmdb_id，不删监控资产。"""
    inst = MonitorInstance.objects.create(
        id="m-linked",
        name="host-from-cmdb",
        monitor_object=host_object,
        cmdb_id=INST_UUID,
        is_active=True,
        is_deleted=False,
    )
    mocker.patch(
        "apps.cmdb.services.module_push.Monitor"
    ).return_value.ingest_from_source.side_effect = lambda **kwargs: MonitorModuleIngestService.ingest(kwargs)
    mocker.patch("apps.node_mgmt.services.module_ingest.NodeModuleIngestService.ingest", return_value={"ignored": True})

    CmdbToMonitorPushService.best_effort_notify_on_delete(
        [_cmdb_instance(monitor_id=inst.id, organization=[1])],
        operator="alice",
        allowed_org_ids=None,
    )

    inst.refresh_from_db()
    assert inst.cmdb_id in (None, "")
    assert inst.is_deleted is False
    assert inst.is_active is True


@pytest.mark.django_db
def test_monitor_ingest_ignores_echo(host_object):
    result = MonitorModuleIngestService.ingest(
        {
            "source_module": "monitor",
            "source_id": "m-self",
            "event_type": "upsert",
            "occurred_at": "2026-08-05T00:00:00Z",
            "raw": {"ip": "10.0.0.9", "name": "echo", "organization_ids": [1]},
            "link_ids": {"cmdb_id": "99"},
            "causation_id": "monitor:m-self:cmdb",
            "allowed_org_ids": [1],
            "operator": "alice",
        }
    )
    assert result["ignored"] is True
    assert result["created"] is False
    assert result["updated"] is False
    assert MonitorInstance.objects.filter(is_deleted=False).count() == 0

    by_causation = MonitorModuleIngestService.ingest(
        {
            "source_module": "cmdb",
            "source_id": INST_UUID,
            "event_type": "upsert",
            "occurred_at": "2026-08-05T00:00:00Z",
            "raw": {"ip": "10.0.0.8", "name": "echo2", "organization_ids": [1]},
            "link_ids": {"cmdb_id": INST_UUID},
            "causation_id": "monitor:m1:cmdb",
            "allowed_org_ids": [1],
            "operator": "alice",
        }
    )
    assert by_causation["ignored"] is True
    assert MonitorInstance.objects.filter(is_deleted=False).count() == 0
