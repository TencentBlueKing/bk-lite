from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal


def _proposal(layout, **extra):
    return {"schemaVersion": "1.0", "layout": layout, **extra}


def _trend(source_id, name="趋势"):
    return {
        "id": source_id,
        "name": name,
        "chart_type": ["line", "bar"],
        "fields": [
            {"name": "day", "type": "string"},
            {"name": "region", "type": "string"},
            {"name": "requests", "type": "number"},
            {"name": "errors", "type": "number"},
        ],
        "params": [],
    }


def _single(source_id=1):
    return {
        "id": source_id,
        "name": "总数",
        "chart_type": ["single", "gauge"],
        "fields": [{"name": "value", "type": "number"}, {"name": "ts", "type": "time"}],
        "params": [],
    }


def test_explicit_height_above_twenty_is_kept():
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "trend",
                    "x": 0,
                    "y": 0,
                    "w": 24,
                    "h": 40,
                    "valueConfig": {"chartType": "line", "dataSource": 1, "dimensionField": "day", "valueField": "requests"},
                }
            ]
        ),
        [_trend(1)],
    )
    assert prepared["ok"] is True
    item = prepared["proposal"]["layout"][0]
    assert item["h"] == 40
    assert item["w"] == 24


def test_composed_line_bar_accepts_two_sources_and_rejects_editor_violations():
    briefs = [_trend(1, "请求"), _trend(2, "错误")]
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "mix",
                    "name": "请求与错误",
                    "x": 0,
                    "y": 0,
                    "w": 16,
                    "h": 6,
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {"chartType": "line", "dataSource": 1, "dimensionField": "day", "valueField": "requests"},
                            {"chartType": "bar", "dataSource": 2, "dimensionField": "day", "valueField": "errors"},
                        ],
                    },
                }
            ]
        ),
        briefs,
    )

    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    config = widget["valueConfig"]
    assert config["chartType"] == "composedLineBar"
    assert "dataSource" not in config
    assert [source["chartType"] for source in config["sources"]] == ["line", "bar"]
    assert config["sources"][0]["dataSource"] == 1
    assert config["sources"][1]["x"] == 0
    assert config["sources"][1]["y"] == 6
    assert config["sources"][1]["w"] == 16

    beside = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "mix",
                    "x": 0,
                    "y": 0,
                    "w": 8,
                    "h": 6,
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {"chartType": "line", "dataSource": 1, "dimensionField": "day", "valueField": "requests"},
                            {"chartType": "bar", "dataSource": 2, "dimensionField": "day", "valueField": "errors"},
                        ],
                    },
                }
            ]
        ),
        briefs,
    )
    assert beside["proposal"]["layout"][0]["valueConfig"]["sources"][1]["x"] == 8
    assert beside["proposal"]["layout"][0]["valueConfig"]["sources"][1]["y"] == 0
    assert "_geometryDefault" not in config["sources"][0]

    nested = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {"chartType": "composedLineBar", "dataSource": 1},
                            {"chartType": "bar", "dataSource": 2, "dimensionField": "day", "valueField": "errors"},
                        ],
                    }
                }
            ]
        ),
        briefs,
    )
    assert nested["ok"] is False
    assert nested["reason"] == "incomplete_widget"

    partial = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {"chartType": "line", "dataSource": 1, "dimensionField": "day"},
                            {"chartType": "bar", "dataSource": 2, "dimensionField": "day", "valueField": "errors"},
                        ],
                    }
                }
            ]
        ),
        briefs,
    )
    assert partial["reason"] == "incomplete_widget"
    assert partial["pending"][0]["missing"] == ["mapping"]

    conflict = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {
                                "chartType": "line",
                                "dataSource": 1,
                                "dimensionField": "day",
                                "valueFields": ["requests", "errors"],
                                "seriesField": "region",
                            },
                            {"chartType": "bar", "dataSource": 2, "dimensionField": "day", "valueField": "errors"},
                        ],
                    }
                }
            ]
        ),
        briefs,
    )
    assert conflict["reason"] == "incomplete_widget"
    assert conflict["pending"][0]["missing"] == ["series_conflict"]

    unknown = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "message", "dataSource": 1}}]),
        briefs,
    )
    assert unknown["reason"] == "chart_type"

    scene = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "networkStatusTopology"}}]),
        briefs,
    )
    assert scene["reason"] == "chart_type"


def test_removed_stub_is_not_packed_and_new_cards_use_24_columns():
    briefs = [_single(1), _single(2), _single(3)]
    removed = prepare_dashboard_proposal(
        _proposal(
            [
                {"i": "old-card", "removed": True},
                {"valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            ]
        ),
        briefs,
    )
    assert removed["ok"] is True
    stub = removed["proposal"]["layout"][-1]
    assert stub == {"i": "old-card", "removed": True}
    fresh = removed["proposal"]["layout"][0]
    assert "x" not in fresh
    assert "w" not in fresh
    assert "h" not in fresh

    packed = prepare_dashboard_proposal(
        _proposal(
            [
                {"valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
                {"valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["value"]}},
                {"valueConfig": {"chartType": "single", "dataSource": 3, "selectedFields": ["value"]}},
            ]
        ),
        briefs,
    )
    assert all("x" not in item and "w" not in item for item in packed["proposal"]["layout"])

    kept = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "narrow",
                    "x": 0,
                    "y": 0,
                    "w": 4,
                    "h": 3,
                    "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]},
                }
            ]
        ),
        briefs,
    )
    assert kept["proposal"]["layout"][0]["w"] == 4
    assert kept["proposal"]["layout"][0]["x"] == 0


def test_editor_field_rules_reject_empty_scalar_and_incomplete_charts():
    single = _single()
    empty = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": []}}]),
        [single],
    )
    assert empty["ok"] is False
    assert empty["reason"] == "incomplete_widget"
    assert "selectedFields" in empty["pending"][0]["missing"]

    counted = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "gauge",
                        "dataSource": 1,
                        "scalarCalc": {"method": "count"},
                        "gaugeShape": "semicircle",
                    }
                }
            ]
        ),
        [single],
    )
    assert counted["ok"] is True
    assert counted["proposal"]["layout"][0]["valueConfig"]["scalarCalc"]["method"] == "count"

    inverted = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "gauge",
                        "dataSource": 1,
                        "scalarCalc": {"method": "count"},
                        "gaugeMin": 80,
                        "gaugeMax": 80,
                    }
                }
            ]
        ),
        [single],
    )
    assert inverted["reason"] == "incomplete_widget"
    assert "gaugeMax" in inverted["pending"][0]["missing"]

    latest = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "single", "dataSource": 1, "scalarCalc": {"method": "latest"}}}]),
        [single],
    )
    assert latest["reason"] == "incomplete_widget"
    assert "scalarCalc.timeField" in latest["pending"][0]["missing"]

    pie = {
        "id": 9,
        "name": "分布",
        "chart_type": ["pie"],
        "fields": [{"name": "name", "type": "string"}, {"name": "count", "type": "number"}],
        "params": [],
    }
    half = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "pie", "dataSource": 9, "dimensionField": "name"}}]),
        [{**pie, "fields": [{"name": "name", "type": "string"}]}],
    )
    assert half["reason"] == "incomplete_widget"
    assert "pie" in half["pending"][0]["missing"]
    one_scalar = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "pie",
                        "dataSource": 9,
                        "pieScalarFields": [{"field": "count"}],
                    }
                }
            ]
        ),
        [pie],
    )
    assert one_scalar["reason"] == "incomplete_widget"

    table = {
        "id": 10,
        "name": "明细",
        "chart_type": ["table", "eventTable"],
        "fields": [{"name": "name", "type": "string"}],
        "params": [],
    }
    columns = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "table", "dataSource": 10, "selectedFields": ["name"]}}]),
        [table],
    )
    assert columns["reason"] == "incomplete_widget"
    assert "tableConfig.columns" in columns["pending"][0]["missing"]

    event = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "eventTable",
                        "dataSource": 10,
                        "tableConfig": {
                            "columns": [
                                {
                                    "key": "name",
                                    "cellType": "badge",
                                    "valueMappings": [{"value": "a"}],
                                    "cellThresholdColors": [{"color": "red"}],
                                }
                            ]
                        },
                    }
                }
            ]
        ),
        [table],
    )
    assert event["ok"] is True
    column = event["proposal"]["layout"][0]["valueConfig"]["tableConfig"]["columns"][0]
    assert column["key"] == "name"
    assert "cellType" not in column
    assert "valueMappings" not in column

    line = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "line",
                        "dataSource": 1,
                        "dimensionField": "day",
                        "valueFields": ["requests", "errors"],
                        "seriesField": "region",
                    }
                }
            ]
        ),
        [_trend(1)],
    )
    assert line["reason"] == "incomplete_widget"

    empty_line = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "line", "dataSource": 1}}]),
        [_trend(1)],
    )
    assert empty_line["ok"] is True


def test_timeline_radar_card_node_and_topology_follow_the_editor():
    timeline_source = {
        "id": 11,
        "name": "事件",
        "chart_type": ["eventTimeline"],
        "fields": [{"name": "ts", "type": "time"}, {"name": "title", "type": "string"}, {"name": "detail", "type": "string"}],
        "params": [],
    }
    timeline = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "eventTimeline",
                        "dataSource": 11,
                        "eventTimeline": {"timeField": "ts", "titleField": "title", "descriptionField": "detail"},
                    }
                }
            ]
        ),
        [timeline_source],
    )
    assert timeline["ok"] is True
    assert timeline["proposal"]["layout"][0]["valueConfig"]["eventTimeline"]["sortOrder"] == "desc"

    missing_title = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "eventTimeline", "dataSource": 11, "eventTimeline": {"timeField": "ts"}}}]),
        [timeline_source],
    )
    assert missing_title["reason"] == "incomplete_widget"

    radar_source = {
        "id": 12,
        "name": "雷达",
        "chart_type": ["radar"],
        "fields": [{"name": "metric", "type": "string"}, {"name": "score", "type": "number"}],
        "params": [],
    }
    radar = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "radar",
                        "dataSource": 12,
                        "radar": {"indicators": [{"key": "cpu", "name": "CPU"}], "min": 0, "max": 100},
                    }
                }
            ]
        ),
        [radar_source],
    )
    assert radar["ok"] is True
    assert radar["proposal"]["layout"][0]["valueConfig"]["radar"]["indicators"][0]["key"] == "cpu"
    range_only = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "radar", "dataSource": 12, "radar": {"max": 80}}}]),
        [radar_source],
    )
    assert range_only["ok"] is True
    empty_indicators = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "radar", "dataSource": 12, "radar": {"indicators": []}}}]),
        [radar_source],
    )
    assert empty_indicators["ok"] is True
    assert empty_indicators["proposal"]["layout"] == []
    assert empty_indicators["skipped"][0]["reason"] == "radar-required"

    bad_range = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "radar",
                        "dataSource": 12,
                        "radar": {"arrayNameField": "metric", "arrayValueField": "score", "min": 10, "max": 10},
                    }
                }
            ]
        ),
        [radar_source],
    )
    assert bad_range["reason"] == "incomplete_widget"

    card_source = {
        "id": 13,
        "name": "卡片",
        "chart_type": ["cardList"],
        "fields": [{"name": "title", "type": "string"}, {"name": "owner", "type": "string"}],
        "params": [],
    }
    omitted_title = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "cardList", "dataSource": 13, "cardList": {"descriptionField": "owner"}}}]),
        [card_source],
    )
    assert omitted_title["ok"] is True
    missing_card = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "cardList", "dataSource": 13, "cardList": {"titleField": ""}}}]),
        [card_source],
    )
    assert missing_card["ok"] is True
    assert missing_card["proposal"]["layout"] == []
    assert missing_card["skipped"][0]["reason"] == "card-title-required"
    card = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "cardList",
                        "dataSource": 13,
                        "cardList": {"titleField": "title", "descriptionField": "owner"},
                    }
                }
            ]
        ),
        [card_source],
    )
    assert card["ok"] is True

    graph_source = {
        "id": 14,
        "name": "关系",
        "chart_type": ["nodeGraph"],
        "fields": [
            {"name": "src", "type": "string"},
            {"name": "dst", "type": "string"},
            {"name": "bytes", "type": "number"},
            {"name": "port", "type": "number"},
        ],
        "params": [],
    }
    service = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "nodeGraph",
                        "dataSource": 14,
                        "nodeGraphIdentityMode": "service",
                        "nodeGraphSourceField": "src",
                        "nodeGraphTargetField": "dst",
                        "nodeGraphValueField": "bytes",
                    }
                }
            ]
        ),
        [graph_source],
    )
    assert service["reason"] == "incomplete_widget"
    ip_graph = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "nodeGraph",
                        "dataSource": 14,
                        "nodeGraphSourceField": "src",
                        "nodeGraphTargetField": "dst",
                        "nodeGraphValueField": "bytes",
                    }
                }
            ]
        ),
        [graph_source],
    )
    assert ip_graph["ok"] is True
    assert ip_graph["proposal"]["layout"][0]["valueConfig"]["nodeGraphIdentityMode"] == "ip"

    topology = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "topologyMap", "dataSource": 15}}]),
        [{"id": 15, "name": "拓扑", "chart_type": ["topologyMap"], "fields": [], "params": []}],
    )
    assert topology["ok"] is True
    assert topology["proposal"]["layout"][0]["valueConfig"]["chartType"] == "topologyMap"

    multi = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "multiValue", "dataSource": 16}}]),
        [{"id": 16, "name": "多值", "chart_type": ["multiValue"], "fields": [], "params": []}],
    )
    assert multi["reason"] == "incomplete_widget"


def test_editor_required_roles_preserve_missing_order_and_mode_priority():
    cases = [
        (
            "eventTimeline",
            {"eventTimeline": {"sortOrder": "sideways"}},
            ["eventTimeline.timeField", "eventTimeline.titleField", "eventTimeline.sortOrder"],
        ),
        (
            "nodeGraph",
            {"nodeGraphIdentityMode": "unknown"},
            ["nodeGraphIdentityMode", "nodeGraphSourceField", "nodeGraphTargetField", "nodeGraphValueField"],
        ),
        (
            "multiValue",
            {},
            ["multiValue"],
        ),
    ]
    for chart_type, fields, expected in cases:
        source = {"id": 20, "name": "来源", "chart_type": [chart_type], "fields": [], "params": []}
        result = prepare_dashboard_proposal(
            _proposal([{"valueConfig": {"chartType": chart_type, "dataSource": 20, **fields}}]),
            [source],
        )
        assert result["reason"] == "incomplete_widget"
        assert result["pending"][0]["missing"] == expected

    unknown = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "eventTimeline", "dataSource": 20, "eventTimeline": {"timeField": "missing"}}}]),
        [{"id": 20, "name": "事件", "chart_type": ["eventTimeline"], "fields": [{"name": "ts", "type": "time"}], "params": []}],
    )
    assert unknown["reason"] == "unknown_field"
    assert unknown["pending"][0]["fields"] == ["missing"]


def test_omitted_filters_stay_absent_and_groups_pass_through():
    brief = _single()
    omitted = prepare_dashboard_proposal(
        _proposal([{"i": "card", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}}]),
        [brief],
    )
    assert omitted["ok"] is True
    assert "filters" not in omitted["proposal"]
    assert "groups" not in omitted["proposal"]
    assert "otherConfig" not in omitted["proposal"]

    cleared = prepare_dashboard_proposal(
        _proposal(
            [{"i": "card", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}}],
            filters=[],
        ),
        [brief],
    )
    assert "filters" not in cleared["proposal"]

    grouped = prepare_dashboard_proposal(
        _proposal(
            [
                {"i": "group-1", "type": "group", "name": "旧组", "x": 0, "y": 0, "w": 24, "h": 2},
                {
                    "i": "card",
                    "groupId": "group-1",
                    "x": 0,
                    "y": 2,
                    "w": 8,
                    "h": 3,
                    "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]},
                },
            ],
            groups=[{"i": "group-2", "name": "新组"}],
        ),
        [brief],
    )
    assert grouped["ok"] is True
    assert grouped["proposal"]["layout"][0]["groupId"] == "group-1"
    assert {item["i"] for item in grouped["proposal"]["groups"]} == {"group-2", "group-1"}

    invalid = prepare_dashboard_proposal(
        _proposal(
            [{"valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}}],
            groups="group-1",
        ),
        [brief],
    )
    assert invalid["reason"] == "group"


def test_data_variables_are_checked_and_declared_switch_does_not_cover_a_written_input():
    brief = {
        "id": 1,
        "name": "总数",
        "chart_type": ["single"],
        "fields": [{"name": "value", "type": "number"}],
        "params": [
            {
                "name": "organization",
                "inputConfig": {"control": "select", "componentSwitch": {"enabled": True}},
            }
        ],
    }
    written = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 1,
                        "selectedFields": ["value"],
                        "dataSourceParams": [{"name": "organization", "value": "org-1", "inputConfig": {"control": "input"}}],
                    }
                }
            ],
            otherConfig={
                "displayMode": "compact",
                "dataVariables": [
                    {
                        "id": "host_count",
                        "name": "主机数",
                        "dataSourceId": 1,
                        "valueField": "value",
                        "params": {"organization": "org-1"},
                        "filterBindings": {"organization": True},
                        "paramInputs": {"organization": {"mode": "fixed"}},
                    }
                ],
            },
            refreshInterval=60000,
        ),
        [brief],
    )
    assert written["ok"] is True
    assert written["proposal"]["otherConfig"]["displayMode"] == "compact"
    assert written["proposal"]["otherConfig"]["dataVariables"][0]["valueField"] == "value"
    assert written["proposal"]["refreshInterval"] == 60000
    param = written["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]
    assert param["inputConfig"] == {"control": "input"}
    assert "componentSwitch" not in param["inputConfig"]

    unknown = prepare_dashboard_proposal(
        _proposal(
            [{"valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}}],
            otherConfig={"dataVariables": [{"id": "bad", "dataSourceId": 1, "valueField": "missing"}]},
        ),
        [brief],
    )
    assert unknown["ok"] is False
    assert unknown["reason"] == "data_variable"


def _line(overlay):
    return {
        "i": "trend",
        "name": "趋势",
        "valueConfig": {
            "chartType": "line",
            "dataSource": 1,
            "dimensionField": "day",
            "valueField": "requests",
            **overlay,
        },
    }


def test_line_bar_overlay_follows_the_editor():
    briefs = [_trend(1)]
    saved = prepare_dashboard_proposal(
        _proposal(
            [
                _line(
                    {
                        "overlayFields": ["requests", "errors"],
                        "overlayRightAxis": True,
                        "overlayUnit": "次",
                        "overlayUnitId": "count",
                        "overlayConversionFactor": 1,
                        "overlayDecimalPlaces": 0,
                        "displayLimit": 5,
                        "sortByValue": True,
                        "stackBars": True,
                    }
                )
            ]
        ),
        briefs,
    )
    assert saved["ok"] is True
    config = saved["proposal"]["layout"][0]["valueConfig"]
    assert config["chartType"] == "line"
    assert config["overlayFields"] == ["requests", "errors"]
    assert config["overlayRightAxis"] is True
    assert config["overlayUnit"] == "次"
    assert config["displayLimit"] == 5
    assert config["stackBars"] is True
    assert "overlaySeriesField" not in config

    closed = prepare_dashboard_proposal(
        _proposal([_line({"overlayFields": ["errors"], "overlayRightAxis": False, "overlayUnit": "次"})]),
        briefs,
    )
    assert closed["ok"] is True
    closed_config = closed["proposal"]["layout"][0]["valueConfig"]
    assert closed_config["overlayFields"] == ["errors"]
    assert closed_config["overlayRightAxis"] is False
    assert "overlayUnit" not in closed_config

    axis_only = prepare_dashboard_proposal(
        _proposal([_line({"overlayRightAxis": False, "overlayUnit": "次"})]),
        briefs,
    )
    assert axis_only["ok"] is True
    axis_config = axis_only["proposal"]["layout"][0]["valueConfig"]
    assert axis_config["overlayRightAxis"] is False
    assert "overlayUnit" not in axis_config
    assert "overlayFields" not in axis_config

    cleared = prepare_dashboard_proposal(_proposal([_line({"overlayFields": []})]), briefs)
    assert cleared["ok"] is True
    assert cleared["proposal"]["layout"][0]["valueConfig"]["overlayFields"] == []

    partial = prepare_dashboard_proposal(
        _proposal([_line({"overlayRightAxis": True, "overlayUnit": "次"})]),
        briefs,
    )
    assert partial["ok"] is True
    partial_config = partial["proposal"]["layout"][0]["valueConfig"]
    assert "overlayFields" not in partial_config
    assert partial_config["overlayRightAxis"] is True
    assert partial_config["overlayUnit"] == "次"

    bare = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "bar", "dataSource": 1, "dimensionField": "day", "valueField": "requests"}}]),
        briefs,
    )
    assert bare["ok"] is True
    assert "overlayFields" not in bare["proposal"]["layout"][0]["valueConfig"]

    missing_main = prepare_dashboard_proposal(
        _proposal([{"valueConfig": {"chartType": "line", "dataSource": 1, "overlayFields": ["errors"]}}]),
        briefs,
    )
    assert missing_main["ok"] is False
    assert missing_main["reason"] == "incomplete_widget"
    assert "mapping" in missing_main["pending"][0]["missing"]

    conflict = prepare_dashboard_proposal(
        _proposal([_line({"overlayFields": ["errors", "requests"], "overlaySeriesField": "region"})]),
        briefs,
    )
    assert conflict["ok"] is False
    assert conflict["reason"] == "incomplete_widget"
    assert conflict["pending"][0]["missing"] == ["overlay_series_conflict"]

    cleared_series = prepare_dashboard_proposal(
        _proposal([_line({"overlayFields": ["errors", "requests"], "overlaySeriesField": ""})]),
        briefs,
    )
    assert cleared_series["ok"] is True
    cleared_config = cleared_series["proposal"]["layout"][0]["valueConfig"]
    assert cleared_config["overlayFields"] == ["errors", "requests"]
    assert cleared_config["overlaySeriesField"] == ""

    colliding = prepare_dashboard_proposal(
        _proposal([_line({"overlayFields": ["errors", "requests"], "overlaySeriesField": "day"})]),
        briefs,
    )
    assert colliding["ok"] is True
    assert "overlaySeriesField" not in colliding["proposal"]["layout"][0]["valueConfig"]

    missing_series = prepare_dashboard_proposal(
        _proposal([_line({"overlayFields": ["errors", "requests"], "overlaySeriesField": None})]),
        briefs,
    )
    assert missing_series["ok"] is True
    assert "overlaySeriesField" not in missing_series["proposal"]["layout"][0]["valueConfig"]

    unknown = prepare_dashboard_proposal(_proposal([_line({"overlayFields": ["missing"]})]), briefs)
    assert unknown["ok"] is False
    assert unknown["reason"] == "unknown_field"

    pie = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "pie",
                        "dataSource": 1,
                        "dimensionField": "day",
                        "valueField": "requests",
                        "overlayFields": ["errors"],
                    }
                }
            ]
        ),
        [{**briefs[0], "chart_type": ["line", "bar", "pie"]}],
    )
    assert pie["ok"] is False
    assert pie["reason"] == "incomplete_widget"
    assert pie["pending"][0]["missing"] == ["overlay"]

    composed = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {
                                "chartType": "line",
                                "dataSource": 1,
                                "dimensionField": "day",
                                "valueField": "requests",
                                "overlayFields": ["errors"],
                            },
                            {"chartType": "bar", "dataSource": 1, "dimensionField": "day", "valueField": "errors"},
                        ],
                    }
                }
            ]
        ),
        briefs,
    )
    assert composed["ok"] is False
    assert composed["reason"] == "incomplete_widget"
    assert composed["pending"][0]["missing"] == ["overlay"]


def test_one_incomplete_radar_does_not_drop_the_rest_or_delete_filters():
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "radar-new",
                    "name": "新雷达",
                    "valueConfig": {"chartType": "radar", "dataSource": 12, "radar": {"indicators": []}},
                },
                {"i": "total", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            ],
            filters=[
                {"id": "region__string", "key": "region", "name": "区域", "removed": True},
                {"id": "org__string", "key": "organization", "name": "组织", "enabled": False},
            ],
        ),
        [
            {
                "id": 12,
                "name": "雷达",
                "chart_type": ["radar"],
                "fields": [{"name": "metric", "type": "string"}, {"name": "score", "type": "number"}],
                "params": [],
            },
            _single(),
        ],
    )
    assert prepared["ok"] is True
    assert [item["i"] for item in prepared["proposal"]["layout"]] == ["total"]
    assert prepared["skipped"][0]["reason"] == "radar-required"
    assert prepared["skipped"][0]["name"] == "新雷达"
    assert prepared["proposal"]["filters"] == [{"id": "org__string", "key": "organization", "name": "组织", "enabled": False}]
    assert any(item["reason"] == "filter-remove-ignored" for item in prepared["skipped"])


def test_invalid_options_source_is_stripped_without_failing_the_proposal():
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {"i": "total", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            ],
            filters=[
                {
                    "id": "device__string",
                    "key": "device",
                    "name": "设备",
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceId": 404,
                            "valueField": "id",
                            "labelField": "name",
                            "queryParams": {"room_id": {"ref": "room"}},
                        },
                    },
                }
            ],
        ),
        [_single()],
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["i"] == "total"
    written = prepared["proposal"]["filters"][0]
    assert written["inputConfig"]["control"] == "select"
    assert written["inputConfig"]["multiple"] is True
    assert "optionsSource" not in written["inputConfig"]
    assert prepared["skipped"] == [{"i": "device__string", "name": "设备", "reason": "options-source-invalid"}]
    assert prepared["pending"] == []
    kept_multiple = prepare_dashboard_proposal(
        _proposal(
            [],
            filters=[
                {
                    "id": "device__string",
                    "key": "device",
                    "name": "设备",
                    "inputConfig": {
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceId": 404,
                            "valueField": "id",
                            "labelField": "name",
                        },
                    },
                }
            ],
        ),
        [_single()],
    )
    assert kept_multiple["ok"] is True
    assert kept_multiple["proposal"]["filters"][0]["inputConfig"] == {"multiple": True}


def test_invalid_static_options_and_component_switch_do_not_fail_the_proposal():
    brief = _single()
    brief["params"] = [
        {"name": "room_id", "type": "string", "filterType": "params"},
        {"name": "keyword", "type": "string", "filterType": "params"},
        {"name": "zone", "type": "string", "filterType": "params"},
    ]
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "total",
                    "name": "总数",
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 1,
                        "selectedFields": ["value"],
                        "dataSourceParams": [
                            {
                                "name": "room_id",
                                "inputConfig": {
                                    "control": "select",
                                    "multiple": True,
                                    "optionsSource": {"type": "static", "staticItems": []},
                                },
                            },
                            {
                                "name": "keyword",
                                "inputConfig": {"control": "input", "componentSwitch": True},
                            },
                            {
                                "name": "zone",
                                "inputConfig": {
                                    "control": "radio",
                                    "optionsSource": {
                                        "type": "static",
                                        "staticItems": [{"label": "一区", "value": "a"}, {"label": "二区", "value": "b"}],
                                    },
                                },
                            },
                        ],
                    },
                }
            ],
            filters=[
                {
                    "id": "site__string",
                    "key": "site",
                    "name": "站点",
                    "inputConfig": {
                        "control": "radio",
                        "componentSwitch": True,
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [{"label": "甲", "value": "x"}, {"label": "乙", "value": "x"}],
                        },
                    },
                }
            ],
        ),
        [brief],
    )
    assert prepared["ok"] is True
    params = {item["name"]: item for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert params["room_id"]["inputConfig"]["control"] == "select"
    assert params["room_id"]["inputConfig"]["multiple"] is True
    assert "optionsSource" not in params["room_id"]["inputConfig"]
    assert params["keyword"]["inputConfig"] == {"control": "input", "componentSwitch": False}
    assert params["zone"]["inputConfig"]["control"] == "radio"
    assert params["zone"]["inputConfig"]["optionsSource"]["staticItems"] == [
        {"label": "一区", "value": "a"},
        {"label": "二区", "value": "b"},
    ]
    written_filter = prepared["proposal"]["filters"][0]["inputConfig"]
    assert written_filter["control"] == "radio"
    assert "optionsSource" not in written_filter
    assert written_filter["componentSwitch"] is False
    reasons = {item["reason"] for item in prepared["skipped"]}
    assert reasons == {"static-options-invalid", "component-switch-control", "component-switch-unsupported"}
    assert prepared["pending"] == []


def test_retired_topn_fields_are_stripped_without_failing():
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "rank-1",
                    "name": "告警排行",
                    "valueConfig": {
                        "chartType": "topN",
                        "dataSource": 4,
                        "topNLabelField": "name",
                        "topNValueField": "count",
                        "displayLimit": 5,
                        "topNScalarFields": [{"field": "count", "label": "次数"}],
                        "barMode": "absolute",
                        "barMax": 100,
                    },
                },
                {"i": "total", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            ]
        ),
        [
            {
                "id": 4,
                "name": "排行",
                "chart_type": ["topN"],
                "fields": [{"name": "name", "type": "string"}, {"name": "count", "type": "number"}],
                "params": [],
            },
            _single(),
        ],
    )
    assert prepared["ok"] is True
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert config["topNLabelField"] == "name"
    assert config["topNValueField"] == "count"
    assert config["displayLimit"] == 5
    assert "topNScalarFields" not in config
    assert "barMode" not in config
    assert "barMax" not in config
    assert prepared["proposal"]["layout"][1]["i"] == "total"
    assert "skipped" not in prepared or prepared["skipped"] == []


def test_dashboard_auto_scroll_is_dropped_and_reported():
    prepared = prepare_dashboard_proposal(
        _proposal(
            [
                {
                    "i": "rank-1",
                    "name": "告警排行",
                    "valueConfig": {
                        "chartType": "topN",
                        "dataSource": 4,
                        "topNLabelField": "name",
                        "topNValueField": "count",
                        "displayLimit": 5,
                        "autoScroll": True,
                        "scrollSeconds": 3,
                    },
                },
                {"i": "total", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            ]
        ),
        [
            {
                "id": 4,
                "name": "排行",
                "chart_type": ["topN"],
                "fields": [{"name": "name", "type": "string"}, {"name": "count", "type": "number"}],
                "params": [],
            },
            _single(),
        ],
    )
    assert prepared["ok"] is True
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert config["topNLabelField"] == "name"
    assert config["displayLimit"] == 5
    assert "autoScroll" not in config
    assert "scrollSeconds" not in config
    assert prepared["proposal"]["layout"][1]["i"] == "total"
    assert prepared["skipped"] == [{"i": "rank-1", "name": "告警排行", "reason": "dashboard-no-auto-scroll"}]
    assert prepared["pending"] == []
