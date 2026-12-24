"""Pi must be able to use confirmed data without another job or an out-of-band planner."""

import json
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from django.test import override_settings
from langchain_core.tools import tool

from apps.opspilot.harness.tools import ToolRegistry
from apps.opspilot.metis.llm.chain import job_report_delivery as delivery
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.services.pi_tools import ReportEvidenceReader, ToolSession
from apps.opspilot.services.tool_policies.job_confirmation import JOB_TOOL
from apps.opspilot.tests import test_pi_harness

endpoint = test_pi_harness.endpoint


@pytest.fixture(autouse=True)
def local_cache():
    with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}):
        yield


def confirmed_collection(monkeypatch, mode, **kwargs):
    report = mode != "analysis"
    goal = "获取容器节点的系统配置并分析是否有需要优化的" + ("，并梳理成html报告。" if report else "")
    submitted, published = [], []

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def collect(script_type: str, script_content: str):
        """Test a confirmed collection."""
        submitted.append(script_content)
        result = {"task_id": 173, "status": "成功", "targets": [{"exit_code": 0, "stdout": "Linux 6.1.7\nUNTRUSTED_SENTINEL"}]}
        if mode == "large":
            result["targets"][0]["stdout"] += "\nCPU count: 4" * 1500
        return json.dumps(result, ensure_ascii=False), {"task_id": 173, "execution_status": "success"}

    @tool(delivery.REPORT_TOOL)
    def publish(filename: str, content: str):
        """Test publishing a generated report."""
        published.append(content)
        return json.dumps(
            {
                "filename": filename,
                "attachment_asset_id": 1,
                "attachment_id": "report",
                "mime_type": "text/html",
                "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/test/",
            }
        )

    extra = {
        "pending_question": {"job_confirmation": {"id": uuid4().hex}, "user_requests": [goal], "options": []},
        "choice_reply_text": "确认执行",
    }
    scope = uuid4().hex
    monkeypatch.setattr(delivery, "job_report_scope", lambda _: scope)
    monkeypatch.setattr(delivery, "_saved_attachment", lambda report: None)
    monkeypatch.setattr(
        "apps.opspilot.services.tool_policies.job_confirmation.saved_job_arguments", lambda _: {"script_type": "shell", "script_content": "uname -r"}
    )
    monkeypatch.setattr("apps.opspilot.services.tool_policies.job_confirmation.resolve_job_reply", AsyncMock(return_value="confirm"))
    session = ToolSession(BasicLLMRequest(user_message="确认执行", extra_config=extra, **kwargs), AsyncMock())
    session.business.tools = [collect] if mode == "missing_permission" else [collect, publish]
    session.business.get_llm_client = Mock(side_effect=AssertionError("unexpected host model"))
    return session, scope, goal, submitted, published


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["analysis", "publish", "repeat_invalid", "large", "missing_permission"])
async def test_confirmed_collection_returns_to_pi_with_only_scoped_capabilities(mode, monkeypatch):
    session, scope, goal, submitted, published = confirmed_collection(monkeypatch, mode)
    async with session:
        if mode == "missing_permission":
            assert "没有使用附件发布工具的权限" in session.terminal
            assert not published and submitted == ["uname -r"]
            return
        assert session.terminal is None and goal in session.system_prompt
        assert "UNTRUSTED_SENTINEL" not in session.system_prompt and "UNTRUSTED_SENTINEL" in str(session.evidence)
        registry = ToolRegistry(session)
        assert JOB_TOOL not in registry.active | registry.catalog.keys()
        assert (await session.call(JOB_TOOL, {}, "repeat"))["error"]
        if mode != "analysis":
            assert (await delivery.restore_job_report(scope)).task_id == 173
            assert "未取得附件" in session.finalize_answer("已经生成")
            assert delivery.REPORT_TOOL in registry.active
            if mode == "large":
                path = session.business.replay.analysis_result_path
                assert path in str(session.evidence) and "read_file" in registry.active
                read = await registry.call("read_file", {"file_path": path}, "read")
                assert "1: Linux 6.1.7" in read["content"]
            else:
                assert "1: Linux 6.1.7" in str(session.evidence)
            draft = {
                "title": "结论",
                "summary": "系统版本",
                "findings": [{"area": "系统", "assessment": "确认版本", "evidence_id": 99999, "recommendation": "定期巡检"}],
            }
            invalid = await registry.call(delivery.REPORT_TOOL, draft, "bad")
            assert invalid["error"] and not invalid["stop"] and "evidence_id" in invalid["content"]
            assert not published
            if mode == "repeat_invalid":
                assert (await registry.call(delivery.REPORT_TOOL, draft, "again"))["stop"]
                assert "#173" in session.terminal and "继续" in session.terminal
                assert not published and submitted == ["uname -r"]
                return
            draft["findings"][0]["evidence_id"] = 1
            output = await registry.call(delivery.REPORT_TOOL, draft, "publish")
            assert output["artifact"]["filename"].endswith(".html")
            assert "Linux 6.1.7" in published[0]
            assert (await registry.call(delivery.REPORT_TOOL, draft, "duplicate"))["error"]
            assert len(published) == 1
        else:
            assert not registry.specs and not published
        assert submitted == ["uname -r"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome, limits, expected_calls",
    [
        ("publish", {"max_model_calls": 3}, 3),
        ("decline", {}, 2),
        ("decline", {"max_model_calls": 2}, 1),
        ("decline", {"max_tokens_budget": 24}, 1),
        ("analysis", {}, 1),
    ],
)
async def test_pi_can_finish_a_report_after_text_only_stop(endpoint, monkeypatch, outcome, limits, expected_calls):
    url, calls, replies = endpoint
    session, _, goal, submitted, published = confirmed_collection(
        monkeypatch, outcome, openai_api_base=url, openai_api_key="fixture", model="fixture", **limits
    )
    replies.append(test_pi_harness.openai("采集已完成。"))
    if outcome == "publish":
        replies.append(
            test_pi_harness.openai(
                None,
                delivery.REPORT_TOOL,
                title="配置",
                summary="内核版本",
                findings=[{"area": "系统", "assessment": "已取得版本", "evidence_id": 1, "recommendation": "定期核查"}],
            )
        )
    replies.append(test_pi_harness.openai("已交付。" if outcome == "publish" else "证据不足。"))
    async with session:
        answer, events = await test_pi_harness.drive(session.request, session)
        final = session.finalize_answer(answer)
    assert len(calls) == expected_calls
    assert len([e for e in events if e.type == "usage"]) == expected_calls
    assert submitted == ["uname -r"]
    if expected_calls > 1:
        followup = calls[1][2]
        assert "采集已完成。" in str(followup["messages"]) and goal in str(followup["messages"])
        assert "1: Linux 6.1.7" in str(followup["messages"])
        assert [t["function"]["name"] for t in followup["tools"]] == [delivery.REPORT_TOOL]
    if outcome == "publish":
        assert len(published) == 1 and "Linux 6.1.7" in published[0]
        assert "已交付。" in final and "未取得附件" not in final
    elif outcome == "decline":
        assert not published and "未取得附件" in final


@pytest.mark.asyncio
async def test_pi_can_cite_authorized_supplement_alongside_job_stdout(endpoint, monkeypatch):
    url, calls, replies = endpoint
    session, scope, _, submitted, published = confirmed_collection(
        monkeypatch, "publish", openai_api_base=url, openai_api_key="fixture", model="fixture"
    )
    reads = []

    def queue_snapshot():
        """Read the authorized queue snapshot."""
        reads.append("read")
        return "queue depth 17\noldest wait 23s"

    session.business.tools.append(ReportEvidenceReader.from_function(queue_snapshot))
    replies.extend(
        [
            test_pi_harness.openai(None, "queue_snapshot"),
            test_pi_harness.openai(
                None,
                delivery.REPORT_TOOL,
                title="巡检",
                summary="节点与队列",
                findings=[
                    {"area": "系统", "assessment": "已取得版本", "evidence_id": 1, "recommendation": "定期核查"},
                    {"area": "队列", "assessment": "已取得队列深度", "evidence_id": 3, "recommendation": "观察趋势"},
                ],
            ),
            test_pi_harness.openai("已交付。"),
        ]
    )
    async with session:
        await test_pi_harness.drive(session.request, session)
    assert len(calls) == 3 and reads == ["read"] and submitted == ["uname -r"]
    assert "3: queue depth 17" in str(calls[1][2]["messages"])
    assert len(published) == 1
    assert all(value in published[0] for value in ("Linux 6.1.7", "queue_snapshot", "queue depth 17"))
    assert "oldest wait" not in published[0]
    saved = await delivery.restore_job_report(scope)
    assert saved.collection_verified and "oldest wait" not in saved.model_dump_json()


@pytest.mark.asyncio
async def test_report_only_numbers_successful_authorized_reads_in_this_run(monkeypatch):
    session, _, _, submitted, published = confirmed_collection(monkeypatch, "publish")

    @tool
    def other_query():
        """A regular query, not a report reader."""
        return "unrelated"

    other_query.metadata = {"readOnlyHint": True}

    def inventory(key: str):
        """Read one inventory field."""
        return {"missing": '{"error":"not found"}', "blank": " ", "long": "x" * 90000, "release": "rev 4"}[key]

    reader = ReportEvidenceReader.from_function(inventory)
    session.business.tools.extend([other_query, reader])
    draft = {
        "title": "发布检查",
        "summary": "版本信息",
        "findings": [{"area": "版本", "assessment": "确认版本", "evidence_id": 3, "recommendation": "定期复核"}],
    }
    async with session:
        registry = ToolRegistry(session)
        assert other_query.name not in registry.active | registry.catalog.keys()
        assert (await session.call(other_query.name, {}, "denied"))["error"]
        for key in ("missing", "blank", "long"):
            response = await registry.call(reader.name, {"key": key}, key)
            assert "3: " not in response["content"]
            assert response["error"] == (key != "blank")
        assert (await registry.call(delivery.REPORT_TOOL, draft, "before"))["error"]
        assert not published
        result = await registry.call(reader.name, {"key": "release"}, "read")
        assert result["content"] == "3: rev 4"
        assert (await registry.call(delivery.REPORT_TOOL, draft, "publish"))["artifact"]
        assert (await registry.call(reader.name, {"key": "release"}, "after"))["error"]
        assert submitted == ["uname -r"] and len(published) == 1

    other, _, _, _, other_publications = confirmed_collection(monkeypatch, "publish")
    other.business.tools.append(reader)
    async with other:
        assert (await ToolRegistry(other).call(delivery.REPORT_TOOL, draft, "unread"))["error"]
        assert not other_publications


@pytest.mark.asyncio
async def test_report_reader_requires_approval_and_does_not_run_after_rejection(monkeypatch):
    session, _, _, submitted, published = confirmed_collection(
        monkeypatch, "publish", thread_id="review", approval_config={"enabled": True, "tools": ["lookup"]}
    )
    reads = []

    def lookup():
        """Read data only with approval."""
        reads.append("called")
        return "unapproved"

    session.business.tools.append(ReportEvidenceReader.from_function(lookup))
    wait = AsyncMock(return_value={"decision": "reject"})
    monkeypatch.setattr("apps.opspilot.services.pi_tools.wait_for_approval", wait)
    async with session:
        registry = ToolRegistry(session)
        result = await registry.call("lookup", {}, "blocked")
        assert result["error"] and result["stop"] and session.rejected
        assert (await registry.call(delivery.REPORT_TOOL, {}, "after"))["stop"]
    wait.assert_awaited_once()
    assert not reads and not published and submitted == ["uname -r"]


@pytest.mark.asyncio
async def test_target_selection_restores_task_in_pi_user_message_and_offers_authorized_job(endpoint):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    url, calls, replies = endpoint
    goal = "采集配置并分析系统瓶颈，整理成 HTML 报告。"
    selected = {"source": "node_mgmt", "id": "node-42", "name": "容器甲", "ip": "192.0.2.15"}
    extra = {
        "pending_question": {"job_target_choice": {"options": {}}, "selected_job_target": selected, "user_requests": [goal]},
        "selected_choice": True,
    }
    request = BasicLLMRequest(user_message="容器甲", extra_config=extra, openai_api_base=url, openai_api_key="fixture", model="fixture")
    session = ToolSession(request, AsyncMock())
    session.business.tools = [job_mgmt_run_custom]
    replies.append(test_pi_harness.openai("等待确认"))
    async with session:
        await test_pi_harness.drive(request, session)
    payload = calls[0][2]
    user = payload["messages"][-1]
    assert user["role"] == "user" and goal in str(user["content"]) and "node-42" in str(user["content"])
    assert request.user_message == "容器甲"
    assert JOB_TOOL in {item["function"]["name"] for item in payload["tools"]}
    assert all(goal not in str(message["content"]) for message in payload["messages"] if message["role"] == "system")


def test_report_references_exclude_failed_and_timed_out_outputs():
    receipt = {
        "targets": [
            {"exit_code": 1, "stdout": "not collected"},
            {"exit_code": 0, "timed_out": True, "stdout": "incomplete"},
            {"exit_code": 0, "stdout": "A    123\nB 456"},
        ]
    }
    indexed, evidence = delivery.indexed_report_receipt(receipt)
    assert evidence == {1: "A 123", 2: "B 456"}
    assert indexed["targets"][2]["stdout"] == ["1: A 123", "2: B 456"]
    assert receipt["targets"][2]["stdout"] == "A    123\nB 456"
