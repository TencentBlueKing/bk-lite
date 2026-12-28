"""大屏编辑器能力清单。

校验和方案准备只读这里的字段与合法值。清单来自编辑器现有类型，
不从用户原话里的词推断允许改哪一项。

来源：
- web/src/app/ops-analysis/types/screen.ts
- web/src/app/ops-analysis/types/dashBoard.ts 的 ScreenWidgetFrame
- web/src/app/ops-analysis/(pages)/view/screen/constants/widgets.ts
- web/src/app/ops-analysis/(pages)/view/screen/utils/screenItems.ts
- web/src/app/ops-analysis/(pages)/view/screen/utils/screenShape.ts
- web/src/app/ops-analysis/(pages)/view/screen/utils/layoutUtils.ts
- web/src/app/ops-analysis/(pages)/view/screen/utils/screenBackground.ts
- web/src/app/ops-analysis/utils/chartDisplay.ts 的列表自动滚动
"""

from __future__ import annotations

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
SCROLL_CHARTS = frozenset({"table", "topN", "eventTable", "cardList", "multiValue"})
FRAME_VALUES = ("panel", "bare")
FRAME_FIELD = "valueConfig.appearance.frame"
TITLE_FRAME_PRESETS = (
    "hero-1",
    "hero-2",
    "hero-3",
    "hero-4",
    "hero-5",
    "hero-6",
    "section-1",
    "section-2",
    "section-3",
    "section-4",
)
CLOCK_FORMATS = (
    "HH:mm:ss",
    "YYYY-MM-DD",
    "YYYY-MM-DD HH:mm:ss",
    "YYYY年M月D日",
    "M月D日 HH:mm",
    "dddd HH:mm:ss",
)
TEXT_ALIGNS = ("left", "center", "right")
TEXT_COLOR_TOKENS = ("canvas", "muted", "accent")
DECORATION_TYPES = ("corner", "divider", "panelFrame")
PANEL_FRAME_PRESETS = (
    "border-21",
    "border-22",
    "border-23",
    "border-25",
    "border-1",
    "tech",
    "border-16",
    "border-20",
    "border-24",
    "border-plate",
)
DIVIDER_PRESETS = ("line-1", "line-2", "line-3", "line-dec", "line-4")
CORNER_PRESETS = ("a", "b")
SHAPE_KINDS = ("rect", "circle", "roundedRect")
THEMES = ("screen-dark", "screen-light")
ADAPTERS = ("fill", "fitWidth", "fitHeight")
WALLPAPER_KEYS = (
    "dark-glow",
    "dark-grid",
    "dark-mesh",
    "dark-horizon",
    "light-mist",
    "light-grid",
    "light-paper",
    "light-studio",
)
_DECORATION_PRESETS = {
    "corner": CORNER_PRESETS,
    "divider": DIVIDER_PRESETS,
    "panelFrame": PANEL_FRAME_PRESETS,
}
_CATEGORIES = ("widget", "appearance", "text", "clock", "titleFrame", "decoration", "shape", "viewport", "filters", "scroll")
CHROME_KINDS = frozenset({"text", "clock", "titleFrame", "decoration", "shape"})
STYLE_OBJECTS = frozenset({"textStyle", "shapeStyle"})
_ITEM_META_FIELDS = frozenset({"id", "i", "kind", "removed", "name", "schemaVersion"})

# 每次配置只给这份短目录。预设、字号、颜色和各图表字段细节在按类读取的结果里。
CAPABILITY_INDEX = (
    "大屏元素：widget 数据图表、text 文本、clock 时钟、titleFrame 标题元素、decoration 装饰、shape 形状。"
    "画布上的标题是 titleFrame，不是 decorations.showTitle 或 decorations.title。"
    "数据图表边框写在 valueConfig.appearance.frame。"
    "还可以改位置和大小、数据源、查询参数、统一筛选、设计尺寸、背景和主题。"
    "列表自动滚动、room3D 和 application3D 按大屏编辑器写入。composedLineBar 留在仪表盘。"
    "要写某一类时调用 describe_screen_capability，category 用 widget、appearance、text、clock、titleFrame、decoration、shape、viewport、filters 或 scroll。"
    "只提交点名的项，没写到的组件和设置留在画布上。"
)


def capability_index() -> str:
    return CAPABILITY_INDEX


def _widget_detail() -> dict:
    return {
        "kind": "widget",
        "fields": ["chartType", "title", "valueConfig", "x", "y", "w", "h", "zIndex"],
        "values": {"chartType": sorted(SCREEN_CHART_TYPES)},
        "note": "数据源、查询参数和字段写在 valueConfig。字段角色以该数据源的图表契约为准，不在这份目录里展开。边框另取 appearance。",
    }


def _appearance_detail() -> dict:
    return {
        "field": FRAME_FIELD,
        "fields": ["valueConfig.appearance.frame"],
        "values": {"frame": list(FRAME_VALUES)},
        "labels": {"panel": "标准", "bare": "无边框"},
        "note": "组件边框只有这两个值。",
    }


def _text_detail() -> dict:
    return {
        "kind": "text",
        "fields": ["content", "textStyle", "x", "y", "w", "h", "zIndex"],
        "values": {"textStyle.align": list(TEXT_ALIGNS), "textStyle.color": list(TEXT_COLOR_TOKENS)},
        "note": "textStyle 还可写 fontSize、fontWeight。color 用这三个标记，或用户选定后不再跟随主题的 #RRGGBB。",
    }


def _clock_detail() -> dict:
    return {
        "kind": "clock",
        "fields": ["format", "textStyle", "x", "y", "w", "h", "zIndex"],
        "values": {"format": list(CLOCK_FORMATS)},
    }


def _title_frame_detail() -> dict:
    return {
        "kind": "titleFrame",
        "fields": ["preset", "content", "textStyle", "x", "y", "w", "h", "zIndex"],
        "values": {"preset": list(TITLE_FRAME_PRESETS), "textStyle.align": list(TEXT_ALIGNS)},
        "note": "这是画布上的标题元素。可见文字写 content，不要写 title。新增时不写 preset 则用 hero-1。不要用 decorations.showTitle 或 decorations.title 代替。",
    }


def _decoration_detail() -> dict:
    return {
        "kind": "decoration",
        "fields": ["decorationType", "preset", "x", "y", "w", "h", "zIndex"],
        "values": {
            "decorationType": list(DECORATION_TYPES),
            "corner": list(CORNER_PRESETS),
            "divider": list(DIVIDER_PRESETS),
            "panelFrame": list(PANEL_FRAME_PRESETS),
        },
    }


def _shape_detail() -> dict:
    return {
        "kind": "shape",
        "fields": ["shape", "shapeStyle", "x", "y", "w", "h", "zIndex"],
        "values": {"shape": list(SHAPE_KINDS)},
        "note": (
            "shapeStyle 可写 backgroundColor、hideBackground、borderColor、borderWidth、hideBorder、shadow、gradient、"
            "gradientDirection、gradientStart、gradientEnd。gradientDirection 是 vertical 或 horizontal。"
        ),
    }


def _viewport_detail() -> dict:
    return {
        "fields": ["width", "height", "theme", "adapter", "background"],
        "values": {
            "theme": list(THEMES),
            "adapter": list(ADAPTERS),
            "background.type": ["color", "preset", "image"],
            "background.key": list(WALLPAPER_KEYS),
        },
        "note": "width 和 height 是大于 0 的设计像素。background.type 为 color 时写 color，为 preset 时写 key，为 image 时写 data:image/ 开头的 src。",
    }


def _filters_detail() -> dict:
    return {
        "fields": ["filters", "filterValues"],
        "note": "filters 不写就保留定义，写 [] 也不清空，removed 不能删除筛选定义。可改已有项的 enabled、name、defaultValue、order。filterValues 不写就保留，某条写 null、空字符串或空数组才清空该条当前值。",
    }


def _scroll_detail() -> dict:
    return {
        "fields": ["valueConfig.autoScroll", "valueConfig.scrollSeconds"],
        "values": {"chartType": sorted(SCROLL_CHARTS), "autoScroll": [True]},
        "note": "只有这些图表可以自动滚动。autoScroll 为 true，scrollSeconds 为正数。其他图表不要写这两项。",
    }


_DETAILS = {
    "widget": _widget_detail,
    "appearance": _appearance_detail,
    "text": _text_detail,
    "clock": _clock_detail,
    "titleFrame": _title_frame_detail,
    "decoration": _decoration_detail,
    "shape": _shape_detail,
    "viewport": _viewport_detail,
    "filters": _filters_detail,
    "scroll": _scroll_detail,
}


def _detail_body(category: str) -> dict:
    builder = _DETAILS.get(category)
    return builder() if builder else {}


def field_classes() -> dict[str, frozenset[str]]:
    """展示类和绑定类字段。授权核对和能力查阅读同一份分类。"""
    return {
        "presentation": frozenset(
            {
                "title",
                "name",
                "x",
                "y",
                "w",
                "h",
                "zIndex",
                "chartType",
                "appearance",
                "viewport",
                "decorations",
                "showLegend",
                "autoScroll",
                "scrollSeconds",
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
    body = _detail_body(name)
    if not body:
        return {"ok": False, "reason": "unknown-category", "categories": list(_CATEGORIES)}
    return {"ok": True, "category": name, **body}


def kind_fields(kind: str) -> frozenset[str]:
    """该 kind 在编辑器里能写的字段。授权和方案准备读同一份。"""
    body = _detail_body(kind if isinstance(kind, str) else "")
    return frozenset(body.get("fields") or [])


def kind_value_paths(kind: str) -> frozenset[str]:
    body = _detail_body(kind if isinstance(kind, str) else "")
    return frozenset((body.get("values") or {}).keys())


def exclusive_chrome_fields() -> frozenset[str]:
    owned = set()
    for kind in CHROME_KINDS:
        owned.update(kind_fields(kind))
    owned.difference_update({"x", "y", "w", "h", "zIndex"})
    return frozenset(owned)


def kind_field_issue(kind: str, field: str, ident: str = "") -> dict:
    fields = sorted(kind_fields(kind))
    label = ident or kind
    note = f"组件 {label} 的 {kind} 不能写 {field}。合法字段：{', '.join(fields)}。"
    if field == "title" and "content" in fields:
        note += " 标题内容写 content。"
    return _issue(field, fields, "kind-field", note=note)


def illegal_kind_fields(kind: str, item: dict) -> list[str]:
    if kind not in CHROME_KINDS or not isinstance(item, dict):
        return []
    allowed = set(kind_fields(kind)) | _ITEM_META_FIELDS
    return [key for key in item if key not in allowed]


def _issue(field: str, values, detail: str, **extra) -> dict:
    issue = {"field": field, "values": list(values), "detail": detail}
    issue.update(extra)
    return issue


def appearance_issue(config: dict) -> dict | None:
    if not isinstance(config, dict) or "appearance" not in config:
        return None
    appearance = config.get("appearance")
    frame = appearance.get("frame") if isinstance(appearance, dict) else None
    if frame in FRAME_VALUES:
        return None
    return _issue(FRAME_FIELD, FRAME_VALUES, "frame")


def legal_appearance(config: dict) -> dict | None:
    if appearance_issue(config):
        return None
    appearance = config.get("appearance") if isinstance(config, dict) else None
    if not isinstance(appearance, dict):
        return None
    return {"frame": appearance["frame"]}


def title_switch_issue() -> dict:
    return _issue(
        "kind",
        ["titleFrame"],
        "titleFrame",
        preset=list(TITLE_FRAME_PRESETS),
        note="新增标题写画布元素 titleFrame，不要写 decorations.showTitle 或 decorations.title。",
    )


def _align_issue(item: dict) -> dict | None:
    style = item.get("textStyle")
    if not isinstance(style, dict) or "align" not in style:
        return None
    if style.get("align") in TEXT_ALIGNS:
        return None
    return _issue("textStyle.align", TEXT_ALIGNS, "align")


def _preset_absent(item: dict) -> bool:
    if "preset" not in item:
        return True
    preset = item.get("preset")
    if preset is None:
        return True
    return isinstance(preset, str) and not preset.strip()


def apply_title_frame_default(item: dict, *, creating: bool) -> dict:
    """新建标题不写 preset 时与编辑器一样用 hero-1。显式非法值留给校验拒绝。"""
    if creating and _preset_absent(item):
        return {**item, "preset": "hero-1"}
    return item


def _title_frame_issue(item: dict, *, creating: bool) -> dict | None:
    if creating and _preset_absent(item):
        return _align_issue(item)
    preset = item.get("preset")
    if (creating or "preset" in item) and preset not in TITLE_FRAME_PRESETS:
        return _issue("preset", TITLE_FRAME_PRESETS, "preset")
    return _align_issue(item)


def _clock_issue(item: dict) -> dict | None:
    if "format" in item and item.get("format") not in CLOCK_FORMATS:
        return _issue("format", CLOCK_FORMATS, "format")
    return _align_issue(item)


def _decoration_issue(item: dict, *, creating: bool) -> dict | None:
    decoration_type = item.get("decorationType")
    if (creating or "decorationType" in item) and decoration_type not in DECORATION_TYPES:
        return _issue("decorationType", DECORATION_TYPES, "decorationType")
    if decoration_type not in _DECORATION_PRESETS:
        return None
    preset = item.get("preset")
    allowed = _DECORATION_PRESETS[decoration_type]
    if (creating or "preset" in item) and preset not in allowed:
        return _issue("preset", allowed, "preset")
    return None


def _shape_issue(item: dict, *, creating: bool) -> dict | None:
    if (creating or "shape" in item) and item.get("shape") not in SHAPE_KINDS:
        return _issue("shape", SHAPE_KINDS, "shape")
    style = item.get("shapeStyle")
    if isinstance(style, dict) and "gradientDirection" in style and style.get("gradientDirection") not in {"vertical", "horizontal"}:
        return _issue("shapeStyle.gradientDirection", ["vertical", "horizontal"], "gradientDirection")
    return None


def chrome_value_issue(kind: str, item: dict, *, creating: bool) -> dict | None:
    if kind == "titleFrame":
        return _title_frame_issue(item, creating=creating)
    if kind == "clock":
        return _clock_issue(item)
    if kind == "decoration":
        return _decoration_issue(item, creating=creating)
    if kind == "shape":
        return _shape_issue(item, creating=creating)
    if kind == "text":
        return _align_issue(item)
    return None


def _positive_px(raw: dict, key: str, viewport: dict, issues: list) -> None:
    if key not in raw:
        return
    value = raw.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        viewport[key] = value
    else:
        issues.append({"field": f"viewport.{key}", "detail": key, "note": f"{key} 是大于 0 的整数。"})


def _background(raw: dict, viewport: dict, issues: list) -> None:
    if "background" not in raw:
        return
    background = raw.get("background")
    if (
        isinstance(background, dict)
        and background.get("type") == "color"
        and isinstance(background.get("color"), str)
        and background["color"].strip()
    ):
        viewport["background"] = {"type": "color", "color": background["color"]}
        return
    if isinstance(background, dict) and background.get("type") == "preset" and background.get("key") in WALLPAPER_KEYS:
        viewport["background"] = {"type": "preset", "key": background["key"]}
        return
    if (
        isinstance(background, dict)
        and background.get("type") == "image"
        and isinstance(background.get("src"), str)
        and background["src"].startswith("data:image/")
    ):
        viewport["background"] = {"type": "image", "src": background["src"]}
        return
    if isinstance(background, dict) and background.get("type") == "preset":
        issues.append(_issue("viewport.background.key", WALLPAPER_KEYS, "background"))
        return
    issues.append(_issue("viewport.background.type", ["color", "preset", "image"], "background"))


def split_viewport(raw: dict) -> tuple[dict, list[dict]]:
    viewport: dict = {}
    issues: list[dict] = []
    _positive_px(raw, "width", viewport, issues)
    _positive_px(raw, "height", viewport, issues)
    if "theme" in raw:
        if raw.get("theme") in THEMES:
            viewport["theme"] = raw["theme"]
        else:
            issues.append(_issue("viewport.theme", THEMES, "theme"))
    if "adapter" in raw:
        if raw.get("adapter") in ADAPTERS:
            viewport["adapter"] = raw["adapter"]
        else:
            issues.append(_issue("viewport.adapter", ADAPTERS, "adapter"))
    _background(raw, viewport, issues)
    return viewport, issues
