"""真实确认卡与工具宿主，网关使用隔离回执。"""

import json
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

from apps.opspilot.tests import test_tool_continuation_service as host
from apps.opspilot.tests.test_tool_continuation_service import BODY, JOB, issue, make_session

offline = host.offline
endpoint = host.endpoint
pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def receipt(data):
    return 200, json.dumps({"result": True, "data": data})


def paths(send):
    return [urlsplit(call.args[1]).path.rsplit("/", 1)[-1] for call in send.call_args_list]


async def test_confirm_tracks_original_task_and_analyzes_output_once(offline, monkeypatch):
    send, _ = offline
    monkeypatch.setenv("JOB_TOOL_POLL_INTERVAL", "0.01")
    await issue()
    send.assert_not_called()
    send.side_effect = [
        receipt({"task_id": 508}),
        receipt([{"task_id": 508, "status": "running"}]),
        receipt([{"task_id": 508, "status": "success"}]),
        receipt(
            {
                "task_id": 508,
                "status": "success",
                "script_content": "PRIVATE_SCRIPT",
                "execution_results": [{"stdout": "partial observation", "exit_code": 0, "stderr": "insufficient data"}],
            }
        ),
    ]
    with patch(f"{JOB}._remember"):
        async with make_session("确认执行", reply=True) as session:
            assert paths(send) == ["script-execute", "job-status", "job-status", "job-detail"]
            assert json.loads(send.call_args_list[0].args[3]) == BODY
            assert json.loads(send.call_args_list[1].args[3]) == {"task_ids": [508]}
            assert urlsplit(send.call_args.args[1]).query == "task_id=508"
            assert not session.terminal
            assert "partial observation" in str(session.evidence) and "insufficient data" in str(session.evidence)
            assert "PRIVATE_SCRIPT" not in str(session.evidence)
            assert "检查运行状态" in session.model_input
            events = session.emit.await_args_list
            assert sum(e.args[0] == "host_tool_start" for e in events) == 4
            assert sum(e.args[0] == "host_tool_end" for e in events) == 4
            assert any(e.args[0] == "job_script_output" and e.args[1]["task_id"] == 508 for e in events)
            assert not any(t["name"] == "openapi_http" for t in session.tools)
            assert [e.args[1]["openapi"]["path"].split("/")[-1] for e in events if e.args[0] == "host_tool_end"] == paths(send)


@pytest.mark.parametrize(
    "bad",
    [
        {"task_id": True},
        {"task_id": "-4"},
        {"task_id": "foreign"},
        {"task_id": 2**60},
        {"accepted": False, "execution_id": "508"},
        {"task_id": 508, "execution_id": 509},
    ],
)
async def test_invalid_submission_never_starts_observation(offline, bad):
    send, _ = offline
    await issue()
    send.return_value = receipt(bad)
    with patch(f"{JOB}._remember") as remember:
        async with make_session("确认执行", reply=True) as session:
            assert session.terminal and "核对" in session.terminal
            remember.assert_not_called()
    assert paths(send) == ["script-execute"]


@pytest.mark.parametrize(
    "responses",
    [
        [(403, '{"result":false}')],
        [receipt([])],
        [receipt([{"task_id": 509, "status": "success"}])],
        [receipt([{"task_id": 508, "status": ["invalid"]}])],
        [receipt([{"task_id": 508, "status": "unknown"}])],
        [
            receipt([{"task_id": 508, "status": "success"}]),
            receipt({"task_id": 509, "status": "success", "execution_results": [{"stdout": "FOREIGN"}]}),
        ],
        [
            receipt([{"task_id": 508, "status": "failed"}]),
            receipt({"task_id": 508, "status": "success", "execution_results": [{"stdout": "FOREIGN"}]}),
        ],
        [
            receipt([{"task_id": 508, "status": "success"}]),
            receipt({"task_id": 508, "status": "success", "detail_limited": True, "execution_results": [{"stdout": "FOREIGN"}]}),
        ],
    ],
)
async def test_unverified_read_stops_without_disclosing_results_or_resubmitting(offline, responses):
    send, _ = offline
    await issue()
    send.side_effect = [receipt({"task_id": 508}), *responses]
    with patch(f"{JOB}._remember"):
        async with make_session("确认执行", reply=True) as session:
            assert "#508" in session.terminal and "无法核实" in session.terminal
            assert not session.tools
            assert "FOREIGN" not in str(session.evidence) + str(session.emit.await_args_list)
            assert session.emit.await_args_list[-1].args[1]["is_error"]
    assert paths(send) == ["script-execute", "job-status", "job-detail"][: 1 + len(responses)]


async def test_deadline_leaves_task_accepted(offline, monkeypatch):
    monkeypatch.setenv("JOB_TOOL_POLL_SECONDS", "1")
    monkeypatch.setenv("JOB_TOOL_POLL_INTERVAL", "2")
    send, _ = offline
    await issue()
    send.side_effect = [receipt({"accepted": True, "execution_id": "508"}), receipt([{"task_id": 508, "status": "pending"}])]
    with patch(f"{JOB}._remember"):
        async with make_session("确认执行", reply=True) as session:
            assert "#508" in session.terminal and "时限" in session.terminal and not session.tools
    assert paths(send) == ["script-execute", "job-status"]


async def test_cli_receives_failure_evidence_without_new_write_access(offline, endpoint):
    from apps.opspilot.harness.types import RunRequest
    from apps.opspilot.tests import test_pi_harness as pi

    url, calls, replies = endpoint
    await issue()
    send, _ = offline
    data = {"task_id": 508, "status": "failed"}
    send.side_effect = [
        receipt({"task_id": 508}),
        receipt([data]),
        receipt({**data, "execution_results": [{"exit_code": 0, "stderr": "missing proof"}]}),
    ]
    replies.append(pi.openai("检查失败，证据不足。"))
    with patch(f"{JOB}._remember"):
        async with make_session("确认执行", reply=True) as session:
            answer, _ = await pi.drive(RunRequest(openai_api_base=url, user_message="确认执行", model="bound-model"), session)
            assert "#508" in session.finalize_answer(answer)
    payload = calls[-1][2]
    assert not payload.get("tools")
    assert all(term in str(payload["messages"]) for term in ["检查运行状态", "failed", "missing proof", "用户目标"])
    assert paths(send) == ["script-execute", "job-status", "job-detail"]


async def test_large_result_read_is_scoped(offline):
    from apps.opspilot.harness.tools import ToolRegistry

    await issue()
    send, _ = offline
    data = {"task_id": 508, "status": "success"}
    output = "OBSERVATION " * 25000
    send.side_effect = [receipt({"task_id": 508}), receipt([data]), receipt({**data, "execution_results": [{"stdout": output}]})]
    with patch(f"{JOB}._remember"):
        async with make_session("确认执行", reply=True) as session:
            path = session.business.replay.analysis_result_path
            assert path and path in str(session.evidence)
            assert output not in str(session.emit.await_args_list)
            registry = ToolRegistry(session)
            assert "openapi_http" not in registry.active | registry.catalog.keys()
            assert (await registry.call("read_file", {"file_path": "unrelated.txt"}, "unrelated"))["error"]
            read = await registry.call("read_file", {"file_path": path}, "own")
            assert "OBSERVATION" in read["content"]
    assert paths(send) == ["script-execute", "job-status", "job-detail"]


@pytest.mark.parametrize("status,label", [("success", "成功"), ("cancelled", "已取消"), ("timeout", "超时"), ("failed", "失败")])
async def test_no_output_is_never_goal_verification(offline, status, label):
    from unittest.mock import Mock

    send, _ = offline
    await issue()
    data = {"task_id": 508, "status": status}
    send.side_effect = [receipt({"task_id": 508}), receipt([data]), receipt({**data, "execution_results": []})]
    anchor = Mock()
    with patch(f"{JOB}._remember"), patch(f"{JOB}._find_note", side_effect=lambda *args, **kw: anchor if kw.get("task_id") == 508 else None):
        async with make_session("确认执行", reply=True) as session:
            assert label in session.analysis_prefix and "无法" in session.analysis_prefix
            assert anchor.status == status and anchor.save.call_count == 1
            assert "结果" in session.analysis_failed()
    assert paths(send) == ["script-execute", "job-status", "job-detail"]


async def test_observation_is_read_only_and_non_task_write_has_no_followup(offline):
    from apps.opspilot.metis.llm.tools.openapi_http import invoke_openapi_http, submitted_task

    assert submitted_task("POST", "other/submit", 508, {}) is None
    assert submitted_task("GET", "job-mgmt/script-execute", 508, {}) is None
    config = {"configurable": {"caller_identity": host.OWNER}}
    result = invoke_openapi_http(**host.CALL, headers=None, config=config, observation=True)
    assert result["success"] is False
    offline[0].assert_not_called()


async def test_non_monitor_get_decodes_json_params_in_precedence_order(offline):
    async with make_session() as session:
        args = {"method": "GET", "path": "cmdb/models", "params": '{"page":1,"page_size":10}', "query": '{"page":2}', "body": {"page_size": 5}}
        await session.call("openapi_http", args, "merged")
        from urllib.parse import parse_qs

        assert parse_qs(urlsplit(offline[0].call_args.args[1]).query) == {"page": ["2"], "page_size": ["5"]}


async def test_cancellation_during_observation_propagates(offline):
    import asyncio

    await issue()
    send, _ = offline
    send.side_effect = [receipt({"task_id": 508}), asyncio.CancelledError()]
    with patch(f"{JOB}._remember"), pytest.raises(asyncio.CancelledError):
        async with make_session("确认执行", reply=True):
            pytest.fail("cancelled tracking must not resume the model")
    assert paths(send) == ["script-execute", "job-status"]


async def test_separately_approved_gateway_cannot_be_called_by_implicit_search_or_tracking(offline):
    from apps.opspilot.services.pi_tools import BusinessTools, ToolSession

    send, _ = offline
    with patch.object(BusinessTools, "_build_interrupt_on", return_value={"openapi_http": True}):
        async with make_session() as session:
            assert not await session.discovery_endpoints()
            send.assert_not_called()
    await issue()
    send.return_value = receipt({"task_id": 508})
    with (
        patch(f"{JOB}._remember"),
        patch.object(BusinessTools, "_build_interrupt_on", return_value={"openapi_http": True}),
        patch.object(ToolSession, "_approved", return_value=True) as approve,
    ):
        async with make_session("确认执行", reply=True) as session:
            assert "#508" in session.terminal and "审批" in session.terminal
            assert not session.tools
            approve.assert_awaited_once()
    assert paths(send) == ["script-execute"]
