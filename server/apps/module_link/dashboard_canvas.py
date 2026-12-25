"""运营分析页面与对话共享的只读画布协议。仅投影编辑目标，不加载产品服务。"""

import json
from functools import cached_property


DASHBOARD_LOCKED_MODES = frozenset({"share", "homepage", "playback", "render"})


def empty_param_value(value) -> bool:
    return value in (None, "", [])


def saved_param_entries(raw) -> list[dict]:
    """只留参数名、别名和非空值。空 value 不带上，避免页面合并时盖掉画布原值。"""
    entries = []
    for item in raw or []:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item.get("name"):
            continue
        if "value" not in item or empty_param_value(item.get("value")):
            continue
        entry = {"name": item["name"], "value": item.get("value")}
        alias = item.get("alias_name")
        if isinstance(alias, str) and alias.strip():
            entry["alias_name"] = alias.strip()
        entries.append(entry)
    return entries


def _saved_source_entries(raw) -> list[dict]:
    sources = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        data_source = item.get("dataSource")
        raw_params = item.get("params", item.get("dataSourceParams"))
        params = saved_param_entries(raw_params)
        if data_source in (None, "") and not params:
            continue
        entry = {"params": params}
        if data_source not in (None, ""):
            entry["dataSource"] = data_source
        sources.append(entry)
    return sources


def canvas_geometry(item: dict) -> dict:
    geometry = {}
    for key in ("x", "y", "w", "h"):
        value = item.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        geometry[key] = value
    return geometry


def _canvas_widget_entry(item: dict, ident: str) -> dict:
    """短名单和完整快照都收成同一份：编号、名称、几何基线、图表类型、数据源、已存参数。不带整份编辑配置。"""
    name = item.get("name") if isinstance(item.get("name"), str) else ""
    entry = {"i": ident, "name": name.strip(), **canvas_geometry(item)}
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = item.get("chartType") if isinstance(item.get("chartType"), str) else config.get("chartType")
    if isinstance(chart, str) and chart:
        entry["chartType"] = chart
    data_source = item.get("dataSource")
    if data_source in (None, ""):
        data_source = config.get("dataSource")
    if data_source not in (None, ""):
        entry["dataSource"] = data_source
    raw_params = item.get("params") if "params" in item else config.get("dataSourceParams")
    params = saved_param_entries(raw_params)
    if params:
        entry["params"] = params
    raw_sources = item.get("sources") if "sources" in item else config.get("sources")
    sources = _saved_source_entries(raw_sources)
    if sources:
        entry["sources"] = sources
    for key in ("dimensionField", "valueField"):
        value = item.get(key) if item.get(key) not in (None, "") else config.get(key)
        if isinstance(value, str) and value:
            entry[key] = value
    return entry


def _targets_from_layout(layout) -> dict:
    widgets = []
    groups = []
    for item in layout or []:
        if not isinstance(item, dict):
            continue
        ident = item.get("i") or item.get("id")
        if not isinstance(ident, str) or not ident:
            continue
        if item.get("itemType") == "group" or item.get("type") == "group":
            name = item.get("name") if isinstance(item.get("name"), str) else ""
            groups.append({"i": ident, "name": name.strip()})
            continue
        widgets.append(_canvas_widget_entry(item, ident))
    return {"widgets": widgets, "groups": groups}


_EDIT_STATE_TOO_LARGE = "仪表盘编辑配置过长，本轮无法安全搭盘。请先减少组件后再描述调整。"


def canvas_entries(raw) -> list[dict]:
    return [
        _canvas_widget_entry(item, item["i"])
        for item in raw or []
        if isinstance(item, dict) and isinstance(item.get("i"), str) and item["i"]
    ]


def _parse(content: str) -> dict | None:
    if content.startswith("{"):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return None
    return None


def _copy_canvas_identity(targets: dict, source: dict) -> None:
    revision = source.get("canvasRevision")
    if isinstance(revision, int) and not isinstance(revision, bool):
        targets["canvasRevision"] = revision
    epoch = source.get("sessionEpoch")
    if isinstance(epoch, str) and epoch:
        targets["sessionEpoch"] = epoch
    request_turn = source.get("requestTurn")
    if isinstance(request_turn, int) and not isinstance(request_turn, bool):
        targets["requestTurn"] = request_turn


class DashboardCanvas:
    def __init__(self, page_context):
        self.sections = (page_context.get("sections") or []) if isinstance(page_context, dict) else []

    def _content(self, section_id: str) -> str:
        for section in self.sections:
            if isinstance(section, dict) and section.get("id") == section_id:
                content = section.get("content")
                return content.strip() if isinstance(content, str) else ""
        return ""

    @cached_property
    def _snapshot(self) -> dict:
        return _parse(self._content("dashboard-edit-state")) or {}

    @property
    def too_long(self) -> bool:
        return self._content("dashboard-edit-state") == _EDIT_STATE_TOO_LARGE

    @property
    def dashboard_id(self) -> int | None:
        value = self._snapshot.get("dashboardId")
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
        return None

    @property
    def targets(self) -> dict | None:
        """优先用短名单。完整快照可能已被过长提示替代。"""
        compact = _parse(self._content("dashboard-canvas-targets")) or {}
        if isinstance(compact.get("widgets"), list):
            targets = {key: canvas_entries(compact.get(key)) for key in ("widgets", "groups")}
            if compact.get("dashboardId") not in (None, "", "current"):
                targets["dashboardId"] = compact["dashboardId"]
                if isinstance(compact.get("lastWrite"), dict):
                    targets["lastWrite"] = compact["lastWrite"]
        else:
            layout = self._snapshot.get("layout")
            if not isinstance(layout, list):
                return None
            targets = _targets_from_layout(layout)
            _copy_canvas_identity(targets, self._snapshot)
        _copy_canvas_identity(targets, compact)
        for payload in (self._snapshot, compact):
            if payload.get("mode") in DASHBOARD_LOCKED_MODES:
                targets["mode"] = payload["mode"]
                break
        return targets
