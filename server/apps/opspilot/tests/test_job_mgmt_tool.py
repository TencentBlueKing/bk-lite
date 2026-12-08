"""作业工具：模型可读取执行输出，暂存文件和定时检查都不重新提交。"""

import json
import subprocess
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
from django.core.files.storage import FileSystemStorage
from django.utils import timezone

from apps.job_mgmt.constants import ExecutionStatus, OSType
from apps.job_mgmt.models import DistributionFile, JobExecution, Playbook, Script, Target
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.metis.llm.middleware.tool_runtime import ToolTimeoutMiddleware
from apps.opspilot.models import ChatAttachment, LLMSkill, SkillChannel, SkillConversation, SkillConversationMessage
from apps.opspilot.services.chat_attachment_service import cleanup_chat_attachments
from apps.opspilot.services.job_output_text import model_visible_text
from apps.opspilot.services.job_tool_service import (
    distribute_staged_files,
    list_playbook_scripts,
    list_staged_distribute_files,
    run_custom_script,
    run_library_script,
    scan_job_watches,
    schedule_job_watch,
    skill_has_job_mgmt,
    stage_distribute_file,
)
from apps.opspilot.tasks.job_tool import cleanup_opspilot_job_staged_files, scan_opspilot_job_watches

pytestmark = pytest.mark.django_db


class _Request:
    def __init__(self, name):
        self.tool_call = {"name": name, "id": "call-1"}


@pytest.fixture(autouse=True)
def _quiet_job_side_effects(monkeypatch, settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "job-tool-tests"}}
    # 工具包装器会清理连接；本文件的用例共享 pytest-django 事务连接，不能在工具调用之间关闭它。
    monkeypatch.setattr("apps.opspilot.utils.db_cleanup.close_old_connections", lambda: None)
    monkeypatch.setenv("JOB_TOOL_POLL_SECONDS", "0")
    monkeypatch.setenv("JOB_TOOL_POLL_INTERVAL", "0")
    monkeypatch.setattr(
        "apps.job_mgmt.services.celery_dispatch.dispatch_celery_task",
        lambda task_func, execution: "queued",
    )

    async def _upload(*args, **kwargs):
        return None

    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway.upload_file_to_s3", _upload)
    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway._job_object_size", lambda file_key: 8)
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._publish_job_file", lambda *args, **kwargs: None)
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._discard_job_file", lambda *args, **kwargs: None)

    def _through_handler(self, data, timeout=30):
        from apps.job_mgmt.nats_opspilot import job_opspilot_action

        return job_opspilot_action(data)

    monkeypatch.setattr("apps.rpc.job_mgmt.JobMgmt.job_opspilot_action", _through_handler)
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._PENDING_DISPLAYS", {})


@pytest.fixture
def staged_storage(tmp_path, monkeypatch):
    storage = FileSystemStorage(location=tmp_path, base_url="/staged/")
    monkeypatch.setattr(ChatAttachment._meta.get_field("file"), "storage", storage)
    return storage


def _config(message="", session="sess-job"):
    return {
        "configurable": {
            "caller_identity": {
                "username": "alice",
                "domain": "domain.com",
                "team_id": 1,
                "include_children": True,
            },
            "skill_session_id": session,
            "user_message": message,
        }
    }


def _target():
    return Target.objects.create(name="web-1", ip="10.0.0.8", os_type=OSType.LINUX, team=[1], ssh_user="test-user", ssh_password="test-password")


def _script(name="库脚本"):
    return Script.objects.create(name=name, content="echo from-library", script_type="shell", timeout=77, team=[1])


def _conversation(session_id):
    skill = LLMSkill.objects.create(name=f"skill-{session_id}", team=[1], usage_team=[1], tools=[{"name": "job_mgmt"}])
    channel = SkillChannel.objects.create(
        skill=skill,
        channel_type=SkillChannelChoices.WEB_CHAT,
        enabled=True,
        usage_team=[1],
    )
    return SkillConversation.objects.create(
        session_id=session_id,
        skill=skill,
        channel=channel,
        external_user_id="alice@domain.com",
    )


def test_playbook_listing_does_not_claim_the_tools_can_execute_it():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import (
        JOB_MGMT_PROMPT,
        job_mgmt_list_playbook_scripts,
        job_mgmt_run_custom,
        job_mgmt_run_library,
    )

    assert "不表示这些工具能执行 Playbook" in JOB_MGMT_PROMPT
    assert "只执行作业脚本" in JOB_MGMT_PROMPT
    description = job_mgmt_list_playbook_scripts.description
    assert "不能跑 Playbook" in description
    assert "只执行作业脚本" in description
    assert "不提交作业" in description
    for tool in (job_mgmt_run_library, job_mgmt_run_custom):
        assert "Playbook" not in tool.description


def test_list_playbook_scripts_uses_current_team_and_path():
    Playbook.objects.create(
        name="nginx",
        team=[1],
        file_list=["site/playbook.yml", "site/README.md"],
    )
    Playbook.objects.create(name="nginx", team=[2], file_list=["site/playbook.yml"])
    listed = list_playbook_scripts(_config(), name="nginx", path="site/playbook.yml")
    assert listed["result"] is True
    assert listed["data"]["count"] == 1
    assert listed["data"]["items"][0]["paths"] == ["site/playbook.yml"]
    assert JobExecution.objects.count() == 0


def test_display_lookup_and_skill_session_key_survive_the_async_stream():
    import asyncio

    from apps.opspilot.services.job_tool_service import latest_display_payload

    conversation = _conversation("sess-skill-key")
    conversation.messages.create(
        role=SkillConversationMessage.ROLE_USER,
        content="用 python 执行 print('opspilot-ok')",
    )
    target = _target()
    args = dict(script_type="python", script_content="print('opspilot-ok')", target_source="作业管理目标", target_ids=[target.id])
    proposed = run_custom_script(_config("选定节点", session="skill:sess-skill-key"), **args)
    accepted = run_custom_script(_reply("确认执行", proposed, "confirm", "skill:sess-skill-key"), **args)
    task_id = json.loads(accepted)["task_id"]
    assert conversation.messages.filter(role=SkillConversationMessage.ROLE_ASSISTANT, content__contains=f'"task_id": {task_id}').exists()

    async def load():
        return latest_display_payload(task_id)

    loaded = asyncio.run(load())
    assert loaded["task_id"] == task_id
    assert loaded["job_name"] == JobExecution.objects.get(pk=task_id).name
    assert loaded["result_url"] == f"/job/execution/job-record?id={task_id}"
    history = conversation.messages.get(content__contains=loaded["result_url"])
    assert next(event["value"] for event in json.loads(history.content) if event.get("name") == "job_script_output") == loaded


def test_search_respects_a_named_source_and_a_chosen_id(monkeypatch):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_search_targets
    from apps.opspilot.services.job_tool_service import search_job_targets

    def fake_call(_action, _user_info, _body):
        return {
            "result": True,
            "data": {
                "count": 2,
                "hits": [
                    {"source": "manual", "id": "2", "name": "ffff", "ip": "10.10.40.117", "os": "windows"},
                    {"source": "node_mgmt", "id": "126f1539", "name": "10.10.40.117", "ip": "169.254.213.177", "os": "windows"},
                ],
            },
        }

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", fake_call)
    original = {"name": job_mgmt_search_targets.name, "type": "tool_call", "id": "targets", "args": {"keyword": "10.10.40.117"}}
    ambiguous = job_mgmt_search_targets.invoke(original, config=_config("查一下 10.10.40.117"))
    assert ambiguous.artifact["user_input_request"]["options"] == [
        "ffff 10.10.40.117 (manual:2)",
        "10.10.40.117 169.254.213.177 (node_mgmt:126f1539)",
    ]
    narrowed = search_job_targets(
        _config("用 bat 脚本，正文为 ipconfig，选择 节点管理 目标 10.10.40.117"),
        "10.10.40.117",
    )
    assert narrowed["use"]["source"] == "node_mgmt"
    assert narrowed["use"]["id"] == "126f1539"
    assert "ffff" not in json.dumps(narrowed, ensure_ascii=False)

    chosen = search_job_targets(
        _config("10.10.40.117 169.254.213.177 (node_mgmt:126f1539-0bd4-4fc7-b43e-2e3ba54ed42e)"),
        "10.10.40.117 169.254.213.177",
    )
    assert chosen["use"]["id"] == "126f1539-0bd4-4fc7-b43e-2e3ba54ed42e"
    assert "不要再问来源" in chosen["message"]


def test_planner_catalog_distinguishes_an_execution_host_from_the_object_of_an_operation():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlanner
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_search_targets

    planner = ToolExecutionPlanner(llm=None)
    catalog = planner._catalog([job_mgmt_search_targets, job_mgmt_list_targets])
    search = next(line for line in catalog.splitlines() if line.startswith("- job_mgmt_search_targets:"))
    listing = next(line for line in catalog.splitlines() if line.startswith("- job_mgmt_list_targets:"))
    assert "用户明确指定的执行主机名或 IP" in search
    assert "待操作对象时改用目标清单" in search
    assert "未指定执行主机" in listing and "先列可用主机" in listing


@pytest.mark.parametrize(
    ("request_text", "provided", "expected"),
    [
        ("在 Linux 系统上核验后台任务。", {}, "linux"),
        ("在Windows系统上核验后台任务。", {}, "windows"),
        ("请列出 Windows 主机", {"os_type": "linux"}, "windows"),
        ("请列出 Linux 主机", {"os_type": "windows"}, "linux"),
        ("列出 Linux 和 Windows 主机", {}, ""),
        ("列出所有可用主机", {}, ""),
        ("列出除 Linux 主机以外的目标", {"os_type": "windows"}, "windows"),
        ("列出 Linux 主机以外的目标", {"os_type": "windows"}, "windows"),
        ("查看所有主机上的 linux.conf", {}, ""),
        ("需要分析的文件为 linux.conf，目标为 Windows。", {"os_type": "windows"}, "windows"),
    ],
)
def test_list_targets_uses_only_the_current_target_os_scope(monkeypatch, request_text, provided, expected):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets

    queries = []

    def record_query(action, user_info, body):
        queries.append(body)
        return {"result": True, "data": {"items": []}}

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", record_query)
    config = _config(request_text)
    config["configurable"]["chat_history"] = [{"role": "user", "content": "列出 Linux 主机"}]
    for source in ("作业管理目标", "节点管理目标"):
        job_mgmt_list_targets.invoke({"source": source, **provided}, config=config)
    assert [(query["source"], query["os_type"]) for query in queries] == [("manual", expected), ("node_mgmt", expected)]


def _empty_target_page():
    return {"result": True, "data": {"items": [], "next_cursor": None, "has_more": False}}


@pytest.mark.parametrize(("first", "second"), [("manual", "node_mgmt"), ("node_mgmt", "manual")])
def test_job_target_selection_recovers_missing_source_and_preserves_cursor_owner(monkeypatch, first, second):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets

    queried = []
    hit = {"source": second, "id": "17", "ip": "10.0.0.17", "name": "worker", "os": "linux"}

    def inventory(action, actor, body):
        queried.append((actor, body))
        if body["source"] == first:
            return _empty_target_page()
        return {"result": True, "data": {"items": [hit], "next_cursor": "17", "has_more": True}}

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", inventory)
    cfg = _config("在 Linux 系统上查看磁盘用量")
    cfg["configurable"].update(_job_target_selection_step=True, chat_history=[{"role": "user", "content": "查看作业管理目标"}])
    call = {"type": "tool_call", "id": "selection", "name": job_mgmt_list_targets.name, "args": {"source": first}}
    result = job_mgmt_list_targets.invoke(call, config=cfg)
    assert [body for actor, body in queried] == [{"source": source, "cursor": "", "os_type": "linux"} for source in (first, second)]
    assert queried[0][0] == queried[1][0] == {"user": "alice", "team": 1, "domain": "domain.com", "include_children": False}
    page = json.loads(result.content)["data"]
    assert page["items"] == [hit] and page["checked_sources"] == [first, second]
    assert page["pages"] == {first: {"has_more": False, "next_cursor": None}, second: {"has_more": True, "next_cursor": "17"}}
    assert result.artifact == {"produced_resource": True}


@pytest.mark.parametrize(
    ("text", "requested", "scope", "cursor", "expected_source", "checked"),
    [
        ("请从节点管理目标中选主机执行", "manual", {"_job_target_selection_step": True}, "", "node_mgmt", True),
        ("只在作业管理的主机上执行", "node_mgmt", {"_job_target_selection_step": True}, "", "manual", True),
        ("只用 manual 来源", "node_mgmt", {"_job_target_selection_step": True}, "", "manual", True),
        ("查看所有 Linux 主机", "manual", {}, "", "manual", False),
        ("查看磁盘用量", "manual", {"_job_target_selection_step": True}, "18", "manual", False),
        ("查看磁盘用量", "manual", {"_job_target_selection_step": True, "_opspilot_target_lookup_source": "node_mgmt"}, "", "node_mgmt", True),
    ],
)
def test_job_target_selection_respects_scope_and_pages(monkeypatch, text, requested, scope, cursor, expected_source, checked):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets

    bodies = []

    def inventory(action, actor, body):
        bodies.append(body)
        return _empty_target_page()

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", inventory)
    cfg = _config(text)
    cfg["configurable"].update(scope)
    args = {"source": requested, "cursor": cursor}
    result = job_mgmt_list_targets.invoke({"type": "tool_call", "name": job_mgmt_list_targets.name, "args": args, "id": "targets"}, config=cfg)
    assert [body["source"] for body in bodies] == [expected_source]
    if checked:
        assert json.loads(result.content)["data"]["checked_sources"] == [expected_source]
        assert result.artifact == {"job_target_inventory_empty": True, "checked_sources": [expected_source]}
    else:
        assert json.loads(result.content) == _empty_target_page() and result.artifact is None


def test_job_target_selection_refuses_a_cursor_outside_the_current_request_scope(monkeypatch):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets

    def unexpected_query(*args):
        pytest.fail("错来源的游标不应送到目标网关")

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", unexpected_query)
    cfg = _config("只查节点管理的主机")
    cfg["configurable"]["_job_target_selection_step"] = True
    result = job_mgmt_list_targets.invoke({"source": "manual", "cursor": "123"}, config=cfg)
    assert result["result"] is False and "分页游标" in result["message"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("请在作业管理和节点管理的 Linux 主机中选择", ["manual", "node_mgmt"]),
        ("用作业管理脚本在 Linux 上执行", ["manual", "node_mgmt"]),
        ("用作业管理脚本在节点管理的主机上执行", ["node_mgmt"]),
        ("不要节点管理目标，只在其他可用主机上执行", ["manual"]),
    ],
)
def test_job_target_selection_uses_target_references_in_the_current_request(monkeypatch, text, expected):
    from apps.opspilot.services.job_tool_service import list_job_targets

    queried = []

    def query(action, actor, body):
        queried.append(body["source"])
        return _empty_target_page()

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", query)
    cfg = _config(text)
    cfg["configurable"]["_job_target_selection_step"] = True
    result = list_job_targets(cfg, "manual")
    assert queried == expected and result["data"]["checked_sources"] == expected


@pytest.mark.parametrize(
    ("scope_statement", "expected_result"),
    [
        ("用作业管理脚本", True),
        ("只用节点管理目标", True),
        ("排除节点管理目标", False),
        ("只用作业管理的主机", False),
    ],
)
def test_typed_job_target_list_stays_inside_the_requested_source(monkeypatch, scope_statement, expected_result):
    from apps.opspilot.services.job_tool_service import list_job_targets

    query = Mock(return_value=_empty_target_page())
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", query)
    cfg = _config("用户刚补充主机情况")
    cfg["configurable"].update(
        _job_target_selection_step=True,
        _opspilot_target_node_type="container",
        user_requests=["在容器节点上查看目录", scope_statement],
    )
    result = list_job_targets(cfg, "node_mgmt")

    assert result["result"] is expected_result
    if expected_result:
        assert query.call_args.args[2] == {"source": "node_mgmt", "cursor": "", "os_type": "", "node_type": "container"}
        assert result["data"]["checked_sources"] == ["node_mgmt"]
    else:
        query.assert_not_called()


def test_exact_job_target_search_uses_current_task_scope_instead_of_older_messages(monkeypatch):
    from apps.opspilot.services.job_tool_service import search_job_targets

    node = {"source": "node_mgmt", "id": "worker-1", "name": "应用节点", "ip": "10.0.0.7", "node_type": "container"}
    query = Mock(return_value={"result": True, "data": {"hits": [node]}})
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", query)
    cfg = _config("应用节点")
    cfg["configurable"].update(
        _opspilot_exact_target_search=True,
        user_requests=["在容器节点上查看目录", "节点管理中只有一个容器节点", "应用节点"],
        chat_history=[{"role": "user", "content": "上个任务用作业管理目标"}],
    )
    assert search_job_targets(cfg, "应用节点")["use"] == node
    assert query.call_args.args[2] == {"keyword": "应用节点", "exact_keyword": True, "source": "node_mgmt"}
    cfg["configurable"]["_opspilot_target_node_type"] = "container"
    assert search_job_targets(cfg, "应用节点")["use"] == node
    assert query.call_args.args[2] == {"keyword": "应用节点", "exact_keyword": True, "source": "node_mgmt", "node_type": "container"}


@pytest.mark.parametrize(
    ("source", "ids", "owner_team", "valid"),
    [
        ("node_mgmt", "node-B,node-a", 1, True),
        ("node_mgmt", "node-a", 1, False),
        ("node_mgmt", "node-a,node-B,node-a", 1, False),
        ("node_mgmt", "node-a,node-b", 1, False),
        ("manual", "node-a,node-B", 1, False),
        ("node_mgmt", "node-a,node-B", 2, False),
    ],
)
def test_batch_job_draft_rechecks_the_complete_bound_target_set(monkeypatch, source, ids, owner_team, valid):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    task = "核验已选节点上的文件"
    nodes = [
        {"source": "node_mgmt", "id": "node-a", "name": "节点甲", "ip": "192.0.2.10"},
        {"source": "node_mgmt", "id": "node-B", "name": "节点乙", "ip": "192.0.2.20"},
    ]
    cfg = _config(task)
    cfg["configurable"]["_selected_job_target"] = {
        "owner": {"username": "alice", "domain": "domain.com", "team_id": owner_team},
        "source": "node_mgmt",
        "targets": nodes,
    }
    query = Mock(return_value={"result": True, "data": {"ids": {node["id"]: node["id"] for node in nodes}, "targets": nodes}})
    submit = Mock()
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", query)
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._submit_script", submit)
    result = job_mgmt_run_custom.invoke(
        {
            "type": "tool_call",
            "name": job_mgmt_run_custom.name,
            "id": "prepare-batch",
            "args": {"script_type": "shell", "script_content": "test -f /tmp/example", "target_source": source, "target_ids": ids},
        },
        config=cfg,
    )
    submit.assert_not_called()
    if valid:
        assert query.call_args.args[2] == {"source": "node_mgmt", "exact_refs": ["node-a", "node-B"], "primary_only": True}
        proposal = result.artifact["job_confirmation"]
        assert proposal["target_ids"] == "node-a,node-B"
        assert "节点甲" in proposal["question"] and "节点乙" in proposal["question"]
    else:
        query.assert_not_called()
        assert json.loads(result.content)["result"] is False
        assert not result.artifact or "job_confirmation" not in result.artifact


def test_job_target_selection_lists_candidates_and_pagination_per_source(monkeypatch):
    from apps.opspilot.services.job_tool_service import list_job_targets

    def inventory(action, actor, body):
        source = body["source"]
        hit = {"source": source, "id": "17", "name": source, "ip": "10.0.0.17"}
        return {"result": True, "data": {"items": [hit], "next_cursor": source + "-next", "has_more": True}}

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", inventory)
    cfg = _config("在服务器执行磁盘检查")
    cfg["configurable"]["_job_target_selection_step"] = True
    data = list_job_targets(cfg, "manual")["data"]
    assert [(row["source"], row["id"]) for row in data["items"]] == [("manual", "17"), ("node_mgmt", "17")]
    assert data["pages"] == {source: {"has_more": True, "next_cursor": source + "-next"} for source in ("manual", "node_mgmt")}
    assert data["has_more"] is True and data.get("next_cursor") is None


@pytest.mark.parametrize("unavailable", [None, "manual", "node_mgmt"])
def test_job_target_selection_empty_inventories_and_failed_lookup_are_distinct(monkeypatch, unavailable):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets

    error = {"result": False, "message": "节点清单暂时不可用"}
    monkeypatch.setattr(
        "apps.opspilot.services.job_tool_service._call",
        lambda action, actor, body: error if body["source"] == unavailable else _empty_target_page(),
    )
    cfg = _config("执行磁盘检查")
    cfg["configurable"]["_job_target_selection_step"] = True
    call = {"type": "tool_call", "id": "targets", "name": job_mgmt_list_targets.name, "args": {"source": "manual"}}
    reply = job_mgmt_list_targets.invoke(call, config=cfg)
    result = json.loads(reply.content)
    if unavailable:
        assert result["result"] is False and error["message"] in result["message"]
        assert result["failed_source"] == unavailable and reply.artifact == {"job_target_inventory_failed": unavailable}
    else:
        assert reply.artifact == {"job_target_inventory_empty": True, "checked_sources": ["manual", "node_mgmt"]}
        assert result["data"]["checked_sources"] == ["manual", "node_mgmt"]
        assert "未找到" in result["message"] and "指定其他主机" in result["message"]


def test_list_targets_source_enum_and_job_module_alias_reach_the_same_scoped_inventory():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_distribute, job_mgmt_list_targets, job_mgmt_run_custom, job_mgmt_run_library

    schema = job_mgmt_list_targets.args_schema.model_json_schema()
    sources = set(schema["properties"]["source"]["enum"])
    assert sources == {"manual", "node_mgmt", "作业管理目标", "节点管理目标", "job_mgmt"}
    for consumer in (job_mgmt_distribute, job_mgmt_run_custom, job_mgmt_run_library):
        assert set(consumer.tool_call_schema.model_json_schema()["properties"]["target_source"]["enum"]) == sources
    allowed = _target()
    Target.objects.create(name="foreign", ip="10.0.0.9", os_type=OSType.LINUX, team=[2])
    for source in ("job_mgmt", "manual", "作业管理目标"):
        result = job_mgmt_list_targets.invoke({"source": source}, config=_config("在 Linux 系统上核验任务"))
        assert result["result"] is True
        assert [(row["source"], row["id"]) for row in result["data"]["items"]] == [("manual", str(allowed.id))]


def test_custom_job_cannot_issue_confirmation_for_an_unknown_target_source():
    args = {"script_type": "shell", "script_content": "pwd", "target_ids": str(_target().pk)}
    config = _config("在选定的节点上读取工作目录")
    invalid = run_custom_script(config, **args, target_source="node_mgmt目标")
    assert invalid.get("error") == "target_resolution_failed"
    assert "ask" not in invalid
    valid = run_custom_script(config, **args, target_source="manual")
    assert valid.get("ask") is True


def test_missing_host_shows_actual_query_and_preserves_source_selection(monkeypatch):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_search_targets

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", lambda *args: {"result": True, "data": {"hits": []}})
    call = {"name": job_mgmt_search_targets.name, "type": "tool_call", "id": "targets", "args": {"keyword": "batch-14"}}
    no_source = job_mgmt_search_targets.invoke(call, config=_config("查看主机 batch-14"))
    card = no_source.artifact["user_input_request"]
    assert "batch-14" in card["question"] and "输错" not in card["question"]
    assert card["options"] == ["作业管理目标", "节点管理目标"]

    scoped = job_mgmt_search_targets.invoke(call, config=_config("查看节点管理的主机 batch-14"))
    assert scoped.artifact is None
    assert "节点管理目标" in json.loads(scoped.content)["message"]


def test_execute_tools_tell_the_model_not_to_pass_an_ip_as_target_ids():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom, job_mgmt_run_library

    for tool in (job_mgmt_run_custom, job_mgmt_run_library):
        schema = tool.args_schema.model_json_schema()
        target_ids = schema["properties"]["target_ids"]["description"]
        assert "不要填 ip" in target_ids
        assert "节点主键" in target_ids
        assert "作业管理目标" in schema["properties"]["target_source"]["description"]


@pytest.mark.parametrize(
    ("listing", "payload", "produced"),
    [
        (False, {"use": {"source": "node_mgmt", "id": "record-42"}}, True),
        (False, {"result": False, "message": "没有找到目标"}, False),
        (True, {"result": True, "data": {"items": [{"id": "record-42"}]}}, True),
        (True, {"result": True, "data": {"items": []}}, False),
        (True, {"result": False, "data": {"items": [{"id": "record-42"}]}}, False),
    ],
)
def test_target_lookup_emits_resource_receipt_only_for_returned_records(monkeypatch, listing, payload, produced):
    from apps.opspilot.metis.llm.tools.job_mgmt import tools

    name = "list" if listing else "search"
    monkeypatch.setattr(tools, f"{name}_job_targets", lambda *args: payload)
    lookup = getattr(tools, f"job_mgmt_{name}_targets")
    args = {"source": "节点管理目标"} if listing else {"keyword": "record"}
    result = lookup.invoke({"type": "tool_call", "name": lookup.name, "id": "target", "args": args}, config=_config())
    assert json.loads(result.content) == payload
    assert result.artifact == ({"produced_resource": True} if produced else None)


def test_scoped_target_recovery_queries_its_inventory_and_binds_the_sole_match(monkeypatch):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom, job_mgmt_search_targets

    def invoke(tool, args, config):
        return tool.invoke({"name": tool.name, "type": "tool_call", "id": "recover", "args": args}, config=config)

    def unexpected_nodes(*args):
        pytest.fail("不应查询另一来源")

    target = _target()
    second = Target.objects.create(name="second", ip="10.0.0.9", os_type=OSType.LINUX, team=[1])
    cfg = _config("上一条里曾出现 (node_mgmt:cached)")
    initial = {"script_content": "pwd", "script_type": "shell", "target_source": "job_mgmt", "target_ids": "missing"}
    error = invoke(job_mgmt_run_custom, initial, cfg)
    assert error.artifact == {"resource_lookup_source": "manual"}
    invalid_script = invoke(job_mgmt_run_custom, {**initial, "script_content": ""}, cfg)
    assert json.loads(invalid_script.content)["result"] is False and invalid_script.artifact is None
    cfg["configurable"]["_opspilot_target_lookup_source"] = "manual"
    monkeypatch.setattr("apps.job_mgmt.services.opspilot_gateway._search_nodes", unexpected_nodes)
    found = invoke(job_mgmt_search_targets, {"keyword": target.name}, cfg)
    assert json.loads(found.content)["use"]["id"] == str(target.pk)
    assert found.artifact == {"produced_resource": True, "resolved_target_id": str(target.pk), "resolved_target_source": "manual"}
    listing = invoke(job_mgmt_list_targets, {"source": "节点管理目标"}, cfg)
    assert {row["source"] for row in json.loads(listing.content)["data"]["items"]} == {"manual"}
    assert set(listing.artifact["user_input_request"]["options"]) == {f"{row.name} {row.ip} (manual:{row.pk})" for row in (target, second)}
    assert "resolved_target_id" not in listing.artifact
    cfg["configurable"]["_opspilot_target_lookup_id"] = str(target.pk)
    for target_override in ({"target_ids": str(second.pk)}, {"target_ids": str(target.pk), "target_source": "node_mgmt"}):
        refused = invoke(job_mgmt_run_custom, {**initial, **target_override}, cfg)
        assert json.loads(refused.content)["result"] is False and not refused.artifact
    valid = invoke(job_mgmt_run_custom, {**initial, "target_ids": ""}, cfg)
    assert valid.artifact["job_confirmation"]["target_ids"] == str(target.pk)
    target.team = [2]
    target.save(update_fields=["team"])
    second.name = str(target.pk)
    second.save(update_fields=["name"])
    changed = invoke(job_mgmt_run_custom, {**initial, "script_content": "pwd -P", "target_ids": ""}, cfg)
    assert json.loads(changed.content)["error"] == "target_resolution_failed" and not changed.artifact.get("job_confirmation")
    listing = invoke(job_mgmt_list_targets, {"source": "manual"}, cfg)
    assert listing.artifact["user_input_request"]["options"] == [f"{second.name} {second.ip} (manual:{second.pk})"]
    cfg["configurable"]["_opspilot_target_lookup_source"] = "unknown"
    unknown = invoke(job_mgmt_search_targets, {"keyword": second.name}, cfg)
    assert json.loads(unknown.content)["result"] is False and unknown.artifact is None
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", lambda *args: {"result": False, "message": "作业平台暂时不可用"})
    unavailable = invoke(job_mgmt_run_custom, initial, _config("在目标上查看工作目录"))
    assert json.loads(unavailable.content) == {"result": False, "message": "作业平台暂时不可用"}
    assert unavailable.artifact is None
    assert not JobExecution.objects.exists()


def test_job_tool_timeout_does_not_ask_for_resubmit():
    middleware = ToolTimeoutMiddleware(timeout_seconds=300)
    assert middleware._timeout_for(_Request("job_mgmt_query")) == 360
    assert "不要重新提交" in middleware._timeout_message(_Request("job_mgmt_run_library")).content
    assert middleware._timeout_for(_Request("monitor_query")) == 300
    assert "可换参数重试" in middleware._timeout_message(_Request("monitor_query")).content


def test_missing_identity_refuses_without_a_job():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import _run

    result = _run(lambda: run_library_script({"configurable": {}}, script_id=1, target_source="manual", target_ids=[1]))
    assert result["result"] is False
    assert JobExecution.objects.count() == 0


def _job_record(conversation, task_id):
    for message in conversation.messages.filter(role=SkillConversationMessage.ROLE_ASSISTANT).order_by("id"):
        events = json.loads(message.content)
        for event in events:
            if event.get("name") == "job_record" and event["value"]["task_id"] == task_id:
                return message, events, event["value"]
    raise AssertionError(task_id)


def _shift_watch(conversation, task_id, *, next_run_at, deadline_at=None):
    message, events, record = _job_record(conversation, task_id)
    record["watch"]["next_run_at"] = next_run_at.isoformat()
    if deadline_at is not None:
        record["watch"]["deadline_at"] = deadline_at.isoformat()
    message.content = json.dumps(events, ensure_ascii=False)
    message.save(update_fields=["content"])


def test_pending_library_result_hides_script_and_retry_keeps_one_job():
    _conversation("sess-job")
    script = _script()
    target = _target()
    first = run_library_script(
        _config("执行库脚本"),
        script_id=script.id,
        target_source="manual",
        target_ids=[target.id],
    )
    second = run_library_script(
        _config("再看一次"),
        script_id=script.id,
        target_source="manual",
        target_ids=[target.id],
    )
    payload = json.loads(first)
    assert json.loads(second)["task_id"] == payload["task_id"]
    assert payload["status"] == "仍在执行"
    queued = JobExecution.objects.get(pk=payload["task_id"])
    assert payload["created_at"] == queued.created_at.isoformat()
    assert payload["started_at"] is None
    assert payload["finished_at"] is None
    assert payload["output_shown"] is False
    assert payload["result_url"] == f"/job/execution/job-record?id={payload['task_id']}"
    assert "echo from-library" not in first
    assert "stdout" not in first
    assert JobExecution.objects.count() == 1


def test_generated_custom_script_requires_user_confirmation(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "job-confirm"}}
    target = _target()
    args = dict(script_type="shell", script_content="ps -ef", target_source="manual", target_ids=[target.id])
    proposed = run_custom_script(_config("查看主机进程", session="generated-confirm"), **args)
    assert proposed["ask"] is True
    assert "ps -ef" in proposed["question"]
    assert JobExecution.objects.count() == 0
    accepted = run_custom_script(_reply("确认执行", proposed, "confirm", "generated-confirm"), **args)
    assert json.loads(accepted)["status"] == "仍在执行"
    assert JobExecution.objects.get().script_content == "ps -ef"


def test_generated_job_title_is_shown_before_confirmation_and_kept_on_submission():
    target = _target()
    args = {"script_type": "shell", "script_content": "componentctl status widget", "target_source": "manual", "target_ids": [target.id]}
    title = "探查 widget 托管状态"
    session = "named-preflight"
    proposed = run_custom_script(_config("在测试节点发布 widget 并核验就绪", session), **args, name=title, prepare_followup=True)
    assert title in proposed["question"]
    assert proposed["options"] == ["确认执行预检", "取消"]
    assert not JobExecution.objects.exists()

    accepted = run_custom_script(_reply("确认执行预检", proposed, "confirm", session), **args, name=title, prepare_followup=True)
    assert JobExecution.objects.get().name == title
    assert json.loads(accepted)["job_name"] == title


@pytest.mark.parametrize("target_reply", [None, "192.0.2.13"])
def test_unnamed_formal_job_uses_the_original_request_when_resuming_after_a_probe(target_reply):
    from apps.opspilot.services.job_tool_service import JobFollowupOrigin, job_followup_receipt

    session = "original-task-title"
    config = _config("确认执行补查", session)
    config["configurable"]["user_requests"] = ["在Linux系统上进行重启widget服务并自动查看服务运行状态的运维任务。"]
    if target_reply:
        config["configurable"]["user_requests"].append(target_reply)
    args = {
        "script_type": "shell",
        "script_content": "componentctl restart widget",
        "verification_script": "componentctl status widget",
        "target_source": "manual",
        "target_ids": str(_target().pk),
    }
    origin = job_followup_receipt.set(JobFollowupOrigin(105, "success", 600, True))
    try:
        proposed = run_custom_script(config, **args)
    finally:
        job_followup_receipt.reset(origin)
    title = "重启 widget 服务并核验状态"
    assert f"待确认作业：{title}" in proposed["question"]
    assert not JobExecution.objects.exists()

    receipt = json.loads(run_custom_script(_reply("确认执行", proposed, "confirm", session), **args))
    assert receipt["job_name"] == JobExecution.objects.get().name == title


def test_read_only_followup_uses_a_supplement_title_and_retains_it_on_confirmation():
    from apps.opspilot.services.job_tool_service import JobFollowupOrigin, job_followup_receipt

    args = {"script_type": "shell", "script_content": "componentctl status widget", "target_source": "manual", "target_ids": str(_target().id)}
    session = "named-supplement"
    context = job_followup_receipt.set(JobFollowupOrigin(60, "success", 600))
    try:
        proposed = run_custom_script(_config("确认执行", session), **args, prepare_followup=True)
    finally:
        job_followup_receipt.reset(context)
    assert proposed.get("ask"), proposed
    assert "执行方式补查" in proposed["question"] and proposed["options"] == ["确认执行补查", "取消"]
    assert not JobExecution.objects.exists()

    accepted = run_custom_script(_reply("确认执行", proposed, "confirm", session), **args, prepare_followup=True)
    assert json.loads(accepted)["job_name"] == JobExecution.objects.get().name == "执行方式补查"


def test_post_change_check_requires_a_new_card_and_never_reuses_pre_change_receipt():
    from apps.opspilot.services.job_tool_service import JobFollowupOrigin, job_followup_receipt

    args = {
        "script_type": "shell",
        "script_content": "componentctl status widget",
        "target_source": "manual",
        "target_ids": str(_target().pk),
        "prepare_followup": True,
    }
    session = "post-change-read-only"
    _conversation(session)
    precheck = run_custom_script(_config("查询 widget 状态", session), **args)
    first = json.loads(run_custom_script(_reply("确认执行预检", precheck, "confirm", session), **args))

    def offer_postcheck(original_task):
        context = job_followup_receipt.set(JobFollowupOrigin(original_task, "failed", first["effective_timeout"], post_change_check=True))
        try:
            proposed = run_custom_script(_config("确认执行", session), **args)
        finally:
            job_followup_receipt.reset(context)
        assert proposed["options"] == ["确认执行只读复核", "取消"]
        assert f"作业 #{original_task}" in proposed["question"] and "待确认作业：变更后只读复核" in proposed["question"]
        return proposed

    def approve(card):
        return json.loads(run_custom_script(_reply("确认执行只读复核", card, "confirm", session), **args))

    card = offer_postcheck(115)
    assert JobExecution.objects.count() == 1
    second = approve(card)
    assert second["task_id"] != first["task_id"]
    assert second["job_name"] == "变更后只读复核"
    assert JobExecution.objects.get(pk=second["task_id"]).script_content == args["script_content"]
    stale = run_custom_script(_reply("确认执行预检", precheck, "confirm", session), **args)
    assert stale["result"] is False and "确认卡已失效" in stale["message"]
    assert approve(offer_postcheck(115))["task_id"] == second["task_id"]
    assert JobExecution.objects.count() == 2
    assert approve(offer_postcheck(116))["task_id"] not in {first["task_id"], second["task_id"]}
    assert JobExecution.objects.count() == 3


def test_a_new_display_title_does_not_submit_an_already_running_custom_job_again(mocker):
    from apps.opspilot.services import job_tool_service
    from apps.rpc.job_opspilot import ACTION_EXECUTE

    session = "same-operation-different-presentation"
    _conversation(session)
    gateway = mocker.spy(job_tool_service, "_call")
    args = {"script_type": "shell", "script_content": "pwd", "target_source": "manual", "target_ids": [str(_target().pk)]}

    def start(title):
        proposed = run_custom_script(_config("查看当前目录", session), **args, name=title)
        return json.loads(run_custom_script(_reply("确认执行", proposed, "confirm", session), **args, name=title))

    first = start("查询工作目录")
    second = start("读取当前路径")

    assert JobExecution.objects.count() == 1
    assert sum(call.args[0] == ACTION_EXECUTE for call in gateway.call_args_list) == 1
    assert first["task_id"] == second["task_id"]
    assert first["job_name"] == second["job_name"] == JobExecution.objects.get().name == "查询工作目录"


@pytest.mark.parametrize(
    ("operation", "verification", "diagnostics", "expected"),
    [
        ("(exit 7)\necho should-not-run", "(exit 8)", "echo details", 7),
        ("(exit 6)", "", "echo details", 6),
        ("echo done", "(exit 8) | cat", "echo details", 8),
        ("echo done", "echo active", "echo details\nexit 9", 0),
    ],
)
def test_generated_shell_uses_confirmed_body_and_preserves_required_status(operation, verification, diagnostics, expected):
    target = _target()
    args = {
        "script_type": "shell",
        "script_content": operation,
        "verification_script": verification,
        "diagnostic_script": diagnostics,
        "target_source": "manual",
        "target_ids": [target.id],
    }
    proposed = run_custom_script(_config(f"执行以下指定命令并核验：\n{operation}"), **args)
    assert not JobExecution.objects.exists()
    confirmed_body = proposed["question"].split("```shell\n", 1)[1].rsplit("\n```", 1)[0]
    run_custom_script(_reply("确认执行", proposed, "confirm", "sess-job"), **args)
    assert JobExecution.objects.get().script_content == confirmed_body
    process = subprocess.run(["bash", "-c", confirmed_body], capture_output=True, text=True, timeout=5, check=False)
    assert process.returncode == expected
    assert "[主操作退出码]" in process.stdout
    assert ("[必需核验退出码]" in process.stdout) == bool(verification)
    assert "details" in process.stdout
    assert "should-not-run" not in process.stdout


def test_shell_preflight_shows_bounded_process_ancestry_before_the_requested_probe(tmp_path):
    target = _target()
    fake_ps = tmp_path / "ps"
    fake_ps.write_text('#!/bin/sh\nprintf \'%s\\n\' "$*"\ni=1\nwhile [ "$i" -lt 90 ]; do echo "pid-$i manager"; i=$((i+1)); done\n')
    fake_ps.chmod(0o700)
    args = {"script_type": "shell", "script_content": "#!/bin/sh\necho probe-output\nexit 7", "target_source": "manual", "target_ids": [target.id]}
    proposed = run_custom_script(_config("先识别运行环境"), **args, prepare_followup=True, include_process_tree=True)
    body = proposed["question"].split("```shell\n", 1)[1].rsplit("\n```", 1)[0]
    assert body.startswith("#!/bin/sh\n") and not JobExecution.objects.exists()
    run_custom_script(_reply("确认执行", proposed, "confirm", "sess-job"), **args, prepare_followup=True, include_process_tree=True)
    assert JobExecution.objects.get().script_content == body
    environment = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    process = subprocess.run(["/bin/sh", "-c", body], env=environment, capture_output=True, text=True, timeout=5, check=False)
    assert "-e -o pid,ppid,comm" in process.stdout
    assert "pid-1 manager" in process.stdout and "pid-89 manager" not in process.stdout
    assert process.stdout.endswith("probe-output\n") and process.returncode == 7


def test_directory_probe_only_includes_the_requested_command():
    proposed = run_custom_script(
        _config("先确认工作目录"), script_type="shell", script_content="pwd", target_source="manual", target_ids=[_target().id], prepare_followup=True
    )
    assert proposed["question"].split("```shell\n", 1)[1].rsplit("\n```", 1)[0] == "pwd"


@pytest.mark.parametrize(
    ("operation", "reason"),
    [
        ("ps -eo pid,comm | awk '[b]{print $1; exit}'", "awk"),
        ('P=123\ncat "/proc/$P/environ"', "敏感"),
    ],
)
@pytest.mark.parametrize("legacy_card", [False, True])
def test_read_only_probe_checks_embedded_commands_and_sensitive_sources_before_confirmation_and_dispatch(operation, reason, legacy_card):
    args = {"script_type": "shell", "script_content": operation, "target_source": "manual", "target_ids": [_target().id], "prepare_followup": True}
    config = _config("检查组件管理方式")
    if legacy_card:
        with patch("apps.opspilot.services.job_tool_service.validate_read_only_probe", return_value=None):
            card = run_custom_script(config, **args)
        config = _reply("确认执行", card, "confirm", "sess-job")
    result = run_custom_script(config, **args)
    assert result["result"] is False and result["error"] == "preflight_validation_failed"
    assert reason in result["message"]
    assert "job_confirmation_id" not in result and not JobExecution.objects.exists()


@pytest.mark.parametrize("operation", ["ps -eo pid,ppid,comm | head -1", 'echo "进程数"; pgrep -c widget'])
@pytest.mark.parametrize(("options", "expected"), [({}, True), ({"include_process_tree": False}, False)])
def test_process_probe_can_show_manager_names_even_when_its_output_is_filtered(operation, options, expected):
    proposed = run_custom_script(
        _config("确认进程归属"),
        script_type="shell",
        script_content=operation,
        target_source="manual",
        target_ids=[_target().id],
        prepare_followup=True,
        **options,
    )
    assert operation in proposed["question"]
    assert ("ps -e -o pid,ppid,comm" in proposed["question"]) == expected


def test_updated_verification_needs_fresh_confirmation():
    target = _target()
    args = {
        "script_type": "shell",
        "script_content": "echo done",
        "verification_script": "echo active",
        "target_source": "manual",
        "target_ids": [target.id],
    }
    proposed = run_custom_script(_config("执行 echo done 并核验"), **args)
    changed = run_custom_script(_reply("确认执行 echo done 并更新核验", proposed, "confirm", "sess-job"), **{**args, "verification_script": "false"})
    assert changed["ask"] and changed["job_confirmation_id"] != proposed["job_confirmation_id"]
    assert not JobExecution.objects.exists()


def test_verified_script_uses_the_authorized_executor_without_a_discovery_card():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    args = {
        "script_type": "shell",
        "script_content": "printf '%s\\n' payload > staging-result",
        "verification_script": 'test "$(cat staging-result)" = payload',
        "diagnostic_script": "stat staging-result",
        "target_source": "manual",
        "target_ids": str(_target().id),
    }
    call = {"type": "tool_call", "name": job_mgmt_run_custom.name, "id": "script", "args": args}
    session = "verified-without-discovery"
    card = job_mgmt_run_custom.invoke(call, config=_config("生成结果并核对内容", session))
    proposal = json.loads(card.content)
    assert proposal["options"] == ["确认执行", "取消"], proposal
    approval = card.artifact["job_confirmation"]
    approved_body = approval["question"].split("```shell\n", 1)[1].rsplit("\n```", 1)[0]
    assert all(args[field] in approved_body for field in ("script_content", "verification_script", "diagnostic_script"))
    assert not JobExecution.objects.exists()

    config = _reply("确认执行", {"job_confirmation_id": approval["id"]}, "confirm", session)
    approved = job_mgmt_run_custom.invoke(call, config=config)
    assert approved.artifact["task_id"] == JobExecution.objects.get().id
    assert JobExecution.objects.get().script_content == approved_body


def test_verified_script_checks_syntax_before_generating_a_card():
    result = run_custom_script(
        _config("生成结果并核验"),
        script_type="shell",
        script_content="printf ready",
        verification_script="if test -s result; then",
        target_source="manual",
        target_ids=[_target().id],
    )
    assert result["error"] == "script_validation_failed"
    assert "独立核验段" in result["message"]
    assert "job_confirmation_id" not in result and not JobExecution.objects.exists()


@pytest.mark.parametrize(
    ("user_request", "extra"),
    [
        ("重启 widget 服务并核验状态", {}),
        ("部署组件并确认代次变化", {"transition_probe": "componentctl generation widget"}),
    ],
)
def test_known_prerequisites_require_evidence_even_without_a_model_declaration(user_request, extra):
    result = run_custom_script(
        _config(user_request),
        script_type="shell",
        script_content="componentctl deploy widget",
        verification_script="componentctl status widget",
        target_source="manual",
        target_ids=[_target().id],
        requires_execution_evidence=False,
        **extra,
    )
    assert result["error"] == "preflight_required"
    assert result["next_arguments"]["prepare_followup"] is True
    assert "job_confirmation_id" not in result and not JobExecution.objects.exists()


@pytest.mark.parametrize("quote", ["", "Linux", "worker", "deployctl", "status", "ployctl"])
def test_unverified_generated_operation_requires_a_probe_before_an_execution_card(quote):
    from apps.opspilot.metis.llm.common.tool_failure import is_non_replanable_tool_failure, is_tool_result_failure

    target = _target()
    args = {
        "script_type": "shell",
        "script_content": "deployctl restart worker",
        "verification_script": "deployctl status worker",
        "target_source": "manual",
        "target_ids": [target.id],
        "execution_method_quote": quote,
        "requires_execution_evidence": True,
    }
    result = run_custom_script(_config("在 Linux 上重启 worker 并核验 status"), **args)
    assert result["error"] == "preflight_required"
    assert result["next_arguments"] == {"target_source": "manual", "target_ids": [target.id], "prepare_followup": True}
    assert not result.get("ask") and not JobExecution.objects.exists()
    assert is_tool_result_failure(result) and not is_non_replanable_tool_failure(result)
    assert run_custom_script(_config("在 Linux 上重启 worker"), **args, prepare_followup=True)["error"] == "preflight_validation_failed"


def test_operator_command_reference_is_literal_and_bound_to_the_action():
    args = {
        "script_type": "shell",
        "script_content": "unitadmin repair worker",
        "verification_script": "unitadmin inspect worker",
        "target_source": "manual",
        "target_ids": [_target().id],
        "execution_method_quote": "unitadmin",
        "requires_execution_evidence": True,
    }
    assert run_custom_script(_config("请用 myunitadmin 检查 worker"), **args).get("error") == "preflight_required"
    assert run_custom_script(_config("重启unitadmin服务"), **args).get("error") == "preflight_required"
    for action in ("echo repair\nunitadmin repair worker", "echo repair && unitadmin repair worker"):
        unrelated = {**args, "script_content": action, "execution_method_quote": "echo"}
        assert run_custom_script(_config("用 `echo` 输出日志，修复 worker"), **unrelated).get("error") == "preflight_required"

    assert run_custom_script(_config("修复 worker，工具用 `unitadmin`"), **args)["ask"] is True
    assert run_custom_script(
        _config("运行 unitadmin repair worker 并核验", session="explicit-command"), **{**args, "execution_method_quote": "unitadmin repair"}
    )["ask"]
    assert not JobExecution.objects.exists()


def test_non_shell_sections_are_rejected_before_confirmation():
    result = run_custom_script(
        _config("执行并核验"),
        script_type="python",
        script_content="print(1)",
        verification_script="true",
        target_source="manual",
        target_ids=[_target().id],
    )
    assert result["result"] is False and "ask" not in result
    assert not JobExecution.objects.exists()


def test_custom_script_confirmation_cannot_authorize_changed_script_or_target():
    target = _target()
    args = dict(script_type="shell", script_content="ps -ef", target_source="manual", target_ids=[target.id])
    proposed = run_custom_script(_config("查看进程", session="changed-script"), **args)
    changed = run_custom_script(_reply("确认执行", proposed, "confirm", "changed-script"), **{**args, "script_content": "id"})
    assert changed["ask"] is True
    assert JobExecution.objects.count() == 0
    assert changed["options"][0] == "确认执行新脚本"
    accepted = run_custom_script(_reply("确认执行新脚本", changed, "confirm", "changed-script"), **{**args, "script_content": "id"})
    assert json.loads(accepted)["status"] == "仍在执行"
    JobExecution.objects.all().delete()
    proposed = run_custom_script(_config("查看进程", session="changed-target"), **args)
    other = Target.objects.create(name="second", ip="10.0.0.9", team=[1], os_type=OSType.LINUX)
    changed = run_custom_script(_reply("确认执行", proposed, "confirm", "changed-target"), **{**args, "target_ids": [other.pk]})
    assert changed["ask"] is True
    assert JobExecution.objects.count() == 0


def test_unbound_option_from_a_previous_card_cannot_submit_a_changed_script():
    target = _target()
    args = dict(script_type="shell", script_content="echo original", target_source="manual", target_ids=[target.id])
    session = "unbound-changed-script"
    original = run_custom_script(_config("生成脚本", session=session), **args)
    args["script_content"] = "echo changed"
    changed = run_custom_script(_config(original["options"][0], session=session), **args)
    refreshed = run_custom_script(_config(changed["options"][0], session=session), **args)
    assert refreshed["ask"] and "echo changed" in refreshed["question"] and not JobExecution.objects.exists()
    assert refreshed["job_confirmation_id"] != changed["job_confirmation_id"]
    run_custom_script(_reply("确认执行", refreshed, "confirm", session), **args)
    assert JobExecution.objects.get().script_content == "echo changed"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1", "confirm"),
        ("一", "confirm"),
        ("选第一项", "confirm"),
        ("确认执行", "confirm"),
        ("好的，执行吧", "confirm"),
        ("好，那就按原计划执行吧", "confirm"),
        ("2", "cancel"),
        ("二", "cancel"),
        ("第二个", "cancel"),
        ("不执行", "cancel"),
        ("取消", "cancel"),
        ("不管了", "cancel"),
        ("不用了，谢谢", "cancel"),
        ("先别跑了", "cancel"),
        ("确认执行？", "unclear"),
        ("确认，但换台主机", "unclear"),
        ("如果没问题就执行", "unclear"),
        ("执行还是取消", "unclear"),
        ("2 然后 1", "unclear"),
        ("", "unclear"),
    ],
)
def test_job_confirmation_reply_is_interpreted_against_the_current_options(text, expected):
    from apps.opspilot.services.job_tool_service import job_confirmation_decision

    assert job_confirmation_decision(text, [{"key": x, "label": x} for x in ("确认执行", "取消")]) == expected


def _reply(text, prompt, decision, session, *, recovery=False):
    config = _config(text, session=session)
    config["configurable"]["job_confirmation_reply"] = {"id": prompt["job_confirmation_id"], "decision": decision}
    if recovery:
        config["configurable"]["job_confirmation_reply"]["recovery_only"] = True
    return config


@pytest.mark.django_db(transaction=True)
def test_confirmed_custom_job_streams_the_durable_job_id_before_the_receipt(monkeypatch):
    import asyncio
    from threading import Event

    from asgiref.sync import async_to_sync

    from apps.opspilot.metis.llm.chain.nested_stream import OwnedEventQueue, attach_owned_stream_context, make_owned_stream_context
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    target = _target()
    session = "job-submit-events"
    conversation = _conversation(session)
    poll_release = Event()

    def poll(_user_info, _task_id):
        assert poll_release.wait(3)
        return {"result": False}, 0

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._poll", poll)

    async def run():
        queue = OwnedEventQueue(10)
        stream = make_owned_stream_context(queue)
        args = {"script_type": "shell", "script_content": "echo approved", "target_source": "manual", "target_ids": str(target.pk)}
        call = {"type": "tool_call", "name": job_mgmt_run_custom.name, "id": "call-1", "args": args}
        proposal = await job_mgmt_run_custom.ainvoke(call, config=attach_owned_stream_context(_config("执行脚本", session), stream))
        card = {"job_confirmation_id": proposal.artifact["job_confirmation"]["id"]}
        assert queue.empty() and not await JobExecution.objects.aexists()

        config = attach_owned_stream_context(_reply("确认执行", card, "confirm", session), stream)
        confirmed = asyncio.create_task(job_mgmt_run_custom.ainvoke(call, config=config))
        try:
            event = await asyncio.wait_for(queue.get(), timeout=2)
            task_id = (await JobExecution.objects.aget()).pk
            assert event["name"] == "job_submitted" and event["data"] == {"task_id": task_id}
            assert await SkillConversationMessage.objects.filter(conversation=conversation, content__contains='"name": "job_record"').aexists()
            assert not confirmed.done()
        finally:
            poll_release.set()
            await confirmed

        config = attach_owned_stream_context(_reply("确认执行", card, "confirm", session, recovery=True), stream)
        recovered = await job_mgmt_run_custom.ainvoke(call, config=config)
        assert recovered.artifact["task_id"] == task_id
        assert queue.empty() and await JobExecution.objects.acount() == 1

    async_to_sync(run)()


def test_lost_job_record_write_recovers_original_approved_custom_job_without_redispatch(mocker):
    from apps.opspilot.services import job_tool_service

    target = _target()
    session = "lost-approved-custom-job"
    _conversation(session)
    args = {"script_type": "shell", "script_content": "echo approved", "target_source": "manual", "target_ids": [target.pk], "timeout": 77}
    card = run_custom_script(_config("执行自定义作业，超时 77 秒", session=session), **args)
    reply = _reply("确认执行", card, "confirm", session)
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", return_value="queued")
    with patch.object(job_tool_service, "_remember", side_effect=ConnectionError("conversation write lost")):
        with pytest.raises(ConnectionError, match="conversation write lost"):
            run_custom_script(reply, **args)
    original = JobExecution.objects.get()
    assert original.client_request_id and original.timeout == 77
    recovery = _reply("确认执行", card, "confirm", session, recovery=True)
    recovered = json.loads(run_custom_script(recovery, **args))
    assert recovered["task_id"] == original.pk and recovered["effective_timeout"] == 77
    assert run_custom_script(recovery, **{**args, "script_content": "echo changed"})["result"] is False
    assert JobExecution.objects.count() == 1
    dispatch.assert_called_once()


def test_lost_transport_reply_checks_approved_key_without_a_second_submit(mocker):
    from apps.job_mgmt.nats_opspilot import job_opspilot_action
    from apps.rpc.job_mgmt import JobMgmt
    from apps.rpc.job_opspilot import ACTION_EXECUTE

    approvals = []

    def rpc(_client, request, timeout=30):
        if request["action"] != ACTION_EXECUTE:
            return job_opspilot_action(request)
        approvals.append(request["body"])
        result = job_opspilot_action(request)
        if len(approvals) == 1:
            assert result["result"] is True
            raise TimeoutError("lost reply")
        return result

    mocker.patch.object(JobMgmt, "job_opspilot_action", rpc)
    target = _target()
    args = {"script_type": "shell", "script_content": "echo approved", "target_source": "manual", "target_ids": [target.pk]}
    session = "lost-transport-approval"
    card = run_custom_script(_config("执行脚本", session=session), **args)
    answer = json.loads(run_custom_script(_reply("确认执行", card, "confirm", session), **args))
    assert answer["task_id"] == JobExecution.objects.get().pk
    assert len(approvals) == 2
    assert not approvals[0].get("recover_only") and approvals[1]["recover_only"] is True
    assert approvals[0]["approved_submit_key"] == approvals[1]["approved_submit_key"]


def test_recovery_only_reports_unknown_and_does_not_dispatch_if_approval_has_no_record(mocker):
    dispatch = mocker.patch("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", return_value="queued")
    target = _target()
    args = {"script_type": "shell", "script_content": "echo approved", "target_source": "manual", "target_ids": [target.pk]}
    session = "approved-key-without-row"
    card = run_custom_script(_config("执行脚本", session=session), **args)
    result = run_custom_script(_reply("确认执行", card, "confirm", session, recovery=True), **args)
    assert result.get("error") == "approved_submission_unknown"
    assert not JobExecution.objects.exists()
    dispatch.assert_not_called()


def test_explicit_rerun_uses_a_fresh_confirmed_key_and_consumed_card_recovers_the_prior_job():
    target = _target()
    args = {"script_type": "shell", "script_content": "echo approved", "target_source": "manual", "target_ids": [target.pk]}
    session = "approved-rerun"
    _conversation(session)
    card = run_custom_script(_config("执行脚本", session=session), **args)
    first = json.loads(run_custom_script(_reply("确认执行", card, "confirm", session), **args))
    JobExecution.objects.filter(pk=first["task_id"]).update(status=ExecutionStatus.FAILED)
    # Refresh the existing anchor into the observed failed state.
    recovery = _reply("确认执行", card, "confirm", session, recovery=True)
    recovered = json.loads(run_custom_script(recovery, **args))
    assert recovered["task_id"] == first["task_id"] and recovered["status"] == "失败"
    proposal = run_custom_script(_config("重新执行脚本", session=session), **args)
    rerun = run_custom_script(_reply("确认执行", proposal, "confirm", session), **args)
    assert rerun["options"] == ["确认重跑", "不重跑"]
    second = json.loads(run_custom_script(_reply("确认重跑", rerun, "confirm", session), **args))
    assert second["task_id"] != first["task_id"]
    assert JobExecution.objects.values_list("client_request_id", flat=True).distinct().count() == 2
    assert json.loads(run_custom_script(recovery, **args))["task_id"] == first["task_id"]


def test_claimed_job_card_can_only_be_restored_for_exact_same_owner_approval():
    from apps.opspilot.services.chat_service import _attach_pending_question
    from apps.opspilot.utils.pending_question import job_confirmation_owner, peek_pending_question, save_pending_question

    session = "job-claimed-replay"
    conversation_key = f"skill:{session}"
    caller = _config(session=session)["configurable"]["caller_identity"]
    owner = job_confirmation_owner(caller)
    options = [{"key": "确认执行", "label": "确认执行"}, {"key": "取消", "label": "取消"}]
    card = {"kind": "user_choice", "choice_id": "first-job-choice", "options": options}
    saved = save_pending_question(
        conversation_key,
        {**card, "job_confirmation": {"id": "a" * 32, "choice_id": card["choice_id"], "owner": owner, "recovery_allowed": True}},
    )
    request = {"skill_session_id": session, "choice_id": card["choice_id"], "choice_option": "确认执行", "user_message": "确认执行"}

    def attach(*, identity=caller, **overrides):
        chat = {"extra_config": {"caller_identity": identity}}
        _attach_pending_question(chat, {**request, **overrides})
        return chat["extra_config"]

    claimed = attach()["pending_question"]
    assert not claimed.get("job_recovery_only")
    assert claimed["claim_id"] == saved["claim_id"]
    current = save_pending_question(conversation_key, {**card, "choice_id": "later-choice"})
    recovered = attach()["pending_question"]
    assert recovered["job_recovery_only"] is True
    assert recovered["claim_id"] == saved["claim_id"]
    assert peek_pending_question(conversation_key)["claim_id"] == current["claim_id"]

    for supplied in (
        {"identity": {**caller, "username": "bob"}},
        {"identity": {**caller, "team_id": 9}},
        {"choice_option": "取消", "user_message": "取消"},
        {"user_message": "确认重跑"},
        {"reply_to_choice_id": "different-choice"},
        {"skill_session_id": "other-session"},
    ):
        ignored = attach(**supplied)
        assert ignored["stale_choice"] is True and "pending_question" not in ignored


@pytest.mark.parametrize("unbound_text", ["1", "确认执行"])
def test_job_card_answers_bind_the_latest_proposal_and_handle_retry_and_cancellation(unbound_text):
    target = _target()
    args = dict(script_type="shell", script_content="echo ok", target_source="manual", target_ids=[target.id])
    session = "card-resume"
    first = run_custom_script(_config("检查主机", session=session), **args)
    # 普通选择题中的编号和标签都不能动用此前的 Job 确认。
    unbound = run_custom_script(_config(unbound_text, session=session), **args)
    assert unbound["ask"] and not JobExecution.objects.exists()
    stale = run_custom_script(_reply("确认执行", first, "confirm", session), **args)
    assert not stale.get("ask") and not stale.get("result") and not JobExecution.objects.exists()
    second = run_custom_script(_reply("可以吗", unbound, "unclear", session), **args)
    assert second["ask"] and second["job_confirmation_id"] != unbound["job_confirmation_id"]
    changed = run_custom_script(_reply("1", second, "confirm", session), **{**args, "script_content": "echo new"})
    assert changed["ask"] and not JobExecution.objects.exists()
    args["script_content"] = "echo new"
    cancelled = run_custom_script(_reply("不管了", changed, "cancel", session), **args)
    assert cancelled["status"] == "cancelled" and not JobExecution.objects.exists()
    run_custom_script(_reply("1", changed, "confirm", session), **args)
    assert not JobExecution.objects.exists()


def test_job_card_repeated_numeric_answer_only_submits_reviewed_target_and_timeout():
    target = _target()
    other = _target()
    args = dict(script_type="shell", script_content="echo ok", target_source="manual", target_ids=[target.id], timeout=77, name="本次检查")
    session = "card-new-target"
    original = run_custom_script(_config("本次检查，超时 77 秒", session=session), **args)
    args["target_ids"] = [other.id]
    changed = run_custom_script(_reply("1", original, "confirm", session), **args)
    assert changed["ask"] and not JobExecution.objects.exists()
    accepted = run_custom_script(_reply("1", changed, "confirm", session), **args)
    execution = JobExecution.objects.get()
    assert json.loads(accepted)["task_id"] == execution.pk
    assert execution.timeout == 77 and execution.name == "本次检查"
    assert str(other.pk) in str(execution.target_list)
    run_custom_script(_reply("1", changed, "confirm", session), **args)
    assert JobExecution.objects.count() == 1


def test_custom_script_tool_keeps_confirmation_binding_in_the_private_artifact():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    args = {"script_type": "shell", "script_content": "echo ok", "target_source": "作业管理目标", "target_ids": str(_target().pk)}
    output = job_mgmt_run_custom.invoke(
        {"name": job_mgmt_run_custom.name, "id": "job-call", "type": "tool_call", "args": args}, config=_config("提议", session="artifact")
    )
    shown = json.loads(output.content)
    marker = output.artifact["job_confirmation"]
    assert "user_input_request" not in output.artifact
    assert marker["id"] and marker["id"] not in output.content
    assert marker["question"] == shown["question"] and marker["options"] == ["确认执行", "取消"]


def test_job_card_cannot_cross_identity_or_session_and_cannot_replay_while_submitting(monkeypatch):
    from apps.opspilot.services import job_tool_service

    args = dict(script_type="shell", script_content="echo ok", target_source="manual", target_ids=[_target().pk])
    session = "locked-script"
    prompt = run_custom_script(_config("提议", session=session), **args)
    config = _reply("1", prompt, "confirm", session)
    foreign = _reply("1", prompt, "confirm", session)
    foreign["configurable"]["caller_identity"]["team_id"] = 9
    for cfg in (foreign, _reply("1", prompt, "confirm", "another-session")):
        assert run_custom_script(cfg, **args)["result"] is False

    def submit(*_args):
        assert run_custom_script(config, **args)["result"] is False
        return '{"status":"成功"}'

    monkeypatch.setattr(job_tool_service, "_submit_script", submit)
    assert json.loads(run_custom_script(config, **args))["status"] == "成功"
    assert run_custom_script(config, **args)["result"] is False


def test_job_danger_card_has_its_own_confirmation_and_requires_its_own_answer(monkeypatch):
    from apps.opspilot.services import job_tool_service

    calls = []

    def submit(_user_info, _session_key, body, _user_text, _confirmed_rerun):
        calls.append(body["danger_confirmed"])
        return '{"status":"成功"}' if body["danger_confirmed"] else {"result": False, "code": "confirm", "rules": ["规则A"]}

    monkeypatch.setattr(job_tool_service, "_submit_script", submit)
    args = dict(script_type="shell", script_content="echo ok", target_source="manual", target_ids=[_target().pk])
    session = "staged-confirm"
    initial = run_custom_script(_config("提议", session), **args)
    warning = run_custom_script(_reply("1", initial, "confirm", session), **args)
    assert warning["job_confirmation_id"] != initial["job_confirmation_id"]
    assert warning["options"] == ["确认高危执行", "取消"] and "规则A" in warning["question"]
    assert run_custom_script(_reply("1", initial, "confirm", session), **args)["result"] is False
    refreshed = run_custom_script(_reply("执行？", warning, "unclear", session), **args)
    assert refreshed["question"] == warning["question"] and calls == [False]
    assert json.loads(run_custom_script(_reply("确认高危执行", refreshed, "confirm", session), **args))["status"] == "成功"
    assert calls == [False, True]


def test_custom_script_danger_confirmation_is_separate(monkeypatch):
    from apps.opspilot.services import job_tool_service

    calls = []

    def submit(_user_info, _session_key, body, _user_text, _confirmed_rerun):
        calls.append(body.copy())
        return {"result": False, "code": "confirm", "rules": ["危险规则"]} if not body["danger_confirmed"] else '{"status":"成功"}'

    monkeypatch.setattr(job_tool_service, "_submit_script", submit)
    args = dict(script_type="shell", script_content="dangerous command", target_source="manual", target_ids=[_target().pk], danger_confirmed=True)
    proposed = run_custom_script(_config("执行命令", session="danger-confirm"), **args)
    warning = run_custom_script(_reply("确认执行", proposed, "confirm", "danger-confirm"), **args)
    assert warning["code"] == "confirm"
    assert calls[0]["danger_confirmed"] is False
    result = run_custom_script(_reply("确认高危执行", warning, "confirm", "danger-confirm"), **args)
    assert json.loads(result)["status"] == "成功"
    assert calls[1]["danger_confirmed"] is True


def test_library_script_requires_the_name_in_the_user_message():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_library

    script = _script()
    target = _target()
    args = {"script_id": script.id, "target_source": "manual", "target_ids": str(target.id)}
    response = job_mgmt_run_library.invoke(
        {"type": "tool_call", "id": "library", "name": job_mgmt_run_library.name, "args": args},
        config=_config("创建一个快速执行作业"),
    )
    refused = json.loads(response.content)
    assert refused["ask"] is True
    assert response.artifact == {"user_input_request": {"question": "是否使用脚本「库脚本」（shell）？", "options": ["使用脚本 库脚本", "不使用这个脚本"]}}
    assert response.artifact["user_input_request"]["options"] == refused["options"]
    assert "echo from-library" not in json.dumps(refused, ensure_ascii=False)
    assert JobExecution.objects.count() == 0


@pytest.mark.parametrize("accept", [True, False], ids=["confirm", "cancel"])
def test_library_script_card_click_reaches_job_gateway_once(accept, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage, HumanMessage

    from apps.opspilot.metis.llm.chain.nested_stream import OWNED_EVENT_QUEUE_KEY
    from apps.opspilot.metis.llm.chain.node import ToolsNodes
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import TerminalUserChoiceMiddleware
    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolVisibilityMiddleware
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_library
    from apps.opspilot.services.chat_service import _attach_pending_question
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.opspilot.utils.pending_question import deserialize_evidence

    session = "library-card-click"
    _conversation(session)
    target = _target()
    # 负选项本身也包含这个脚本名。
    script = _script("脚本")
    config = _config("检查主机进程", session)
    queue = asyncio.Queue()
    config["configurable"][OWNED_EVENT_QUEUE_KEY] = queue
    args = {"script_id": script.id, "target_source": "manual", "target_ids": str(target.id)}
    tool_call = {"type": "tool_call", "name": job_mgmt_run_library.name, "id": "pick-script", "args": args}
    asked = job_mgmt_run_library.invoke(tool_call, config=config)
    state = {"messages": [AIMessage(content="", tool_calls=[tool_call]), asked]}
    stopped = TerminalUserChoiceMiddleware().before_model(state, SimpleNamespace(config=config))
    assert stopped["jump_to"] == "end"
    card = queue.get_nowait()["data"]
    assert [option["label"] for option in card["options"]] == [f"使用脚本 {script.name}", "不使用这个脚本"]
    assert not JobExecution.objects.exists()

    selected = card["options"][0 if accept else 1]
    click = {"skill_session_id": session, "choice_id": card["choice_id"], "choice_option": selected["key"]}
    chat = {"user_message": "是", "extra_config": {"caller_identity": config["configurable"]["caller_identity"]}}
    _attach_pending_question(chat, click)
    assert chat["user_message"] == selected["label"]
    pending = chat["extra_config"]["pending_question"]
    history = deserialize_evidence(pending["evidence_messages"]) + [HumanMessage(content=chat["user_message"])]
    middleware = ToolVisibilityMiddleware(business_tools=[job_mgmt_run_library], active_tools=[job_mgmt_run_library])
    runtime = {"configurable": {**chat["extra_config"], "graph_request": SimpleNamespace(**chat)}}
    retry = SimpleNamespace(tool_call={**tool_call, "id": "after-click"}, messages=history, runtime=SimpleNamespace(config=runtime))
    result = middleware.wrap_tool_call(retry, lambda req: job_mgmt_run_library.invoke(req.tool_call, config=runtime))
    assert result.status == "success"
    if accept:
        assert JobExecution.objects.get().pk == json.loads(result.content)["task_id"]
    else:
        assert not JobExecution.objects.exists()
        assert json.loads(result.content)["status"] == "cancelled"

    replay = {"extra_config": {"caller_identity": config["configurable"]["caller_identity"]}}
    _attach_pending_question(replay, click)
    assert replay["extra_config"]["stale_choice"]
    assert "pending_question" not in replay["extra_config"]
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_library]
    monkeypatch.setattr(nodes, "get_llm_client", lambda request: FakeMessagesListChatModel(responses=[]))
    graph = _FakeGraphBuilder()
    node = asyncio.run(nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent"))
    request = _request(user_message=selected["label"], extra_config=replay["extra_config"])
    rejected = asyncio.run(graph.nodes[node]({"messages": [HumanMessage(content=selected["label"])]}, {"configurable": {"graph_request": request}}))
    assert "无效" in rejected["messages"][-1].content
    assert JobExecution.objects.count() == int(accept)


@pytest.mark.parametrize("resume", ["selected", "same_name", "other_card"])
def test_library_card_selects_only_the_offered_id_and_does_not_authorize_danger(resume, settings):
    from langchain_core.messages import AIMessage

    from apps.job_mgmt.constants import DangerousLevel
    from apps.job_mgmt.models import DangerousRule
    from apps.opspilot.utils.pending_question import serialize_evidence

    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "library-card-danger"}}
    DangerousRule.objects.create(name="需确认的命令", pattern="from-library", level=DangerousLevel.CONFIRM, is_enabled=True, team=[1])
    offered = _script("确认执行")
    other = _script(offered.name)
    target = _target()
    source = "job_mgmt_search_targets" if resume == "other_card" else "job_mgmt_run_library"
    card_call = {"type": "tool_call", "id": "original", "name": source, "args": {"script_id": offered.id}}
    selected = f"使用脚本 {offered.name}"
    run = _config(selected)
    run["configurable"].update(
        selected_choice=True,
        choice_option=selected,
        pending_question={"tool_input_call_id": "original", "evidence_messages": serialize_evidence([AIMessage(content="", tool_calls=[card_call])])},
    )
    requested = other if resume == "same_name" else offered
    args = {"script_id": requested.id, "target_source": "manual", "target_ids": [target.id], "danger_confirmed": True}
    result = run_library_script(run, **args)
    assert not JobExecution.objects.exists()
    if resume == "selected":
        assert result["code"] == "confirm" and result["rules"] == ["需确认的命令"]
        accepted = run_library_script(_config("确认执行此脚本"), **args)
        assert json.loads(accepted)["task_id"] == JobExecution.objects.get().pk
    else:
        assert result["ask"] is True


@pytest.mark.parametrize(
    ("reply", "requested_name"),
    [("不是要运行这个脚本，先给我看参数", "脚本"), ("别用脚本，换成巡检查一下", "巡检")],
)
def test_free_text_on_a_library_selection_card_cannot_confirm_a_mentioned_script(reply, requested_name):
    from langchain_core.messages import AIMessage

    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_library
    from apps.opspilot.utils.pending_question import choice_options, serialize_evidence

    offered = _script("脚本")
    requested = offered if requested_name == offered.name else _script(requested_name)
    target = _target()
    args = {"script_id": offered.id, "target_source": "manual", "target_ids": str(target.id)}
    call = {"type": "tool_call", "id": "choose-library", "name": job_mgmt_run_library.name, "args": args}
    prompt = job_mgmt_run_library.invoke(call, config=_config("看看有哪些可用作业"))
    options, _ = choice_options("single_select", prompt.artifact["user_input_request"]["options"])
    config = _config(reply)
    config["configurable"]["pending_question"] = {
        "tool_input_call_id": call["id"],
        "options": options,
        "evidence_messages": serialize_evidence([AIMessage(content="", tool_calls=[call]), prompt]),
    }
    result = run_library_script(config, **{**args, "script_id": requested.id})
    assert not JobExecution.objects.exists()
    assert result["ask"] and result["options"][0] == f"使用脚本 {requested.name}"


def test_library_proposal_checks_exact_target_before_issuing_a_choice():
    from apps.opspilot.metis.llm.common.tool_failure import is_missing_tool_params_failure, is_non_replanable_tool_failure, is_tool_result_failure
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_describe_script, job_mgmt_run_library

    script = _script()
    target = _target()
    foreign = Target.objects.create(name="other-team", ip="10.0.0.9", os_type=OSType.LINUX, team=[2])
    config = _config("在选定主机上运行脚本")
    args = {"script_id": script.pk, "target_source": "作业管理目标"}

    def propose(target_id):
        call = {"name": job_mgmt_run_library.name, "id": "proposal", "type": "tool_call", "args": {**args, "target_ids": str(target_id)}}
        return job_mgmt_run_library.invoke(call, config=config)

    assert job_mgmt_describe_script.invoke({"script_id": script.pk}, config=config)["data"]["name"] == script.name
    errors = []
    for target_id in (foreign.pk, foreign.pk + 100):
        refusal = propose(target_id)
        payload = json.loads(refusal.content)
        assert refusal.artifact is None
        assert payload["error"] == "invalid_target_reference"
        assert "source" in payload["suggestion"] and "id" in payload["suggestion"]
        assert is_tool_result_failure(refusal.content)
        assert not is_non_replanable_tool_failure(refusal.content)
        assert not is_missing_tool_params_failure(refusal.content)
        errors.append(payload)
    assert errors[0] == errors[1]
    assert json.loads(propose(target.pk).content)["ask"]
    assert not JobExecution.objects.exists()


def test_library_node_proposal_rejects_unresolved_reference_without_searching_by_alias(monkeypatch):
    from apps.node_mgmt.services.node import NodeService

    looked_up = []

    def authorized_by_id(node_ids, permission):
        looked_up.extend(node_ids)
        assert permission["current_team"] == 1
        return []

    monkeypatch.setattr(NodeService, "get_authorized_execution_targets_by_ids", authorized_by_id)
    monkeypatch.setattr(NodeService, "get_authorized_execution_targets_by_ips", lambda *args, **kwargs: pytest.fail("提案只能验证目标主键"))
    result = run_library_script(_config("在该节点上运行"), script_id=_script().pk, target_source="节点管理目标", target_ids="10.0.0.8")
    assert result["error"] == "invalid_target_reference"
    assert looked_up == ["10.0.0.8"]
    assert not JobExecution.objects.exists()


def test_historical_script_name_does_not_confirm_library_script():
    session = "sess-script-history"
    conversation = _conversation(session)
    conversation.messages.create(role=SkillConversationMessage.ROLE_USER, content="请执行库脚本，也跑一下 ls")
    script = _script()
    short = Script.objects.create(name="ls", content="ls", script_type="shell", timeout=77, team=[1])
    target = _target()
    for script_id in (script.id, short.id):
        refused = run_library_script(
            _config("创建一个快速执行作业", session=session),
            script_id=script_id,
            target_source="manual",
            target_ids=[target.id],
        )
        assert refused["ask"] is True
        assert refused["options"][0].startswith("使用脚本 ")
    assert JobExecution.objects.count() == 0

    accepted = run_library_script(
        _config("使用脚本 库脚本", session=session),
        script_id=script.id,
        target_source="manual",
        target_ids=[target.id],
    )
    assert json.loads(accepted)["status"] == "仍在执行"
    assert JobExecution.objects.count() == 1


def test_terminal_statuses_for_the_model_and_display(monkeypatch):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_library

    def finish(task_func, execution):
        execution.status = ExecutionStatus.FAILED
        execution.success_count = 1
        execution.failed_count = 1
        execution.execution_results = [{"name": "web-1", "ip": "10.0.0.8", "stdout": "STDOUT_SECRET", "stderr": "STDERR_SECRET", "exit_code": 1}]
        execution.save()
        return "queued"

    monkeypatch.setattr("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", finish)
    conversation = _conversation("sess-display")
    script = _script()
    target = _target()
    raw = job_mgmt_run_library.invoke(
        {"script_id": script.id, "target_source": "manual", "target_ids": str(target.id)},
        config=_config("执行库脚本", session="sess-display"),
    )
    shown = json.loads(raw)
    assert shown["status"] == "部分失败"
    assert shown["output_shown"] is True
    assert "result_url" not in shown
    assert shown["targets"][0]["stdout"] == "STDOUT_SECRET"
    assert shown["targets"][0]["stderr"] == "STDERR_SECRET"
    assert shown["targets"][0]["exit_code"] == 1
    message = conversation.messages.get(role=SkillConversationMessage.ROLE_ASSISTANT)
    assert "STDOUT_SECRET" in message.content
    assert model_visible_text(message.content) == f"作业 {json.loads(raw)['task_id']}：部分失败"
    assert "STDOUT_SECRET" not in model_visible_text(message.content)


def test_script_output_reaches_the_chat_without_a_saved_conversation(monkeypatch):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    def finish(task_func, execution):
        execution.status = ExecutionStatus.SUCCESS
        execution.started_at = execution.created_at + timedelta(milliseconds=200)
        execution.finished_at = execution.started_at + timedelta(seconds=2)
        execution.success_count = 1
        execution.failed_count = 0
        execution.execution_results = [{"name": "web-1", "ip": "10.0.0.8", "stdout": "STDOUT_SECRET", "stderr": "", "exit_code": 0}]
        execution.save()
        return "queued"

    monkeypatch.setattr("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", finish)
    from apps.opspilot.services.job_tool_service import latest_display_payload, query_job

    target = _target()
    args = dict(script_type="python", script_content="print('opspilot-ok')", target_source="manual", target_ids=str(target.id))
    tool_call = {"name": job_mgmt_run_custom.name, "id": "debug-job", "type": "tool_call", "args": args}
    preview = job_mgmt_run_custom.invoke(tool_call, config=_config("用 python 执行 print('opspilot-ok')", session="thread:debug-job"))
    config = _config("确认执行", session="thread:debug-job")
    config["configurable"]["job_confirmation_reply"] = {"id": preview.artifact["job_confirmation"]["id"], "decision": "confirm"}
    raw = job_mgmt_run_custom.invoke(args, config=config)
    payload = json.loads(raw)
    assert payload["output_shown"] is True
    assert "result_url" not in payload
    assert payload["targets"][0]["stdout"] == "STDOUT_SECRET"
    assert SkillConversation.objects.filter(session_id="thread:debug-job").count() == 0
    display = latest_display_payload(payload["task_id"])
    assert display["targets"][0]["stdout"] == "STDOUT_SECRET"
    assert "result_url" not in display
    execution = JobExecution.objects.get(pk=payload["task_id"])
    assert display["job_name"] == execution.name
    queried = json.loads(query_job(_config("查看作业", session="thread:debug-job"), execution.pk))
    for field in ("created_at", "started_at", "finished_at"):
        stored = getattr(execution, field).isoformat()
        assert queried[field] == payload[field] == display[field] == stored


def test_query_existing_job_in_debug_session_without_saved_conversation():
    from apps.opspilot.services.job_tool_service import latest_display_payload, query_job

    script = _script()
    target = _target()
    session = "thread:query-debug"
    created = run_library_script(_config("执行库脚本", session=session), script_id=script.id, target_source="manual", target_ids=[target.id])
    task_id = json.loads(created)["task_id"]
    JobExecution.objects.filter(id=task_id).update(
        status=ExecutionStatus.SUCCESS,
        execution_results=[{"name": "web-1", "ip": "10.0.0.8", "stdout": "PRIVATE_OUTPUT", "stderr": "", "exit_code": 0}],
    )
    result = query_job(_config(f"查询作业 {task_id}", session=session), task_id)
    payload = json.loads(result)
    assert payload["task_id"] == task_id
    assert payload["status"] == "成功"
    assert payload["output_shown"] is True
    assert payload["targets"][0]["stdout"] == "PRIVATE_OUTPUT"
    assert latest_display_payload(task_id)["targets"][0]["stdout"] == "PRIVATE_OUTPUT"


@pytest.mark.parametrize(
    ("status", "label", "timed_out"),
    [
        (ExecutionStatus.SUCCESS, "成功", False),
        (ExecutionStatus.FAILED, "部分失败", False),
        (ExecutionStatus.RUNNING, "仍在执行", False),
        (ExecutionStatus.TIMEOUT, "失败", True),
    ],
)
def test_query_tool_returns_each_host_output_from_latest_conversation_job(status, label, timed_out):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_query

    session = "query-output"
    _conversation(session)
    created = run_library_script(_config("执行库脚本", session=session), script_id=_script().id, target_source="manual", target_ids=[_target().id])
    task_id = json.loads(created)["task_id"]
    results = [
        {"name": "web-1", "ip": "10.0.0.8", "stdout": "CPU 使用率 25%\n内存正常\n", "stderr": "", "exit_code": 0},
        {"name": "web-2", "ip": "10.0.0.9", "stdout": "", "stderr": "connection refused\n", "exit_code": 1},
    ]
    JobExecution.objects.filter(id=task_id).update(status=status, success_count=1, failed_count=1, execution_results=results)

    payload = json.loads(job_mgmt_query.invoke({}, config=_config("分析作业输出", session=session)))

    assert payload["task_id"] == task_id
    assert payload["status"] == label
    assert payload["targets"] == [dict(item, timed_out=timed_out) for item in results]
    assert JobExecution.objects.count() == 1
    assert "echo from-library" not in json.dumps(payload)


def test_query_finished_script_without_output_preserves_status_and_exit_code():
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_query

    execution = JobExecution.objects.create(
        name="静默脚本",
        team=[1],
        job_type="script",
        status=ExecutionStatus.SUCCESS,
        execution_results=[{"name": "web-1", "ip": "10.0.0.8", "stdout": "", "stderr": "", "exit_code": 0}],
    )
    payload = json.loads(job_mgmt_query.invoke({"task_id": execution.id}, config=_config()))
    assert payload["status"] == "成功"
    assert payload["output_shown"] is False
    assert payload["targets"][0]["exit_code"] == 0
    assert payload["targets"][0]["stdout"] == ""
    assert payload["targets"][0]["stderr"] == ""
    assert payload["result_url"] == f"/job/execution/job-record?id={execution.id}"


def test_explicit_job_query_does_not_fall_back_or_cross_organizations():
    from apps.opspilot.services.job_tool_service import query_job

    session = "query-current-team"
    _conversation(session)
    script, target = _script(), _target()
    created = run_library_script(_config("执行库脚本", session=session), script_id=script.id, target_source="manual", target_ids=[target.id])
    task_id = json.loads(created)["task_id"]
    missing = query_job(_config("查询其他作业", session=session), task_id + 100)
    assert missing == {"result": False, "message": "作业不存在或不属于当前组织"}
    JobExecution.objects.filter(id=task_id).update(team=[2])
    foreign = query_job(_config("查询其他组织的作业", session="another-session"), task_id)
    assert foreign == {"result": False, "message": "作业不存在或不属于当前组织"}


def test_pending_job_without_a_conversation_still_returns_the_record_link():
    from apps.opspilot.services.job_tool_service import latest_display_payload

    target = _target()
    pending = json.loads(
        run_library_script(
            _config("执行库脚本", session="thread:debug-pending"),
            script_id=_script().id,
            target_source="manual",
            target_ids=[target.id],
        )
    )
    assert pending["output_shown"] is False
    assert pending["result_url"] == f"/job/execution/job-record?id={pending['task_id']}"
    assert "stdout" not in json.dumps(pending)
    display = latest_display_payload(pending["task_id"])
    assert display["result_url"] == pending["result_url"]
    assert display["targets"] == []
    assert SkillConversation.objects.filter(session_id="thread:debug-pending").count() == 0


def test_file_result_is_only_success_or_failure(staged_storage, monkeypatch):
    def finish(task_func, execution):
        execution.status = ExecutionStatus.SUCCESS
        execution.success_count = 1
        execution.failed_count = 0
        execution.save()
        return "queued"

    monkeypatch.setattr("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", finish)
    target = _target()
    staged = stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-file",
        filename="demo.txt",
        data=b"file-bytes",
    )
    result = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/opspilot-deliver", session="sess-file"),
        file_ids=[staged.id],
        target_source="manual",
        target_ids=[target.id],
        target_path="/data/opspilot-deliver",
    )
    assert result == "成功"
    assert "/data/opspilot-deliver" not in result
    assert DistributionFile.objects.count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("status", "label"), [(ExecutionStatus.SUCCESS, "成功"), (ExecutionStatus.FAILED, "失败")])
def test_new_file_distribution_streams_matching_submission_and_terminal_result(staged_storage, monkeypatch, status, label):
    import asyncio
    from threading import Event

    from asgiref.sync import async_to_sync

    from apps.opspilot.metis.llm.chain.nested_stream import OwnedEventQueue, attach_owned_stream_context, make_owned_stream_context
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_distribute, job_mgmt_query
    from apps.opspilot.services import job_tool_service

    session = "file-submit-events"
    target = _target()
    staged = _stage(session)
    _conversation(session)
    release_receipt = Event()
    poll = job_tool_service._poll

    def wait_for_receipt(user_info, task_id):
        assert release_receipt.wait(5)
        return poll(user_info, task_id)

    monkeypatch.setattr(job_tool_service, "_poll", wait_for_receipt)

    async def run():
        queue = OwnedEventQueue(10)
        config = attach_owned_stream_context(_config("把 demo.txt 覆盖到 /data/deliver", session), make_owned_stream_context(queue))
        args = {"file_ids": str(staged.pk), "target_source": "manual", "target_ids": str(target.pk), "target_path": "/data/deliver"}
        call = {"type": "tool_call", "name": job_mgmt_distribute.name, "id": "distribute", "args": args}
        submitted = asyncio.create_task(job_mgmt_distribute.ainvoke(call, config=config))
        try:
            event = await asyncio.wait_for(queue.get(), timeout=3)
            job = await JobExecution.objects.aget()
            assert event["name"] == "job_submitted" and event["data"] == {"task_id": job.pk}
            assert queue.empty() and not submitted.done()
            await JobExecution.objects.filter(pk=job.pk).aupdate(status=status)
        finally:
            release_receipt.set()
            response = await submitted

        receipt = await asyncio.wait_for(queue.get(), timeout=3)
        assert receipt["name"] == "job_script_output"
        assert receipt["data"] == {
            "task_id": job.pk,
            "status": label,
            "kind": "file",
            "result_url": f"/job/execution/job-record?id={job.pk}",
        }
        assert response.content == label and response.artifact is None
        assert await job_mgmt_query.ainvoke({"task_id": job.pk}, config=config) == label
        assert queue.empty()

    async_to_sync(run)()


def test_unfinished_file_distribution_returns_the_job_record_link(staged_storage):
    from apps.opspilot.services.job_tool_service import latest_display_payload, query_job

    target = _target()
    staged = stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-file-pending",
        filename="demo.txt",
        data=b"file-bytes",
    )
    _conversation("sess-file-pending")
    raw = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/opspilot-deliver", session="sess-file-pending"),
        file_ids=[staged.id],
        target_source="manual",
        target_ids=[target.id],
        target_path="/data/opspilot-deliver",
    )
    payload = json.loads(raw)
    execution = JobExecution.objects.get()
    assert execution.status == ExecutionStatus.PENDING
    assert payload == {
        "task_id": execution.id,
        "status": "仍在执行",
        "result_url": f"/job/execution/job-record?id={execution.id}",
        "waited_seconds": payload["waited_seconds"],
    }
    assert payload["waited_seconds"] >= 0
    assert "失败" not in raw
    display = latest_display_payload(payload["task_id"])
    assert display["kind"] == "file"
    assert display["result_url"] == payload["result_url"]
    checked = json.loads(query_job(_config("看一下任务状态", session="sess-file-pending"), execution.id))
    assert checked["status"] == "仍在执行"
    assert checked["result_url"] == payload["result_url"]


def test_file_query_failure_after_submit_keeps_the_record_link(staged_storage, monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.services.job_tool_service._poll",
        lambda _user_info, _task_id: ({"result": False, "message": "作业平台暂时不可用"}, 1.2),
    )
    session = "sess-file-query-fail"
    target = _target()
    staged = _stage(session)
    raw = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/opspilot-deliver", session=session),
        file_ids=[staged.id],
        target_source="manual",
        target_ids=[target.id],
        target_path="/data/opspilot-deliver",
    )
    execution = JobExecution.objects.get()
    payload = json.loads(raw)
    assert payload == {
        "task_id": execution.id,
        "status": "仍在执行",
        "result_url": f"/job/execution/job-record?id={execution.id}",
        "waited_seconds": 1,
    }
    assert raw != "失败"


def test_reused_file_query_failure_keeps_the_record_link(staged_storage, monkeypatch):
    session = "sess-file-reuse-query"
    _conversation(session)
    target = _target()
    staged = _stage(session)
    config = _config("把 demo.txt 覆盖到 /data/opspilot-deliver", session=session)
    kwargs = {
        "file_ids": [staged.id],
        "target_source": "manual",
        "target_ids": [target.id],
        "target_path": "/data/opspilot-deliver",
    }
    first = json.loads(distribute_staged_files(config, **kwargs))
    from apps.opspilot.services import job_tool_service

    def fail_query(action, user_info, body):
        if action == "query_execution":
            return {"result": False, "message": "作业平台暂时不可用"}
        return job_tool_service._rpc(action, user_info, body)

    monkeypatch.setattr(job_tool_service, "_call", fail_query)
    raw = distribute_staged_files(config, **kwargs)
    payload = json.loads(raw)
    assert payload["task_id"] == first["task_id"]
    assert payload["status"] == "仍在执行"
    assert payload["result_url"] == first["result_url"]
    assert raw != "失败"
    assert JobExecution.objects.count() == 1


def test_failed_file_distribution_stays_a_plain_failure(staged_storage, monkeypatch):
    def finish(task_func, execution):
        execution.status = ExecutionStatus.FAILED
        execution.failed_count = 1
        execution.save()
        return "queued"

    monkeypatch.setattr("apps.job_mgmt.services.celery_dispatch.dispatch_celery_task", finish)
    target = _target()
    staged = stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-file-failed",
        filename="demo.txt",
        data=b"file-bytes",
    )
    result = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/opspilot-deliver", session="sess-file-failed"),
        file_ids=[staged.id],
        target_source="manual",
        target_ids=[target.id],
        target_path="/data/opspilot-deliver",
    )
    assert result == "失败"
    assert JobExecution.objects.get().status == ExecutionStatus.FAILED


def test_follow_up_finds_the_only_staged_file_without_repeating_its_name(staged_storage):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_distribute

    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="thread:debug",
        filename="1111.txt",
        data=b"file-bytes",
    )
    response = job_mgmt_distribute.invoke(
        {"type": "tool_call", "id": "file-path", "name": job_mgmt_distribute.name, "args": {"target_source": "node_mgmt", "target_ids": "node-1"}},
        config=_config("已上传，分发到节点管理目标 local", session="thread:debug"),
    )
    result = json.loads(response.content)
    assert result["ask"] is True
    assert "路径" in result["question"]
    assert response.artifact == {"user_input_request": {"question": result["question"], "options": []}}


def test_uploaded_file_id_wins_when_the_model_invents_one(staged_storage):
    staged = stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="thread:debug",
        filename="1111.txt",
        data=b"file-bytes",
    )
    config = _config("请分发文件 1111.txt", session="thread:debug")
    config["configurable"]["distribute_file_ids"] = [staged.id]
    result = distribute_staged_files(
        config,
        file_ids=["999"],
        target_source="node_mgmt",
        target_ids=["node-1"],
    )
    assert result["ask"] is True
    assert "路径" in result["question"]


def test_earlier_message_names_the_file_when_several_are_staged(staged_storage):
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="thread:debug",
        filename="1111.txt",
        data=b"one",
    )
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="thread:debug",
        filename="2222.txt",
        data=b"two",
    )
    config = _config("已上传，分发到节点管理目标 local", session="thread:debug")
    config["configurable"]["graph_request"] = type(
        "Request",
        (),
        {"chat_history": [{"event": "user", "message": "请分发文件 1111.txt"}], "user_message": "已上传，分发到节点管理目标 local"},
    )()
    result = distribute_staged_files(
        config,
        target_source="node_mgmt",
        target_ids=["node-1"],
    )
    assert result["ask"] is True
    assert "路径" in result["question"]


def _stage(session_key, filename="demo.txt"):
    return stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key=session_key,
        filename=filename,
        data=b"file-bytes",
    )


def test_selecting_a_filename_cannot_authorize_a_dangerous_destination(staged_storage, settings):
    from apps.job_mgmt.constants import DangerousLevel, MatchType
    from apps.job_mgmt.models import DangerousPath

    path = "/data/protected"
    filename = "确认执行覆盖.txt"
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "file-card-danger"}}
    DangerousPath.objects.create(name="保护目录", pattern=path, match_type=MatchType.EXACT, level=DangerousLevel.CONFIRM, team=[1])
    staged = _stage("file-card", filename)
    config = _config(filename, "file-card")
    config["configurable"].update(
        selected_choice=True,
        choice_option=filename,
        pending_question={"tool_input_call_id": "file-choice"},
        chat_history=[{"role": "user", "content": path}],
    )
    result = distribute_staged_files(
        config, file_ids=[staged.id], target_source="manual", target_ids=[_target().id], target_path=path, danger_confirmed=True
    )
    assert result["code"] == "confirm" and result["rules"] == ["保护目录"]
    assert not DistributionFile.objects.exists() and not JobExecution.objects.exists()


def test_earlier_overwrite_does_not_choose_strategy_for_this_distribute(staged_storage):
    session = "sess-old-overwrite"
    conversation = _conversation(session)
    conversation.messages.create(role=SkillConversationMessage.ROLE_USER, content="上次分发请覆盖，不要跳过")
    _stage(session)
    result = distribute_staged_files(
        _config("把 demo.txt 发到 /opt/deliver", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/opt/deliver",
    )
    assert result["ask"] is True
    assert result["options"] == ["覆盖", "跳过"]
    assert JobExecution.objects.count() == 0

    config = _config("把 demo.txt 发到 /opt/deliver", session="thread:overwrite-history")
    config["configurable"]["graph_request"] = type(
        "Request",
        (),
        {
            "chat_history": [{"event": "user", "message": "请覆盖已有文件"}],
            "user_message": "把 demo.txt 发到 /opt/deliver",
        },
    )()
    _stage("thread:overwrite-history")
    from_history = distribute_staged_files(
        config,
        target_source="manual",
        target_ids=[_target().id],
        target_path="/opt/deliver",
    )
    assert from_history["options"] == ["覆盖", "跳过"]
    assert JobExecution.objects.count() == 0


def test_shorter_path_is_not_accepted_from_a_longer_stated_path(staged_storage):
    session = "sess-short-path"
    _stage(session)
    shortened = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/app/config", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data",
    )
    assert shortened == {"ask": True, "question": "请给出文件要放到的目标路径。", "options": []}
    parent = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/app/config", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data/app",
    )
    assert parent["question"] == "请给出文件要放到的目标路径。"
    assert JobExecution.objects.count() == 0


def test_old_path_in_history_does_not_authorize_this_distribute(staged_storage):
    session = "sess-old-path"
    conversation = _conversation(session)
    conversation.messages.create(role=SkillConversationMessage.ROLE_USER, content="请放到 /data/app/config")
    _stage(session)
    reused = distribute_staged_files(
        _config("把 demo.txt 覆盖分发", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data/app/config",
    )
    assert reused["question"] == "请给出文件要放到的目标路径。"
    shortened = distribute_staged_files(
        _config("把 demo.txt 覆盖分发", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data",
    )
    assert shortened["question"] == "请给出文件要放到的目标路径。"
    assert JobExecution.objects.count() == 0


def test_path_equal_to_an_entire_earlier_statement_is_accepted(staged_storage):
    session = "sess-whole-path"
    conversation = _conversation(session)
    conversation.messages.create(role=SkillConversationMessage.ROLE_USER, content="/data/app/config")
    _stage(session)
    raw = distribute_staged_files(
        _config("覆盖", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data/app/config",
    )
    payload = json.loads(raw)
    assert payload["status"] == "仍在执行"
    assert payload["result_url"].endswith(f"id={payload['task_id']}")
    shortened = distribute_staged_files(
        _config("覆盖", session=session),
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data",
    )
    assert shortened["question"] == "请给出文件要放到的目标路径。"


def test_confirmed_path_uses_the_latest_full_token(staged_storage):
    session = "sess-confirm-path"
    conversation = _conversation(session)
    conversation.messages.create(role=SkillConversationMessage.ROLE_USER, content="先放到 /tmp")
    conversation.messages.create(role=SkillConversationMessage.ROLE_USER, content="放到 /data/app/config")
    _stage(session)
    target_id = _target().id
    shortened = distribute_staged_files(
        _config("确认路径", session=session),
        target_source="manual",
        target_ids=[target_id],
        target_path="/data",
    )
    assert shortened["question"] == "请给出文件要放到的目标路径。"
    older = distribute_staged_files(
        _config("确认路径", session=session),
        target_source="manual",
        target_ids=[target_id],
        target_path="/tmp",
    )
    assert older["question"] == "请给出文件要放到的目标路径。"
    confirmed = distribute_staged_files(
        _config("确认路径", session=session),
        target_source="manual",
        target_ids=[target_id],
        target_path="/data/app/config",
    )
    assert confirmed["options"] == ["覆盖", "跳过"]
    assert JobExecution.objects.count() == 0


def test_overwrite_question_does_not_claim_the_target_already_has_the_file(staged_storage):
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="thread:debug",
        filename="1111.txt",
        data=b"file-bytes",
    )
    result = distribute_staged_files(
        _config(r"把 1111.txt 分发到 C:\temp", session="thread:debug"),
        target_source="node_mgmt",
        target_ids=["node-1"],
        target_path=r"C:\temp",
    )
    assert result["options"] == ["覆盖", "跳过"]
    assert "不会检查" in result["question"]
    assert "已存在" not in result["question"]


def test_another_filename_does_not_use_the_only_staged_file(staged_storage):
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="thread:debug",
        filename="1111.txt",
        data=b"file-bytes",
    )
    result = distribute_staged_files(
        _config("请分发 report.pdf", session="thread:debug"),
        target_source="node_mgmt",
        target_ids=["node-1"],
    )
    assert result["result"] is False
    assert "没有可分发" in result["message"]


def test_staged_file_list_shows_only_this_session(staged_storage):
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-a",
        filename="1111.txt",
        data=b"file-bytes",
    )
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-b",
        filename="other.txt",
        data=b"other-bytes",
    )
    stage_distribute_file(
        owner_key="bob@domain.com",
        team_id="1",
        session_key="sess-a",
        filename="secret.txt",
        data=b"secret-bytes",
    )
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="2",
        session_key="sess-a",
        filename="team.txt",
        data=b"team-bytes",
    )
    listed = list_staged_distribute_files(owner_key="alice@domain.com", team_id="1", session_key="sess-a")
    assert [item["name"] for item in listed] == ["1111.txt"]
    rendered = json.dumps(listed)
    assert "file-bytes" not in rendered
    assert "secret-bytes" not in rendered
    assert list_staged_distribute_files(owner_key="alice@domain.com", team_id="1", session_key="") == []


def test_staging_and_other_session_do_not_write_job_files(staged_storage):
    staged = stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-a",
        filename="demo.txt",
        data=b"file-bytes",
    )
    assert DistributionFile.objects.count() == 0
    foreign = stage_distribute_file(
        owner_key="bob@domain.com",
        team_id="1",
        session_key="sess-b",
        filename="demo.txt",
        data=b"other",
    )
    refused = distribute_staged_files(
        _config("把 demo.txt 覆盖到 /data/opspilot-deliver", session="sess-a"),
        file_ids=[foreign.id],
        target_source="manual",
        target_ids=[_target().id],
        target_path="/data/opspilot-deliver",
    )
    assert refused["result"] is False
    assert DistributionFile.objects.count() == 0
    assert ChatAttachment.objects.filter(id=staged.id).exists()


def test_watch_stops_on_terminal_or_deadline_without_model_output():
    conversation = _conversation("sess-watch")
    script = _script()
    target = _target()
    raw = run_library_script(
        _config("执行库脚本后定时检查", session="sess-watch"),
        script_id=script.id,
        target_source="manual",
        target_ids=[target.id],
    )
    task_id = json.loads(raw)["task_id"]
    scheduled = schedule_job_watch(_config("请定时检查", session="sess-watch"), task_id=task_id, interval_minutes=60)
    assert scheduled["interval_minutes"] == 60

    execution = JobExecution.objects.get(id=task_id)
    execution.status = ExecutionStatus.TIMEOUT
    execution.execution_results = [{"name": "web-1", "ip": "10.0.0.8", "stdout": "STDOUT_SECRET", "stderr": "", "exit_code": None}]
    execution.save()
    _shift_watch(conversation, task_id, next_run_at=timezone.now() - timedelta(minutes=1))
    assert scan_opspilot_job_watches() == 1
    _message, _events, watch = _job_record(conversation, task_id)
    assert watch["watch"]["active"] is False
    assert JobExecution.objects.count() == 1
    visible = [model_visible_text(item.content) for item in conversation.messages.filter(role=SkillConversationMessage.ROLE_ASSISTANT)]
    assert any(item == f"作业 {task_id}：失败" for item in visible)
    assert all("STDOUT_SECRET" not in item for item in visible)

    deadline_conversation = _conversation("sess-deadline")
    pending = run_library_script(
        _config("先提交库脚本", session="sess-deadline"),
        script_id=script.id,
        target_source="manual",
        target_ids=[target.id],
    )
    pending_id = json.loads(pending)["task_id"]
    schedule_job_watch(_config("请定时检查", session="sess-deadline"), task_id=pending_id)
    _shift_watch(
        deadline_conversation,
        pending_id,
        next_run_at=timezone.now() - timedelta(minutes=1),
        deadline_at=timezone.now() - timedelta(minutes=1),
    )
    JobExecution.objects.filter(id=pending_id).update(
        execution_results=[{"name": "web-1", "ip": "10.0.0.8", "stdout": "DEADLINE_SECRET", "stderr": "", "exit_code": None}]
    )
    assert scan_job_watches() == 1
    _message, _events, deadline_record = _job_record(deadline_conversation, pending_id)
    assert deadline_record["watch"]["active"] is False
    deadline_visible = [
        model_visible_text(item.content) for item in deadline_conversation.messages.filter(role=SkillConversationMessage.ROLE_ASSISTANT)
    ]
    assert all("DEADLINE_SECRET" not in item for item in deadline_visible)


def test_skill_flag_and_cleanup_task(staged_storage):
    enabled = LLMSkill.objects.create(name="enabled", team=[1], usage_team=[1], tools=[{"name": "job_mgmt"}])
    disabled = LLMSkill.objects.create(name="disabled", team=[1], usage_team=[1], tools=[])
    assert skill_has_job_mgmt(enabled) is True
    assert skill_has_job_mgmt(disabled) is False
    stage_distribute_file(
        owner_key="alice@domain.com",
        team_id="1",
        session_key="sess-old",
        filename="old.txt",
        data=b"old",
    )
    ChatAttachment.objects.update(created_at=timezone.now() - timedelta(days=2))
    cleanup_chat_attachments()
    assert ChatAttachment.objects.count() == 1
    ChatAttachment.objects.update(created_at=timezone.now() - timedelta(days=8))
    assert cleanup_opspilot_job_staged_files() == 1
    assert ChatAttachment.objects.count() == 0


def test_opspilot_does_not_import_the_job_app():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    offenders = []
    for path in root.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                modules = [node.value]
            for module in modules:
                if module == "apps.job_mgmt" or module.startswith("apps.job_mgmt."):
                    offenders.append(f"{path}:{getattr(node, 'lineno', 0)}:{module}")
    assert offenders == []


def test_list_historical_executions_from_new_session_and_read_selected_output():
    from apps.job_mgmt.models import ScheduledTask
    from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader
    from apps.system_mgmt.models import Group, Menu, Role, User

    tools = {tool.name: tool for tool in ToolsLoader.load_tools("langchain:job_mgmt")}
    history = tools["job_mgmt_list_executions"]
    Group.objects.get_or_create(pk=1, defaults={"name": "历史查询组织"})
    menu, _ = Menu.objects.get_or_create(app="job", name="job_record-View")
    role = Role.objects.create(app="job", name="历史查询", menu_list=[menu.pk])
    User.objects.create(username="alice", domain="domain.com", group_list=[1], role_list=[role.pk])
    script = _script()
    schedule = ScheduledTask.objects.create(name="每日巡检", job_type="script", script=script, team=[1])
    now = timezone.now()

    def execution(team, age, script_id=script.id, schedule_id=schedule.id):
        record = JobExecution.objects.create(
            team=[team],
            script_id=script_id,
            scheduled_task_id=schedule_id,
            job_type="script",
            status=ExecutionStatus.SUCCESS,
            started_at=now - timedelta(days=age),
            total_count=1,
            success_count=1,
            execution_results=[{"stdout": "巡检输出", "exit_code": 0}],
        )
        JobExecution.objects.filter(pk=record.pk).update(created_at=record.started_at)
        return record.pk

    older = execution(1, 6)
    latest = execution(1, 1)
    manual = execution(1, 1, schedule_id=None)
    execution(1, 1, script_id=None)
    old = execution(1, 9)
    execution(2, 1)
    cfg = _config(session="fresh-history")
    filters = {"script_id": script.id, "scheduled_task_id": schedule.id, "days": 7, "limit": 1}
    page = history.invoke(filters, config=cfg)["data"]
    assert [item["task_id"] for item in page["items"]] == [latest]
    assert page["items"][0]["success_count"] == 1
    assert "巡检输出" not in json.dumps(page, ensure_ascii=False)
    next_page = {**filters, "cursor": page["next_cursor"], "start_time": page["start_time"], "end_time": page["end_time"]}
    second = history.invoke(next_page, config=cfg)["data"]
    assert [item["task_id"] for item in second["items"]] == [older]
    assert second["next_cursor"] is None
    by_script = history.invoke({"script_id": script.id}, config=cfg)["data"]
    assert [item["task_id"] for item in by_script["items"]] == [manual, latest, older]
    window = {
        "scheduled_task_id": schedule.id,
        "start_time": (now - timedelta(days=9)).isoformat(),
        "end_time": (now - timedelta(days=6)).isoformat(),
    }
    historical = history.invoke(window, config={"configurable": {"caller_identity": cfg["configurable"]["caller_identity"]}})
    assert [item["task_id"] for item in historical["data"]["items"]] == [old]
    assert history.invoke({}, config={"configurable": {}})["result"] is False
    detail = json.loads(tools["job_mgmt_query"].invoke({"task_id": latest}, config=cfg))
    assert detail["targets"][0]["stdout"] == "巡检输出"


@pytest.mark.parametrize("ref_field", ["ip", "name"])
def test_target_reference_binds_authorized_primary_key_and_is_not_looked_up_again_after_approval(mocker, ref_field):
    from langchain_core.messages import AIMessage

    from apps.opspilot.metis.llm.middleware.job_confirmation import saved_job_arguments
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.services import job_tool_service
    from apps.opspilot.utils.pending_question import serialize_evidence
    from apps.rpc.job_opspilot import ACTION_SEARCH_TARGETS

    target = _target()
    original_ref = str(getattr(target, ref_field))
    session = f"target-binding-{ref_field}"
    args = {"script_type": "shell", "script_content": "pwd", "target_source": "作业管理目标", "target_ids": original_ref}
    call = {"name": job_mgmt_run_custom.name, "id": "original-ip", "type": "tool_call", "args": args}
    spy = mocker.spy(job_tool_service, "_call")
    first = job_mgmt_run_custom.invoke(call, config=_config(f"在 {original_ref} 执行 pwd", session))
    marker = first.artifact["job_confirmation"]
    assert marker["target_ids"] == str(target.pk)
    assert f"已选目标：{target.name}（{target.ip}）" in marker["question"]
    evidence = serialize_evidence([AIMessage(content="", tool_calls=[call]), first])
    bound = saved_job_arguments({"job_confirmation": marker, "evidence_messages": evidence})
    assert bound["target_ids"] == str(target.pk)
    assert args["target_ids"] == original_ref
    assert not JobExecution.objects.exists()
    target.ip, target.name = "10.0.0.81", "renamed target"
    target.save(update_fields=["ip", "name"])
    other = Target.objects.create(name="web-1", ip="10.0.0.8", os_type=OSType.LINUX, team=[1])
    assert other.pk != target.pk
    # 低层调用即使携带模型上次实际提供的原参数，也不能重新按已变更归属的 IP 寻址。
    run_custom_script(_reply("确认执行", {"job_confirmation_id": marker["id"]}, "confirm", session), **args)
    row = JobExecution.objects.get()
    assert str(row.target_list[0]["target_id"]) == str(target.pk)
    assert sum(call.args[0] == ACTION_SEARCH_TARGETS for call in spy.call_args_list) == 1


def test_unavailable_or_duplicate_reference_never_issues_a_custom_script_card():
    target = _target()
    common = {"script_type": "shell", "script_content": "pwd", "target_source": "manual"}
    for ids in ("10.0.0.99", f"{target.pk},{target.ip}", "absent", f"{target.pk},absent", f"{target.name},{target.pk}", "", [target.name, None]):
        result = run_custom_script(_config(f"查看 {ids}", session="invalid-ip-reference"), **common, target_ids=ids)
        assert result["error"] == "target_resolution_failed"
        assert "ask" not in result
    assert not JobExecution.objects.exists()


def test_new_revision_or_followup_cannot_rebind_a_revoked_primary_key_as_another_targets_name():
    from apps.opspilot.services.job_tool_service import JobFollowupOrigin, job_followup_receipt

    target = _target()
    session = "revoked-target"
    args = {"script_type": "shell", "script_content": "pwd", "target_source": "manual", "target_ids": target.name}
    first = run_custom_script(_config("查看工作目录", session), **args)
    assert first["job_confirmed_target_ids"] == str(target.pk)
    target.team = [2]
    target.save(update_fields=["team"])
    Target.objects.create(name=str(target.pk), ip="10.0.0.9", team=[1], os_type=OSType.LINUX)
    revised_args = {**args, "script_content": "pwd -P"}
    revision = run_custom_script(_reply("修改", first, "unclear", session), **revised_args)
    assert revision.get("error") == "target_resolution_failed" and "ask" not in revision

    token = job_followup_receipt.set(JobFollowupOrigin(84, "success", None))
    try:
        followup = run_custom_script(_config("继续", session), **{**revised_args, "target_ids": str(target.pk)})
    finally:
        job_followup_receipt.reset(token)
    assert followup.get("error") == "target_resolution_failed" and "ask" not in followup
    assert not JobExecution.objects.exists()


@pytest.mark.parametrize("decision", ["confirm", "cancel"])
def test_legacy_ip_card_keeps_its_original_identity_even_if_address_or_permissions_change(mocker, decision):
    from django.core.cache import cache

    from apps.opspilot.services import job_tool_service

    address = "192.0.2.34"
    args = {"target_source": "节点管理目标", "target_ids": address, "script_type": "shell", "script_content": "pwd"}
    session = f"old-ip-card-{decision}"
    search = mocker.patch.object(job_tool_service, "_call", return_value={"result": True, "data": {"ids": {address: address}}})
    saved = mocker.spy(cache, "set")
    first = run_custom_script(_config(f"在节点 {address} 上执行 pwd", session), **args)
    cache_key = saved.call_args.args[0]
    legacy = cache.get(cache_key)
    del legacy["target_binding"]
    cache.set(cache_key, legacy, timeout=1800)
    search.side_effect = AssertionError("旧卡必须按原签名目标回放")
    submit = mocker.patch.object(job_tool_service, "_submit_script", return_value='{"status":"仍在执行"}')
    result = run_custom_script(_reply("确认执行" if decision == "confirm" else "取消", first, decision, session), **args)
    if decision == "cancel":
        assert result["status"] == "cancelled"
        submit.assert_not_called()
    else:
        assert submit.call_args.args[2]["target_ids"] == address
    assert search.call_count == 1


def test_followup_uses_the_submitted_jobs_timeout_even_when_the_reply_has_no_number():
    from apps.opspilot.services.job_tool_service import JobFollowupOrigin, job_followup_receipt

    target = _target()
    scope = {"target_source": "manual", "target_ids": str(target.pk), "script_type": "shell"}
    config = _config("确认执行", "inherit-confirmed-timeout")
    token = job_followup_receipt.set(JobFollowupOrigin(50, "success", 60))
    try:
        card = run_custom_script(config, **scope, script_content="pwd", prepare_followup=True)
    finally:
        job_followup_receipt.reset(token)
    assert "超时 60 秒" in card["question"]
    assert not JobExecution.objects.exists()
    receipt = run_custom_script(_reply("确认执行", card, "confirm", "inherit-confirmed-timeout"), **scope, script_content="pwd", prepare_followup=True)
    assert JobExecution.objects.get().timeout == 60
    assert json.loads(receipt)["effective_timeout"] == 60


@pytest.mark.parametrize(
    ("operation", "expected"),
    [
        ("echo probe; ps -o pid,ppid,cmd -C worker", True),
        ('command -v ps && ps -p "$pid" -o "pid,ppid,comm"', True),
        ('parent="$(ps -o ppid= -p "$pid")"', True),
        ("echo '; ps -o pid,ppid,cmd'; pwd", False),
        ('echo "sample; ps -o pid,ppid,cmd"', False),
        ("echo ok # ; ps -o pid,ppid,cmd", False),
        ("cat <<'SAMPLE'\nps -o pid,ppid,cmd\nSAMPLE", False),
        ("echo ok; ps -o comm -C ppid", False),
    ],
)
def test_only_actual_parent_process_queries_add_the_bounded_snapshot(operation, expected):
    from apps.opspilot.services.job_tool_service import _custom_script_content

    content = _custom_script_content(operation, "", "", "", "shell", True, None)
    assert ("LC_ALL=C ps -e -o pid,ppid,comm" in content) == expected
    assert content.endswith(operation)


def test_stored_preflight_confirmation_cannot_authorize_an_added_process_snapshot():
    args = {
        "script_type": "shell",
        "script_content": "echo probe; ps -o pid,ppid,comm -C worker",
        "target_source": "manual",
        "target_ids": [_target().id],
        "prepare_followup": True,
    }
    session = "upgraded-process-preflight"
    # 老版本对这段探测的执行正文与显式关闭快照时一致。
    previous = run_custom_script(_config("核实进程归属", session), **args, include_process_tree=False)
    updated = run_custom_script(_reply("确认执行", previous, "confirm", session), **args)
    assert "LC_ALL=C ps -e -o pid,ppid,comm" in updated["question"]
    assert updated["job_confirmation_id"] != previous["job_confirmation_id"] and not JobExecution.objects.exists()
    run_custom_script(_reply("确认执行新脚本", updated, "confirm", session), **args)
    assert JobExecution.objects.get().script_content == updated["question"].split("```shell\n", 1)[1].rsplit("\n```", 1)[0]
