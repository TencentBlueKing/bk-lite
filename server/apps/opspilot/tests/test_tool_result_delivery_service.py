"""工具结果落盘后仍可分析，且作业展示事件不丢失。"""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from apps.opspilot.harness.workspace import Workspace
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_query
from apps.opspilot.services.job_tool_service import _model_script_json
from apps.opspilot.services.pi_tools import ToolSession
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox


@pytest.fixture
def workspace():
    sandbox = PythonSandbox()
    yield sandbox
    sandbox.close()


@pytest.mark.parametrize("size", [3500, 6000])
@pytest.mark.asyncio
async def test_job_result_file_can_be_read_without_python_tool_after_compaction(workspace, size):
    payload = {
        "task_id": 73,
        "status": "失败",
        "targets": [{"name": "web-1", "stdout": "x" * size, "stderr": "ROOT_CAUSE_AT_END", "exit_code": 1}],
    }
    raw = _model_script_json(payload)
    work = Workspace(workspace)
    preview = work.offload("job", raw, 750)
    assert "/large_tool_results/job" in preview and "ROOT_CAUSE_AT_END" not in preview
    assert "ROOT_CAUSE_AT_END" in await work.invoke("grep", {"path": "/large_tool_results/job", "pattern": "ROOT_CAUSE_AT_END"})
    assert Path(workspace.files()[0]).read_text(encoding="utf-8") == raw


@pytest.mark.django_db
@pytest.mark.asyncio
async def test_offloaded_job_message_still_produces_display_event(monkeypatch):
    payload = {"task_id": 73, "status": "成功", "targets": [{"stdout": "x" * 6000}]}
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.job_mgmt.tools.query_job", lambda *args: _model_script_json(payload))
    monkeypatch.setattr("apps.opspilot.services.job_tool_service._PENDING_DISPLAYS", {73: payload})
    emit = AsyncMock()
    async with ToolSession(BasicLLMRequest(user_message="查询作业"), emit) as session:
        session._handlers[job_mgmt_query.name] = job_mgmt_query
        result = await session.call("job_mgmt_query", {"task_id": 73}, "display-job")
    assert "read_file" in result["content"]
    emit.assert_any_await("job_script_output", {**payload, "tool_call_id": "display-job"})
    assert "tool_call_id" not in payload


def test_default_offload_boundary(workspace):
    work = Workspace(workspace)
    assert work.offload("job", "文" * 4000, 1000) == "文" * 4000
    assert not workspace.files()
    assert "read_file" in work.offload("job", "文" * 4001, 1000)
    assert Path(workspace.files()[0]).read_text(encoding="utf-8") == "文" * 4001


def test_complete_alert_file_is_aggregated_beyond_preview(workspace, mocker):
    from apps.opspilot.metis.llm.tools.alerts.queries import alerts_list_alerts
    from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct

    mocker.patch("apps.opspilot.utils.db_cleanup.close_old_connections")
    rows = [{"alert_id": str(index), "item": "cpu" if index < 100 else "memory", "content": "x" * 100} for index in range(203)]
    mocker.patch(
        "apps.opspilot.metis.llm.tools.alerts.queries.call_alerts_rpc",
        side_effect=[
            {"success": True, "data": {"count": 203, "page": page, "page_size": 100, "items": rows[(page - 1) * 100 : page * 100]}}
            for page in (1, 2, 3)
        ],
    )
    config = {"configurable": {"python_sandbox": workspace}}
    message = alerts_list_alerts.invoke(
        {"name": "alerts_list_alerts", "args": {"status": "active"}, "id": "alerts", "type": "tool_call"}, config=config
    )
    result = Workspace(workspace).offload("alerts", message.content, 1000)
    assert "/large_tool_results/alerts" in result
    code = (
        "import json\nfrom collections import Counter\n"
        "with open('large_tool_results/alerts') as stream:\n    data = json.load(stream)['data']\n"
        "assert data['complete'] and len(data['items']) == data['count']\n"
        "print(json.dumps({'count': data['count'], 'metrics': dict(Counter(row['item'] for row in data['items'])), "
        "'last_id': data['items'][-1]['alert_id']}))"
    )
    aggregate = json.loads(python_execute_direct.invoke({"code": code}, config=config))
    assert aggregate == {"count": 203, "metrics": {"cpu": 100, "memory": 103}, "last_id": "202"}


def _gateway_page(rows, limit):
    from apps.opspilot.metis.llm.common.tool_failure import attach_coverage

    body = {"result": True, "data": {"items": rows, "limit": limit}}
    return json.dumps(attach_coverage({"success": True, "data": {"status": 200, "body": body}}))


def test_python_merges_saved_and_inline_pages_without_replaying_a_page(workspace):
    from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct

    work = Workspace(workspace)
    big = _gateway_page([{"key": "A", "note": "x" * 5300}, {"key": "B"}], 2)
    small = _gateway_page([{"key": "B"}, {"key": "C"}], 3)
    preview = work.offload("big", big, 1000, query=True)
    inline = work.offload("small", small, 1000, query=True)
    assert "query_rows" in preview and "big" in preview and len(preview) < 1300
    assert json.loads(inline)["coverage"]["page_ref"] == "small"
    assert json.loads(inline)["data"] == json.loads(small)["data"]
    assert len(workspace.files()) == 2
    assert workspace.read_workspace_file(work.result_path("big")) == big.encode()
    assert workspace.read_workspace_file(work.result_path("small")) == small.encode()
    config = {"configurable": {"python_sandbox": workspace}}
    code = "keys = [r['key'] for r in query_rows('big', 'small', 'big')]\nprint(len(keys), len(set(keys)), keys[-1])"
    assert python_execute_direct.invoke({"code": code}, config=config) == "4 3 C"


def test_inline_query_remains_available_when_page_storage_fails(workspace, mocker):
    from apps.opspilot.services.python_sandbox.runtime import SandboxUnavailable

    work = Workspace(workspace)
    raw = _gateway_page([{"key": "A"}], 2)
    write = mocker.patch.object(workspace, "write_workspace_file", side_effect=SandboxUnavailable("offline"))
    assert work.offload("small", raw, 1000, query=True) == raw
    write.assert_called_once()
    assert work.result_path("small") is None


def test_saved_page_preview_shows_original_record_fields_not_just_index(workspace):
    work = Workspace(workspace)
    page = _gateway_page([{"a": i, "b": 2, "unit": "cm", "detail": "Y" * 320} for i in range(40)], 80)
    preview = work.offload("reports", page, 1000, query=True)
    assert '"unit": "cm"' in preview
    assert len(preview) < 1200
    assert workspace.read_workspace_file(work.result_path("reports")) == page.encode()
