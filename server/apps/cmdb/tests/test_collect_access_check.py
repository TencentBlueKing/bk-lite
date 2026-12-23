import json

import pytest

from apps.cmdb.constants.constants import CollectRunStatusType
from apps.cmdb.models.collect_access_check import CollectAccessCheck, CollectAccessCheckRow
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.services.collect_access_check_service import CollectAccessCheckService, apply_access_check_callback
from apps.cmdb.services.collect_service import CollectModelService
from apps.cmdb.services.stargazer_collect_trigger import StargazerCollectTriggerClient

pytestmark = pytest.mark.django_db


def _task(**overrides):
    payload = {
        "name": "access-check-task",
        "task_type": "protocol",
        "driver_type": "protocol",
        "model_id": "mysql",
        "team": [1],
        "timeout": 60,
        "cycle_value_type": "cycle",
        "ip_range": "10.0.0.8,10.0.0.9",
        "credential": [
            {"credential_id": "credential-1", "name": "凭据 1", "password": "secret-value"},
            {"credential_id": "credential-2", "name": "凭据 2", "password": "other-secret", "target_host": "10.0.0.9"},
        ],
        "params": {},
        "enabled": True,
    }
    payload.update(overrides)
    return CollectModels.objects.create(**payload)


class _Hosts:
    def get_hosts(self):
        return "hosts", "10.0.0.8,10.0.0.9"


@pytest.mark.parametrize(
    "model_id",
    [
        "k8s",
        "k8s_cluster",
        "ip",
        "ip_discovery",
    ],
)
def test_out_of_scope_task_is_rejected_without_calling_stargazer(model_id, mocker):
    client = mocker.patch("apps.cmdb.services.stargazer_collect_trigger.StargazerCollectTriggerClient.admit_access_check")
    task_type = "ip" if model_id in {"ip", "ip_discovery"} else "k8s" if model_id in {"k8s", "k8s_cluster"} else "protocol"
    task = _task(name=f"out-{model_id}", model_id=model_id, task_type=task_type, driver_type="protocol")

    response = CollectAccessCheckService.start(task, "admin")

    assert response.status_code == 400
    assert json.loads(response.content)["data"]["error_code"] == "out_of_scope"
    client.assert_not_called()
    assert CollectAccessCheck.objects.filter(task=task).count() == 0


def test_ip_task_type_is_rejected_even_when_model_id_is_in_scope(mocker):
    client = mocker.patch("apps.cmdb.services.stargazer_collect_trigger.StargazerCollectTriggerClient.admit_access_check")
    task = _task(name="out-ip-type", model_id="mysql", task_type="ip", driver_type="protocol")

    response = CollectAccessCheckService.start(task, "admin")

    assert response.status_code == 400
    assert json.loads(response.content)["data"]["error_code"] == "out_of_scope"
    client.assert_not_called()


def test_ip_range_is_one_row_per_address(mocker):
    class _RangeHosts:
        def get_hosts(self):
            return "hosts", "127.0.0.1-127.0.0.3,10.0.0.8"

    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_RangeHosts(),
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {kwargs["config_ids"][0]: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"}}
    }
    task = _task(
        ip_range="127.0.0.1-127.0.0.3,10.0.0.8",
        credential=[{"credential_id": "credential-1", "name": "凭据 1", "password": "secret-value"}],
    )

    response = CollectAccessCheckService.start(task, "admin")

    body = json.loads(response.content)
    assert response.status_code == 202
    assert [row["target"] for row in body["data"]["rows"]] == [
        "127.0.0.1",
        "127.0.0.2",
        "127.0.0.3",
        "10.0.0.8",
    ]
    assert {row["conclusion"] for row in body["data"]["rows"]} == {"pending"}
    assert body["data"]["total_count"] == 4


def _accept_access_check(mocker):
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {kwargs["config_ids"][0]: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"}}
    }
    return node


def test_mysql_instance_target_uses_instance_ip(mocker):
    _accept_access_check(mocker)
    task = _task(
        name="mysql-instance",
        ip_range="",
        instances=[{"inst_uuid": "11111111-1111-4111-8111-111111111111", "ip_addr": "10.0.0.8", "inst_name": "db-a"}],
        credential=[{"credential_id": "credential-1", "name": "凭据 1", "password": "secret-value"}],
    )

    response = CollectAccessCheckService.start(task, "admin")

    body = json.loads(response.content)
    assert response.status_code == 202
    assert [row["target"] for row in body["data"]["rows"]] == ["10.0.0.8"]


def test_cloud_instance_without_endpoint_uses_logical_collect_target(mocker):
    _accept_access_check(mocker)
    task = _task(
        name="aliyun-instance",
        task_type="cloud",
        model_id="aliyun_account",
        ip_range="",
        instances=[{"inst_uuid": "9099ee81-e550-4fa2-9590-ca9e69411105", "inst_name": "aliyun1", "model_id": "aliyun_account"}],
        credential=[{"accessKey": "access-key-sentinel", "accessSecret": "access-secret-sentinel", "regions": {"resource_id": "cn-shenzhen"}}],
    )

    response = CollectAccessCheckService.start(task, "admin")

    body = json.loads(response.content)
    assert response.status_code == 202, body
    assert [row["target"] for row in body["data"]["rows"]] == [f"cmdb_{task.id}"]
    assert "access-key-sentinel" not in response.content.decode()
    assert "access-secret-sentinel" not in response.content.decode()


def test_cloud_instance_with_endpoint_keeps_endpoint_target(mocker):
    _accept_access_check(mocker)
    task = _task(
        name="aliyun-endpoint",
        task_type="cloud",
        model_id="aliyun_account",
        ip_range="",
        instances=[{"inst_uuid": "9099ee81-e550-4fa2-9590-ca9e69411105", "inst_name": "aliyun1", "endpoint": "ecs.example.com"}],
        credential=[{"accessKey": "ak", "accessSecret": "sk", "regions": {"resource_id": "cn-shenzhen"}}],
    )

    response = CollectAccessCheckService.start(task, "admin")

    body = json.loads(response.content)
    assert response.status_code == 202, body
    assert [row["target"] for row in body["data"]["rows"]] == ["ecs.example.com"]


def test_task_without_ip_range_or_instances_still_has_no_target(mocker):
    client = _accept_access_check(mocker)
    task = _task(name="empty-target", ip_range="", instances=[], credential=[{"credential_id": "credential-1", "name": "凭据 1"}])

    response = CollectAccessCheckService.start(task, "admin")

    assert response.status_code == 400
    assert json.loads(response.content)["message"] == "采集任务没有目标"
    client.return_value.run_telegraf_child_configs_once.assert_not_called()


def test_in_scope_start_keeps_task_status_and_hides_secrets(mocker):
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {kwargs["config_ids"][0]: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"}}
    }
    task = _task()

    response = CollectAccessCheckService.start(task, "admin")

    task.refresh_from_db()
    body = json.loads(response.content)
    assert response.status_code == 202
    assert body["data"]["status"] == "running"
    assert task.exec_status == CollectRunStatusType.NOT_START
    assert task.enabled is True
    assert "secret-value" not in response.content.decode()
    assert "other-secret" not in response.content.decode()
    assert [row["conclusion"] for row in body["data"]["rows"]] == ["pending", "pending", "pending"]
    node.return_value.run_telegraf_child_configs_once.assert_called_once()


@pytest.mark.parametrize(
    "model_id",
    ["host", "redis", "network_config_file", "dell_unity", "ssl_cer", "physcial_server", "highgo", "kingbase", "ibm_storwize", "macrosan", "aix"],
)
def test_expanded_scope_tasks_can_start_access_check(model_id, mocker):
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {kwargs["config_ids"][0]: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"}}
    }
    overrides = {"name": f"in-{model_id}", "model_id": model_id}
    if model_id == "ssl_cer":
        overrides["credential"] = []
        overrides["ip_range"] = "www.example.com"
    task = _task(**overrides)

    response = CollectAccessCheckService.start(task, "admin")

    assert response.status_code == 202
    node.return_value.run_telegraf_child_configs_once.assert_called_once()


def test_ssl_without_login_writes_pending_rows_not_no_credential(mocker):
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {kwargs["config_ids"][0]: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"}}
    }
    task = _task(name="ssl-no-login", model_id="ssl_cer", credential=[], ip_range="www.example.com,bad.example")

    response = CollectAccessCheckService.start(task, "admin")
    rows = json.loads(response.content)["data"]["rows"]

    assert response.status_code == 202
    assert [row["conclusion"] for row in rows] == ["pending", "pending"]
    assert all(row["credential_id"] == "" for row in rows)


def test_custom_plugin_mysql_target_stays_in_scope(mocker):
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {kwargs["config_ids"][0]: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"}}
    }
    task = _task(
        name="custom-mysql",
        model_id="mysql",
        task_type="custom_script",
        driver_type="job",
        params={"custom_plugin_pk": 17},
    )

    response = CollectAccessCheckService.start(task, "admin")

    assert CollectAccessCheckService.in_scope(task) is True
    assert response.status_code == 202


def test_custom_plugin_mysql_target_uses_custom_script_node_params():
    from apps.cmdb.node_configs.config_factory import NodeParamsFactory

    task = _task(
        name="custom-mysql-route",
        model_id="mysql",
        task_type="custom_script",
        driver_type="job",
        params={"custom_plugin_pk": 17},
        access_point=[{"id": "node-1", "ip": "192.0.2.10"}],
    )

    node = NodeParamsFactory.get_node_params(task, resolve_credentials=False)

    assert node.plugin_name == "custom_script_info"
    assert node.supported_model_id == "custom_script"


def test_running_access_check_blocks_execute():
    task = _task(name="running-check")
    check = CollectAccessCheck.objects.create(
        task=task,
        status="running",
        total_count=1,
        finished_count=0,
        started_at=task.created_at,
        operator="admin",
    )
    check.rows.create(
        position=0,
        target="10.0.0.8",
        credential_id="credential-1",
        credential_name="凭据 1",
        conclusion="pending",
    )

    response = CollectModelService.exec_task(task, "admin")

    task.refresh_from_db()
    assert response.status_code == 409
    assert json.loads(response.content)["data"]["error_code"] == "check_running"
    assert task.exec_status == CollectRunStatusType.NOT_START


def test_deleting_the_task_deletes_its_access_check_and_rows():
    task = _task(name="delete-check")
    check = CollectAccessCheck.objects.create(
        task=task,
        status="finished",
        total_count=1,
        finished_count=1,
        started_at=task.created_at,
        operator="admin",
    )
    check.rows.create(
        position=0,
        target="10.0.0.8",
        credential_id="credential-1",
        credential_name="凭据 1",
        conclusion="credential_rejected",
        detail_code="credential_password",
        attempted=True,
    )
    task_id = task.id
    check_id = check.id

    task.delete()

    assert not CollectModels.objects.filter(id=task_id).exists()
    assert not CollectAccessCheck.objects.filter(id=check_id).exists()
    assert not CollectAccessCheckRow.objects.filter(access_check_id=check_id).exists()


def test_remote_rows_replace_pending_without_storing_secrets():
    task = _task(name="remote-rows")
    check = CollectAccessCheck.objects.create(
        task=task,
        status="running",
        total_count=1,
        finished_count=0,
        started_at=task.created_at,
        operator="admin",
    )
    check.rows.create(
        position=0,
        target="10.0.0.8",
        credential_id="credential-1",
        credential_name="凭据 1",
        conclusion="pending",
    )

    CollectAccessCheckService.apply_remote_rows(
        check,
        [
            {
                "target": "10.0.0.8",
                "credential_id": "credential-1",
                "credential_name": "凭据 1",
                "conclusion": "credential_ok",
                "detail_code": "authentication_failed; password=secret-value",
                "attempted": True,
                "password": "secret-value",
            }
        ],
    )

    check.refresh_from_db()
    task.refresh_from_db()
    row = check.rows.get()
    assert check.status == "finished"
    assert row.conclusion == "credential_ok"
    assert row.detail_code == ""
    assert task.exec_status == CollectRunStatusType.NOT_START
    assert "secret-value" not in row.credential_name


def test_timeout_waits_for_every_target_and_does_not_mark_probe_error():
    from datetime import timedelta

    from django.utils.timezone import now

    task = _task(name="timeout-scale", timeout=60)
    check = CollectAccessCheck.objects.create(
        task=task,
        status="running",
        total_count=2,
        finished_count=0,
        started_at=now() - timedelta(seconds=100),
        operator="admin",
    )
    for index, target in enumerate(("10.0.0.8", "10.0.0.9")):
        check.rows.create(
            position=index,
            target=target,
            credential_id="credential-1",
            credential_name="凭据 1",
            conclusion="pending",
        )

    CollectAccessCheckService._expire_if_stale(check, task)

    check.refresh_from_db()
    assert check.status == "running"
    check.started_at = now() - timedelta(seconds=200)
    check.save(update_fields=["started_at"])
    CollectAccessCheckService._expire_if_stale(check, task)
    check.refresh_from_db()
    row = check.rows.get(target="10.0.0.8")
    assert check.status == "failed"
    assert check.error_code == "stargazer_timeout"
    assert row.conclusion == "no_response"
    assert row.detail_code == "stargazer_timeout"
    assert row.attempted is False


def test_system_error_row_drops_exception_text():
    task = _task(name="system-error-row")
    check = CollectAccessCheck.objects.create(
        task=task,
        status="running",
        total_count=1,
        finished_count=0,
        started_at=task.created_at,
        operator="admin",
    )
    check.rows.create(
        position=0,
        target="10.0.0.8",
        credential_id="credential-1",
        credential_name="凭据 1",
        conclusion="pending",
    )

    CollectAccessCheckService.apply_remote_rows(
        check,
        [
            {
                "target": "10.0.0.8",
                "credential_id": "credential-1",
                "credential_name": "凭据 1",
                "conclusion": "system_error",
                "detail_code": "ValueError password=secret-value",
                "attempted": True,
            }
        ],
    )

    row = check.rows.get()
    assert row.conclusion == "system_error"
    assert row.detail_code == ""
    assert "secret-value" not in row.detail_code


def _running_check(name, targets):
    task = _task(name=name)
    check = CollectAccessCheck.objects.create(
        task=task,
        status="running",
        total_count=len(targets),
        finished_count=0,
        started_at=task.created_at,
        operator="admin",
    )
    for index, target in enumerate(targets):
        check.rows.create(
            position=index,
            target=target,
            credential_id="credential-1",
            credential_name="凭据 1",
            conclusion="pending",
        )
    return task, check


def test_batches_keep_the_check_running_until_every_row_returns():
    task, check = _running_check("batch-order", ("10.0.0.8", "10.0.0.9"))

    apply_access_check_callback(
        {
            "collect_task_id": str(task.id),
            "check_id": str(check.id),
            "status": "running",
            "error_code": "",
            "rows": [
                {
                    "target": "10.0.0.8",
                    "credential_id": "credential-1",
                    "credential_name": "凭据 1",
                    "conclusion": "network_unreachable",
                    "detail_code": "tcp_connection_refused",
                    "attempted": False,
                }
            ],
        }
    )

    check.refresh_from_db()
    assert check.status == "running"
    assert check.finished_count == 1
    assert check.rows.get(target="10.0.0.9").conclusion == "pending"

    apply_access_check_callback(
        {
            "collect_task_id": str(task.id),
            "check_id": str(check.id),
            "status": "finished",
            "error_code": "",
            "rows": [
                {
                    "target": "10.0.0.9",
                    "credential_id": "credential-1",
                    "credential_name": "凭据 1",
                    "conclusion": "credential_rejected",
                    "detail_code": "credential_password",
                    "attempted": True,
                }
            ],
        }
    )

    check.refresh_from_db()
    assert check.status == "finished"
    assert check.finished_count == 2
    assert check.error_code == ""
    assert check.rows.get(target="10.0.0.8").detail_code == "tcp_connection_refused"


def test_later_batch_can_arrive_before_the_earlier_one():
    task, check = _running_check("batch-reorder", ("10.0.0.8", "10.0.0.9"))
    finished = {
        "collect_task_id": str(task.id),
        "check_id": str(check.id),
        "status": "finished",
        "error_code": "",
        "rows": [
            {
                "target": "10.0.0.9",
                "credential_id": "credential-1",
                "credential_name": "凭据 1",
                "conclusion": "credential_ok",
                "detail_code": "",
                "attempted": True,
            }
        ],
    }
    earlier = {
        "collect_task_id": str(task.id),
        "check_id": str(check.id),
        "status": "running",
        "error_code": "",
        "rows": [
            {
                "target": "10.0.0.8",
                "credential_id": "credential-1",
                "credential_name": "凭据 1",
                "conclusion": "network_unreachable",
                "detail_code": "tcp_connect_timeout",
                "attempted": False,
            }
        ],
    }

    apply_access_check_callback(finished)
    check.refresh_from_db()
    assert check.status == "running"
    assert check.rows.get(target="10.0.0.8").conclusion == "pending"

    apply_access_check_callback(earlier)
    check.refresh_from_db()
    assert check.status == "finished"
    assert check.rows.get(target="10.0.0.8").detail_code == "tcp_connect_timeout"
    assert check.rows.get(target="10.0.0.9").conclusion == "credential_ok"


def test_admission_failure_marks_check_failed_and_returns_error(mocker):
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = RuntimeError("node down")
    task = _task(name="admit-failed")

    response = CollectAccessCheckService.start(task, "admin")

    check = CollectAccessCheck.objects.get(task=task)
    assert response.status_code == 503
    assert json.loads(response.content)["data"]["error_code"] == "stargazer_unavailable"
    assert check.status == "failed"
    assert check.rows.filter(conclusion="pending").count() == 0
    assert check.rows.filter(conclusion="system_error", detail_code="system_error").count() == check.rows.count()


def test_callback_worker_writes_rows_and_ignores_a_finished_check():
    task = _task(name="callback-worker")
    check = CollectAccessCheck.objects.create(
        task=task,
        status="running",
        total_count=1,
        finished_count=0,
        started_at=task.created_at,
        operator="admin",
    )
    check.rows.create(
        position=0,
        target="10.0.0.8",
        credential_id="credential-1",
        credential_name="凭据 1",
        conclusion="pending",
    )
    payload = {
        "collect_task_id": str(task.id),
        "check_id": str(check.id),
        "status": "finished",
        "error_code": "",
        "rows": [
            {
                "target": "10.0.0.8",
                "credential_id": "credential-1",
                "credential_name": "凭据 1",
                "conclusion": "credential_rejected",
                "detail_code": "authentication_failed",
                "attempted": True,
                "password": "secret-value",
            }
        ],
    }

    apply_access_check_callback(payload)
    apply_access_check_callback(payload)

    check.refresh_from_db()
    row = check.rows.get()
    assert check.status == "finished"
    assert row.conclusion == "credential_rejected"
    assert row.detail_code == "authentication_failed"
    assert "secret-value" not in row.credential_name


def test_receive_result_queues_without_secrets(mocker):
    delay = mocker.patch("apps.cmdb.tasks.celery_tasks.apply_access_check_result.delay")
    from apps.cmdb.nats.nats import receive_access_check_result

    result = receive_access_check_result(
        {
            "check_id": "6",
            "collect_task_id": "50",
            "status": "finished",
            "password": "secret-value",
            "rows": [
                {
                    "target": "127.0.0.1",
                    "credential_name": "凭据 1",
                    "conclusion": "credential_ok",
                    "detail_code": "",
                    "attempted": True,
                    "password": "secret-value",
                }
            ],
        }
    )

    assert result == {"accepted": True, "check_id": "6"}
    queued = delay.call_args.args[0]
    assert "secret-value" not in json.dumps(queued)
    assert queued["rows"][0]["target"] == "127.0.0.1"


def test_admit_targets_cloud_region_stargazer(mocker):
    task = _task(name="zone-task", access_point=[{"cloud_name": "zone-a"}])
    mocker.patch.object(
        StargazerCollectTriggerClient,
        "_build_request",
        return_value=("http://stargazer", {}, {"cmdbmodel_id": "mysql", "cmdbhosts": "10.0.0.8"}),
    )
    client = mocker.Mock()
    client.request.return_value = {"success": True, "status": "accepted"}
    stargazer = mocker.patch("apps.cmdb.services.stargazer_collect_trigger.Stargazer")
    stargazer.return_value.client = client

    assert StargazerCollectTriggerClient().admit_access_check(task, task.id) == "accepted"

    assert stargazer.call_args.kwargs["instance_id"] == "zone-a_stargazer"
    sent = client.request.call_args.kwargs
    assert sent["_timeout"] == 10
    assert sent["check_id"] == str(task.id)
    assert sent["collect_task_id"] == str(task.id)
    assert "run_purpose" not in sent
    assert "password" not in sent


def _http(method, user, data=None):
    from rest_framework.test import APIRequestFactory, force_authenticate

    factory = APIRequestFactory()
    call = getattr(factory, method)
    request = call("/x/") if data is None else call("/x/", data=data, format="json")
    request.COOKIES["current_team"] = "1"
    force_authenticate(request, user=user)
    return request


def _json(response):
    if hasattr(response, "render"):
        response.render()
        return json.loads(response.rendered_content)
    return json.loads(response.content)


@pytest.fixture
def superuser(authenticated_user):
    user = authenticated_user
    user.is_superuser = True
    user.group_list = [{"id": 1}]
    user.roles = ["admin"]
    user.domain = "domain.com"
    return user


def _open_access_check(superuser, monkeypatch, mocker, task):
    from apps.cmdb.views.collect import CollectModelViewSet

    monkeypatch.setattr(
        CollectModelViewSet,
        "get_queryset_by_permission",
        lambda self, request, queryset, permission_key=None: queryset,
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")

    def run_once(**kwargs):
        return {
            "channels": {config_id: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"} for config_id in kwargs["config_ids"]}
        }

    node.return_value.run_telegraf_child_configs_once.side_effect = run_once
    return node, CollectModelViewSet


def test_access_check_once_uses_a_temporary_config_and_keeps_the_formal_one(superuser, monkeypatch, mocker):
    from apps.node_mgmt.models import ChildConfig

    task = _task(name="once-test", access_point=[{"id": "node-1"}])
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node, view = _open_access_check(superuser, monkeypatch, mocker, task)
    before = list(ChildConfig.objects.order_by("id").values_list("id", "content"))

    started = view.as_view({"post": "access_check"})(_http("post", superuser), pk=task.id)
    looked = view.as_view({"get": "access_check"})(_http("get", superuser), pk=task.id)
    body = _json(looked)

    assert started.status_code == 202
    assert body["data"]["status"] == "running"
    assert node.return_value.run_telegraf_child_configs_once.call_args.kwargs["config_ids"] == [f"cmdb_{task.id}_test"]
    assert list(ChildConfig.objects.order_by("id").values_list("id", "content")) == before


def test_node_busy_access_check_is_a_channel_failure_without_a_credential_result(superuser, monkeypatch, mocker):
    task = _task(name="busy-test", access_point=[{"id": "node-1"}])
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node, view = _open_access_check(superuser, monkeypatch, mocker, task)
    node.return_value.run_telegraf_child_configs_once.side_effect = None
    node.return_value.run_telegraf_child_configs_once.return_value = {
        "channels": {f"cmdb_{task.id}_test": {"status": "failed", "error_type": "NodeBusy"}}
    }

    view.as_view({"post": "access_check"})(_http("post", superuser), pk=task.id)
    looked = view.as_view({"get": "access_check"})(_http("get", superuser), pk=task.id)
    raw = looked.rendered_content.decode() if hasattr(looked, "rendered_content") else looked.content.decode()
    body = _json(looked)

    assert body["data"]["status"] == "failed"
    assert body["data"]["error_code"] == "node_busy"
    assert "凭据可用" not in raw
    assert "credential_ok" not in raw


def test_probe_callback_writes_credential_rows_without_new_tasks(superuser, monkeypatch, mocker):
    task = _task(name="probe-rows", access_point=[{"id": "node-1"}])
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    _node, view = _open_access_check(superuser, monkeypatch, mocker, task)
    view.as_view({"post": "access_check"})(_http("post", superuser), pk=task.id)
    check = CollectAccessCheck.objects.get(task=task)
    task_count = CollectModels.objects.count()

    apply_access_check_callback(
        {
            "collect_task_id": str(task.id),
            "check_id": str(check.id),
            "status": "finished",
            "error_code": "",
            "rows": [
                {
                    "target": "10.0.0.8",
                    "credential_id": "credential-1",
                    "credential_name": "凭据 1",
                    "conclusion": "credential_ok",
                    "detail_code": "",
                    "attempted": True,
                }
            ],
        }
    )
    looked = view.as_view({"get": "access_check"})(_http("get", superuser), pk=task.id)

    assert CollectModels.objects.count() == task_count
    assert _json(looked)["data"]["rows"][0]["conclusion"] == "credential_ok"


def test_never_tested_lookup_does_not_call_the_node(superuser, monkeypatch, mocker):
    from apps.cmdb.views.collect import CollectModelViewSet

    monkeypatch.setattr(
        CollectModelViewSet,
        "get_queryset_by_permission",
        lambda self, request, queryset, permission_key=None: queryset,
    )
    task = _task(name="never-tested")
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")

    looked = CollectModelViewSet.as_view({"get": "access_check"})(_http("get", superuser), pk=task.id)

    assert looked.status_code == 404
    assert _json(looked)["message"] == "尚未测试"
    node.return_value.run_telegraf_child_configs_once.assert_not_called()


def test_immediate_collect_and_access_check_block_each_other_but_lookup_stays_open(superuser, monkeypatch, mocker):
    from django.utils.timezone import now

    from apps.cmdb.models.immediate_collection_run import ImmediateCollectionRun

    task = _task(name="mutex", access_point=[{"id": "node-1"}])
    mocker.patch(
        "apps.cmdb.services.collect_access_check_service.NodeParamsFactory.get_node_params",
        return_value=_Hosts(),
    )
    node, view = _open_access_check(superuser, monkeypatch, mocker, task)
    started = view.as_view({"post": "access_check"})(_http("post", superuser), pk=task.id)
    assert started.status_code == 202
    collect = view.as_view({"post": "collect_now"})(_http("post", superuser), pk=task.id)
    looked = view.as_view({"get": "access_check"})(_http("get", superuser), pk=task.id)

    assert collect.status_code == 409
    assert _json(looked)["data"]["status"] == "running"
    assert node.return_value.run_telegraf_child_configs_once.call_count == 1

    other = _task(name="mutex-collect", access_point=[{"id": "node-1"}])
    CollectAccessCheck.objects.create(
        task=other,
        status="finished",
        total_count=1,
        finished_count=1,
        started_at=now(),
        operator="admin",
        error_code="",
    )
    ImmediateCollectionRun.objects.create(
        collect_task=other,
        stage="collect",
        operator="admin",
        started_at=now(),
    )
    blocked = view.as_view({"post": "access_check"})(_http("post", superuser), pk=other.id)
    still = view.as_view({"get": "access_check"})(_http("get", superuser), pk=other.id)

    assert blocked.status_code == 409
    assert _json(still)["data"]["status"] == "finished"
    assert node.return_value.run_telegraf_child_configs_once.call_count == 1


def test_config_file_access_check_lists_every_target_and_dispatches_child_ids(mocker):
    import apps.cmdb.node_configs  # noqa: F401

    uuid_a = "123e4567-e89b-42d3-a456-426614174000"
    uuid_b = "223e4567-e89b-42d3-a456-426614174000"
    task = _task(
        name="config-file-check",
        model_id="config_file",
        task_type="config_file",
        driver_type="job",
        ip_range="",
        access_point=[{"id": "node-1"}],
        instances=[
            {"inst_uuid": uuid_a, "ip_addr": "10.0.0.8", "model_id": "host"},
            {"inst_uuid": uuid_b, "ip_addr": "10.0.0.9", "model_id": "host"},
        ],
        credential=[{"credential_id": "credential-1", "name": "凭据 1", "username": "admin", "password": "secret-value"}],
    )
    node = mocker.patch("apps.cmdb.services.collect_access_check_service.NodeMgmt")
    node.return_value.run_telegraf_child_configs_once.side_effect = lambda **kwargs: {
        "channels": {config_id: {"status": "accepted", "task_id": "req-test", "round_key": "round-test"} for config_id in kwargs["config_ids"]}
    }

    response = CollectAccessCheckService.start(task, "admin")
    body = json.loads(response.content)

    assert response.status_code == 202
    assert [row["target"] for row in body["data"]["rows"]] == ["10.0.0.8", "10.0.0.9"]
    assert node.return_value.run_telegraf_child_configs_once.call_args.kwargs["config_ids"] == [
        f"cmdb_{task.id}_{uuid_a.replace('-', '')}_test",
        f"cmdb_{task.id}_{uuid_b.replace('-', '')}_test",
    ]
