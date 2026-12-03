import json

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.views.collect import CollectModelViewSet


@pytest.fixture
def superuser(authenticated_user):
    user = authenticated_user
    user.is_superuser = True
    user.group_list = [{"id": 1}]
    user.roles = ["admin"]
    user.domain = "domain.com"
    return user


def _request(method, user, data=None):
    factory = APIRequestFactory()
    call = getattr(factory, method)
    request = call("/x/") if data is None else call("/x/", data=data, format="json")
    request.COOKIES["current_team"] = "1"
    force_authenticate(request, user=user)
    return request


def _body(response):
    if hasattr(response, "render"):
        response.render()
        return json.loads(response.rendered_content)
    return json.loads(response.content)


def _bypass_permission(monkeypatch):
    monkeypatch.setattr(
        CollectModelViewSet,
        "get_queryset_by_permission",
        lambda self, request, queryset, permission_key=None: queryset,
    )


def _task():
    return CollectModels.objects.create(
        name="immediate-mysql",
        task_type="protocol",
        driver_type="protocol",
        model_id="mysql",
        team=[1],
        timeout=60,
        cycle_value_type="cycle",
        enabled=True,
    )


@pytest.mark.django_db
def test_new_task_has_empty_sync_status_and_no_collect_run(superuser, monkeypatch):
    _bypass_permission(monkeypatch)
    task = _task()

    listed = CollectModelViewSet.as_view({"get": "list"})(_request("get", superuser))
    payload = _body(listed)
    rows = (
        payload["items"]
        if isinstance(payload, dict) and "items" in payload
        else payload["data"]
        if isinstance(payload, dict) and "data" in payload
        else payload
    )
    row = next(item for item in rows if item["id"] == task.id)
    assert row["sync_status"] == ""

    progress = CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id)
    body = _body(progress)
    assert progress.status_code == 200
    assert body["result"] is True
    assert body["data"] is None


def _mysql(**overrides):
    payload = {
        "name": "immediate-mysql",
        "task_type": "protocol",
        "driver_type": "protocol",
        "model_id": "mysql",
        "team": [1],
        "timeout": 60,
        "cycle_value_type": "cycle",
        "enabled": True,
        "sync_status": "success",
        "access_point": [{"id": "node-1"}],
    }
    payload.update(overrides)
    return CollectModels.objects.create(**payload)


def _rows(payload):
    if isinstance(payload, dict) and "items" in payload:
        return payload["items"]
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


@pytest.mark.django_db
def test_collect_now_dispatches_formal_config_then_enters_collection(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    seen = {}

    def run_once(**kwargs):
        run = task.immediate_collection_runs.get()
        assert run.stage == "dispatch"
        seen["config_ids"] = kwargs["config_ids"]
        return {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}}

    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = run_once

    response = CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    body = _body(response)
    task.refresh_from_db()

    assert response.status_code == 200
    assert seen["config_ids"] == [f"cmdb_{task.id}"]
    assert body["data"]["stage"] == "collect"
    assert body["data"]["round_key"] == "round-15"
    assert body["data"]["logs"][0]["stage"] == "dispatch"
    assert task.sync_status == "success"


@pytest.mark.django_db
def test_matching_round_marker_marks_sync_pending(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    started = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))

    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15"})
    task.refresh_from_db()
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert task.sync_status == "pending"
    assert task.sync_round == "round-15"
    assert progress["data"]["id"] == started["data"]["id"]
    assert progress["data"]["stage"] == "upload"


@pytest.mark.django_db
def test_detail_sync_writes_the_uploaded_round_without_another_dispatch(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15"})
    mocker.patch(
        "apps.cmdb.services.immediate_collection.write_uploaded_round",
        return_value={"success_count": 2, "failure_count": 0},
    )

    response = CollectModelViewSet.as_view({"post": "exec_task"})(_request("post", superuser), pk=task.id)
    body = _body(response)
    task.refresh_from_db()

    assert response.status_code == 200
    assert task.sync_status == "success"
    assert body["data"]["stage"] == "finished"
    assert node.return_value.run_telegraf_child_configs_once.call_count == 1


@pytest.mark.django_db
def test_partial_instance_write_marks_sync_failed_with_counts(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node_result = {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}}
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.return_value = node_result
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15"})
    mocker.patch(
        "apps.cmdb.services.immediate_collection.write_uploaded_round",
        return_value={"success_count": 2, "failure_count": 1},
    )

    response = CollectModelViewSet.as_view({"post": "exec_task"})(_request("post", superuser), pk=task.id)
    body = _body(response)
    task.refresh_from_db()

    assert task.sync_status == "failed"
    assert body["data"]["logs"][-1]["result"] == "成功 2 条，失败 1 条"


@pytest.mark.django_db
def test_second_collect_now_returns_the_open_run(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    first = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))
    second = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))

    assert second["data"]["id"] == first["data"]["id"]
    assert node.return_value.run_telegraf_child_configs_once.call_count == 1


@pytest.mark.django_db
def test_disabled_task_rejects_collect_now(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(enabled=False)
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")

    response = CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)

    assert response.status_code == 400
    assert _body(response)["message"] == "任务已关闭"
    node.return_value.run_telegraf_child_configs_once.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("error_type", "error_code"),
    [("NodeBusy", "node_busy"), ("not_linux", "not_linux")],
)
def test_node_busy_and_non_linux_stop_at_dispatch(superuser, monkeypatch, mocker, error_type, error_code):
    _bypass_permission(monkeypatch)
    task = _mysql(name=f"immediate-{error_code}")
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {"channels": {f"cmdb_{task.id}": {"status": "failed", "error_type": error_type}}}

    response = CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    body = _body(response)
    task.refresh_from_db()

    assert body["data"]["stage"] == "failed"
    assert body["data"]["error_stage"] == "dispatch"
    assert body["data"]["error_code"] == error_code
    assert task.sync_status == "success"


@pytest.mark.django_db
def test_collect_now_without_permission_is_forbidden(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    monkeypatch.setattr(CollectModelViewSet, "get_has_permission", lambda *args, **kwargs: False)

    response = CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)

    assert response.status_code == 403
    node.return_value.run_telegraf_child_configs_once.assert_not_called()


@pytest.mark.django_db
def test_stage_timeout_keeps_the_same_run(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    first = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))
    from apps.cmdb.services.immediate_collection import expire_open_run

    expire_open_run(task)
    second = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))

    assert second["data"]["id"] == first["data"]["id"]
    assert second["data"]["error_code"] == "stage_timeout"
    assert node.return_value.run_telegraf_child_configs_once.call_count == 1


def _accepted_node(mocker, task):
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    return node


@pytest.mark.django_db
def test_config_file_callback_records_sync_success_without_pending(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="config-file", model_id="config_file", task_type="config_file", sync_status="")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch(
        "apps.cmdb.nats.nats.ConfigFileService.process_collect_result",
        return_value={"changed": True},
    )
    from apps.cmdb.nats.nats import receive_config_file_result

    receive_config_file_result({"collect_task_id": task.id, "status": "success"})
    task.refresh_from_db()
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert task.sync_status == "success"
    assert progress["data"]["stage"] == "finished"
    assert "pending" not in json.dumps(progress["data"])


@pytest.mark.django_db
def test_config_file_write_failure_is_past_upload_and_sync_failed(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="config-file-fail", model_id="config_file", task_type="config_file", sync_status="")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch(
        "apps.cmdb.nats.nats.ConfigFileService.process_collect_result",
        return_value={"error": "db write failed"},
    )
    from apps.cmdb.nats.nats import receive_config_file_result

    receive_config_file_result({"collect_task_id": task.id, "status": "success"})
    task.refresh_from_db()
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert task.sync_status == "failed"
    assert progress["data"]["error_stage"] == "sync"
    assert any(item["stage"] == "upload" for item in progress["data"]["logs"])


@pytest.mark.django_db
def test_failed_topology_channel_does_not_write_or_delete(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(
        name="network-both",
        model_id="network",
        task_type="snmp",
        params={"has_network_topo": True},
        sync_status="success",
    )
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    writer = mocker.patch("apps.cmdb.services.immediate_collection.sync_collect_task")
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15", "channel": "device", "ok": True})
    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15", "channel": "topology", "ok": False})
    task.refresh_from_db()
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert task.sync_status == "success"
    assert progress["data"]["error_code"] == "channel_upload_failed"
    writer.assert_not_called()
