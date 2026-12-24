"""Wiki 引用在 Agent 运行前派发，空列表不派发。"""

import asyncio
import json
from types import SimpleNamespace


def _parse_sse_lines(lines):
    payloads = []
    for line in lines:
        if not line.startswith("data: "):
            continue
        try:
            payloads.append(json.loads(line[6:].strip()))
        except (json.JSONDecodeError, ValueError):
            continue
    return payloads


def _drive_agui_stream(monkeypatch, *, extra_config, params, skill_type="basic_tool"):
    from apps.opspilot.utils import agui_chat

    chat_kwargs = {
        "llm_model": SimpleNamespace(id=1),
        "extra_config": extra_config,
    }
    monkeypatch.setattr(
        agui_chat,
        "_prepare_agui_chat_kwargs",
        lambda _params: chat_kwargs,
    )

    async def empty_stream(request, **kwargs):
        for line in ():
            yield line

    monkeypatch.setattr(agui_chat, "agui_stream", empty_stream)

    async def _collect():
        gen = agui_chat._generate_agui_stream(
            params,
            skill_name="test-skill",
            skill_type=skill_type,
            show_think=False,
            final_stats={"content": []},
            kwargs={},
            current_ip="127.0.0.1",
            user_message="hi",
            skill_id=None,
            history_log=None,
        )
        return [line async for line in gen]

    return asyncio.run(_collect())


def _params(wiki_kb_ids=None, matched_skill_packages=None):
    return {
        "skill_type": "basic_tool",
        "llm_model": 1,
        "user_message": "hi",
        "chat_history": [{"event": "user", "message": "hi"}],
        "user_id": "u1",
        "skill_prompt": "test",
        "skill_params": [],
        "enable_suggest": False,
        "enable_query_rewrite": False,
        "temperature": 0.5,
        "tools": [],
        "wiki_kb_ids": wiki_kb_ids or [],
        "matched_skill_packages": matched_skill_packages or [],
        "show_think": False,
    }


def test_wiki_citations_dispatched_in_agui_stream(monkeypatch):
    """request.extra_config 含 wiki_citations 时,流必须 yield wiki_citations CUSTOM event。"""
    citations = [
        {"n": 1, "kb_id": 10, "kind": "page", "id": 100, "title": "服务操作手册"},
        {"n": 2, "kb_id": 10, "kind": "page", "id": 101, "title": "故障排查指南"},
    ]
    extra_config = {"wiki_citations": citations}

    lines = _drive_agui_stream(monkeypatch, extra_config=extra_config, params=_params())

    payloads = _parse_sse_lines(lines)
    wiki_events = [p for p in payloads if p.get("type") == "CUSTOM" and p.get("name") == "wiki_citations"]

    assert len(wiki_events) == 1, f"应派发恰好 1 个 wiki_citations event,实际 {len(wiki_events)} 个"
    event = wiki_events[0]
    assert event["value"] == {"citations": citations}
    assert "timestamp" in event


def test_wiki_citations_event_follows_skill_view_event(monkeypatch):
    """wiki_citations event 必须紧跟 skill_view event 之后(yield 顺序固定,前端事件按序到达)。"""
    extra_config = {"wiki_citations": [{"n": 1, "kb_id": 1, "kind": "page", "id": 1, "title": "t"}]}

    lines = _drive_agui_stream(
        monkeypatch,
        extra_config=extra_config,
        params=_params(matched_skill_packages=[{"id": "p1"}]),
    )

    payloads = _parse_sse_lines(lines)
    custom_events = [p for p in payloads if p.get("type") == "CUSTOM"]
    names = [e["name"] for e in custom_events]
    assert "skill_view" in names and "wiki_citations" in names
    assert names.index("skill_view") < names.index("wiki_citations")


def test_no_wiki_citations_event_when_extra_config_empty(monkeypatch):
    """extra_config 无 wiki_citations 时必须不发 wiki_citations event(避免空事件污染流)。"""
    lines = _drive_agui_stream(monkeypatch, extra_config={"other_key": []}, params=_params())

    payloads = _parse_sse_lines(lines)
    wiki_events = [p for p in payloads if p.get("name") == "wiki_citations"]
    assert wiki_events == []


def test_no_wiki_citations_event_when_citations_list_empty(monkeypatch):
    """wiki_citations 字段存在但是空列表,也不应派发 event(None / [] 都跳过)。"""
    lines = _drive_agui_stream(monkeypatch, extra_config={"wiki_citations": []}, params=_params())

    payloads = _parse_sse_lines(lines)
    wiki_events = [p for p in payloads if p.get("name") == "wiki_citations"]
    assert wiki_events == []


def test_no_wiki_citations_event_when_no_extra_config(monkeypatch):
    """extra_config 缺省(None / 空 dict)也不派发,不抛异常。"""
    lines = _drive_agui_stream(monkeypatch, extra_config=None, params=_params())
    payloads = _parse_sse_lines(lines)
    wiki_events = [p for p in payloads if p.get("name") == "wiki_citations"]
    assert wiki_events == []

    # 二次确认:空 dict 也安全
    lines2 = _drive_agui_stream(monkeypatch, extra_config={}, params=_params())
    payloads2 = _parse_sse_lines(lines2)
    wiki_events2 = [p for p in payloads2 if p.get("name") == "wiki_citations"]
    assert wiki_events2 == []
