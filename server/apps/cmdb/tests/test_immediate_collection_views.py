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
def test_new_task_has_no_collect_run(superuser, monkeypatch):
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
    assert any(item["id"] == task.id for item in rows)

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
def test_k8s_collect_now_is_rejected(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = CollectModels.objects.create(
        name="k8s-now",
        task_type="k8s",
        driver_type="k8s",
        model_id="k8s_cluster",
        team=[1],
        timeout=60,
        cycle_value_type="cycle",
        enabled=True,
    )
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")

    response = CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)

    assert response.status_code == 400
    node.return_value.run_telegraf_child_configs_once.assert_not_called()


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
    mocker.patch("apps.cmdb.services.collect_service.sync_collect_task")

    response = CollectModelViewSet.as_view({"post": "exec_task"})(_request("post", superuser), pk=task.id)

    assert response.status_code == 200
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
    from apps.cmdb.constants.constants import CollectRunStatusType
    from apps.cmdb.services.immediate_collection import settle_synced_run

    settle_synced_run(task.id, CollectRunStatusType.PARTIAL_SUCCESS, {"collect_success": 2, "collect_failed": 1})
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] == "failed"
    assert progress["data"]["logs"][-1]["result"] == "成功 2 条，失败 1 条。有一部分数据没有写入"


@pytest.mark.django_db
def test_sync_failure_log_includes_the_instance_reason(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node_result = {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}}
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.return_value = node_result
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15"})
    task.format_data = {
        "update": [
            {"_status": "failed", "_error": "已有资产属于其他采集任务，无法自动接管", "inst_name": "switch-a"},
            {"_status": "failed", "_error": "已有资产属于其他采集任务，无法自动接管", "inst_name": "switch-b"},
        ]
    }
    task.save(update_fields=["format_data"])
    from apps.cmdb.constants.constants import CollectRunStatusType
    from apps.cmdb.services.immediate_collection import settle_synced_run

    settle_synced_run(task.id, CollectRunStatusType.ERROR, {"collect_success": 0, "update_error": 30})
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["logs"][-1]["result"] == "成功 0 条，失败 30 条。已有资产属于其他采集任务，无法自动接管（switch-a、switch-b）"


@pytest.mark.django_db
def test_sync_failure_log_drops_a_traceback(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="sync-stack")
    node_result = {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}}
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.return_value = node_result
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15"})
    task.format_data = {
        "update": [
            {
                "_status": "failed",
                "_error": 'Traceback (most recent call last):\n  File "apps/cmdb/x.py", line 12, in write\nValueError: boom',
            }
        ]
    }
    task.save(update_fields=["format_data"])
    from apps.cmdb.constants.constants import CollectRunStatusType
    from apps.cmdb.services.immediate_collection import settle_synced_run

    settle_synced_run(task.id, CollectRunStatusType.ERROR, {"decision": "collection_exception", "update_error": 1})
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    result = progress["data"]["logs"][-1]["result"]

    assert result == "成功 0 条，失败 1 条。采集执行失败"
    assert "Traceback" not in result
    assert "ValueError" not in result
    assert "x.py" not in result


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
def test_paused_task_still_dispatches_collect_now(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(enabled=False)
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    projected = mocker.patch("apps.cmdb.services.collect_service.CollectModelService.push_butch_node_params")
    withdrawn = mocker.patch("apps.cmdb.services.collect_service.CollectModelService.delete_butch_node_params")

    response = CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    body = _body(response)

    assert response.status_code == 200
    assert body["data"]["stage"] == "collect"
    projected.assert_called_once()
    withdrawn.assert_called_once()
    node.return_value.run_telegraf_child_configs_once.assert_called_once()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("error_type", "error_code", "reason"),
    [
        ("NodeBusy", "node_busy", "节点正在执行另一次采集"),
        ("not_linux", "not_linux", "采集节点不是 Linux"),
        ("config_missing", "config_missing", "采集配置还没有下发到节点"),
        ("node_mismatch", "node_mismatch", "执行节点不匹配"),
    ],
)
def test_node_busy_and_non_linux_stop_at_dispatch(superuser, monkeypatch, mocker, error_type, error_code, reason):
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
    assert body["data"]["logs"][0]["result"] == reason


@pytest.mark.django_db
def test_dispatch_exception_records_a_reason_without_the_stack(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="dispatch-stack")
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = RuntimeError(
        'Traceback (most recent call last):\n  File "apps/node.py", line 4\nRuntimeError: boom'
    )

    body = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))
    rendered = json.dumps(body["data"], ensure_ascii=False)

    assert body["data"]["error_code"] == "dispatch_failed"
    assert body["data"]["logs"][0]["result"] == "指令没有下发到节点"
    assert "Traceback" not in rendered
    assert "node.py" not in rendered
    assert "RuntimeError" not in rendered


@pytest.mark.django_db
def test_dispatch_plugin_fault_replaces_the_generic_sentence(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="dispatch-plugin-fault")
    detail = "采集器访问 http://stargazer:8083/api/collect/collect_info 时连接被重置"
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "failed", "error_type": "NatsClientException", "error_detail": detail}}
    }

    body = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))

    assert body["data"]["stage"] == "failed"
    assert body["data"]["error_stage"] == "dispatch"
    assert body["data"]["error_code"] == "dispatch_failed"
    assert body["data"]["logs"][0]["result"] == detail
    assert "NatsClientException" not in json.dumps(body["data"], ensure_ascii=False)


@pytest.mark.django_db
def test_dispatch_rejects_an_unstructured_error_detail(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="dispatch-raw-detail")
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {
            f"cmdb_{task.id}": {
                "status": "failed",
                "error_type": "NatsClientException",
                "error_detail": 'Traceback (most recent call last):\n  File "/tmp/config.toml", line 4\npassword=top-secret',
            }
        }
    }

    body = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))
    rendered = json.dumps(body["data"], ensure_ascii=False)

    assert body["data"]["logs"][0]["result"] == "指令没有下发到节点"
    assert "Traceback" not in rendered
    assert "config.toml" not in rendered
    assert "top-secret" not in rendered


@pytest.mark.django_db
def test_collect_failure_records_the_reason_not_an_exception_name(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="collect-reason")
    node_result = {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}}
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.return_value = node_result
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "failed",
            "error_code": "ValueError",
            "channel": "device",
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    rendered = json.dumps(progress["data"], ensure_ascii=False)

    assert progress["data"]["error_code"] == "collect_failed"
    assert progress["data"]["logs"][-1]["result"] == "目标资源没有采集成功"
    assert "ValueError" not in rendered


@pytest.mark.django_db
def test_collect_failure_uses_the_same_credential_sentence_as_the_test_drawer(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="collect-credential-sentence")
    node_result = {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-18", "task_id": "req-18"}}}
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.return_value = node_result
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-18",
            "stage": "collect",
            "result": "failed",
            "error_code": "credential_user_or_password",
            "channel": "device",
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["error_code"] == "credential_user_or_password"
    assert progress["data"]["logs"][-1]["result"] == "用户名或密码不正确"


@pytest.mark.django_db
def test_snmp_no_response_is_recorded_on_the_collect_stage(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="collect-snmp")
    node_result = {"channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-57", "task_id": "req-57"}}}
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.return_value = node_result
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-57",
            "stage": "collect",
            "result": "failed",
            "error_code": "snmp_no_response",
            "channel": "device",
            "done": 0,
            "total": 1,
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] == "failed"
    assert progress["data"]["error_stage"] == "collect"
    assert progress["data"]["error_code"] == "snmp_no_response"
    assert progress["data"]["finished_at"]
    assert progress["data"]["logs"][-1]["result"] == "设备没有 SNMP 响应，成功 0，未完成 1"


@pytest.mark.django_db
def test_plugin_timeout_keeps_the_budget_sentence(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="docker-timeout")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "failed",
            "error_code": "plugin_timeout",
            "channel": "device",
            "done": 0,
            "failed": 1,
            "total": 1,
            "detail": "10.11.27.147 的远程脚本在15秒内没有返回",
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["logs"][-1]["result"] == ("采集超时，成功 0，未完成 1。10.11.27.147 的远程脚本在15秒内没有返回。" "可先调大超时时间；调大后仍超时，就是目标上的采集命令卡住了。")


@pytest.mark.django_db
def test_script_exit_code_is_shown_on_the_collect_stage(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="docker-exit")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "failed",
            "error_code": "collection_failed",
            "channel": "device",
            "done": 0,
            "failed": 1,
            "total": 1,
            "detail": "10.11.27.147 的脚本退出码为 7。脚本输出：docker script failed on purpose",
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["logs"][-1]["result"] == ("目标资源没有采集成功，成功 0，未完成 1。" "10.11.27.147 的脚本退出码为 7。脚本输出：docker script failed on purpose")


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
def test_stage_timeout_closes_the_run_and_allows_another(superuser, monkeypatch, mocker):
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

    assert second["data"]["id"] != first["data"]["id"]
    assert first["data"]["id"]
    assert second["data"]["stage"] == "collect"
    assert second["data"]["finished_at"] == ""
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    assert progress["data"]["id"] == second["data"]["id"]
    assert node.return_value.run_telegraf_child_configs_once.call_count == 2


@pytest.mark.django_db
def test_repeat_expire_stays_on_the_collect_stage(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.services.immediate_collection import expire_open_run

    expire_open_run(task)
    expire_open_run(task)
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    timeouts = [item for item in progress["data"]["logs"] if item["error_code"] == "stage_timeout"]

    assert progress["data"]["error_stage"] == "collect"
    assert progress["data"]["finished_at"]
    assert len(timeouts) == 1
    assert timeouts[0]["stage"] == "collect"


@pytest.mark.django_db
def test_single_target_expires_after_its_budget(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(timeout=60)
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    _age_open_run(task, 170)
    from apps.cmdb.services.immediate_collection import expire_stale_open_runs

    assert expire_stale_open_runs() == 0
    _age_open_run(task, 181)

    assert expire_stale_open_runs() == 1


@pytest.mark.django_db
def test_many_targets_wait_for_each_collection_wave(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(timeout=60, instances=[{"ip_addr": f"10.0.0.{index}"} for index in range(160)])
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    _age_open_run(task, 200)
    from apps.cmdb.models.immediate_collection_run import ImmediateCollectionRun
    from apps.cmdb.services.immediate_collection import expire_stale_open_runs

    assert expire_stale_open_runs() == 0
    assert ImmediateCollectionRun.objects.get(collect_task=task).stage == "collect"
    _age_open_run(task, 250)

    assert expire_stale_open_runs() == 1
    run = ImmediateCollectionRun.objects.get(collect_task=task)
    assert run.error_stage == "collect"
    assert run.error_code == "stage_timeout"


@pytest.mark.django_db
def test_ip_range_counts_toward_the_collection_budget(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(timeout=60, ip_range="10.0.0.1-10.0.0.160")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    _age_open_run(task, 200)
    from apps.cmdb.services.immediate_collection import expire_stale_open_runs

    assert expire_stale_open_runs() == 0


@pytest.mark.django_db
def test_late_progress_does_not_change_a_timed_out_run(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch("apps.cmdb.services.immediate_collection.sync_collect_task.apply_async")
    from apps.cmdb.nats.nats import receive_collection_progress
    from apps.cmdb.services.immediate_collection import expire_open_run

    expire_open_run(task)
    receive_collection_progress(
        {"collect_task_id": task.id, "round_key": "round-15", "stage": "collect", "result": "succeeded", "channel": "device", "done": 1, "total": 1}
    )
    receive_collection_progress(
        {"collect_task_id": task.id, "round_key": "round-15", "stage": "upload", "result": "succeeded", "channel": "device", "done": 1, "total": 1}
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] == "failed"
    assert progress["data"]["error_code"] == "stage_timeout"
    assert progress["data"]["error_stage"] == "collect"
    assert progress["data"]["finished_at"]
    assert all(not str(item["result"]).startswith("目标采集结束") for item in progress["data"]["logs"])


def _age_open_run(task, seconds):
    from datetime import timedelta

    from django.utils.timezone import now

    from apps.cmdb.models.immediate_collection_run import ImmediateCollectionRun

    run = ImmediateCollectionRun.objects.get(collect_task=task)
    started = now() - timedelta(seconds=seconds)
    logs = list(run.logs or [])
    if logs:
        logs[0] = {**logs[0], "time": started.isoformat()}
    run.started_at = started
    run.logs = logs
    run.save(update_fields=["started_at", "logs"])


def _accepted_node(mocker, task):
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    return node


@pytest.mark.django_db
def test_config_file_callback_records_sync_success_without_pending(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="config-file", model_id="config_file", task_type="config_file")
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

    assert progress["data"]["stage"] == "finished"
    assert "pending" not in json.dumps(progress["data"])


@pytest.mark.django_db
def test_config_file_write_failure_is_past_upload_and_sync_failed(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="config-file-fail", model_id="config_file", task_type="config_file")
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

    assert progress["data"]["error_stage"] == "sync"
    assert any(item["stage"] == "upload" for item in progress["data"]["logs"])


@pytest.mark.django_db
def test_config_file_collect_failure_stops_at_collect(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="config-file-collect-fail", model_id="config_file", task_type="config_file")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch(
        "apps.cmdb.nats.nats.ConfigFileService.process_collect_result",
        return_value={"version_obj": None, "changed": False},
    )
    from apps.cmdb.nats.nats import receive_config_file_result

    receive_config_file_result({"collect_task_id": task.id, "status": "error"})
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["error_stage"] == "collect"
    assert progress["data"]["error_code"] == "collect_failed"
    assert not any(item["stage"] == "upload" for item in progress["data"]["logs"])


@pytest.mark.django_db
def test_failed_topology_channel_does_not_write_or_delete(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(
        name="network-both",
        model_id="network",
        task_type="snmp",
        params={"has_network_topo": True},
    )
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    writer = mocker.patch("apps.cmdb.services.immediate_collection.sync_collect_task")
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService

    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15", "channel": "device", "ok": True})
    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15", "channel": "topology", "ok": False})
    task.refresh_from_db()
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["error_code"] == "channel_upload_failed"
    writer.assert_not_called()


@pytest.mark.django_db
def test_duplicate_active_stops_the_manual_run(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "duplicate_active", "round_key": "round-live", "task_id": "req-live"}}
    }

    body = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))
    task.refresh_from_db()

    assert body["data"]["stage"] == "failed"
    assert body["data"]["error_code"] == "periodic_in_progress"
    assert body["data"]["finished_at"]
    assert body["data"]["logs"][0]["result"] == "周期任务正在采集，本次手动执行已终止。"
    assert task.exec_status == 0


@pytest.mark.django_db
def test_upload_progress_before_collect_progress_stays_pending(superuser, monkeypatch, mocker, django_capture_on_commit_callbacks):
    _bypass_permission(monkeypatch)
    task = _mysql()
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}": {"status": "accepted", "round_key": "round-15", "task_id": "req-15"}}
    }
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    queued = mocker.patch("apps.cmdb.services.immediate_collection.sync_collect_task.apply_async")
    from apps.cmdb.nats.nats import receive_collection_progress

    with django_capture_on_commit_callbacks(execute=True):
        receive_collection_progress(
            {
                "collect_task_id": task.id,
                "round_key": "round-15",
                "stage": "upload",
                "result": "succeeded",
                "channel": "device",
                "done": 1,
                "total": 1,
            }
        )
    queued.assert_called_once_with(args=(task.id,), kwargs={"resolve_latest_round": True}, countdown=10)
    receive_collection_progress(
        {"collect_task_id": task.id, "round_key": "round-15", "stage": "collect", "result": "succeeded", "channel": "device", "done": 1, "total": 1}
    )
    task.refresh_from_db()
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] == "upload"
    assert any(item["result"] == "目标采集结束，成功 1，未完成 0" and item["done"] == 1 for item in progress["data"]["logs"])


@pytest.mark.django_db
def test_partial_collect_keeps_the_count_and_still_uploads(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="partial-collect")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch("apps.cmdb.services.immediate_collection.sync_collect_task.apply_async")
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "succeeded",
            "error_code": "snmp_no_response",
            "channel": "device",
            "done": 2,
            "failed": 1,
            "total": 3,
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] == "upload"
    assert progress["data"]["finished_at"] == ""
    assert progress["data"]["logs"][-1]["result"] == "目标采集结束，成功 2，失败 1。设备没有 SNMP 响应"


@pytest.mark.django_db
def test_partial_collect_keeps_per_target_reason_after_sync_settle(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="partial-collect-settle")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch("apps.cmdb.services.immediate_collection.sync_collect_task.apply_async")
    from apps.cmdb.constants.constants import CollectRunStatusType
    from apps.cmdb.nats.nats import receive_collection_progress
    from apps.cmdb.services.immediate_collection import ImmediateCollectionService, settle_synced_run

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "succeeded",
            "error_code": "dns_resolution_failed",
            "channel": "device",
            "done": 2,
            "failed": 1,
            "total": 3,
            "failures": "bad.example|collect|dns_resolution_failed",
        }
    )
    ImmediateCollectionService.apply_marker(task, {"round_key": "round-15"})
    settle_synced_run(task.id, CollectRunStatusType.PARTIAL_SUCCESS, {"collect_success": 2, "collect_failed": 1})
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    collect_logs = [item["result"] for item in progress["data"]["logs"] if item.get("stage") == "collect"]

    assert progress["data"]["stage"] == "failed"
    assert any("成功 2，失败 1" in text and "bad.example 解析失败" in text for text in collect_logs)


@pytest.mark.django_db
def test_paused_withdraw_failure_is_retried_and_visible(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(enabled=False, name="paused-withdraw")
    _accepted_node(mocker, task)
    mocker.patch("apps.cmdb.services.collect_service.CollectModelService.push_butch_node_params")
    withdrawn = mocker.patch(
        "apps.cmdb.services.collect_service.CollectModelService.delete_butch_node_params",
        side_effect=RuntimeError("nope"),
    )

    body = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))

    assert withdrawn.call_count == 2
    assert body["data"]["stage"] == "collect"
    assert body["data"]["error_code"] == ""
    assert "暂停配置没有撤回，周期采集可能继续" in body["data"]["logs"][0]["result"]


@pytest.mark.django_db
def test_collect_now_collision_returns_the_open_run(superuser, monkeypatch, mocker):
    from django.db import IntegrityError
    from django.utils.timezone import now

    from apps.cmdb.models.immediate_collection_run import ImmediateCollectionRun
    from apps.cmdb.services.immediate_collection import _open_run

    _bypass_permission(monkeypatch)
    task = _mysql(name="collide")
    node = mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt")
    existing = ImmediateCollectionRun.objects.create(
        collect_task=task,
        stage="collect",
        operator="admin",
        started_at=now(),
        round_key="round-live",
        logs=[],
    )
    seen = {"checks": 0}

    def hide_the_open_run_once(candidate):
        seen["checks"] += 1
        if seen["checks"] == 1:
            return None
        return _open_run(candidate)

    mocker.patch("apps.cmdb.services.immediate_collection._open_run", side_effect=hide_the_open_run_once)
    mocker.patch.object(ImmediateCollectionRun.objects, "create", side_effect=IntegrityError)
    body = _body(CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id))

    assert body["data"]["id"] == f"run-{existing.id}"
    assert body["data"]["round_key"] == "round-live"
    node.return_value.run_telegraf_child_configs_once.assert_not_called()


@pytest.mark.django_db
def test_cidr_counts_toward_the_collection_budget(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(timeout=60, ip_range="10.0.0.0/24")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    _age_open_run(task, 200)
    from apps.cmdb.services.immediate_collection import expire_stale_open_runs

    assert expire_stale_open_runs() == 0
    _age_open_run(task, 361)

    assert expire_stale_open_runs() == 1


@pytest.mark.django_db
def test_all_unreachable_stops_at_collect_with_stable_reason(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="all-unreachable")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "failed",
            "error_code": "dns_resolution_failed",
            "channel": "device",
            "done": 0,
            "failed": 2,
            "total": 2,
            "failures": "bad.example|collect|dns_resolution_failed,other.example|collect|dns_resolution_failed",
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] == "failed"
    assert progress["data"]["error_stage"] == "collect"
    assert progress["data"]["error_code"] == "dns_resolution_failed"
    assert "完成标记没有写入" not in json.dumps(progress["data"], ensure_ascii=False)
    assert "解析失败" in progress["data"]["logs"][-1]["result"]
    assert "bad.example 解析失败" in progress["data"]["logs"][-1]["result"]


@pytest.mark.django_db
def test_failure_sample_overflow_keeps_remainder_count(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    task = _mysql(name="failure-sample-overflow")
    _accepted_node(mocker, task)
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    from apps.cmdb.nats.nats import receive_collection_progress

    receive_collection_progress(
        {
            "collect_task_id": task.id,
            "round_key": "round-15",
            "stage": "collect",
            "result": "failed",
            "error_code": "dns_resolution_failed",
            "channel": "device",
            "done": 0,
            "failed": 4,
            "total": 4,
            "failures": (
                "a.example|collect|dns_resolution_failed,"
                "b.example|collect|dns_resolution_failed,"
                "c.example|collect|dns_resolution_failed,"
                "d.example|collect|dns_resolution_failed"
            ),
        }
    )
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    text = progress["data"]["logs"][-1]["result"]

    assert "a.example 解析失败" in text
    assert "c.example 解析失败" in text
    assert "d.example 解析失败" not in text
    assert "另有 1 个失败目标" in text


@pytest.mark.django_db
def test_config_file_collect_now_dispatches_child_configs(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    uuid_a = "123e4567-e89b-42d3-a456-426614174000"
    uuid_b = "223e4567-e89b-42d3-a456-426614174000"
    task = _mysql(
        name="config-file-children",
        model_id="config_file",
        task_type="config_file",
        driver_type="job",
        instances=[
            {"inst_uuid": uuid_a, "ip_addr": "10.0.0.8", "model_id": "host"},
            {"inst_uuid": uuid_b, "ip_addr": "10.0.0.9", "model_id": "host"},
        ],
    )
    seen = {}

    def run_once(**kwargs):
        seen["config_ids"] = kwargs["config_ids"]
        return {"channels": {config_id: {"status": "accepted", "round_key": "round-15", "task_id": "req-15"} for config_id in kwargs["config_ids"]}}

    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.side_effect = run_once
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)

    assert seen["config_ids"] == [
        f"cmdb_{task.id}_{uuid_a.replace('-', '')}",
        f"cmdb_{task.id}_{uuid_b.replace('-', '')}",
    ]


@pytest.mark.django_db
def test_config_file_waits_for_every_callback_before_finishing(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    uuid_a = "123e4567-e89b-42d3-a456-426614174000"
    uuid_b = "223e4567-e89b-42d3-a456-426614174000"
    task = _mysql(
        name="config-file-wait",
        model_id="config_file",
        task_type="config_file",
        driver_type="job",
        instances=[
            {"inst_uuid": uuid_a, "ip_addr": "10.0.0.8", "model_id": "host"},
            {"inst_uuid": uuid_b, "ip_addr": "10.0.0.9", "model_id": "host"},
        ],
    )
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {config_id: {"status": "accepted", "round_key": "round-15", "task_id": "req-15"} for config_id in kwargs["config_ids"]}
    }
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch("apps.cmdb.nats.nats.ConfigFileService.process_collect_result", return_value={"changed": True})
    from apps.cmdb.nats.nats import receive_config_file_result

    receive_config_file_result({"collect_task_id": task.id, "status": "success", "instance_uuid": uuid_a})
    first = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))
    receive_config_file_result({"collect_task_id": task.id, "status": "error", "instance_uuid": uuid_b})
    second = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert first["data"]["stage"] != "finished"
    assert first["data"]["finished_at"] == ""
    assert second["data"]["stage"] == "failed"
    assert second["data"]["error_stage"] == "collect"
    assert any(item["stage"] == "upload" for item in second["data"]["logs"])


@pytest.mark.django_db
def test_config_file_foreign_callback_does_not_finish_the_run(superuser, monkeypatch, mocker):
    _bypass_permission(monkeypatch)
    uuid_a = "123e4567-e89b-42d3-a456-426614174000"
    uuid_b = "223e4567-e89b-42d3-a456-426614174000"
    foreign = "323e4567-e89b-42d3-a456-426614174000"
    task = _mysql(
        name="config-file-foreign",
        model_id="config_file",
        task_type="config_file",
        driver_type="job",
        instances=[
            {"inst_uuid": uuid_a, "ip_addr": "10.0.0.8", "model_id": "host"},
            {"inst_uuid": uuid_b, "ip_addr": "10.0.0.9", "model_id": "host"},
        ],
    )
    mocker.patch("apps.cmdb.services.immediate_collection.NodeMgmt").return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {config_id: {"status": "accepted", "round_key": "round-15", "task_id": "req-15"} for config_id in kwargs["config_ids"]}
    }
    CollectModelViewSet.as_view({"post": "collect_now"})(_request("post", superuser), pk=task.id)
    mocker.patch("apps.cmdb.nats.nats.ConfigFileService.process_collect_result", return_value={"changed": True})
    from apps.cmdb.nats.nats import receive_config_file_result

    receive_config_file_result({"collect_task_id": task.id, "status": "success", "instance_uuid": uuid_a})
    receive_config_file_result({"collect_task_id": task.id, "status": "success", "instance_uuid": foreign})
    progress = _body(CollectModelViewSet.as_view({"get": "collect_run"})(_request("get", superuser), pk=task.id))

    assert progress["data"]["stage"] != "finished"
    assert progress["data"]["finished_at"] == ""
