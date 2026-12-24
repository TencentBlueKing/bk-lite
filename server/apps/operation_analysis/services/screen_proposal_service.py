"""运营分析大屏方案。

仪表盘仍用 dashboard_proposal_service。这里只校验大屏自己的条目，
不把仪表盘的分组、24 列网格或「去掉自动滚动」写进大屏。
"""

from __future__ import annotations

import json

SCHEMA_VERSION = "1.0"
ROW_SCROLL_CHARTS = frozenset({"table", "topN", "eventTable", "cardList", "multiValue"})
SCREEN_CHART_TYPES = frozenset(
    {
        "single",
        "multiValue",
        "gauge",
        "line",
        "bar",
        "pie",
        "table",
        "topN",
        "eventTable",
        "eventTimeline",
        "cardList",
        "radar",
        "nodeGraph",
        "topologyMap",
        "room3D",
        "networkStatusTopology",
        "application3D",
        "relatedTopology",
        "applicationTopology",
    }
)
SCENE_CHART_TYPES = frozenset(
    {
        "networkStatusTopology",
        "relatedTopology",
        "applicationTopology",
        "application3D",
        "room3D",
    }
)
SCROLL_KEYS = ("autoScroll", "scrollSeconds")
GEOMETRY_KEYS = ("x", "y", "w", "h", "zIndex")
_DATA_KEYS = frozenset(
    {
        "dataSource",
        "dataSourceParams",
        "selectedFields",
        "sources",
        "tableConfig",
        "dimensionField",
        "valueField",
        "valueFields",
        "seriesField",
        "filterBindings",
        "scalarCalc",
        "singleStyle",
        "radar",
        "cardList",
        "nodeGraph",
        "overlayFields",
    }
)


def _section_json(page_context, section_id: str):
    if not isinstance(page_context, dict):
        return None
    for section in page_context.get("sections") or []:
        if not isinstance(section, dict) or section.get("id") != section_id:
            continue
        content = section.get("content")
        if not isinstance(content, str) or not content.strip().startswith("{"):
            return None
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _compact_item(item: dict) -> dict | None:
    ident = item.get("id") or item.get("i")
    if not isinstance(ident, str) or not ident:
        return None
    name = item.get("name") if isinstance(item.get("name"), str) else ""
    if not name:
        title = item.get("title") if isinstance(item.get("title"), str) else ""
        content = item.get("content") if isinstance(item.get("content"), str) else ""
        name = title or content
    entry = {"id": ident, "name": name}
    kind = item.get("kind")
    if isinstance(kind, str) and kind:
        entry["kind"] = kind
    elif item.get("type") == "widget" or item.get("chartType"):
        entry["kind"] = "widget"
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = item.get("chartType") if isinstance(item.get("chartType"), str) else config.get("chartType")
    if isinstance(chart, str) and chart:
        entry["chartType"] = chart
    return entry


def screen_canvas_from_page_context(page_context) -> dict | None:
    """当前大屏的编号、模式和组件短名单。完整快照过长时改用短名单。"""
    snapshot = _section_json(page_context, "screen-edit-state")
    compact = _section_json(page_context, "screen-canvas-targets")
    source = snapshot if isinstance(snapshot, dict) and isinstance(snapshot.get("items"), list) else compact
    if not isinstance(source, dict):
        return None
    screen_id = source.get("screenId")
    if screen_id in (None, ""):
        return None
    mode = source.get("mode") if source.get("mode") in {"view", "edit", "share", "playback"} else "view"
    items = []
    for item in source.get("items") or []:
        if not isinstance(item, dict):
            continue
        compact_item = _compact_item(item)
        if compact_item:
            items.append(compact_item)
    return {"screenId": screen_id, "mode": mode, "items": items}


def _skip(item, reason: str, *, kept: bool, detail: str | None = None) -> dict:
    skip = {
        "i": item.get("id") or item.get("i"),
        "name": item.get("title") or item.get("name") or item.get("content"),
        "reason": reason,
        "kept": kept,
    }
    if detail:
        skip["detail"] = detail
    return skip


def _chart_type(item: dict, stored: dict | None) -> str:
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = item.get("chartType") or config.get("chartType")
    if isinstance(chart, str) and chart:
        return chart
    stored_chart = (stored or {}).get("chartType")
    return stored_chart if isinstance(stored_chart, str) else ""


def _stored_item(item: dict, canvas_items: list[dict]) -> dict | None:
    ident = item.get("id") or item.get("i")
    if not isinstance(ident, str):
        return None
    for entry in canvas_items:
        if entry.get("id") == ident:
            return entry
    return None


def _retarget(item: dict, canvas_items: list[dict]):
    ident = item.get("id") or item.get("i")
    if isinstance(ident, str) and any(entry.get("id") == ident for entry in canvas_items):
        item["id"] = ident
        return item
    name = item.get("title") or item.get("name") or item.get("content")
    if isinstance(name, str) and name.strip():
        hits = [entry for entry in canvas_items if entry.get("name") == name.strip()]
        if len(hits) == 1 and isinstance(hits[0].get("id"), str):
            item["id"] = hits[0]["id"]
            return item
    if item.get("removed") is True:
        return None
    return item


def _copy_geometry(source: dict, dest: dict) -> None:
    for key in GEOMETRY_KEYS:
        if key not in source:
            continue
        value = source.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if key in {"w", "h"} and value <= 0:
            continue
        dest[key] = value


def _scroll_request(config: dict) -> dict:
    scroll = {}
    if config.get("autoScroll") is True:
        scroll["autoScroll"] = True
    seconds = config.get("scrollSeconds")
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds > 0:
        scroll["scrollSeconds"] = seconds
    return scroll


def _restore_scroll(config: dict, scroll: dict, chart: str, item: dict, skips: list, kept: bool) -> None:
    wrote = "autoScroll" in (item.get("valueConfig") or {}) or "scrollSeconds" in (item.get("valueConfig") or {})
    if not wrote:
        return
    if chart not in ROW_SCROLL_CHARTS:
        config.pop("autoScroll", None)
        config.pop("scrollSeconds", None)
        skips.append(_skip(item, "screen-scroll-unsupported", kept=kept))
        return
    if scroll.get("autoScroll") is True:
        config["autoScroll"] = True
    elif "autoScroll" in (item.get("valueConfig") or {}):
        config.pop("autoScroll", None)
    if "scrollSeconds" in scroll:
        config["scrollSeconds"] = scroll["scrollSeconds"]
    elif "scrollSeconds" in (item.get("valueConfig") or {}):
        config.pop("scrollSeconds", None)


def _scene_item(item: dict, chart: str) -> dict:
    config = dict(item.get("valueConfig") or {})
    config["chartType"] = chart
    config["sceneWidgetType"] = chart
    config.pop("autoScroll", None)
    config.pop("scrollSeconds", None)
    prepared = {"id": item.get("id"), "kind": "widget", "chartType": chart, "valueConfig": config}
    title = item.get("title") or item.get("name")
    if isinstance(title, str):
        prepared["title"] = title
    _copy_geometry(item, prepared)
    if item.get("removed") is True:
        prepared["removed"] = True
    return prepared


def _geometry_item(item: dict, chart: str) -> dict:
    prepared = {"id": item.get("id"), "kind": item.get("kind") or "widget"}
    if chart:
        prepared["chartType"] = chart
    title = item.get("title") or item.get("name")
    if isinstance(title, str):
        prepared["title"] = title
    content = item.get("content")
    if isinstance(content, str):
        prepared["content"] = content
    _copy_geometry(item, prepared)
    if item.get("removed") is True:
        prepared["removed"] = True
    return prepared


def _prepare_data_widget(item: dict, chart: str, briefs, kept: bool, skips: list) -> dict | None:
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal

    config = dict(item.get("valueConfig") or {})
    scroll = _scroll_request(config)
    cleaned = {key: value for key, value in config.items() if key not in SCROLL_KEYS}
    cleaned["chartType"] = chart
    ident = item.get("id") or "screen-widget"
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": SCHEMA_VERSION,
            "layout": [
                {
                    "i": ident,
                    "name": item.get("title") or item.get("name") or "",
                    "valueConfig": cleaned,
                }
            ],
        },
        briefs,
    )
    if not isinstance(prepared, dict) or prepared.get("ok") is not True:
        skips.append(
            _skip(
                item,
                "screen-widget-rejected",
                kept=kept,
                detail=str((prepared or {}).get("reason") or "rejected"),
            )
        )
        if kept and any(key in item for key in GEOMETRY_KEYS):
            return _geometry_item(item, chart)
        return None
    layout = (prepared.get("proposal") or {}).get("layout") or []
    written = next((entry for entry in layout if isinstance(entry, dict) and entry.get("removed") is not True), None)
    if not isinstance(written, dict) or not isinstance(written.get("valueConfig"), dict):
        skips.append(_skip(item, "screen-widget-rejected", kept=kept, detail="empty"))
        return None
    value = dict(written["valueConfig"])
    _restore_scroll(value, scroll, chart, item, skips, kept)
    result = {
        "id": item.get("id"),
        "kind": "widget",
        "chartType": chart,
        "valueConfig": value,
    }
    title = item.get("title") or item.get("name") or written.get("name")
    if isinstance(title, str) and title:
        result["title"] = title
    _copy_geometry(item, result)
    return result


def _prepare_item(item: dict, canvas_items: list[dict], briefs, skips: list) -> dict | None:
    if not isinstance(item, dict):
        skips.append({"reason": "screen-chrome-invalid", "kept": False})
        return None
    if "groupId" in item:
        item = {key: value for key, value in item.items() if key != "groupId"}
    retargeted = _retarget(dict(item), canvas_items)
    if retargeted is None:
        skips.append(_skip(item, "screen-target-unknown", kept=False))
        return None
    item = retargeted
    stored = _stored_item(item, canvas_items)
    kept = stored is not None
    if item.get("removed") is True:
        if not kept:
            skips.append(_skip(item, "screen-target-unknown", kept=False))
            return None
        return {"id": item["id"], "removed": True}
    chart = _chart_type(item, stored)
    kind = item.get("kind") or ("widget" if chart else stored.get("kind") if stored else "")
    if chart in {"composedLineBar"} or (chart and chart not in SCREEN_CHART_TYPES and kind in {"", "widget"}):
        skips.append(_skip(item, "screen-chart-unsupported", kept=kept))
        return None
    if chart in SCENE_CHART_TYPES:
        return _scene_item(item, chart)
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    touches_data = any(key in config for key in _DATA_KEYS) or (not kept and chart)
    if kind in {"", "widget"} and chart and touches_data:
        return _prepare_data_widget(item, chart, briefs, kept, skips)
    if kind in {"", "widget"} and chart and _scroll_request(config):
        if chart not in ROW_SCROLL_CHARTS:
            skips.append(_skip(item, "screen-scroll-unsupported", kept=kept))
            prepared = _geometry_item(item, chart)
            prepared.pop("valueConfig", None)
            return prepared if any(key in prepared for key in GEOMETRY_KEYS) or prepared.get("title") else None
        prepared = _geometry_item(item, chart)
        prepared["valueConfig"] = {"chartType": chart, **_scroll_request(config)}
        return prepared
    if kind in {"", "widget"} and chart:
        return _geometry_item(item, chart)
    if kind in {"text", "clock", "titleFrame", "decoration", "shape"}:
        prepared = _geometry_item(item, "")
        prepared["kind"] = kind
        for key in ("format", "preset", "decorationType", "shape", "textStyle", "shapeStyle"):
            if key in item:
                prepared[key] = item[key]
        return prepared
    if not kept:
        skips.append(_skip(item, "screen-target-unknown", kept=False))
        return None
    return _geometry_item(item, chart)


def _viewport(raw, skips: list) -> dict | None:
    if not isinstance(raw, dict):
        return None
    viewport = {}
    invalid = False
    for key in ("width", "height"):
        if key not in raw:
            continue
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            viewport[key] = value
        else:
            invalid = True
    if "theme" in raw:
        if raw.get("theme") in {"screen-dark", "screen-light"}:
            viewport["theme"] = raw["theme"]
        else:
            invalid = True
    if "adapter" in raw:
        if raw.get("adapter") in {"fill", "fitWidth", "fitHeight"}:
            viewport["adapter"] = raw["adapter"]
        else:
            invalid = True
    background = raw.get("background")
    if "background" in raw:
        if (
            isinstance(background, dict)
            and background.get("type") == "color"
            and isinstance(background.get("color"), str)
            and background["color"].strip()
        ):
            viewport["background"] = {"type": "color", "color": background["color"]}
        elif (
            isinstance(background, dict)
            and background.get("type") == "preset"
            and isinstance(background.get("key"), str)
            and background["key"].strip()
        ):
            viewport["background"] = {"type": "preset", "key": background["key"]}
        elif (
            isinstance(background, dict)
            and background.get("type") == "image"
            and isinstance(background.get("src"), str)
            and background["src"].startswith("data:image/")
        ):
            viewport["background"] = {"type": "image", "src": background["src"]}
        else:
            invalid = True
    if invalid:
        skips.append({"reason": "screen-viewport-invalid", "kept": True})
    return viewport or None


def _decorations(raw, skips: list) -> dict | None:
    if not isinstance(raw, dict):
        return None
    decorations = {}
    invalid = False
    for key in ("showTitle", "showClock"):
        if key not in raw:
            continue
        if isinstance(raw.get(key), bool):
            decorations[key] = raw[key]
        else:
            invalid = True
    if "title" in raw:
        if isinstance(raw.get("title"), str):
            decorations["title"] = raw["title"]
        else:
            invalid = True
    if invalid:
        skips.append({"reason": "screen-chrome-invalid", "name": "装饰", "kept": True})
    return decorations or None


def screen_target_matches(requested, canvas: dict) -> bool:
    """current 表示正在打开的这张大屏。点名的编号必须和画布一致。"""
    if requested in (None, "", "current"):
        return True
    screen_id = canvas.get("screenId")
    text = str(requested)
    return text == str(screen_id) or text == f"screen_{screen_id}"


def prepare_screen_proposal(proposal: dict, briefs: list[dict], canvas=None, utterance: str = "") -> dict:
    """校验大屏方案。写不进去的条目记入 skipped，其余留下。"""
    del utterance
    if not isinstance(canvas, dict):
        return {"ok": False, "reason": "screen_missing", "pending": []}
    if canvas.get("mode") in {"share", "playback"}:
        return {"ok": False, "reason": "screen_locked", "pending": []}
    if not isinstance(proposal, dict) or proposal.get("schemaVersion") != SCHEMA_VERSION:
        return {"ok": False, "reason": "schema", "pending": []}
    if "layout" in proposal and "items" not in proposal:
        return {"ok": False, "reason": "items", "pending": []}
    if "items" in proposal and not isinstance(proposal.get("items"), list):
        return {"ok": False, "reason": "items", "pending": []}
    canvas_items = [item for item in (canvas.get("items") or []) if isinstance(item, dict)]
    skips = []
    if "groups" in proposal or any(isinstance(item, dict) and "groupId" in item for item in proposal.get("items") or []):
        skips.append({"reason": "screen-no-groups", "kept": False})
    items = []
    for raw in proposal.get("items") or []:
        prepared = _prepare_item(raw, canvas_items, briefs, skips)
        if prepared:
            items.append(prepared)
    finished = {"schemaVersion": SCHEMA_VERSION, "screenId": canvas.get("screenId")}
    if "items" in proposal:
        finished["items"] = items
    viewport = _viewport(proposal.get("viewport"), skips) if "viewport" in proposal else None
    if viewport:
        finished["viewport"] = viewport
    decorations = _decorations(proposal.get("decorations"), skips) if "decorations" in proposal else None
    if decorations:
        finished["decorations"] = decorations
    if isinstance(proposal.get("filters"), list):
        finished["filters"] = [item for item in proposal["filters"] if isinstance(item, dict) and "groupId" not in item]
    if isinstance(proposal.get("filterValues"), dict):
        finished["filterValues"] = proposal["filterValues"]
    result = {"ok": True, "proposal": finished, "pending": []}
    if skips:
        result["skipped"] = skips
    return result
