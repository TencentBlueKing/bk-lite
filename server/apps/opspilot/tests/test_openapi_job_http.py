"""HTTP 工具在确认、选择和会话约束完成前不向作业网关发执行请求。"""

import json
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.files.storage import FileSystemStorage

from apps.job_mgmt.constants import DangerousLevel, ExecutionStatus, JobType
from apps.job_mgmt.models import DangerousRule, JobExecution, Playbook, Script, Target
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.metis.llm.tools.openapi_http import invoke_openapi_http
from apps.opspilot.models import ChatAttachment, LLMSkill, SkillChannel, SkillConversation, SkillConversationMessage
from apps.opspilot.services.builtin_openapi_token import derive_builtin_secret
from apps.opspilot.services.job_tool_service import scan_job_watches, stage_distribute_file
from apps.system_mgmt.models import Group, SystemAPIToken
from apps.system_mgmt.models import User as SystemUser

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _local_cache(settings, monkeypatch):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "openapi-job-http"}}
    cache.clear()

    def _through_handler(self, data, timeout=30):
        from apps.job_mgmt.nats_opspilot import job_opspilot_action

        return job_opspilot_action(data)

    monkeypatch.setattr("apps.rpc.job_mgmt.JobMgmt.job_opspilot_action", _through_handler)
    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway._job_object_size", lambda file_key: 8)
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._publish_job_file", lambda *args, **kwargs: None)
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._discard_job_file", lambda *args, **kwargs: None)
    yield
    cache.clear()


@pytest.fixture
def staged_storage(tmp_path, monkeypatch):
    storage = FileSystemStorage(location=tmp_path, base_url="/staged/")
    monkeypatch.setattr(ChatAttachment._meta.get_field("file"), "storage", storage)
    return storage


def _token():
    secret = derive_builtin_secret()
    SystemAPIToken.objects.create(
        system_id="opspilot-built-in",
        name="opspilot-built-in",
        secret_hash=SystemAPIToken.hash_secret(secret),
        scope={"mode": "allowlist", "endpoints": ["POST job-mgmt/script-execute"]},
        enabled=True,
        created_by="system",
        created_by_domain="domain.com",
    )


def _org(target_id=None):
    team = Group.objects.create(name="job-http-a")
    SystemUser.objects.create(username="alice", domain="example.com", group_list=[team.id])
    target = Target.objects.create(id=target_id, name="web-1", ip="10.0.0.8", os_type="linux", team=[team.id], ssh_user="qa", ssh_password="qa")
    return team, target


def _conversation(session_id, team_id):
    skill = LLMSkill.objects.create(name=f"skill-{session_id}", team=[team_id], usage_team=[team_id], tools=[{"id": -14, "name": "openapi_http"}])
    channel = SkillChannel.objects.create(skill=skill, channel_type=SkillChannelChoices.WEB_CHAT, enabled=True, usage_team=[team_id])
    return SkillConversation.objects.create(session_id=session_id, skill=skill, channel=channel, external_user_id="alice@example.com")


def _config(team_id, message="", session="sess-job", **extra):
    configurable = {
        "caller_identity": {
            "username": "alice",
            "domain": "example.com",
            "team_id": team_id,
            "include_children": False,
        },
        "skill_session_id": session,
        "user_message": message,
    }
    configurable.update(extra)
    return {"configurable": configurable}


def _execute_body(target, content="echo hello"):
    return {
        "name": "检查",
        "target_source": "manual",
        "target_list": [{"target_id": target.id, "name": target.name, "ip": target.ip}],
        "script_type": "shell",
        "script_content": content,
    }


def test_unconfirmed_execute_does_not_send():
    _token()
    team, target = _org()
    _conversation("sess-job", team.id)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        result = invoke_openapi_http("POST", "job-mgmt/script-execute", _execute_body(target), None, _config(team.id, "执行 echo hello"))

    assert result["success"] is True
    assert result["data"]["ask"] is True
    assert result["data"]["job_confirmation_id"]
    send.assert_not_called()
    assert JobExecution.objects.count() == 0


def test_changed_body_after_confirm_does_not_send():
    _token()
    team, target = _org()
    _conversation("sess-job", team.id)
    body = _execute_body(target)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        first = invoke_openapi_http("POST", "job-mgmt/script-execute", body, None, _config(team.id, "执行 echo hello"))
        changed = dict(body)
        changed["script_content"] = "echo changed"
        second = invoke_openapi_http(
            "POST",
            "job-mgmt/script-execute",
            changed,
            None,
            _config(
                team.id,
                "确认执行",
                job_confirmation_reply={"id": first["data"]["job_confirmation_id"], "decision": "confirm"},
            ),
        )

    assert first["data"]["ask"] is True
    assert second["data"]["ask"] is True
    assert second["data"]["job_confirmation_id"] != first["data"]["job_confirmation_id"]
    send.assert_not_called()


def test_matching_confirm_sends_once():
    _token()
    team, target = _org()
    _conversation("sess-job", team.id)
    body = _execute_body(target)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        first = invoke_openapi_http("POST", "job-mgmt/script-execute", body, None, _config(team.id, "执行 echo hello"))
        send.return_value = (200, json.dumps({"result": True, "data": {"task_id": 41}}))
        second = invoke_openapi_http(
            "POST",
            "job-mgmt/script-execute",
            body,
            None,
            _config(
                team.id,
                "确认执行",
                job_confirmation_reply={"id": first["data"]["job_confirmation_id"], "decision": "confirm"},
            ),
        )

    assert second["success"] is True
    send.assert_called_once()
    sent_body = json.loads(send.call_args.args[3].decode("utf-8"))
    assert sent_body["script_content"] == "echo hello"
    assert "team" not in sent_body


def test_os_mismatch_does_not_ask_or_send():
    _token()
    team, target = _org()
    target.os_type = "windows"
    target.save(update_fields=["os_type"])
    _conversation("sess-job", team.id)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        result = invoke_openapi_http("POST", "job-mgmt/script-execute", _execute_body(target), None, _config(team.id, "执行 echo hello"))

    assert result["success"] is False
    assert "没有提交作业" in result["error"]
    send.assert_not_called()


def test_unnamed_library_script_asks_before_confirm():
    _token()
    team, target = _org()
    script = Script.objects.create(name="库脚本", content="echo from-library", script_type="shell", team=[team.id])
    _conversation("sess-job", team.id)
    body = {
        "script_id": script.id,
        "target_source": "manual",
        "target_list": [{"target_id": target.id}],
    }
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        result = invoke_openapi_http("POST", "job-mgmt/script-execute", body, None, _config(team.id, "执行这个脚本"))

    assert result["data"]["ask"] is True
    assert "库脚本" in result["data"]["question"]
    assert "job_confirmation_id" not in result["data"]
    send.assert_not_called()


def test_forbidden_rule_rejects_without_confirm():
    _token()
    team, target = _org()
    DangerousRule.objects.create(name="禁止重启", pattern=r"reboot", level=DangerousLevel.FORBIDDEN, team=[team.id], is_enabled=True)
    _conversation("sess-job", team.id)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        result = invoke_openapi_http(
            "POST",
            "job-mgmt/script-execute",
            _execute_body(target, "reboot"),
            None,
            _config(team.id, "执行 reboot"),
        )

    assert result["success"] is False
    assert "禁止" in result["error"]
    send.assert_not_called()


def test_warning_rule_needs_second_confirm():
    _token()
    team, target = _org()
    DangerousRule.objects.create(name="警告删除", pattern=r"rm -rf", level=DangerousLevel.CONFIRM, team=[team.id], is_enabled=True)
    _conversation("sess-job", team.id)
    body = _execute_body(target, "rm -rf /tmp/demo")
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        first = invoke_openapi_http("POST", "job-mgmt/script-execute", body, None, _config(team.id, "执行清理"))
        second = invoke_openapi_http(
            "POST",
            "job-mgmt/script-execute",
            body,
            None,
            _config(team.id, "确认执行", job_confirmation_reply={"id": first["data"]["job_confirmation_id"], "decision": "confirm"}),
        )

    assert first["data"]["options"] == ["确认执行", "取消"]
    assert second["data"]["options"] == ["确认高危执行", "取消"]
    assert "警告删除" in second["data"]["question"]
    send.assert_not_called()


def test_multi_target_search_hides_ids_and_blocks_unselected_execute():
    _token()
    # 小整数主键也可能出现在 IP 或名称中，使用可区分的标识检验隐藏行为。
    team, target = _org(target_id=742613)
    Target.objects.create(name="web-2", ip="10.0.0.9", os_type="linux", team=[team.id], ssh_user="qa", ssh_password="qa")
    _conversation("sess-job", team.id)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        send.return_value = (
            200,
            json.dumps(
                {
                    "result": True,
                    "data": {
                        "hits": [
                            {"source": "manual", "id": str(target.id), "name": "web-1", "ip": "10.0.0.8"},
                            {"source": "manual", "id": "99", "name": "web-2", "ip": "10.0.0.9"},
                        ]
                    },
                }
            ),
        )
        search = invoke_openapi_http("POST", "job-mgmt/target-search", {"keyword": "web"}, None, _config(team.id, "查 web"))
        blocked = invoke_openapi_http("POST", "job-mgmt/script-execute", _execute_body(target), None, _config(team.id, "执行 echo hello"))

    assert search["data"]["ask"] is True
    assert "hits" not in search["data"]
    assert all(str(target.id) not in option and "99" not in option for option in search["data"]["options"])
    assert blocked["success"] is False
    assert send.call_count == 1


def test_other_session_cannot_use_latest_job_or_staged_file(staged_storage):
    _token()
    team, target = _org()
    own = _conversation("sess-a", team.id)
    _conversation("sess-b", team.id)
    execution = JobExecution.objects.create(name="own", job_type=JobType.SCRIPT, status=ExecutionStatus.RUNNING, team=[team.id])
    SkillConversationMessage.objects.create(
        conversation=own,
        role=SkillConversationMessage.ROLE_ASSISTANT,
        content=json.dumps([{"type": "CUSTOM", "name": "job_record", "value": {"task_id": execution.id, "kind": "script", "status": "pending"}}]),
    )
    stage_distribute_file(owner_key="alice@example.com", team_id=str(team.id), session_key="sess-a", filename="demo.txt", data=b"file-bytes")
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        detail = invoke_openapi_http("GET", "job-mgmt/job-detail", {}, None, _config(team.id, "看结果", session="sess-b"))
        distribute = invoke_openapi_http(
            "POST",
            "job-mgmt/file-distribute",
            {
                "name": "分发",
                "target_source": "manual",
                "target_list": [{"target_id": target.id}],
                "target_path": "/tmp/demo",
                "file_ids": [1],
            },
            None,
            _config(team.id, "把 demo.txt 覆盖到 /tmp/demo", session="sess-b"),
        )

    assert detail["success"] is False
    assert distribute["success"] is False
    send.assert_not_called()


def test_unselected_file_asks_before_send(staged_storage):
    _token()
    team, target = _org()
    _conversation("sess-job", team.id)
    stage_distribute_file(owner_key="alice@example.com", team_id=str(team.id), session_key="sess-job", filename="a.txt", data=b"aaa")
    stage_distribute_file(owner_key="alice@example.com", team_id=str(team.id), session_key="sess-job", filename="b.txt", data=b"bbb")
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        result = invoke_openapi_http(
            "POST",
            "job-mgmt/file-distribute",
            {"name": "分发", "target_source": "manual", "target_list": [{"target_id": target.id}], "target_path": "/tmp/demo"},
            None,
            _config(team.id, "分发到 /tmp/demo，覆盖"),
        )

    assert result["data"]["ask"] is True
    send.assert_not_called()


def test_rerun_asks_before_second_submit():
    _token()
    team, target = _org()
    conversation = _conversation("sess-job", team.id)
    body = _execute_body(target)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        first = invoke_openapi_http("POST", "job-mgmt/script-execute", body, None, _config(team.id, "执行 echo hello"))
        send.return_value = (200, json.dumps({"result": True, "data": {"task_id": 77}}))
        invoke_openapi_http(
            "POST",
            "job-mgmt/script-execute",
            body,
            None,
            _config(team.id, "确认执行", job_confirmation_reply={"id": first["data"]["job_confirmation_id"], "decision": "confirm"}),
        )
        send.reset_mock()
        message = conversation.messages.order_by("-id").first()
        note = json.loads(message.content)
        note[0]["value"]["status"] = "success"
        message.content = json.dumps(note)
        message.save(update_fields=["content"])
        again = invoke_openapi_http("POST", "job-mgmt/script-execute", body, None, _config(team.id, "再执行一次"))

    assert again["data"]["ask"] is True
    assert "确认重跑" in again["data"]["options"]
    send.assert_not_called()


def test_watch_is_not_registered_until_user_agrees():
    _token()
    team, _target = _org()
    conversation = _conversation("sess-job", team.id)
    execution = JobExecution.objects.create(name="running", job_type=JobType.SCRIPT, status=ExecutionStatus.RUNNING, team=[team.id])
    SkillConversationMessage.objects.create(
        conversation=conversation,
        role=SkillConversationMessage.ROLE_ASSISTANT,
        content=json.dumps(
            [
                {
                    "type": "CUSTOM",
                    "name": "job_record",
                    "value": {"task_id": execution.id, "kind": "script", "status": "pending", "session_key": "sess-job"},
                }
            ]
        ),
    )
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        send.return_value = (200, json.dumps({"result": True, "data": {"task_id": execution.id, "status": "running"}}))
        result = invoke_openapi_http("GET", "job-mgmt/job-detail", {"task_id": execution.id}, None, _config(team.id, "看一下结果"))

    assert result["data"]["status"] == "仍在执行"
    assert result["data"]["ask"] is True
    assert result["data"]["options"] == ["定时检查", "不用检查"]
    record = json.loads(conversation.messages.get().content)[0]["value"]
    assert record.get("watch") in (None, {})


def test_watch_scan_does_not_create_another_execution():
    team, _target = _org()
    conversation = _conversation("sess-watch", team.id)
    execution = JobExecution.objects.create(
        name="running",
        job_type=JobType.SCRIPT,
        status=ExecutionStatus.SUCCESS,
        team=[team.id],
        execution_results=[{"name": "web-1", "ip": "10.0.0.8", "stdout": "ok", "stderr": "", "exit_code": 0}],
    )
    SkillConversationMessage.objects.create(
        conversation=conversation,
        role=SkillConversationMessage.ROLE_ASSISTANT,
        content=json.dumps(
            [
                {
                    "type": "CUSTOM",
                    "name": "job_record",
                    "value": {
                        "task_id": execution.id,
                        "kind": "script",
                        "status": "pending",
                        "session_key": "sess-watch",
                        "user": "alice",
                        "domain": "example.com",
                        "team": team.id,
                        "submitted_at": "2026-12-21T00:00:00+00:00",
                        "watch": {
                            "interval_minutes": 60,
                            "next_run_at": "2026-12-20T00:00:00+00:00",
                            "deadline_at": "2026-12-22T00:00:00+00:00",
                            "active": True,
                        },
                    },
                }
            ]
        ),
    )
    with patch(
        "apps.opspilot.services.job_tool_service._call",
        return_value={"result": True, "data": {"task_id": execution.id, "status": "success", "targets": []}},
    ):
        scanned = scan_job_watches()

    assert scanned == 1
    assert JobExecution.objects.count() == 1


def test_other_token_execute_does_not_use_chat_confirmation(tenant=None):
    del tenant
    from rest_framework.test import APIClient

    from apps.base.models import User, UserAPISecret
    from apps.system_mgmt.models import Menu, Role

    team = Group.objects.create(name="job-http-token")
    user = User.objects.create(username="token-user", domain="token.test")
    system_user = SystemUser.objects.create(username=user.username, domain=user.domain, group_list=[team.id])
    menu, _ = Menu.objects.get_or_create(
        name="quick_exec-Add", app="job", defaults={"display_name": "quick_exec-Add", "url": "", "menu_type": "button"}
    )
    role, _ = Role.objects.get_or_create(name="job-http-token", app="job", defaults={"menu_list": [menu.id]})
    role.menu_list = [menu.id]
    role.save(update_fields=["menu_list"])
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])
    token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(username=user.username, domain=user.domain, api_secret=UserAPISecret.hash_api_secret(token), team=team.id)
    target = Target.objects.create(name="web-token", ip="10.0.0.18", os_type="linux", team=[team.id], ssh_user="qa", ssh_password="qa")
    with patch("apps.job_mgmt.nats_api.DangerousChecker.check_command") as mock_check, patch(
        "apps.job_mgmt.nats_api.execute_script_task.delay"
    ) as mock_delay:
        mock_check.return_value.can_execute = True
        mock_check.return_value.forbidden = []
        mock_delay.return_value.id = "celery-token"
        response = APIClient().post(
            "/openapi/v1/job-mgmt/script-execute",
            {
                "name": "直接执行",
                "target_source": "manual",
                "target_list": [{"target_id": target.id}],
                "script_type": "shell",
                "script_content": "echo token",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["task_id"]
    assert "job_confirmation_id" not in response.json()
    mock_delay.assert_called_once()


def test_multi_playbook_query_asks_for_path():
    _token()
    team, _target = _org()
    _conversation("sess-job", team.id)
    Playbook.objects.create(name="巡检", team=[team.id], file_list=[{"name": "a.yml"}])
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        send.return_value = (
            200,
            json.dumps(
                {
                    "result": True,
                    "data": {
                        "items": [
                            {"id": 1, "name": "巡检", "path": "a.yml"},
                            {"id": 2, "name": "发布", "path": "b.yml"},
                        ]
                    },
                }
            ),
        )
        result = invoke_openapi_http("POST", "job-mgmt/playbooks", {}, None, _config(team.id, "查 Playbook"))

    assert result["data"]["ask"] is True
    assert "items" not in result["data"]
    assert all("(1)" not in option and "(2)" not in option for option in result["data"]["options"])
