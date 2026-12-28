"""统一 OpenAPI 网关：作业脚本执行、状态与详情双租户契约。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.test import APIClient

from apps.base.models import User, UserAPISecret
from apps.job_mgmt.constants import ExecutionStatus, JobType
from apps.job_mgmt.models import JobExecution, Script, Target
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

EXECUTE_URL = "/openapi/v1/job-mgmt/script-execute"
ASYNC_EXECUTE_URL = "/openapi/v1/job-mgmt/script-execute-async"
STATUS_URL = "/openapi/v1/job-mgmt/job-status"
DETAIL_URL = "/openapi/v1/job-mgmt/job-detail"
SCRIPTS_URL = "/openapi/v1/job-mgmt/scripts"
_JOB_OPENAPI_MENUS = ("script_library-View", "quick_exec-Add", "job_record-View")


def _grant_job_openapi_menus(system_user):
    menu_ids = []
    for name in _JOB_OPENAPI_MENUS:
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app="job",
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.get_or_create(
        name="job-openapi-operator",
        app="job",
        defaults={"menu_list": menu_ids},
    )
    role.menu_list = menu_ids
    role.save(update_fields=["menu_list"])
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


@pytest.fixture
def tenant():
    team = Group.objects.create(name="job-exec-a")
    other_team = Group.objects.create(name="job-exec-b")
    user = User.objects.create(username="job-exec-a", domain="a.test.com")
    system_user = SystemUser.objects.create(username=user.username, domain=user.domain, group_list=[team.id])
    _grant_job_openapi_menus(system_user)
    token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=user.username,
        domain=user.domain,
        api_secret=UserAPISecret.hash_api_secret(token),
        team=team.id,
    )
    other_user = User.objects.create(username="job-exec-b", domain="b.test.com")
    other_system_user = SystemUser.objects.create(
        username=other_user.username,
        domain=other_user.domain,
        group_list=[other_team.id],
    )
    _grant_job_openapi_menus(other_system_user)
    other_token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=other_user.username,
        domain=other_user.domain,
        api_secret=UserAPISecret.hash_api_secret(other_token),
        team=other_team.id,
    )
    target = Target.objects.create(name="web-01", ip="10.0.0.1", team=[team.id], ssh_user="qa", ssh_password="qa-placeholder")
    other_target = Target.objects.create(name="db-01", ip="10.0.0.2", team=[other_team.id], ssh_user="qa", ssh_password="qa-placeholder")
    return SimpleNamespace(
        team=team,
        other_team=other_team,
        user=user,
        token=token,
        other_user=other_user,
        other_token=other_token,
        target=target,
        other_target=other_target,
    )


def _auth(tenant):
    return {"HTTP_AUTHORIZATION": f"Bearer {tenant.token}"}


def _other_auth(tenant):
    return {"HTTP_AUTHORIZATION": f"Bearer {tenant.other_token}"}


def _execute_body(tenant, **overrides):
    payload = {
        "name": "补丁安装",
        "target_source": "manual",
        "target_list": [{"target_id": tenant.target.id, "name": tenant.target.name, "ip": tenant.target.ip}],
        "script_type": "shell",
        "script_content": "echo hello",
    }
    payload.update(overrides)
    return payload


def test_job_openapi_without_menu_returns_perm_missing_before_validation():
    """有效令牌但没有作业菜单时，网关在参数校验和执行之前返回 403。"""
    team = Group.objects.create(name="job-no-menu")
    user = User.objects.create(username="job-no-menu", domain="no-menu.test")
    SystemUser.objects.create(username=user.username, domain=user.domain, group_list=[team.id])
    token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=user.username,
        domain=user.domain,
        api_secret=UserAPISecret.hash_api_secret(token),
        team=team.id,
    )
    client = APIClient()
    auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
    cases = [
        ("post", SCRIPTS_URL),
        ("post", EXECUTE_URL),
        ("post", ASYNC_EXECUTE_URL),
        ("post", STATUS_URL),
        ("get", DETAIL_URL),
        ("post", "/openapi/v1/job-mgmt/file-distribute"),
    ]
    with patch("apps.job_mgmt.nats_api.execute_script_task.delay") as execute_delay, patch(
        "apps.job_mgmt.nats_api.distribute_files_task.delay"
    ) as distribute_delay:
        for method, url in cases:
            response = getattr(client, method)(url, {}, format="json", **auth)
            assert response.status_code == 403, (url, response.status_code, response.json())
            assert response.json()["code"] == "PERM_MISSING", (url, response.json())
        execute_delay.assert_not_called()
        distribute_delay.assert_not_called()


def test_api_tenant_can_execute_script_on_own_target(tenant):
    with patch("apps.job_mgmt.nats_api.DangerousChecker.check_command") as mock_check, patch(
        "apps.job_mgmt.nats_api.execute_script_task.delay"
    ) as mock_delay:
        mock_check.return_value = MagicMock(can_execute=True, forbidden=[])
        mock_delay.return_value.id = "celery-1"
        response = APIClient().post(EXECUTE_URL, _execute_body(tenant), format="json", **_auth(tenant))

    assert response.status_code == 200, response.json()
    execution = JobExecution.objects.get(id=response.json()["data"]["task_id"])
    assert execution.team == [tenant.team.id]
    assert execution.created_by == tenant.user.username[:32]
    assert execution.executor_user == tenant.user.username
    assert execution.script_content == "echo hello"
    mock_delay.assert_called_once()


def test_api_tenant_cannot_execute_script_on_other_tenant_target(tenant):
    with patch("apps.job_mgmt.nats_api.execute_script_task.delay") as mock_delay:
        response = APIClient().post(
            EXECUTE_URL,
            _execute_body(
                tenant,
                target_list=[{"target_id": tenant.other_target.id, "name": tenant.other_target.name, "ip": tenant.other_target.ip}],
            ),
            format="json",
            **_auth(tenant),
        )

    assert response.status_code == 403
    assert response.json()["code"] == "TEAM_OUT_OF_SCOPE"
    assert not JobExecution.objects.filter(name="补丁安装").exists()
    mock_delay.assert_not_called()


def test_script_execute_scope_reject_logs_stable_template(tenant):
    with patch("apps.job_mgmt.openapi_api.logger.warning") as mock_log, patch("apps.job_mgmt.nats_api.execute_script_task.delay") as mock_delay:
        response = APIClient().post(
            EXECUTE_URL,
            _execute_body(
                tenant,
                target_list=[{"target_id": tenant.other_target.id, "name": tenant.other_target.name, "ip": tenant.other_target.ip}],
            ),
            format="json",
            **_auth(tenant),
        )

    assert response.status_code == 403
    mock_delay.assert_not_called()
    template, user, domain, team_id, target_source, target_count, target_ids, reason = mock_log.call_args.args
    assert "%s" in template
    assert "user=%s" in template
    assert user == tenant.user.username
    assert domain == tenant.user.domain
    assert team_id == tenant.team.id
    assert target_source == "manual"
    assert target_count == 1
    assert target_ids == [tenant.other_target.id]
    formatted = template % (user, domain, team_id, target_source, target_count, target_ids, reason)
    assert tenant.user.username in formatted
    assert str(tenant.other_target.id) in formatted
    assert "无权访问该组织" in reason


def test_script_execute_forged_team_is_rejected(tenant):
    with patch("apps.job_mgmt.nats_api.execute_script_task.delay") as mock_delay:
        response = APIClient().post(
            EXECUTE_URL,
            _execute_body(tenant, team=[tenant.other_team.id]),
            format="json",
            **_auth(tenant),
        )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    mock_delay.assert_not_called()


def test_api_tenant_can_read_own_job_status(tenant):
    own = JobExecution.objects.create(
        name="own",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.RUNNING,
        team=[tenant.team.id],
        total_count=2,
        success_count=1,
    )
    foreign = JobExecution.objects.create(
        name="foreign",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        team=[tenant.other_team.id],
    )
    response = APIClient().post(
        STATUS_URL,
        {"task_ids": [own.id, foreign.id, 99999]},
        format="json",
        **_auth(tenant),
    )

    assert response.status_code == 200, response.json()
    by_id = {item["task_id"]: item for item in response.json()["data"]}
    assert by_id[own.id]["status"] == ExecutionStatus.RUNNING
    assert by_id[foreign.id] == {"task_id": foreign.id, "status": "not_found"}
    assert by_id[99999] == {"task_id": 99999, "status": "not_found"}


def test_api_tenant_cannot_read_other_org_job_status(tenant):
    own = JobExecution.objects.create(
        name="own",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.RUNNING,
        team=[tenant.team.id],
    )
    response = APIClient().post(
        STATUS_URL,
        {"task_ids": [own.id]},
        format="json",
        **_other_auth(tenant),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"] == [{"task_id": own.id, "status": "not_found"}]


def test_job_status_forged_team_is_rejected(tenant):
    response = APIClient().post(
        STATUS_URL,
        {"task_ids": [1], "team": [tenant.other_team.id]},
        format="json",
        **_auth(tenant),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_read_own_job_detail(tenant):
    own = JobExecution.objects.create(
        name="own-detail",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        team=[tenant.team.id],
        script_content="echo secret",
        execution_results=[{"stdout": "ok"}],
    )
    response = APIClient().get(DETAIL_URL, {"task_id": own.id}, **_auth(tenant))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["task_id"] == own.id
    assert data["script_content"] == "echo secret"
    assert data["detail_limited"] is False


def test_api_tenant_cannot_read_other_org_job_detail(tenant):
    own = JobExecution.objects.create(
        name="hidden-detail",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        team=[tenant.team.id],
        script_content="echo secret",
    )
    response = APIClient().get(DETAIL_URL, {"task_id": own.id}, **_other_auth(tenant))

    assert response.status_code == 400
    body = response.json()
    assert body["result"] is False
    assert body["code"] == "BUSINESS_REJECTED"
    assert body["message"] == "任务不存在"
    assert "script_content" not in (body.get("data") or {})


def test_job_detail_forged_team_is_rejected(tenant):
    response = APIClient().get(
        DETAIL_URL,
        {"task_id": 1, "team": tenant.other_team.id},
        **_auth(tenant),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def _async_body(tenant, **overrides):
    payload = _execute_body(tenant)
    payload["callback_context"] = {
        "callback_url": "https://example.com/openapi/v1/itsm/openapi/v1/action_components/callback/",
        "callback_token": "tok-async-1",
        "operator": "system",
        "timeout": 3600,
    }
    payload.update(overrides)
    return payload


def test_api_tenant_can_submit_async_script_on_own_target(tenant):
    with patch("apps.job_mgmt.nats_api.DangerousChecker.check_command") as mock_check, patch(
        "apps.job_mgmt.nats_api.execute_script_task.delay"
    ) as mock_delay, patch("apps.job_mgmt.nats_api.SSRFValidator.validate_callback"):
        mock_check.return_value = MagicMock(can_execute=True, forbidden=[])
        mock_delay.return_value.id = "celery-async-1"
        response = APIClient().post(ASYNC_EXECUTE_URL, _async_body(tenant), format="json", **_auth(tenant))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["accepted"] is True
    execution = JobExecution.objects.get(id=int(data["execution_id"]))
    assert execution.team == [tenant.team.id]
    assert execution.async_callback_context["callback_token"] == "tok-async-1"
    assert execution.callback_url in ("", None)
    mock_delay.assert_called_once()


def test_api_tenant_cannot_submit_async_script_on_other_tenant_target(tenant):
    with patch("apps.job_mgmt.nats_api.execute_script_task.delay") as mock_delay:
        response = APIClient().post(
            ASYNC_EXECUTE_URL,
            _async_body(
                tenant,
                target_list=[{"target_id": tenant.other_target.id, "name": tenant.other_target.name, "ip": tenant.other_target.ip}],
            ),
            format="json",
            **_auth(tenant),
        )

    assert response.status_code == 403
    assert response.json()["code"] == "TEAM_OUT_OF_SCOPE"
    assert not JobExecution.objects.filter(async_callback_key__isnull=False).exists()
    mock_delay.assert_not_called()


def test_async_script_execute_forged_team_is_rejected(tenant):
    with patch("apps.job_mgmt.nats_api.execute_script_task.delay") as mock_delay:
        response = APIClient().post(
            ASYNC_EXECUTE_URL,
            _async_body(tenant, team=[tenant.other_team.id]),
            format="json",
            **_auth(tenant),
        )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    mock_delay.assert_not_called()


def _create_scripts(tenant):
    own = Script.objects.create(
        name="打印测试",
        description="ITSM 联调",
        content="echo itsm-job-ok",
        script_type="shell",
        timeout=60,
        team=[tenant.team.id],
    )
    Script.objects.create(
        name="foreign-hidden",
        content="echo secret",
        script_type="shell",
        timeout=60,
        team=[tenant.other_team.id],
    )
    return own


def test_api_tenant_can_list_own_scripts(tenant):
    own = _create_scripts(tenant)
    response = APIClient().post(SCRIPTS_URL, {"page": 1, "page_size": 20}, format="json", **_auth(tenant))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    names = [item["name"] for item in data["items"]]
    ids = [item["id"] for item in data["items"]]
    assert data["count"] == 1
    assert names == ["打印测试"]
    assert ids == [str(own.id)]
    assert "content" not in data["items"][0]
    assert "script_content" not in data["items"][0]
    assert "params" in data["items"][0]


def test_api_tenant_cannot_list_other_org_scripts(tenant):
    _create_scripts(tenant)
    response = APIClient().post(SCRIPTS_URL, {"page": 1, "page_size": 20}, format="json", **_other_auth(tenant))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    names = [item["name"] for item in data["items"]]
    assert data["count"] == 1
    assert names == ["foreign-hidden"]
    assert "打印测试" not in names


def test_script_list_forged_team_is_rejected(tenant):
    response = APIClient().post(
        SCRIPTS_URL,
        {"page": 1, "page_size": 20, "team": [tenant.other_team.id]},
        format="json",
        **_auth(tenant),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_execute_library_script_on_own_target(tenant):
    own = _create_scripts(tenant)
    body = {
        "script_id": own.id,
        "target_source": "manual",
        "target_list": [{"target_id": tenant.target.id, "name": tenant.target.name, "ip": tenant.target.ip}],
    }
    with patch("apps.job_mgmt.nats_api.DangerousChecker.check_command") as mock_check, patch(
        "apps.job_mgmt.nats_api.execute_script_task.delay"
    ) as mock_delay:
        mock_check.return_value = MagicMock(can_execute=True, forbidden=[])
        mock_delay.return_value.id = "celery-lib-1"
        response = APIClient().post(EXECUTE_URL, body, format="json", **_auth(tenant))

    assert response.status_code == 200, response.json()
    execution = JobExecution.objects.get(id=response.json()["data"]["task_id"])
    assert execution.script_content == "echo itsm-job-ok"
    assert execution.name == "打印测试"
    assert execution.script_type == "shell"
    mock_delay.assert_called_once()


def test_api_tenant_cannot_execute_other_org_library_script(tenant):
    own = _create_scripts(tenant)
    foreign = Script.objects.get(name="foreign-hidden")
    body = {
        "script_id": foreign.id,
        "target_source": "manual",
        "target_list": [{"target_id": tenant.target.id, "name": tenant.target.name, "ip": tenant.target.ip}],
    }
    with patch("apps.job_mgmt.nats_api.execute_script_task.delay") as mock_delay:
        response = APIClient().post(EXECUTE_URL, body, format="json", **_auth(tenant))

    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"
    assert "脚本不存在" in response.json()["message"]
    assert not JobExecution.objects.filter(name="foreign-hidden").exists()
    mock_delay.assert_not_called()
    assert own.id != foreign.id


def test_api_tenant_can_submit_async_library_script(tenant):
    own = _create_scripts(tenant)
    body = _async_body(tenant, script_id=own.id)
    body.pop("name", None)
    body.pop("script_type", None)
    body.pop("script_content", None)
    with patch("apps.job_mgmt.nats_api.DangerousChecker.check_command") as mock_check, patch(
        "apps.job_mgmt.nats_api.execute_script_task.delay"
    ) as mock_delay, patch("apps.job_mgmt.nats_api.SSRFValidator.validate_callback"):
        mock_check.return_value = MagicMock(can_execute=True, forbidden=[])
        mock_delay.return_value.id = "celery-lib-async-1"
        response = APIClient().post(ASYNC_EXECUTE_URL, body, format="json", **_auth(tenant))

    assert response.status_code == 200, response.json()
    execution = JobExecution.objects.get(id=int(response.json()["data"]["execution_id"]))
    assert execution.script_content == "echo itsm-job-ok"
    assert execution.name == "打印测试"
    mock_delay.assert_called_once()


@pytest.mark.parametrize("endpoint", ["openapi_script_execute", "openapi_script_execute_async"])
def test_rejected_script_only_logs_bounded_identifiers(tenant, endpoint, caplog, mocker):
    from apps.job_mgmt import openapi_api

    sentinel = "PRIVATE_SCRIPT_SENTINEL"
    run = mocker.patch.object(openapi_api, "_run_script_execute")
    ids = list(range(10001, 10026))
    params = {
        "team": [tenant.team.id],
        "user_info": {"user": "actor", "domain": "test"},
        "target_source": "manual",
        "target_list": [{"target_id": pk, "name": sentinel} for pk in ids],
        "script_content": sentinel,
        "params": [sentinel],
    }
    if endpoint.endswith("_async"):
        params["callback_context"] = {"callback_token": sentinel}

    result = getattr(openapi_api, endpoint)(**params)
    run.assert_not_called()
    assert result == {"result": False, "message": "部分目标不存在或无权访问该组织的目标"}
    records = [record for record in caplog.records if record.name == openapi_api.logger.name]
    assert len(records) == 1
    record = records[0]
    assert not record.exc_info and record.levelname == "WARNING"
    assert record.msg == f"[{endpoint}] scope rejected: user=%s domain=%s team=%s target_source=%s target_count=%s target_ids=%s reason=%s"
    assert record.args == ("actor", "test", tenant.team.id, "manual", len(ids), ids[:20], result["message"])
    assert record.getMessage() == (
        f"[{endpoint}] scope rejected: user=actor domain=test team={tenant.team.id} target_source=manual "
        f"target_count=25 target_ids={ids[:20]} reason={result['message']}"
    )
    assert sentinel not in caplog.text


@pytest.mark.parametrize("collision", [False, True])
def test_retrying_script_keeps_the_original_execution(tenant, miss_first_job_replay, collision):
    body = _execute_body(tenant, idempotency_key="first-request")
    with (
        patch("apps.job_mgmt.nats_api.DangerousChecker.check_command", return_value=MagicMock(can_execute=True, forbidden=[])),
        patch("apps.job_mgmt.nats_api.execute_script_task.delay") as delay,
    ):
        delay.return_value.id = "celery-replay"
        first = APIClient().post(EXECUTE_URL, body, format="json", **_auth(tenant))
        if collision:
            miss_first_job_replay()
        repeated = APIClient().post(EXECUTE_URL, body, format="json", **_auth(tenant))
        changed = APIClient().post(EXECUTE_URL, {**body, "script_content": "echo changed"}, format="json", **_auth(tenant))
        denied = APIClient().post(EXECUTE_URL, body, format="json", **_other_auth(tenant))
    assert denied.status_code == 403
    assert changed.json()["data"] == repeated.json()["data"]
    assert JobExecution.objects.get().script_content == body["script_content"]
    assert first.status_code == repeated.status_code == 200
    assert first.json()["data"]["task_id"] == repeated.json()["data"]["task_id"]
    assert repeated.json()["data"]["idempotent_replay"] is True
    delay.assert_called_once()


def test_async_script_replays_submission_key_without_replacing_callback(tenant):
    body = _async_body(tenant, idempotency_key="async-request")
    with (
        patch("apps.job_mgmt.nats_api.DangerousChecker.check_command", return_value=MagicMock(can_execute=True, forbidden=[])),
        patch("apps.job_mgmt.nats_api.execute_script_task.delay") as delay,
        patch("apps.job_mgmt.nats_api.SSRFValidator.validate_callback"),
    ):
        delay.return_value.id = "celery-async-replay"
        first = APIClient().post(ASYNC_EXECUTE_URL, body, format="json", **_auth(tenant))
        body["callback_context"]["callback_token"] = "different-callback"
        replay = APIClient().post(ASYNC_EXECUTE_URL, body, format="json", **_auth(tenant))
    assert first.status_code == replay.status_code == 200
    assert first.json()["data"] == replay.json()["data"]
    execution = JobExecution.objects.get(pk=first.json()["data"]["execution_id"])
    assert execution.async_callback_context["callback_token"] == "tok-async-1"
    delay.assert_called_once()


def test_same_submission_key_is_independent_in_different_teams(tenant):
    body = _execute_body(tenant, idempotency_key="same")
    other = {**body, "target_list": [{"target_id": tenant.other_target.pk}]}
    with (
        patch("apps.job_mgmt.nats_api.DangerousChecker.check_command", return_value=MagicMock(can_execute=True, forbidden=[])),
        patch("apps.job_mgmt.nats_api.execute_script_task.delay") as delay,
    ):
        delay.return_value.id = "celery-test"
        first = APIClient().post(EXECUTE_URL, body, format="json", **_auth(tenant))
        second = APIClient().post(EXECUTE_URL, other, format="json", **_other_auth(tenant))
    assert first.status_code == second.status_code == 200
    assert JobExecution.objects.get(pk=first.json()["data"]["task_id"]).team == [tenant.team.pk]
    assert JobExecution.objects.get(pk=second.json()["data"]["task_id"]).team == [tenant.other_team.pk]
    assert delay.call_count == 2
