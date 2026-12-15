"""下发采集配置时，已选资产以实时查询为准，不用任务表里的副本。"""

import logging

import pytest

from apps.cmdb.constants.constants import CollectDriverTypes, CollectPluginTypes
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.services.collect_service import CollectModelService
from apps.cmdb.services.instance import InstanceManage

ACCOUNT_UUID = "11111111-1111-4111-8111-111111111111"
HOST_UUID = "22222222-2222-4222-8222-222222222222"
SUBNET_UUID = "33333333-3333-4333-8333-333333333333"
OTHER_UUID = "44444444-4444-4444-8444-444444444444"


def _task(name, *, instances, enabled=True, model_id="aliyun_account"):
    return CollectModels.objects.create(
        name=name,
        task_type=CollectPluginTypes.CLOUD,
        driver_type=CollectDriverTypes.PROTOCOL,
        model_id=model_id,
        cycle_value_type="minute",
        enabled=enabled,
        instances=instances,
    )


def _project(monkeypatch):
    pushed = []

    def fake_push(instance):
        pushed.append(instance.instances)

    monkeypatch.setattr(CollectModelService, "push_butch_node_params", fake_push)
    monkeypatch.setattr(CollectModelService, "delete_butch_node_params", lambda *args, **kwargs: None)
    monkeypatch.setattr(CollectModelService, "_sync_projection_beat", lambda *args, **kwargs: None)
    return pushed


@pytest.mark.django_db
def test_dispatch_uses_live_asset_and_keeps_stored_snapshot(monkeypatch):
    task = _task(
        "aliyun",
        instances=[{"inst_uuid": ACCOUNT_UUID, "inst_name": "aliyun", "model_id": "aliyun_account", "endpoint": "*.aliyun.com"}],
    )
    pushed = _project(monkeypatch)

    def query_by_uuids(inst_uuids, **kwargs):
        assert inst_uuids == [ACCOUNT_UUID]
        return [{"inst_uuid": ACCOUNT_UUID, "model_id": "aliyun_account", "inst_name": "aliyun-live"}]

    monkeypatch.setattr(InstanceManage, "query_entity_by_uuids", query_by_uuids)
    monkeypatch.setattr(InstanceManage, "query_entity_by_ids", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("uuid is enough")))

    CollectModelService.project_collect_task(task, replace=True)

    task.refresh_from_db()
    assert task.instances[0]["endpoint"] == "*.aliyun.com"
    assert pushed == [[{"inst_uuid": ACCOUNT_UUID, "model_id": "aliyun_account", "inst_name": "aliyun-live"}]]


@pytest.mark.django_db
def test_dispatch_uses_live_host_ip_and_instance_id(monkeypatch):
    task = _task(
        "host",
        model_id="host",
        instances=[{"_id": 7, "ip_addr": "1.1.1.1", "inst_name": "old-host"}],
    )
    pushed = _project(monkeypatch)
    monkeypatch.setattr(InstanceManage, "query_entity_by_uuids", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("no uuid")))
    monkeypatch.setattr(
        InstanceManage,
        "query_entity_by_ids",
        lambda inst_ids: [{"_id": 7, "inst_uuid": HOST_UUID, "ip_addr": "10.0.0.8", "inst_name": "live-host"}],
    )

    CollectModelService.project_collect_task(task, replace=True)

    task.refresh_from_db()
    assert task.instances[0]["ip_addr"] == "1.1.1.1"
    assert pushed[0][0]["ip_addr"] == "10.0.0.8"
    assert pushed[0][0]["inst_name"] == "live-host"


@pytest.mark.django_db
def test_missing_asset_does_not_keep_stale_endpoint(monkeypatch):
    task = _task(
        "missing",
        instances=[{"inst_uuid": ACCOUNT_UUID, "endpoint": "*.aliyun.com"}],
    )
    pushed = _project(monkeypatch)
    monkeypatch.setattr(InstanceManage, "query_entity_by_uuids", lambda inst_uuids, **kwargs: [])

    CollectModelService.project_collect_task(task, replace=True)

    assert pushed == [[{"inst_uuid": ACCOUNT_UUID}]]


@pytest.mark.django_db
def test_ip_range_without_selected_asset_is_not_requeried(monkeypatch):
    task = _task("range", instances=[], model_id="host")
    task.ip_range = "10.0.0.0/24"
    task.save(update_fields=["ip_range"])
    pushed = _project(monkeypatch)
    monkeypatch.setattr(InstanceManage, "query_entity_by_uuids", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("query")))
    monkeypatch.setattr(InstanceManage, "query_entity_by_ids", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("query")))

    CollectModelService.project_collect_task(task, replace=True)

    assert pushed == [[]]


@pytest.mark.django_db
def test_asset_update_reprojects_enabled_tasks_without_rewriting_snapshot(monkeypatch):
    account = _task(
        "aliyun",
        instances=[{"inst_uuid": ACCOUNT_UUID, "endpoint": "*.aliyun.com"}],
    )
    host = _task("host", model_id="host", instances=[{"_id": 7, "ip_addr": "1.1.1.1"}])
    subnet = _task("subnet", model_id="ip", instances={"subnet_uuids": [SUBNET_UUID], "scan_method": "icmp"})
    other = _task("other", instances=[{"inst_uuid": OTHER_UUID, "endpoint": "cvm.tencentcloudapi.com"}])
    paused = _task("paused", enabled=False, instances=[{"inst_uuid": ACCOUNT_UUID, "endpoint": "*.aliyun.com"}])
    projected = []
    monkeypatch.setattr(
        CollectModelService,
        "project_collect_task",
        lambda task, *, replace=False, previous=None: projected.append((task.id, replace, task.instances)),
    )

    CollectModelService.reproject_tasks_for_asset({"inst_uuid": ACCOUNT_UUID, "_id": 9, "endpoint": ""})
    CollectModelService.reproject_tasks_for_asset({"_id": 7, "ip_addr": "10.0.0.8"})
    CollectModelService.reproject_tasks_for_asset({"inst_uuid": SUBNET_UUID, "_id": 8})

    account.refresh_from_db()
    host.refresh_from_db()
    paused.refresh_from_db()
    assert account.instances[0]["endpoint"] == "*.aliyun.com"
    assert host.instances[0]["ip_addr"] == "1.1.1.1"
    assert paused.instances[0]["endpoint"] == "*.aliyun.com"
    assert {(task_id, replace) for task_id, replace, _instances in projected} == {
        (account.id, True),
        (host.id, True),
        (subnet.id, True),
    }
    assert other.id not in {task_id for task_id, _replace, _instances in projected}


@pytest.mark.django_db
def test_reproject_failure_keeps_snapshot_and_owns_one_safe_traceback(monkeypatch, caplog):
    task = _task("aliyun", instances=[{"inst_uuid": ACCOUNT_UUID, "endpoint": "*.aliyun.com"}])
    secret = "SENTINEL_ENDPOINT_REFRESH_SECRET"

    def fail(*args, **kwargs):
        raise RuntimeError(secret)

    monkeypatch.setattr(CollectModelService, "project_collect_task", fail)
    with caplog.at_level(logging.ERROR, logger="cmdb"):
        CollectModelService.reproject_tasks_for_asset({"inst_uuid": ACCOUNT_UUID, "_id": 9})

    task.refresh_from_db()
    assert task.instances[0]["endpoint"] == "*.aliyun.com"
    records = [record for record in caplog.records if record.name == "cmdb" and record.exc_info]
    assert len(records) == 1
    record = records[0]
    assert record.msg == ("event=collect_task_asset_reproject_failed task_id=%s inst_uuid=%s inst_id=%s failed_stage=%s error_type=%s")
    assert record.args == (task.id, ACCOUNT_UUID, 9, "replace_node_config", "RuntimeError")
    rendered = logging.Formatter().format(record)
    assert secret not in rendered
    assert record.exc_info[0].__name__ == "SafeLogException"


def test_empty_asset_update_does_not_reproject():
    from apps.cmdb.services.instance import InstanceManage

    called = []
    original = CollectModelService.reproject_tasks_for_asset
    CollectModelService.reproject_tasks_for_asset = lambda asset: called.append(asset)
    try:
        InstanceManage._reproject_collect_tasks_for_asset({"inst_uuid": ACCOUNT_UUID}, {})
        InstanceManage._reproject_collect_tasks_for_asset({"inst_uuid": ACCOUNT_UUID}, None)
    finally:
        CollectModelService.reproject_tasks_for_asset = original
    assert called == []
