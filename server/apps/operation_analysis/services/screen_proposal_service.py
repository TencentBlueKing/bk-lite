"""运营分析大屏方案。

仪表盘仍用 dashboard_proposal_service。这里只校验大屏自己的条目，
不把仪表盘的分组、24 列网格或「去掉自动滚动」写进大屏。
"""

from __future__ import annotations

import json
import re

from apps.operation_analysis.services.screen_editor_catalog import (
    SCENE_CHART_TYPES,
    SCREEN_CHART_TYPES,
    SCROLL_CHARTS,
    appearance_issue,
    apply_title_frame_default,
    chrome_value_issue,
    illegal_kind_fields,
    kind_field_issue,
    legal_appearance,
    split_viewport,
    title_switch_issue,
)

SCHEMA_VERSION = "1.0"
ROW_SCROLL_CHARTS = SCROLL_CHARTS
SCROLL_KEYS = ("autoScroll", "scrollSeconds")
GEOMETRY_KEYS = ("x", "y", "w", "h", "zIndex")
_CHROME_KINDS = frozenset({"text", "clock", "titleFrame", "decoration", "shape"})
_ROLE_RANK = {"time": 0, "number": 1, "category": 2}
_CATEGORY_FIELD_KINDS = frozenset({"category", "time"})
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
    from apps.operation_analysis.services.dashboard_proposal_service import _canvas_geometry

    entry = {"id": ident, "name": name, **_canvas_geometry(item)}
    kind = item.get("kind")
    if isinstance(kind, str) and kind:
        entry["kind"] = kind
    elif item.get("type") == "widget" or item.get("chartType"):
        entry["kind"] = "widget"
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = item.get("chartType") if isinstance(item.get("chartType"), str) else config.get("chartType")
    if isinstance(chart, str) and chart:
        entry["chartType"] = chart
    source = item.get("dataSource")
    if source in (None, ""):
        source = config.get("dataSource")
    if source not in (None, ""):
        entry["dataSource"] = source
    raw_params = item.get("params") if "params" in item else config.get("dataSourceParams")
    params = _saved_params(raw_params)
    if params:
        entry["params"] = params
    return entry


def _saved_params(raw) -> list[dict]:
    from apps.operation_analysis.services.dashboard_proposal_service import _saved_param_entries

    return _saved_param_entries(raw)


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
    canvas = {"screenId": screen_id, "mode": mode, "items": items}
    identity_source = compact if isinstance(compact, dict) and str(compact.get("screenId")) == str(screen_id) else source
    if isinstance(identity_source, dict):
        revision = identity_source.get("canvasRevision")
        if isinstance(revision, int) and not isinstance(revision, bool):
            canvas["canvasRevision"] = revision
        epoch = identity_source.get("sessionEpoch")
        if isinstance(epoch, str) and epoch:
            canvas["sessionEpoch"] = epoch
        request_turn = identity_source.get("requestTurn")
        if isinstance(request_turn, int) and not isinstance(request_turn, bool):
            canvas["requestTurn"] = request_turn
    if isinstance(compact, dict) and str(compact.get("screenId")) == str(screen_id) and isinstance(compact.get("lastWrite"), dict):
        canvas["lastWrite"] = compact["lastWrite"]
    selected = compact.get("selectedItemId") if isinstance(compact, dict) else None
    if isinstance(selected, str) and selected:
        canvas["selectedId"] = selected
    return canvas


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
    elif config.get("autoScroll") is False:
        scroll["autoScroll"] = False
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
    elif scroll.get("autoScroll") is False:
        config["autoScroll"] = False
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


def _geometry_item(item: dict, chart: str, appearance: dict | None = None) -> dict:
    prepared = {"id": item.get("id"), "kind": item.get("kind") or "widget"}
    if chart:
        prepared["chartType"] = chart
    kind = prepared["kind"]
    if kind in {"", "widget"}:
        title = item.get("title") or item.get("name")
        if isinstance(title, str):
            prepared["title"] = title
    content = item.get("content")
    if isinstance(content, str) and kind in {"text", "titleFrame"}:
        prepared["content"] = content
    _copy_geometry(item, prepared)
    if item.get("removed") is True:
        prepared["removed"] = True
    return _attach_appearance(prepared, appearance)


def _attach_appearance(prepared: dict, appearance: dict | None) -> dict:
    if not appearance:
        return prepared
    config = dict(prepared.get("valueConfig") or {})
    config["appearance"] = appearance
    prepared["valueConfig"] = config
    return prepared


def _invalid_skip(item, kept: bool, issue: dict) -> dict:
    skip = _skip(item, "screen-item-invalid", kept=kept, detail=issue.get("detail"))
    for key in ("field", "values", "note", "preset"):
        if issue.get(key) not in (None, "", []):
            skip[key] = issue[key]
    return skip


def _dashboard_widget(stored: dict | None, ident: str) -> dict | None:
    """短名单上的数据源、参数和图表类型要交给仪表盘准备逻辑，不能只在大屏条目里留着。"""
    if not isinstance(stored, dict):
        return None
    config = stored.get("valueConfig") if isinstance(stored.get("valueConfig"), dict) else {}
    widget = {"i": stored.get("id") or ident, "name": stored.get("title") or stored.get("name") or ""}
    chart = stored.get("chartType") if isinstance(stored.get("chartType"), str) else config.get("chartType")
    if isinstance(chart, str) and chart:
        widget["chartType"] = chart
    source = stored.get("dataSource")
    if source in (None, ""):
        source = config.get("dataSource")
    if source not in (None, ""):
        widget["dataSource"] = source
    params = stored.get("params")
    if isinstance(params, list) and params:
        widget["params"] = params
    for key in ("dimensionField", "valueField", "selectedFields"):
        value = stored.get(key) if stored.get(key) not in (None, "", []) else config.get(key)
        if value not in (None, "", []):
            widget[key] = value
    if config:
        widget["valueConfig"] = config
    return widget


def _prepare_data_widget(
    item: dict, chart: str, briefs, kept: bool, skips: list, *, utterance: str = "", option_rows=None, stored: dict | None = None
) -> dict | None:
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal

    config = dict(item.get("valueConfig") or {})
    appearance = legal_appearance(config)
    scroll = _scroll_request(config)
    cleaned = {key: value for key, value in config.items() if key not in SCROLL_KEYS}
    cleaned["chartType"] = chart
    ident = item.get("id") or "screen-widget"
    existing = _dashboard_widget(stored, ident)
    canvas = {"widgets": [existing]} if existing else None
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
        option_rows=option_rows,
        utterance=utterance,
        canvas=canvas,
    )
    if not isinstance(prepared, dict) or prepared.get("ok") is not True:
        pending = (prepared or {}).get("pending") if isinstance(prepared, dict) else None
        required = (
            isinstance(pending, list) and pending and all(isinstance(entry, dict) and entry.get("reason") == "required_param" for entry in pending)
        )
        reason = "param-required" if required else "screen-widget-rejected"
        skip = _skip(item, reason, kept=kept, detail=str((prepared or {}).get("reason") or "rejected"))
        if required:
            skip["missing"] = [entry.get("name") for entry in pending if entry.get("name")]
            choices = next((entry.get("choices") for entry in pending if entry.get("choices")), None)
            if choices:
                skip["choices"] = choices
        if isinstance(pending, list) and pending:
            skip["pending"] = pending
            first = pending[0] if isinstance(pending[0], dict) else {}
            if first.get("allowedFields"):
                skip["allowedFields"] = first["allowedFields"]
            field = first.get("field") or ((first.get("fields") or [None])[0] if isinstance(first.get("fields"), list) else None)
            if field:
                skip["field"] = field
            if first.get("missing"):
                skip["missing"] = first["missing"]
        skips.append(skip)
        if kept and (appearance or any(key in item for key in GEOMETRY_KEYS)):
            return _geometry_item(item, chart, appearance)
        return None
    layout = (prepared.get("proposal") or {}).get("layout") or []
    written = next((entry for entry in layout if isinstance(entry, dict) and entry.get("removed") is not True), None)
    if not isinstance(written, dict) or not isinstance(written.get("valueConfig"), dict):
        skips.append(_skip(item, "screen-widget-rejected", kept=kept, detail="empty"))
        return None
    value = dict(written["valueConfig"])
    _restore_scroll(value, scroll, chart, item, skips, kept)
    if appearance:
        value["appearance"] = appearance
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


_AGAIN_RE = re.compile(r"再加|再来|另外加|再新增|再建")


def _known_chart_kind(kind: str) -> bool:
    from apps.operation_analysis.services.dashboard_proposal_service import AI_CHART_TYPES

    return kind in SCREEN_CHART_TYPES or kind in AI_CHART_TYPES


def _explicit_chart(item: dict) -> str:
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = item.get("chartType") or config.get("chartType") or item.get("chart_type")
    return chart.strip() if isinstance(chart, str) and chart.strip() else ""


def _rewrite_chart_kind(item: dict) -> tuple[dict, str | None]:
    """图表类型写在 kind 上时收成 kind widget + chartType。两种写法互相矛盾则不挑一个。"""
    rewritten = dict(item)
    alias = rewritten.get("chart_type")
    if not rewritten.get("chartType") and isinstance(alias, str) and alias.strip():
        rewritten["chartType"] = alias.strip()
    kind = rewritten.get("kind") if isinstance(rewritten.get("kind"), str) else ""
    if kind in _CHROME_KINDS or kind in {"", "widget"} or not _known_chart_kind(kind):
        return rewritten, None
    explicit = _explicit_chart(rewritten)
    if explicit and explicit != kind:
        return rewritten, "conflict"
    rewritten["kind"] = "widget"
    if not explicit:
        rewritten["chartType"] = kind
    return rewritten, None


def _field_name_list(raw) -> list[str] | None:
    from apps.operation_analysis.services.dashboard_proposal_service import field_name_list

    return field_name_list(raw)


def _lift_root_config(item: dict, config: dict) -> str | None:
    """条目顶层的数据配置收进 valueConfig。与 valueConfig 里已有值矛盾时不覆盖。"""
    from apps.operation_analysis.services.dashboard_proposal_service import _OVERLAY_KEYS, _VALUE_CONFIG_KEYS, _first_present

    aliases = {
        "dataSource": ("dataSource", "dataSourceId", "data_source_id", "data_source"),
        "selectedFields": ("selectedFields", "selected_fields"),
        "dimensionField": ("dimensionField", "dimension_field"),
        "valueField": ("valueField", "value_field"),
        "valueFields": ("valueFields",),
        "dataSourceParams": ("dataSourceParams", "data_source_params"),
    }
    for key in (*_VALUE_CONFIG_KEYS, *_OVERLAY_KEYS):
        aliases.setdefault(key, (key,))
    for key, names in aliases.items():
        found = _first_present(item, names)
        if found is None:
            continue
        current = config.get(key)
        if current in (None, "", []):
            config[key] = found
        elif current != found:
            return "conflict"
    return None


def _source_fields(briefs, source_id) -> list[dict]:
    if source_id in (None, ""):
        return []
    wanted = str(source_id)
    for brief in briefs or []:
        if not isinstance(brief, dict) or str(brief.get("id")) != wanted:
            continue
        return [field for field in brief.get("fields") or [] if isinstance(field, dict) and field.get("name")]
    return []


def _nested_text(config: dict, key: str) -> str:
    if "." in key:
        parent, child = key.split(".", 1)
        nested = config.get(parent)
        value = nested.get(child) if isinstance(nested, dict) else None
    else:
        value = config.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _string_names(raw) -> set[str]:
    if not isinstance(raw, list):
        return set()
    return {item.strip() for item in raw if isinstance(item, str) and item.strip()}


def _role_names(config: dict, roles: list[dict]) -> set[str]:
    names: set[str] = set()
    for role in roles:
        key = str(role.get("key") or "")
        if key == "selectedFields":
            names.update(_string_names(config.get("selectedFields")))
            continue
        if key == "valueField":
            names.update(_string_names(config.get("valueFields")))
        if key == "tableConfig.columns":
            table = config.get("tableConfig") if isinstance(config.get("tableConfig"), dict) else {}
            for column in table.get("columns") or []:
                if isinstance(column, dict) and isinstance(column.get("key"), str) and column["key"].strip():
                    names.add(column["key"].strip())
            continue
        text = _nested_text(config, key)
        if text:
            names.add(text)
    return names


def _role_filled(config: dict, key: str) -> bool:
    if key == "selectedFields":
        return bool(_string_names(config.get("selectedFields")))
    if key == "valueField" and _string_names(config.get("valueFields")):
        return True
    if key == "tableConfig.columns":
        table = config.get("tableConfig") if isinstance(config.get("tableConfig"), dict) else {}
        return any(isinstance(column, dict) and isinstance(column.get("key"), str) and column["key"].strip() for column in table.get("columns") or [])
    return bool(_nested_text(config, key))


def _field_matches(field_kind: str, role_kind: str) -> bool:
    if role_kind == "number":
        return field_kind == "number"
    if role_kind == "time":
        return field_kind == "time"
    if role_kind == "category":
        return field_kind in _CATEGORY_FIELD_KINDS
    return False


def _apply_named_fields(config: dict, chart: str, names: list[str], briefs) -> bool:
    """按控件角色把 fields 名单放进 valueConfig。对不上或有多种放法时不猜。"""
    from apps.operation_analysis.services.dashboard_proposal_service import widget_specs
    from apps.operation_analysis.services.dashboard_widget_draft import _field_kind, _set_role

    spec = widget_specs().get(str(chart or "")) or {}
    roles = [role for role in spec.get("roles") or [] if isinstance(role, dict) and role.get("key")]
    if not roles:
        return False
    keys = [str(role["key"]) for role in roles]
    if keys in (["selectedFields"], ["tableConfig.columns"]):
        if _role_filled(config, keys[0]):
            return set(names) == _role_names(config, roles)
        _set_role(config, keys[0], list(names))
        return True
    if any(_role_filled(config, str(role["key"])) for role in roles):
        return set(names) == _role_names(config, roles)
    by_name = {str(field["name"]): field for field in _source_fields(briefs, config.get("dataSource"))}
    remaining = list(names)
    assigned: dict[str, str] = {}
    ordered = sorted(roles, key=lambda role: _ROLE_RANK.get(str(role.get("kind") or ""), 9))
    for role in ordered:
        key = str(role["key"])
        kind = str(role.get("kind") or "")
        if kind not in _ROLE_RANK:
            return False
        strict = [name for name in remaining if name in by_name and _field_matches(_field_kind(by_name[name]), kind)]
        if len(strict) > 1:
            return False
        if len(strict) == 1:
            assigned[key] = strict[0]
            remaining.remove(strict[0])
            continue
        if role.get("required"):
            return False
    if remaining or not assigned:
        return False
    for key, value in assigned.items():
        _set_role(config, key, value)
    return True


def _move_data_config(item: dict, chart: str, briefs) -> tuple[dict, str | None]:
    moved = dict(item)
    config = dict(moved.get("valueConfig") or {}) if isinstance(moved.get("valueConfig"), dict) else {}
    if _lift_root_config(moved, config):
        return moved, "conflict"
    raw_fields = moved.get("fields") if "fields" in moved else None
    nested_fields = config.get("fields") if "fields" in config else None
    if raw_fields is not None and nested_fields is not None and raw_fields != nested_fields:
        return moved, "fields"
    chosen = raw_fields if raw_fields is not None else nested_fields
    config.pop("fields", None)
    if chosen is not None:
        if isinstance(chosen, dict):
            from apps.operation_analysis.services.dashboard_proposal_service import normalize_widget_field_shapes

            probe = dict(config)
            probe["chartType"] = chart
            probe["fields"] = chosen
            normalize_widget_field_shapes(probe)
            if "fields" in probe:
                return moved, "fields"
            config.update({key: value for key, value in probe.items() if key != "chartType" or "chartType" not in config})
            if probe.get("chartType") and not config.get("chartType"):
                config["chartType"] = probe["chartType"]
        else:
            names = _field_name_list(chosen)
            if names is None or (names and not _apply_named_fields(config, chart, names, briefs)):
                return moved, "fields"
    if config:
        moved["valueConfig"] = config
    return moved, None


def _drop_group_id(item: dict) -> dict:
    if "groupId" not in item:
        return item
    return {key: value for key, value in item.items() if key != "groupId"}


def _same_title_exists(item: dict, canvas_items: list[dict], utterance: str, stored) -> bool:
    if stored is not None or item.get("removed") is True:
        return False
    title = str(item.get("title") or item.get("name") or "").strip()
    if not title or _AGAIN_RE.search(utterance or ""):
        return False
    return any(str(existing.get("title") or existing.get("name") or "").strip() == title for existing in canvas_items)


def _removed_item(item: dict, kept: bool, skips: list) -> dict | None:
    if not kept:
        skips.append(_skip(item, "screen-target-unknown", kept=False))
        return None
    return {"id": item["id"], "removed": True}


def _item_kind(item: dict, chart: str, stored: dict | None) -> str:
    kind = item.get("kind")
    if kind:
        return kind
    if chart:
        return "widget"
    if not stored:
        return ""
    return stored.get("kind") or ""


def _chart_unsupported(chart: str, kind: str) -> bool:
    if chart == "composedLineBar":
        return True
    return bool(chart) and chart not in SCREEN_CHART_TYPES and kind in {"", "widget"}


def _skip_unsupported_chart(item, chart: str, kept: bool, skips: list) -> None:
    skip = _skip(item, "screen-chart-unsupported", kept=kept)
    skip["field"] = "chartType"
    skip["values"] = sorted(SCREEN_CHART_TYPES)
    if chart == "composedLineBar":
        skip["note"] = "composedLineBar 留在仪表盘。"
    skips.append(skip)


def _widget_appearance(item, kind: str, chart: str, kept: bool, skips: list):
    incoming = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    if kind not in {"", "widget"} or not (chart or "appearance" in incoming):
        return None, False
    issue = appearance_issue(incoming)
    if issue:
        skips.append(_invalid_skip(item, kept, issue))
        return None, True
    return legal_appearance(incoming), False


def _scroll_item(item, chart: str, config: dict, appearance, kept: bool, skips: list):
    if chart not in ROW_SCROLL_CHARTS:
        skips.append(_skip(item, "screen-scroll-unsupported", kept=kept))
        prepared = _geometry_item(item, chart, appearance)
        if appearance or any(key in prepared for key in GEOMETRY_KEYS) or prepared.get("title"):
            return prepared
        return None
    prepared = _geometry_item(item, chart, None)
    value = {"chartType": chart, **_scroll_request(config)}
    if appearance:
        value["appearance"] = appearance
    prepared["valueConfig"] = value
    return prepared


def _chrome_item(item, kind: str, kept: bool, skips: list):
    if kind == "titleFrame":
        item = apply_title_frame_default(item, creating=not kept)
    illegal = illegal_kind_fields(kind, item)
    writable = [key for key in item if key not in {"id", "i", "kind", "removed", "name"}]
    if illegal:
        ident = item.get("id") or item.get("i") or ""
        for field in illegal:
            skips.append(_invalid_skip(item, kept, kind_field_issue(kind, field, str(ident))))
        leftover = [key for key in writable if key not in illegal]
        if not leftover:
            return None
        item = {key: value for key, value in item.items() if key not in illegal}
    issue = chrome_value_issue(kind, item, creating=not kept)
    if issue:
        skips.append(_invalid_skip(item, kept, issue))
        return None
    prepared = _geometry_item(item, "")
    prepared["kind"] = kind
    for key in ("format", "preset", "decorationType", "shape", "textStyle", "shapeStyle"):
        if key in item:
            prepared[key] = item[key]
    return prepared


def _other_item(item, chart: str, kind: str, kept: bool, skips: list):
    if kind in _CHROME_KINDS:
        return _chrome_item(item, kind, kept, skips)
    if not kept:
        skips.append(_skip(item, "screen-item-invalid", kept=False, detail="kind"))
        return None
    return _geometry_item(item, chart)


def _finish_item(item, chart, kind, appearance, briefs, kept, skips, stored, utterance, option_rows):
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    if kind not in {"", "widget"} or not chart:
        return _other_item(item, chart, kind, kept, skips)
    leftover = {key for key in config if key not in {"chartType", "appearance", *SCROLL_KEYS}}
    if any(key in config for key in _DATA_KEYS) or leftover or not kept:
        return _prepare_data_widget(item, chart, briefs, kept, skips, utterance=utterance, option_rows=option_rows, stored=stored)
    if _scroll_request(config):
        return _scroll_item(item, chart, config, appearance, kept, skips)
    return _geometry_item(item, chart, appearance)


def _prepare_shaped_item(item, stored, kept, briefs, skips, utterance, option_rows):
    chart = _chart_type(item, stored)
    kind = _item_kind(item, chart, stored)
    if _chart_unsupported(chart, kind):
        _skip_unsupported_chart(item, chart, kept, skips)
        return None
    appearance, blocked = _widget_appearance(item, kind, chart, kept, skips)
    if blocked:
        return None
    if chart in SCENE_CHART_TYPES:
        return _attach_appearance(_scene_item(item, chart), appearance)
    if chart and kind in {"", "widget"}:
        item, shape_issue = _move_data_config(item, chart, briefs)
        if shape_issue:
            skip = _skip(item, "screen-item-invalid", kept=kept, detail=shape_issue)
            skip["field"] = "fields" if shape_issue == "fields" else shape_issue
            source_id = (item.get("valueConfig") or {}).get("dataSource") if isinstance(item.get("valueConfig"), dict) else item.get("dataSource")
            names = [str(field["name"]) for field in _source_fields(briefs, source_id)]
            if names:
                skip["values"] = names
            skips.append(skip)
            return None
    return _finish_item(item, chart, kind, appearance, briefs, kept, skips, stored, utterance, option_rows)


def _prepare_item(item: dict, canvas_items: list[dict], briefs, skips: list, *, utterance: str = "", option_rows=None) -> dict | None:
    if not isinstance(item, dict):
        skips.append({"reason": "screen-chrome-invalid", "kept": False})
        return None
    item = _drop_group_id(item)
    retargeted = _retarget(dict(item), canvas_items)
    if retargeted is None:
        skips.append(_skip(item, "screen-target-unknown", kept=False))
        return None
    item = retargeted
    stored = _stored_item(item, canvas_items)
    kept = stored is not None
    if _same_title_exists(item, canvas_items, utterance, stored):
        skips.append(_skip(item, "duplicate-widget", kept=False))
        return None
    if item.get("removed") is True:
        return _removed_item(item, kept, skips)
    item, shape_issue = _rewrite_chart_kind(item)
    if shape_issue:
        skips.append(_skip(item, "screen-item-invalid", kept=kept, detail=shape_issue))
        return None
    return _prepare_shaped_item(item, stored, kept, briefs, skips, utterance, option_rows)


def _viewport(raw, skips: list) -> dict | None:
    if not isinstance(raw, dict):
        return None
    viewport, issues = split_viewport(raw)
    for issue in issues:
        skip = {"reason": "screen-viewport-invalid", "kept": True}
        for key in ("field", "values", "detail", "note"):
            if issue.get(key) not in (None, "", []):
                skip[key] = issue[key]
        skips.append(skip)
    return viewport or None


def _decorations(raw, skips: list) -> dict | None:
    if not isinstance(raw, dict):
        return None
    if "showTitle" in raw or "title" in raw:
        skips.append(_invalid_skip({"title": raw.get("title") if isinstance(raw.get("title"), str) else "标题"}, True, title_switch_issue()))
    decorations = {}
    if "showClock" not in raw:
        return decorations or None
    if isinstance(raw.get("showClock"), bool):
        decorations["showClock"] = raw["showClock"]
    else:
        skips.append({"reason": "screen-chrome-invalid", "name": "装饰", "kept": True})
    return decorations or None


def screen_target_matches(requested, canvas: dict) -> bool:
    """current 表示正在打开的这张大屏。点名的编号必须和画布一致。"""
    if requested in (None, "", "current"):
        return True
    screen_id = canvas.get("screenId")
    text = str(requested)
    return text == str(screen_id) or text == f"screen_{screen_id}"


def prepare_screen_proposal(proposal: dict, briefs: list[dict], canvas=None, utterance: str = "", option_rows=None) -> dict:
    """校验大屏方案。写不进去的条目记入 skipped，其余留下。"""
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
        prepared = _prepare_item(raw, canvas_items, briefs, skips, utterance=utterance, option_rows=option_rows)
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
