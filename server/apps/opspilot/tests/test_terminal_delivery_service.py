"""终态结果必须明确区分报告派发、修复执行和无法确认。"""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.harness.delivery import agui_stream
from apps.opspilot.harness.types import RunRequest
from apps.opspilot.services.pi_tools import BusinessTools, ToolSession


@pytest.mark.parametrize("case", ["empty", "blank", "error", "media", "answer"])
def test_terminal_without_visible_answer_never_claims_completion(case):
    session = ToolSession(RunRequest(user_message="询问处理结果"), None)
    tool = ToolMessage(content="internal-sentinel", tool_call_id="trace", status="error")
    messages = {
        "empty": [],
        "blank": [AIMessage(content="   ")],
        "error": [tool],
        "media": [AIMessage(content=[{"type": "image", "description": "internal-sentinel"}])],
        "answer": [tool, AIMessage(content="等待用户确认")],
    }[case]
    history = list(session.messages)
    session._finish(messages)
    assert session.messages == history + [m for m in messages if isinstance(m, ToolMessage)]
    text = session.finalize_answer("不应覆盖终态")
    assert "internal-sentinel" not in text and "已完成" not in text
    if case == "answer":
        assert text == "等待用户确认"
    else:
        assert "无法确认" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["normal", "fallback", "empty", "no_renderer", "dispatch_error"])
async def test_repair_terminal_tracks_report_delivery(monkeypatch, mode):
    from apps.opspilot.metis.llm.chain import repair_report
    from apps.opspilot.metis.llm.chain.report_renderers import k8s

    if mode in {"fallback", "no_renderer"}:
        monkeypatch.setattr(k8s, "render_repair_diff_report", lambda *_: None)
    if mode == "no_renderer":
        monkeypatch.setattr(repair_report, "get_renderer", lambda *_: None)

    async def setup(self, request):
        self._skill_package_capabilities = {"repair_diff_report", "config_analysis_report"}

    async def prepare(self, request, config, tools, messages):
        output = []
        scope = config["configurable"]
        scope["graph_request"] = request
        scope["execution_id"] = "offline-repair"
        if mode == "dispatch_error":

            async def unavailable(*_):
                raise RuntimeError("internal-sentinel")

            scope["pi_emit"] = unavailable
        assert await self._run_pending_k8s_repair_workflow(messages, config, output_messages=output)
        return {"messages": output}

    monkeypatch.setattr(BusinessTools, "setup", setup)
    monkeypatch.setattr(BusinessTools, "collect", lambda *_: [])
    monkeypatch.setattr(BusinessTools, "prepare", prepare)
    deployment = {"name": "api", "namespace": "lab", "issues": ["容器以 root 用户运行"], "config_analysis": {}}
    analysis = {"deployments": [] if mode == "empty" else [deployment], "problematic": 1}
    pending = {"kind": "k8s_repair_mode", "k8s_analysis": analysis}
    request = RunRequest(user_message="按工作负载展示", extra_config={"pending_question": pending})
    frames = [frame async for frame in agui_stream(request)]
    events = [json.loads(f[5:]) for f in frames if f.startswith("data:")]
    text = "".join(e["delta"] for e in events if e["type"] == "TEXT_MESSAGE_CONTENT")
    reports = [e["value"] for e in events if e.get("name") == "repair_diff_report"]
    assert "internal-sentinel" not in "".join(frames)
    assert "已完成" not in text and "kubectl" not in text
    if mode == "dispatch_error":
        assert events[-1]["type"] == "RUN_ERROR" and not reports and not text
        return
    assert events[-1]["type"] == "RUN_FINISHED"
    assert "未执行修复" in text
    if mode in {"normal", "fallback"}:
        assert len(reports) == 1 and reports[0]["items"]
        assert "已生成修复对比报告" in text
    else:
        assert not reports and "无法确认" in text


@pytest.mark.asyncio
async def test_repair_terminal_requires_report_permission():
    node = BusinessTools()
    node._skill_package_capabilities = {"config_analysis_report"}
    pending = {"kind": "k8s_repair_mode", "k8s_analysis": {"problematic": 1}}
    request = RunRequest(user_message="按工作负载展示", extra_config={"pending_question": pending})
    output = []
    assert not await node._run_pending_k8s_repair_workflow([], {"configurable": {"graph_request": request}}, output_messages=output)
    assert output == [] and request.extra_config["pending_question"] == pending
