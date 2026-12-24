"""仪表盘编辑器能力清单。

校验和方案准备只读这里的字段与合法值。图表类型、字段角色和默认尺寸来自
dashboard_widget_capabilities.json，不从用户原话里的词推断允许改哪一项。
"""

from __future__ import annotations

import json
from pathlib import Path

_CAPABILITY_PATH = Path(__file__).with_name("dashboard_widget_capabilities.json")

SCALAR_METHODS = frozenset({"count", "avg", "max", "min", "sum", "latest"})
ICON_SIZES = frozenset({"small", "medium", "large"})
ICON_POSITIONS = ("left", "right")
GAUGE_SHAPES = ("semicircle", "circle")
TIMELINE_SORT = ("asc", "desc")
REFRESH_MS = {0: 0, 60: 60_000, 300: 300_000, 600: 600_000, 60_000: 60_000, 300_000: 300_000, 600_000: 600_000}
REFRESH_VALUES = (0, 60000, 300000, 600000)
COMPOSED_SLOT_TYPES = ("line", "bar")
OPEN_MODES = ("sameTab", "newTab")
INTERACTION_KINDS = ("title", "data")
SCENE_CHART_TYPES = frozenset({"networkStatusTopology", "relatedTopology", "applicationTopology", "application3D", "room3D"})

_CATEGORIES = (
    "widget",
    "layout",
    "filters",
    "groups",
    "params",
    "appearance",
    "composed",
    "overlay",
    "refresh",
    "variables",
    "table",
)


def load_widget_capabilities() -> dict:
    with _CAPABILITY_PATH.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("dashboard widget capabilities must be an object")
    return payload


def widget_specs() -> dict[str, dict]:
    specs = {}
    for item in load_widget_capabilities().get("widgets") or []:
        if isinstance(item, dict) and item.get("type"):
            specs[str(item["type"])] = item
    return specs


def widget_chart_types() -> frozenset[str]:
    return frozenset(widget_specs())


def grid_columns() -> int:
    raw = load_widget_capabilities().get("gridColumns")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        return raw
    return 24


CAPABILITY_INDEX = (
    "仪表盘组件放在 layout，图表类型写 valueConfig.chartType。"
    "可以改位置和大小、数据源、查询参数、筛选、分组、刷新间隔和数据变量。"
    "composedLineBar 只属于仪表盘。仪表盘没有自动滚动，也没有 titleFrame、装饰或形状。"
    "要写某一类时调用 describe_dashboard_capability，category 用 widget、layout、filters、groups、params、appearance、composed、overlay、refresh、variables 或 table。"
    "只提交点名的项，没写到的组件和设置留在画布上。"
)


def capability_index() -> str:
    return CAPABILITY_INDEX


def _roles(spec: dict) -> list[dict]:
    roles = []
    for role in spec.get("roles") or []:
        if isinstance(role, dict) and role.get("key"):
            roles.append({"key": role["key"], "kind": role.get("kind"), "required": bool(role.get("required"))})
    return roles


def _widget_detail() -> dict:
    specs = widget_specs()
    charts = []
    for chart_type, spec in specs.items():
        charts.append(
            {
                "type": chart_type,
                "label": spec.get("label") or chart_type,
                "w": spec.get("w"),
                "h": spec.get("h"),
                "roles": _roles(spec),
            }
        )
    return {
        "fields": ["i", "name", "description", "valueConfig", "x", "y", "w", "h", "groupId"],
        "values": {
            "chartType": sorted(specs),
            "scalarCalc.method": sorted(SCALAR_METHODS),
            "gaugeShape": list(GAUGE_SHAPES),
            "eventTimeline.sortOrder": list(TIMELINE_SORT),
        },
        "charts": charts,
        "unsupported": sorted(SCENE_CHART_TYPES | {"titleFrame", "text", "clock", "decoration", "shape"}),
        "note": (
            "chartType 必须属于该数据源的 chart_type，composedLineBar 例外。"
            "single 和 gauge 没有 scalarCalc 时 selectedFields 必须有一个字段。"
            "pie 的 dimensionField 与 valueField 成对。"
            "字段名只能填该数据源 fields 里的 name。"
            "仪表盘没有自动滚动，不要写 autoScroll 或 scrollSeconds。"
            "用户点名要自动滚动时，告诉他要到大屏画布里使用。"
            "topN 不要写 topNScalarFields、barMode、barMax。这三项写了也会被去掉。"
            "大屏专有的 titleFrame、装饰、形状和场景图不能写进仪表盘。"
        ),
    }


def _layout_detail() -> dict:
    columns = grid_columns()
    return {
        "fields": ["x", "y", "w", "h"],
        "values": {"gridColumns": columns},
        "note": f"画布 {columns} 列，同一行宽度之和不得超过 {columns}。没写坐标时按当前画布的默认布局。新组件没写坐标时不要填 0。",
    }


def _filters_detail() -> dict:
    return {
        "fields": ["filters", "filterValues", "filterBindings"],
        "note": (
            "filters 不写就保留定义，写 [] 也不清空，removed 不能删除筛选定义。"
            "可改已有项的 enabled、name、defaultValue、order、inputConfig。"
            "filterValues 不写就保留，某条写 null、空字符串或空数组才清空该条当前值。"
            "filterBindings 写了就覆盖，不写就保留。"
        ),
    }


def _groups_detail() -> dict:
    return {
        "fields": ["groups", "groupId"],
        "note": ("groups 不写就保留分组和入组关系。新建或改名只写 groups 的 i 和 name。" "解散一组写 removed:true。组件 groupId 写了才入组，null 才移出。" "已有组件不写 groupId 则留在原来的组里。"),
    }


def _params_detail() -> dict:
    return {
        "fields": ["dataSourceParams", "paramInputs"],
        "values": {"control": ["select", "radio"], "optionsSource.type": ["dynamic", "static"]},
        "note": (
            "参数控件可以是下拉 control=select，或单选 control=radio。自由文本不要写 optionsSource。单选不要写 multiple。"
            "选项可以是检索到的动态源 {type:dynamic, sourceId, valueField, labelField}，也可以是自定义选项 {type:static, staticItems:[{label, value}, ...]}。"
            "自定义选项至少一项，选项值不能重复。"
            "选项查询要带上游时，在 optionsSource.queryParams 写 {参数名: {ref: 其它参数name}}。"
            "0、false 和合法空值不是未填写。明确清空不要用默认值填回。"
        ),
    }


def _appearance_detail() -> dict:
    return {
        "fields": ["valueConfig.singleStyle", "valueConfig.interaction", "valueConfig.gaugeShape"],
        "values": {
            "iconSize": sorted(ICON_SIZES),
            "iconPosition": list(ICON_POSITIONS),
            "gaugeShape": list(GAUGE_SHAPES),
            "interaction.kind": list(INTERACTION_KINDS),
            "interaction.openMode": list(OPEN_MODES),
        },
        "note": "showIcon 为 true 才显示图标。用户没点名具体图标就写 cc-default。iconKey 必须是图标库 id。",
    }


def _composed_detail() -> dict:
    return {
        "fields": ["valueConfig.sources"],
        "values": {"chartType": ["composedLineBar"], "sources.chartType": list(COMPOSED_SLOT_TYPES)},
        "note": "sources 恰好两路，每路只能是 line 或 bar，并带上该路 dataSource 和完整字段映射，不能嵌套合成图。sources 里不要写 overlay 键。",
    }


def _overlay_detail() -> dict:
    return {
        "fields": [
            "overlayFields",
            "overlaySeriesField",
            "overlayRightAxis",
            "overlayUnit",
            "overlayUnitId",
            "overlayConversionFactor",
            "overlayDecimalPlaces",
        ],
        "values": {"chartType": ["line", "bar"], "overlayRightAxis": [True, False]},
        "note": (
            "line 或 bar 可在同一次查询叠加另一种形状，这不是新的 chartType。"
            "这 7 个键不写就保留，写了就覆盖。overlayRightAxis 写 false 会关掉已有右轴并去掉右轴单位。清空只写 overlayFields:[]。"
            "改成两列及以上叠加时，必须同时把 overlaySeriesField 写成空字符串来清掉系列。"
            "不写这个键不会删掉画布上的旧系列，合并会被拦住，叠加不会更新。"
        ),
    }


def _refresh_detail() -> dict:
    return {
        "fields": ["refreshInterval"],
        "values": {"refreshInterval": list(REFRESH_VALUES)},
        "note": "不写则保持原值。",
    }


def _variables_detail() -> dict:
    return {
        "fields": ["otherConfig.dataVariables"],
        "note": "字段是 id、name、dataSourceId、valueField、params、filterBindings、paramInputs。写了会替换整份变量列表。不写 otherConfig 则保留已有变量。不要写 timeSelector。",
    }


def _table_detail() -> dict:
    return {
        "fields": ["tableConfig.columns", "tableConfig.filterFields"],
        "values": {"chartType": ["table", "eventTable"]},
        "note": "列字段是 key、title、visible、order、width。列按 key 更新，没写到的原列保留。删除列写 removed:true。不要把 table 的列写成 selectedFields。eventTable 不要写单元格样式。",
    }


_DETAILS = {
    "widget": _widget_detail,
    "layout": _layout_detail,
    "filters": _filters_detail,
    "groups": _groups_detail,
    "params": _params_detail,
    "appearance": _appearance_detail,
    "composed": _composed_detail,
    "overlay": _overlay_detail,
    "refresh": _refresh_detail,
    "variables": _variables_detail,
    "table": _table_detail,
}


def field_classes() -> dict[str, frozenset[str]]:
    """展示类和绑定类字段。授权核对和能力查阅读同一份分类。"""
    return {
        "presentation": frozenset(
            {
                "name",
                "title",
                "description",
                "x",
                "y",
                "w",
                "h",
                "groupId",
                "chartType",
                "titleColor",
                "color",
                "chartThemeMode",
                "thresholdColors",
                "appearance",
                "showLegend",
            }
        ),
        "binding": frozenset(
            {
                "dataSource",
                "dataSourceParams",
                "filterBindings",
                "filters",
                "filterValues",
                "selectedFields",
                "dimensionField",
                "valueField",
                "valueFields",
                "seriesField",
                "sources",
                "scalarCalc",
                "tableConfig",
                "topNLabelField",
                "topNValueField",
            }
        ),
    }


def capability_detail(category: str) -> dict:
    """按调用方给出的类别返回字段和合法值。不读取用户原话。"""
    name = category.strip() if isinstance(category, str) else ""
    builder = _DETAILS.get(name)
    if builder is None:
        return {"ok": False, "reason": "unknown-category", "categories": list(_CATEGORIES)}
    return {"ok": True, "category": name, **builder()}
