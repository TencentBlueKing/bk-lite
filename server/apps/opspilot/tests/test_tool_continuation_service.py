"""跨轮工具恢复，所有下发均由测试替身接收。"""
import json
from unittest.mock import AsyncMock, patch

import pytest
from django.core.cache import cache

from apps.opspilot.metis.llm.tools.openapi_http import openapi_http
from apps.opspilot.services.chat_service import _attach_pending_question
from apps.opspilot.services.pi_tools import ToolSession
from apps.opspilot.tests import test_pi_harness as pi_harness
from apps.opspilot.tests.pi_business import _request
from apps.opspilot.utils.pending_question import peek_pending_question

endpoint = pi_harness.endpoint
pytestmark = pytest.mark.unit
HTTP = "apps.opspilot.metis.llm.tools.openapi_http"
JOB = "apps.opspilot.services.openapi_job_session"
OWNER = {"username": "alice", "domain": "example.test", "team_id": 7, "include_children": False}
BODY = {"name": "check", "target_source": "manual", "target_list": [{"target_id": 8}], "script_content": "echo sample", "script_type": "shell"}
CALL = {"method": "POST", "path": "job-mgmt/script-execute", "body": BODY}


@pytest.fixture(autouse=True)
def offline(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tool-continuation"}}
    cache.clear()
    with (
        patch(f"{HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{HTTP}.send_gateway_request", return_value=(200, json.dumps({"result": True, "data": {"status": "ok"}}))) as send,
        patch(f"{JOB}.preview_job_request", return_value={"result": True, "data": {"targets": [{"name": "sample", "ip": "192.0.2.1"}]}}) as preview,
        patch(f"{JOB}._existing_anchor", return_value=None),
        patch(f"{JOB}._find_note", return_value=None),
        patch("apps.opspilot.services.pi_tools.BusinessTools.setup", new_callable=AsyncMock),
        patch("apps.opspilot.services.pi_tools.BusinessTools._build_knowledge_retrieve_tool", return_value=None),
    ):
        yield send, preview
    cache.clear()


def make_session(text="检查运行状态", *, reply=False, owner=OWNER, tools=None):
    extra = {"caller_identity": owner, "skill_session_id": "test-session"}
    if reply:
        card = peek_pending_question("skill:test-session")
        _attach_pending_question(
            {"extra_config": extra},
            {
                "skill_session_id": "test-session",
                "user_message": text,
                "choice_id": card["choice_id"],
                "choice_option": next((o["key"] for o in card["options"] if o["label"] == text), text),
            },
        )
    session = ToolSession(_request(user_message=text, extra_config=extra), AsyncMock())
    session.business._extra_config = None
    session.business.tools = [openapi_http] if tools is None else tools
    return session


async def issue():
    async with make_session() as session:
        result = await session.call("openapi_http", CALL, "draft")
        assert result["stop"] and not result["error"]
    card = peek_pending_question("skill:test-session")
    assert card["job_confirmation"]["owner"]["team_id"] == 7
    return card


@pytest.mark.asyncio
async def test_confirm_resumes_exact_http_request_once_without_model(offline):
    send, preview = offline
    await issue()
    send.assert_not_called()
    async with make_session("确认执行", reply=True) as session:
        assert not session.tools
        assert not session.terminal
        assert "ok" in session.evidence[0]["result"]
        assert session.model_input == "检查运行状态"
    assert preview.call_count == 2
    send.assert_called_once()
    assert json.loads(send.call_args.args[3]) == BODY
    assert send.call_args.args[1].endswith("/job-mgmt/script-execute")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["cancel", "revoked", "foreign", "mismatch", "expired", "denied"])
async def test_http_resume_fails_closed(offline, case):
    send, preview = offline
    await issue()
    session = make_session(
        "取消" if case == "cancel" else "确认执行",
        reply=True,
        owner={**OWNER, "team_id": 9} if case == "foreign" else OWNER,
        tools=[] if case == "revoked" else None,
    )
    if case == "mismatch":
        session.config["configurable"]["choice_id"] = "old"
    if case == "expired":
        cache.clear()
    if case == "denied":
        preview.return_value = {"result": False, "message": "目标不再可用"}
    async with session:
        assert session.terminal or not session.tools
    send.assert_not_called()


@pytest.mark.asyncio
async def test_high_risk_http_needs_its_own_second_confirmation(offline):
    send, preview = offline
    preview.return_value["data"]["warnings"] = ["高危操作"]
    await issue()
    async with make_session("确认执行", reply=True) as session:
        assert "高危" in session.terminal
    send.assert_not_called()
    async with make_session("确认高危执行", reply=True):
        pass
    send.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"confirmed": True}, {"target_list": [{}]}])
async def test_invalid_contract_never_issues_card(offline, change):
    async with make_session() as session:
        result = await session.call("openapi_http", {**CALL, "body": {**BODY, **change}}, "bad")
        assert result["error"] and not session.terminal, result
    assert not peek_pending_question("skill:test-session")
    offline[0].assert_not_called()


@pytest.mark.asyncio
async def test_replayed_after_transport_failure_is_not_reissued(offline):
    send, _ = offline
    await issue()
    send.side_effect = TimeoutError()
    first = make_session("确认执行", reply=True)
    second = make_session("确认执行")
    second.config["configurable"].update(first.request.extra_config)
    second.request.extra_config = first.request.extra_config
    async with first:
        assert "回执" in first.terminal and first.terminal_failed
    async with second:
        assert "失效" in second.terminal
    send.assert_called_once()


SEARCH = {"method": "POST", "path": "job-mgmt/target-search", "body": {"keyword": "sample"}}
TARGET = {"id": "8", "source": "manual", "ip": "192.0.2.1", "name": "sample", "os": "linux"}


@pytest.mark.asyncio
async def test_target_survives_trimming_but_cannot_change_source(offline):
    send, _ = offline
    send.return_value = (200, json.dumps({"result": True, "data": {"hits": [{**TARGET, "unused": "ignore"}]}}))
    async with make_session() as session:
        await session.call("openapi_http", SEARCH, "search")
        assert session.config["configurable"]["_selected_job_target"] == {
            **TARGET,
            "owner": {k: v for k, v in OWNER.items() if k != "include_children"},
        }
        send.return_value = (200, '{"result":true,"data":{"items":[1]}}')
        for page in range(5):
            await session.call("openapi_http", {"method": "GET", "path": "monitor/metrics", "body": {"page": page + 1}}, f"q{page}")
        denied = await session.call("request_user_choice", {"question": "是否执行这项操作？", "question_type": "confirm"}, "redundant")
        assert denied["error"] and not denied["stop"]
        asked = await session.call(
            "request_user_choice", {"question": "选用哪种方式？", "question_type": "single_select", "options": ["方式一", "方式二"]}, "choose"
        )
        assert asked["stop"]
    async with make_session("方式一", reply=True) as resumed:
        assert "manual:8" in resumed.system_prompt and "linux" in resumed.system_prompt
        changed = {**BODY, "target_source": "node_mgmt", "target_list": [{"node_id": "8"}]}
        denied = await resumed.call("openapi_http", {**CALL, "body": changed}, "wrong")
        assert denied["error"] and not denied["stop"]
        assert (await resumed.call("openapi_http", CALL, "ok"))["stop"]
    assert send.call_count == 6


@pytest.mark.asyncio
async def test_page_with_more_results_is_not_a_selection(offline):
    offline[0].return_value = (200, json.dumps({"result": True, "data": {"hits": [TARGET], "has_more": True}}))
    async with make_session() as session:
        await session.call("openapi_http", SEARCH, "page")
        assert not session.config["configurable"].get("_selected_job_target")


@pytest.mark.asyncio
async def test_multi_target_card_binds_server_side_identifier(offline):
    offline[0].return_value = (200, json.dumps({"result": True, "data": {"hits": [TARGET, {**TARGET, "id": "9", "name": "two", "ip": "192.0.2.2"}]}}))
    async with make_session() as session:
        assert (await session.call("openapi_http", SEARCH, "list"))["stop"]
    card = peek_pending_question("skill:test-session")
    assert card["job_target_choice"]["options"][card["options"][0]["key"]]["id"] == "8"
    async with make_session(card["options"][0]["label"], reply=True) as resumed:
        assert "manual:8" in resumed.system_prompt
        assert (await resumed.call("openapi_http", CALL, "draft"))["stop"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unverified",
    [
        (400, '{"result":false}'),
        (500, '{"result":true}'),
        (200, '{"result":false}'),
        (200, '{"success":false}'),
        (200, '{"result":true,"success":false}'),
        (200, '{"message":"unknown"}'),
        (200, "not JSON"),
    ],
)
async def test_unverified_read_is_not_reused_as_success(offline, unverified):
    send, _ = offline
    send.side_effect = [unverified, (200, '{"result":true,"data":{"items":["fresh"]}}')]
    args = {"method": "GET", "path": "monitor/instances"}
    async with make_session() as session:
        await session.call("openapi_http", args, "first")
        assert send.call_count == 1
        fresh = await session.call("openapi_http", args, "retry")
        assert send.call_count == 2
        assert not fresh["error"] and not fresh["stop"]
        assert json.loads(fresh["content"])["data"]["body"]["data"]["items"] == ["fresh"]
        cached = await session.call("openapi_http", args, "again")
        assert send.call_count == 2 and cached["content"] == fresh["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("success", [True, False])
async def test_offloaded_query_reuses_only_verified_success(offline, success):
    send, _ = offline
    send.side_effect = [(200, json.dumps({"result": success, "data": "x" * 90000})), (200, '{"result":true,"data":"fresh"}')]
    args = {"method": "GET", "path": "monitor/instances"}
    async with make_session() as session:
        first = await session.call("openapi_http", args, "original")
        assert "/large_tool_results/original" in first["content"]
        second = await session.call("openapi_http", args, "repeat")
        assert not second["error"] and not second["stop"]
        if success:
            assert send.call_count == 1 and second["content"] == first["content"]
            assert session.messages[-1].response_metadata["query_reused"] is True
            assert session.messages[-1].response_metadata["openapi_success"] is True
        else:
            assert send.call_count == 2 and json.loads(second["content"])["data"]["body"]["data"] == "fresh"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("receipt", "reuse"),
    [
        ('{"success":true,"data":{"status":200,"body":{"result":true}}}', True),
        ('{"success":true,"data":{"status":200,"body":{"result":false}}}', False),
        ('{"success":true,"data":{"status":500,"body":{"result":true}}}', False),
        ('{"success":true,"data":{"body":{"result":true}}}', False),
        ('{"success":true,"data":{"status":200,"body":', False),
    ],
)
async def test_legacy_read_needs_a_complete_success_receipt(offline, receipt, reuse):
    args = {"method": "GET", "path": "monitor/instances"}
    async with make_session() as session:
        await session.call("openapi_http", args, "old")
        session.messages[-1].response_metadata = {}
        session.messages[-1].content = receipt
        result = await session.call("openapi_http", args, "retry")
        assert not result["error"]
        assert (result["content"] == receipt) is reuse
        assert offline[0].call_count == (1 if reuse else 2)


@pytest.mark.asyncio
async def test_cannot_reuse_an_unsaved_result(offline):
    send, _ = offline
    args = {"method": "GET", "path": "monitor/instances"}
    async with make_session() as session:
        with patch.object(session.workspace, "offload", side_effect=OSError):
            first = await session.call("openapi_http", args, "original")
            assert first["error"] and not first["stop"]
        second = await session.call("openapi_http", args, "retry")
        assert send.call_count == 2 and not second["error"]
        assert json.loads(second["content"])["data"]["body"]["data"]["status"] == "ok"


@pytest.mark.asyncio
async def test_query_resume_never_resurrects_pre_refresh_results(offline):
    from langchain_core.messages import HumanMessage

    send, _ = offline
    send.side_effect = [(200, '{"result":true,"data":"old"}'), (200, '{"result":true,"data":"fresh"}')]
    args = {"method": "GET", "path": "monitor/instances"}
    async with make_session() as session:
        await session.call("openapi_http", args, "original")
        session.messages.append(HumanMessage(content="请刷新"))
        await session.call("openapi_http", args, "refresh")
        session.messages.append(HumanMessage(content="继续"))
        resumed = await session.call("openapi_http", args, "resume")
        assert json.loads(resumed["content"])["data"]["body"]["data"] == "fresh"
        assert send.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [{"method": "GET", "path": "system-mgmt/openapi-catalog"}, SEARCH])
@pytest.mark.parametrize("mode", ["cleared", "expired", "refresh", "reuse"])
async def test_only_reloads_unavailable_or_refreshed_queries(offline, args, mode):
    from langchain_core.messages import HumanMessage

    from apps.opspilot.utils.pending_question import CLEARED_TOOL_RESULT_PLACEHOLDER, EXPIRED_RESULT_FILE

    async with make_session() as session:
        first = await session.call("openapi_http", args, "a")
        if mode == "expired":
            session.messages[-1].response_metadata[EXPIRED_RESULT_FILE] = True
        if mode == "cleared":
            session.messages[-1].content = CLEARED_TOOL_RESULT_PLACEHOLDER
        session.messages.append(HumanMessage(content="请刷新" if mode == "refresh" else "继续"))
        second = await session.call("openapi_http", args, "b")
        assert not second["error"] and first["content"] == second["content"]
        assert not (await session.call("openapi_http", args, "c"))["error"]
    assert offline[0].call_count == (1 if mode == "reuse" else 2)


@pytest.mark.asyncio
async def test_query_retention_never_dispatches_mixed_tool_writes(offline):
    from apps.opspilot.harness.tools import ToolRegistry
    from apps.opspilot.metis.llm.tools.monitor import monitor_list_object_instances
    from apps.opspilot.metis.llm.tools.shell import shell_execute

    async with make_session(tools=[openapi_http, shell_execute, monitor_list_object_instances]) as session:
        assert not session.is_read_only_tool("openapi_http")
        for spec in session.tools:
            spec["active"] = False
        registry = ToolRegistry(session)
        await registry.call("tool_search", {"query": "openapi_http", "limit": 1}, "one")
        changed = await registry.call("tool_search", {"query": "monitor_list_object_instances", "limit": 1}, "two")
        assert "shell_execute" not in changed["active"] and "openapi_http" in json.loads(changed["content"])["query_only"]
        assert not (await registry.call("openapi_http", SEARCH, "read"))["error"]
        for index, method in enumerate(("PUT", "POST", "DELETE")):
            denied = await registry.call("openapi_http", {"method": method, "path": "cmdb/instance"}, f"deny{index}")
            assert denied["error"]
        await registry.call("tool_search", {"query": "openapi_http"}, "explicit")
        assert (await registry.call("openapi_http", CALL, "draft"))["stop"]
    offline[0].assert_called_once()


@pytest.mark.asyncio
async def test_local_literals_warn_stop_and_reset_after_real_work(offline):
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.tools.shell import shell_execute

    async with make_session(tools=[shell_execute]) as session:

        async def invoke(current):
            return ToolMessage(content="output", name="shell_execute", tool_call_id=current.tool_call["id"])

        session._invoke = invoke
        for i, cmd in enumerate(("echo first", "printf second", "echo ok > result.txt", "cat result.txt", "echo one", "echo two", "echo three")):
            outcome = await session.call("shell_execute", {"commands": [cmd]}, str(i))
            assert outcome["stop"] == (i == 6)
            if i in (1, 5):
                assert "继续重复" in outcome["content"]
        assert "无法确认远端状态" in session.terminal


@pytest.mark.asyncio
async def test_changed_query_failures_preserve_prior_results_and_allow_correction(offline):
    send, _ = offline
    query = {"method": "GET", "path": "monitor/instances"}
    policy = {"method": "GET", "path": "monitor/policy-admin/instance-policy"}
    success = (200, '{"result":true,"data":{"interval_seconds":30}}')
    send.side_effect = [success] * 3 + [(400, '{"result":false,"message":"invalid"}')] * 3 + [success]
    async with make_session() as session:
        for i in range(3):
            result = await session.call("openapi_http", {**query, "body": {"keyword": str(i)}}, f"q{i}")
            assert not result["error"]
        for i in range(3):
            result = await session.call("openapi_http", {**policy, "params": json.dumps({"instance_id": str(i)})}, f"p{i}")
            assert result["error"] and not result["stop"] and "invalid" in result["content"]
            assert "重复" not in result["content"]
        fixed = await session.call("openapi_http", {**policy, "body": {"instance_id": "actual-id"}}, "fixed")
        assert not fixed["error"] and not fixed["stop"]
        assert session.finalize_answer("30 秒") == "30 秒"
    assert send.call_count == 7


@pytest.mark.asyncio
async def test_only_consecutive_equivalent_read_failures_prompt_a_correction(offline):
    send, _ = offline
    send.return_value = (400, '{"result":false,"message":"invalid"}')
    async with make_session() as session:
        for i in range(5):
            args = {**SEARCH, "body": {"keyword": "same" if i != 3 else "other"}}
            result = await session.call("openapi_http", args, str(i))
            assert result["error"] and not result["stop"] and "invalid" in result["content"]
            assert ("重复" in result["content"]) == (i == 2)
    assert send.call_count == 5


@pytest.mark.asyncio
async def test_distinct_successful_cache_hits_do_not_stop_the_turn(offline):
    async with make_session() as session:
        for i in range(6):
            args = {**SEARCH, "body": {"keyword": str(i % 3)}}
            result = await session.call("openapi_http", args, str(i))
            assert not result["error"] and not result["stop"]
    assert offline[0].call_count == 3


@pytest.mark.asyncio
async def test_same_success_keeps_a_parseable_gateway_receipt(offline):
    async with make_session() as session:
        for i in range(5):
            result = await session.call("openapi_http", SEARCH, str(i))
            assert not result["error"] and not result["stop"]
            assert json.loads(result["content"])["data"]["body"]["result"] is True
    offline[0].assert_called_once()


@pytest.mark.asyncio
async def test_failed_read_of_missing_workspace_file_can_be_corrected(offline):
    async with make_session() as session:
        for i in range(3):
            result = await session.call("read_file", {"file_path": "/large_tool_results/missing"}, str(i))
            assert result["error"] and not result["stop"]
        assert not (await session.call("openapi_http", SEARCH, "lookup"))["error"]


@pytest.mark.asyncio
async def test_permission_failure_still_ends_read(offline):
    offline[0].return_value = (403, '{"result":false}')
    async with make_session() as session:
        result = await session.call("openapi_http", SEARCH, "first")
        assert result["error"] and result["stop"] and session.terminal_failed
        assert (await session.call("openapi_http", SEARCH, "second"))["stop"]
    offline[0].assert_called_once()


@pytest.mark.asyncio
async def test_policy_confirmation_recovers_without_exposing_server_token(offline):
    send, _ = offline
    change = {"action": "update_group_rule", "payload": {"group_id": 3, "rule_id": 8}}
    send.side_effect = [
        (200, json.dumps({"result": True, "data": {"summary": "修改规则", "confirm_token": "private-value"}})),
        (200, '{"result":true,"data":{"id":8}}'),
    ]
    async with make_session("调整策略") as session:
        for action in ["preview", "apply"]:
            result = await session.call("openapi_http", {"method": "POST", "path": f"monitor/policy-admin/{action}", "body": change}, action)
            assert "private-value" not in result["content"]
        assert result["stop"]
    async with make_session("确认执行", reply=True) as resumed:
        assert not resumed.terminal
        assert "private-value" not in str(resumed.evidence)
    assert send.call_count == 2
    assert json.loads(send.call_args.args[3]) == {**change, "confirm_token": "private-value"}


@pytest.mark.asyncio
async def test_distribution_rechecks_files_without_uploading_again(offline):
    from types import SimpleNamespace

    send, _ = offline
    files = [SimpleNamespace(id=5, original_name="sample.txt")]
    with (
        patch(f"{JOB}.user_statement_texts", return_value=[]),
        patch(f"{JOB}._staged_files", return_value=((files, []), None)) as check,
        patch(f"{JOB}._stage_files", return_value=(["job-files/sample.txt"], None)) as stage,
    ):
        async with make_session("分发到 /tmp/probe/ 同名文件跳过") as session:
            body = {"name": "send", "target_source": "manual", "target_list": [{"target_id": 8}], "target_path": "/tmp/probe/"}
            result = await session.call("openapi_http", {"method": "POST", "path": "job-mgmt/file-distribute", "body": body}, "draft")
            assert result["stop"] and "确认执行" in result["content"], result
        async with make_session("确认执行", reply=True) as resumed:
            assert not resumed.terminal
        stage.assert_called_once()
        assert check.call_count == 2 and check.call_args.args[2] == [5]
        send.assert_called_once()
        assert json.loads(send.call_args.args[3])["overwrite_strategy"] == "skip"


@pytest.mark.asyncio
async def test_successful_write_is_not_repeated_after_refresh_or_trimming(offline):
    from langchain_core.messages import HumanMessage

    from apps.opspilot.utils.pending_question import CLEARED_TOOL_RESULT_PLACEHOLDER

    args = {"method": "PUT", "path": "cmdb/instance", "body": {"id": 1}}
    async with make_session() as session:
        assert not (await session.call("openapi_http", args, "first"))["error"]
        session.messages[-1].content = CLEARED_TOOL_RESULT_PLACEHOLDER
        session.messages.append(HumanMessage(content="重新查询"))
        assert (await session.call("openapi_http", args, "repeat"))["error"]
    offline[0].assert_called_once()


@pytest.mark.asyncio
async def test_real_cli_confirmation_only_receives_original_task_and_receipt(offline, endpoint):
    from apps.opspilot.harness.types import RunRequest

    url, calls, replies = endpoint
    task = "核验远端运行状态"
    request = RunRequest(openai_api_base=url, user_message=task, model="bound-model")
    replies.extend([pi_harness.openai(None, "tool_search", query="openapi_http"), pi_harness.openai(None, "openapi_http", **CALL)])
    async with make_session(task) as session:
        question, _ = await pi_harness.drive(request, session)
        assert "确认执行" in question
    send, _ = offline
    send.assert_not_called()
    replies.append(pi_harness.openai("已取得回执"))
    async with make_session("确认执行", reply=True) as session:
        send.assert_called_once()
        answer, _ = await pi_harness.drive(request.model_copy(update={"user_message": "确认执行"}), session)
        assert answer == "已取得回执"
    assert len(calls) == 3
    payload = calls[-1][2]
    assert not payload.get("tools")
    assert task in str(payload["messages"]) and "ok" in str(payload["messages"])
    send.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("partial", [False, True])
async def test_metric_batch_retries_after_item_failure_and_reuses_complete_result(offline, partial):
    send, _ = offline
    ok = {"result": True, "series": []}
    failed = {"result": False, "message": "unavailable"}
    items = [ok if partial else failed, failed]
    send.side_effect = [(200, json.dumps({"result": True, "data": {"items": rows}})) for rows in (items, [ok, ok])]
    args = {"method": "GET", "path": "monitor/metrics/range", "body": {"metric_id": 1, "instance_ids": ["a", "b"]}}
    async with make_session() as session:
        first = await session.call("openapi_http", args, "first")
        assert first["error"] is (not partial)
        assert json.loads(first["content"])["data"]["body"]["data"]["items"] == items
        second = await session.call("openapi_http", args, "retry")
        assert json.loads(second["content"])["data"]["batch"]["status"] == "complete"
        third = await session.call("openapi_http", args, "again")
        assert third["content"] == second["content"]
        assert send.call_count == 2


@pytest.mark.asyncio
async def test_large_gateway_result_retains_host_source_and_only_activates_catalog_readers(offline):
    from types import SimpleNamespace

    from apps.opspilot.harness.runner import _record_tool_receipts
    from apps.opspilot.harness.tools import ToolRegistry

    offline[0].return_value = (200, json.dumps({"result": True, "data": "x" * 90000 + "private-end"}))
    args = {"method": "GET", "path": "monitor/objects"}
    async with make_session() as session:
        registry = ToolRegistry(session)
        await registry.call("tool_search", {"query": "openapi_http"}, "search")
        registry.catalog.pop("grep")
        result = await registry.call("openapi_http", args, "original")
        events = SimpleNamespace(openapi_receipts={})
        _record_tool_receipts(events, session, {"name": "openapi_http", "id": "original", "args": args}, result)
        metadata = events.openapi_receipts["original"]
        assert metadata == {**args, "summary": metadata["summary"]}
        assert "监控对象" in metadata["summary"]
        assert "预览" in result["content"] and "private-end" not in str(result)
        assert "read_file" in result["active"] and "grep" not in result["active"]
        assert "saved" not in result and "openapi" not in result


@pytest.mark.asyncio
async def test_query_references_are_reusable_only_in_current_python_workspace(offline):
    from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct

    send, _ = offline
    pages = [[{"key": 5, "detail": "x" * 90000}, {"key": 6}], [{"key": 6}]]
    send.side_effect = [
        (200, json.dumps({"result": True, "data": {"items": items, "page": page, "page_size": 2, "count": 3}})) for page, items in enumerate(pages, 1)
    ]
    tools = [openapi_http, python_execute_direct]
    async with make_session(tools=tools) as session:
        args = {"method": "GET", "path": "monitor/instances", "body": {"page": 1, "page_size": 2}}
        first = await session.call("openapi_http", args, "first")
        assert "query_rows" in first["content"] and first["saved"]
        assert (await session.call("openapi_http", args, "again"))["content"] == first["content"]
        args = {**args, "body": {"page": 2, "page_size": 2}}
        tail = await session.call("openapi_http", args, "tail")
        assert json.loads(tail["content"])["coverage"]["page_ref"] == "tail"
        assert (await session.call("openapi_http", args, "repeat"))["content"] == tail["content"]
        assert send.call_count == 2 and len(session.workspace.sandbox.files()) == 2
        code = "len({row['key'] for row in query_rows('first', 'tail')})"
        result = await session.call("python_execute_direct", {"code": code}, "calc")
        assert not result["error"] and result["content"] == "2"
    async with make_session(tools=tools) as fresh:
        result = await fresh.call("python_execute_direct", {"code": code}, "again")
        assert result["error"] and "FileNotFoundError" in result["content"]
