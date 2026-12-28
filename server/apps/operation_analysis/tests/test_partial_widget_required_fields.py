"""已有组件局部修改时，没提交的原必填配置不能当成缺失。"""

from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal

TABLE_ID = "table-1"
TABLE_NAME = "模型实例明细"
TABLE_SOURCE = 193
OTHER_SOURCE = 194


def _table_brief(source_id=TABLE_SOURCE, name="模型实例明细源"):
    return brief_from_source(
        {
            "id": source_id,
            "name": name,
            "chart_type": ["table", "eventTable", "single"],
            "field_schema": [
                {"key": "name", "title": "名称", "value_type": "string"},
                {"key": "count", "title": "数量", "value_type": "number"},
            ],
            "params": [],
        }
    )


def _single_brief():
    return brief_from_source(
        {
            "id": 1,
            "name": "总数",
            "chart_type": ["single", "gauge"],
            "field_schema": [{"key": "value", "title": "值", "value_type": "number"}],
            "params": [],
        }
    )


def _screen_canvas():
    return {
        "screenId": 47,
        "mode": "edit",
        "items": [
            {
                "id": TABLE_ID,
                "kind": "widget",
                "name": TABLE_NAME,
                "chartType": "table",
                "dataSource": TABLE_SOURCE,
            }
        ],
    }


def _dashboard_canvas():
    return {"widgets": [{"i": TABLE_ID, "name": TABLE_NAME, "chartType": "table", "dataSource": TABLE_SOURCE}]}


def _screen_item(value_config, **extra):
    item = {"id": TABLE_ID, "kind": "widget", "chartType": "table", "valueConfig": value_config}
    item.update(extra)
    return {"schemaVersion": "1.0", "items": [item]}


def _dashboard_item(value_config, **extra):
    item = {"i": TABLE_ID, "valueConfig": value_config}
    item.update(extra)
    return {"schemaVersion": "1.0", "layout": [item]}


def _missing(prepared):
    pending = prepared.get("pending") or []
    skipped = prepared.get("skipped") or []
    blobs = pending + [entry.get("pending") or [entry] for entry in skipped if isinstance(entry, dict)]
    missing = []
    for blob in blobs:
        if isinstance(blob, list):
            for item in blob:
                if isinstance(item, dict):
                    missing.extend(item.get("missing") or [])
        elif isinstance(blob, dict):
            missing.extend(blob.get("missing") or [])
    return missing


def test_existing_table_title_change_with_repeated_source_keeps_omitted_columns():
    prepared = prepare_screen_proposal(
        _screen_item({"chartType": "table", "dataSource": TABLE_SOURCE}, title="实例明细"),
        [_table_brief()],
        canvas=_screen_canvas(),
        utterance="把模型实例明细的标题改成实例明细。",
    )
    assert prepared["ok"] is True, prepared
    assert prepared.get("skipped") in (None, [])
    written = prepared["proposal"]["items"][0]
    assert written["title"] == "实例明细"
    assert "tableConfig" not in (written.get("valueConfig") or {})


def test_existing_table_scroll_change_with_repeated_source_keeps_omitted_columns():
    opened = prepare_screen_proposal(
        _screen_item({"chartType": "table", "dataSource": TABLE_SOURCE, "autoScroll": True}),
        [_table_brief()],
        canvas=_screen_canvas(),
        utterance="给模型实例明细开启自动滚动。",
    )
    closed = prepare_screen_proposal(
        _screen_item({"chartType": "table", "dataSource": TABLE_SOURCE, "autoScroll": False}),
        [_table_brief()],
        canvas=_screen_canvas(),
        utterance="关闭模型实例明细的自动滚动。",
    )
    assert opened["ok"] is True, opened
    assert opened.get("skipped") in (None, [])
    assert opened["proposal"]["items"][0]["valueConfig"]["autoScroll"] is True
    assert "tableConfig" not in opened["proposal"]["items"][0]["valueConfig"]
    assert closed["ok"] is True, closed
    assert closed.get("skipped") in (None, [])
    assert closed["proposal"]["items"][0]["valueConfig"]["autoScroll"] is False
    assert "tableConfig" not in closed["proposal"]["items"][0]["valueConfig"]


def test_existing_dashboard_table_title_change_with_repeated_source_succeeds():
    prepared = prepare_dashboard_proposal(
        _dashboard_item({"chartType": "table", "dataSource": TABLE_SOURCE}, name="实例明细"),
        [_table_brief()],
        canvas=_dashboard_canvas(),
        utterance="把模型实例明细的标题改成实例明细。",
    )
    assert prepared["ok"] is True, prepared
    written = prepared["proposal"]["layout"][0]
    assert written["name"] == "实例明细"
    assert "tableConfig" not in written["valueConfig"]


def test_existing_single_title_change_with_repeated_source_keeps_omitted_fields():
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "total", "name": "新总数", "valueConfig": {"chartType": "single", "dataSource": 1}}],
        },
        [_single_brief()],
        canvas={"widgets": [{"i": "total", "name": "总数", "chartType": "single", "dataSource": 1}]},
        utterance="把总数的标题改成新总数。",
    )
    assert prepared["ok"] is True, prepared
    assert "selectedFields" not in prepared["proposal"]["layout"][0]["valueConfig"]


def test_new_table_without_columns_still_fails():
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "new-table", "valueConfig": {"chartType": "table", "dataSource": TABLE_SOURCE}}]},
        [_table_brief()],
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "tableConfig.columns" in prepared["pending"][0]["missing"]


def test_existing_table_source_change_without_columns_still_fails():
    screen = prepare_screen_proposal(
        _screen_item({"chartType": "table", "dataSource": OTHER_SOURCE}),
        [_table_brief(), _table_brief(OTHER_SOURCE, "另一明细源")],
        canvas=_screen_canvas(),
        utterance="把模型实例明细换成另一数据源。",
    )
    dashboard = prepare_dashboard_proposal(
        _dashboard_item({"chartType": "table", "dataSource": OTHER_SOURCE}),
        [_table_brief(), _table_brief(OTHER_SOURCE, "另一明细源")],
        canvas=_dashboard_canvas(),
        utterance="把模型实例明细换成另一数据源。",
    )
    assert screen["proposal"]["items"] == []
    assert "tableConfig.columns" in _missing(screen)
    assert dashboard["ok"] is False
    assert dashboard["reason"] == "incomplete_widget"
    assert "tableConfig.columns" in dashboard["pending"][0]["missing"]


def test_existing_table_chart_change_without_required_fields_still_fails():
    prepared = prepare_dashboard_proposal(
        _dashboard_item({"chartType": "single", "dataSource": TABLE_SOURCE}),
        [_table_brief()],
        canvas=_dashboard_canvas(),
        utterance="把模型实例明细改成指标卡。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "selectedFields" in prepared["pending"][0]["missing"]


def test_submitted_empty_table_columns_still_fail():
    prepared = prepare_dashboard_proposal(
        _dashboard_item({"chartType": "table", "dataSource": TABLE_SOURCE, "tableConfig": {"columns": []}}),
        [_table_brief()],
        canvas=_dashboard_canvas(),
        utterance="清空模型实例明细的列。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "tableConfig.columns" in prepared["pending"][0]["missing"]


def test_submitted_illegal_table_columns_still_fail():
    prepared = prepare_dashboard_proposal(
        _dashboard_item(
            {
                "chartType": "table",
                "dataSource": TABLE_SOURCE,
                "tableConfig": {"columns": [{"key": "not_a_field", "title": "非法", "visible": True, "order": 0}]},
            }
        ),
        [_table_brief()],
        canvas=_dashboard_canvas(),
        utterance="改模型实例明细的列。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "unknown_field"


def _composed_briefs():
    return [
        brief_from_source(
            {
                "id": 1,
                "name": "请求",
                "chart_type": ["line", "bar"],
                "field_schema": [
                    {"key": "day", "title": "日", "value_type": "string"},
                    {"key": "requests", "title": "请求", "value_type": "number"},
                ],
                "params": [],
            }
        ),
        brief_from_source(
            {
                "id": 2,
                "name": "错误",
                "chart_type": ["line", "bar"],
                "field_schema": [
                    {"key": "day", "title": "日", "value_type": "string"},
                    {"key": "errors", "title": "错误", "value_type": "number"},
                ],
                "params": [],
            }
        ),
    ]


def _composed_canvas():
    return {
        "widgets": [
            {
                "i": "combo",
                "name": "合成",
                "chartType": "composedLineBar",
                "sources": [{"dataSource": 1}, {"dataSource": 2}],
            }
        ]
    }


def test_existing_composed_title_change_keeps_omitted_sources():
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "combo", "name": "新合成", "valueConfig": {"chartType": "composedLineBar"}}],
        },
        _composed_briefs(),
        canvas=_composed_canvas(),
        utterance="把合成图标题改成新合成。",
    )
    assert prepared["ok"] is True, prepared
    written = prepared["proposal"]["layout"][0]
    assert written["name"] == "新合成"
    assert "sources" not in written["valueConfig"]


def test_existing_composed_repeated_original_sources_keeps_omitted_mapping():
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "combo",
                    "name": "新合成",
                    "valueConfig": {"chartType": "composedLineBar", "sources": [{"dataSource": 1}, {"dataSource": 2}]},
                }
            ],
        },
        _composed_briefs(),
        canvas=_composed_canvas(),
        utterance="把合成图标题改成新合成。",
    )
    assert prepared["ok"] is True, prepared
    written = prepared["proposal"]["layout"][0]
    assert written["name"] == "新合成"
    assert "sources" not in written["valueConfig"]


def test_new_composed_without_sources_still_fails():
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "new-combo", "valueConfig": {"chartType": "composedLineBar"}}]},
        _composed_briefs(),
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "sources" in prepared["pending"][0]["missing"]


def test_existing_composed_source_change_without_mapping_still_fails():
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "combo",
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [{"dataSource": 1}, {"dataSource": 3}],
                    },
                }
            ],
        },
        [
            *_composed_briefs(),
            brief_from_source(
                {
                    "id": 3,
                    "name": "延迟",
                    "chart_type": ["line", "bar"],
                    "field_schema": [
                        {"key": "day", "title": "日", "value_type": "string"},
                        {"key": "latency", "title": "延迟", "value_type": "number"},
                    ],
                    "params": [],
                }
            ),
        ],
        canvas=_composed_canvas(),
        utterance="把合成图的柱状数据源换成延迟。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"


def _line_brief():
    return brief_from_source(
        {
            "id": 1,
            "name": "趋势",
            "chart_type": ["line", "bar"],
            "field_schema": [
                {"key": "day", "title": "日", "value_type": "string"},
                {"key": "requests", "title": "请求", "value_type": "number"},
                {"key": "errors", "title": "错误", "value_type": "number"},
                {"key": "region", "title": "区域", "value_type": "string"},
            ],
            "params": [],
        }
    )


def _line_canvas():
    return {"widgets": [{"i": "trend", "name": "趋势", "chartType": "line", "dataSource": 1, "dimensionField": "day", "valueField": "requests"}]}


def test_existing_line_submitted_series_conflict_still_fails():
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "trend",
                    "valueConfig": {
                        "chartType": "line",
                        "dataSource": 1,
                        "dimensionField": "day",
                        "valueFields": ["requests", "errors"],
                        "seriesField": "region",
                    },
                }
            ],
        },
        [_line_brief()],
        canvas=_line_canvas(),
        utterance="给趋势加上冲突的系列字段。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "series_conflict" in prepared["pending"][0]["missing"]


def test_existing_line_submitted_overlay_series_conflict_still_fails():
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "trend",
                    "valueConfig": {
                        "chartType": "line",
                        "dataSource": 1,
                        "overlayFields": ["requests", "errors"],
                        "overlaySeriesField": "region",
                    },
                }
            ],
        },
        [_line_brief()],
        canvas=_line_canvas(),
        utterance="给趋势加上冲突的叠加系列。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "overlay_series_conflict" in prepared["pending"][0]["missing"]


def test_existing_composed_repeated_sources_keep_submitted_params():
    briefs = [
        brief_from_source(
            {
                "id": 1,
                "name": "请求",
                "chart_type": ["line", "bar"],
                "field_schema": [
                    {"key": "day", "title": "日", "value_type": "string"},
                    {"key": "requests", "title": "请求", "value_type": "number"},
                ],
                "params": [{"name": "limit", "alias_name": "条数", "type": "number", "required": False, "filterType": "params"}],
            }
        ),
        brief_from_source(
            {
                "id": 2,
                "name": "错误",
                "chart_type": ["line", "bar"],
                "field_schema": [
                    {"key": "day", "title": "日", "value_type": "string"},
                    {"key": "errors", "title": "错误", "value_type": "number"},
                ],
                "params": [{"name": "limit", "alias_name": "条数", "type": "number", "required": False, "filterType": "params"}],
            }
        ),
    ]
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "combo",
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {"dataSource": 1, "dataSourceParams": [{"name": "limit", "value": 10}]},
                            {"dataSource": 2},
                        ],
                    },
                }
            ],
        },
        briefs,
        canvas=_composed_canvas(),
        utterance="把合成图第一条的条数改成 10。",
    )
    assert prepared["ok"] is True, prepared
    sources = prepared["proposal"]["layout"][0]["valueConfig"]["sources"]
    assert sources[0]["dataSourceParams"][0]["value"] == 10
    assert "dimensionField" not in sources[0]


def test_existing_table_chart_change_to_composed_without_sources_still_fails():
    prepared = prepare_dashboard_proposal(
        _dashboard_item({"chartType": "composedLineBar"}),
        [_table_brief(), *_composed_briefs()],
        canvas=_dashboard_canvas(),
        utterance="把模型实例明细改成合成图。",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "incomplete_widget"
    assert "sources" in prepared["pending"][0]["missing"]
