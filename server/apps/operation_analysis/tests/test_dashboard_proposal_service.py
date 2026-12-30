import json

import pytest

from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal, search_briefs
from apps.operation_analysis.services.dashboard_widget_draft import proposal_from_edit_state


def test_structured_edit_state_preserves_widget_contract_and_filters():
    snapshot = {
        "snapshotVersion": "1.0",
        "dashboardId": 7,
        "mode": "edit",
        "name": "资产概览",
        "layout": [
            {
                "i": "card-1",
                "x": 0,
                "y": 0,
                "w": 3,
                "h": 2,
                "name": "资产总数",
                "valueConfig": {
                    "chartType": "single",
                    "dataSource": 23,
                    "selectedFields": ["value"],
                    "dataSourceParams": [{"name": "organization", "value": "org-1"}],
                    "filterBindings": {"organization__string": True},
                    "thresholdColors": [{"value": "10", "color": "red"}],
                },
            }
        ],
        "filters": [
            {
                "id": "organization__string",
                "key": "organization",
                "name": "组织",
                "type": "string",
                "defaultValue": "org-1",
                "order": 0,
                "enabled": True,
            }
        ],
        "filterValues": {"organization__string": "org-2"},
        "otherConfig": {"displayMode": "compact"},
        "refreshInterval": 60,
    }
    message = f"用户要调整当前盘\n\n## 仪表盘编辑状态\n{json.dumps(snapshot, ensure_ascii=False)}\n</current_page>"

    proposal = proposal_from_edit_state(message)

    assert proposal["dashboardId"] == 7
    assert proposal["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "org-1"
    assert proposal["layout"][0]["valueConfig"]["filterBindings"] == {"organization__string": True}
    assert proposal["filters"][0]["id"] == "organization__string"
    assert proposal["otherConfig"] == {"displayMode": "compact"}


def test_incomplete_source_is_not_recommended():
    assert brief_from_source({"id": 1, "name": "空", "chart_type": ["single"], "field_schema": []}) is None
    brief = brief_from_source(
        {
            "id": 2,
            "name": "资产统计",
            "desc": "资产总数",
            "chart_type": ["single"],
            "field_schema": [{"name": "value", "type": "number"}],
            "params": [{"name": "organization_id", "alias_name": "组织", "required": True, "value": "org-001"}],
        }
    )
    assert brief["chart_type"] == ["single"]
    assert brief["params"][0]["default"] == "org-001"
    keyed = brief_from_source(
        {
            "id": 4,
            "name": "主机列表",
            "chart_type": ["table"],
            "field_schema": [{"key": "hostname", "title": "主机名", "value_type": "string", "description": "主机名称"}],
        }
    )
    assert keyed["fields"] == [{"name": "hostname", "type": "string", "desc": "主机名称", "title": "主机名"}]


def test_prepare_keeps_organization_control_and_declared_option_source():
    brief = brief_from_source(
        {
            "id": 2,
            "name": "资产统计",
            "chart_type": ["single"],
            "field_schema": [{"key": "value", "title": "数量", "value_type": "number"}],
            "params": [
                {
                    "name": "organization",
                    "type": "string",
                    "filterType": "filter",
                    "inputConfig": {"control": "organization"},
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "card-1",
                    "valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["value"]},
                }
            ],
            "filters": [],
        },
        [brief],
    )
    param = prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]
    assert prepared["ok"] is True
    assert param["inputConfig"]["control"] == "organization"

    dynamic = brief_from_source(
        {
            "id": 3,
            "name": "机房列表",
            "chart_type": ["table"],
            "field_schema": [{"key": "name"}],
            "params": [
                {
                    "name": "room",
                    "type": "string",
                    "filterType": "filter",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "cmdb/get_room_list"},
                            "valueField": "id",
                            "labelField": "name",
                        },
                    },
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "table-1",
                    "valueConfig": {
                        "chartType": "table",
                        "dataSource": 3,
                        "tableConfig": {"columns": [{"key": "name"}]},
                    },
                }
            ],
            "filters": [],
        },
        [dynamic],
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["inputConfig"]["optionsSource"]["sourceRef"]["type"] == "rest_api"


_NATS_LINE = "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
_NATS_BRIEFS = [
    {
        "id": 10,
        "name": "近7日告警等级趋势",
        "chart_type": ["line"],
        "fields": [{"name": "time", "title": "时间", "type": "time"}, {"name": "level", "title": "等级", "type": "string"}],
        "rest_api": "alert/get_alert_level_trend",
        "namespaces": ["默认命名空间", "bklite"],
        "query": "alert/get_alert_level_trend",
    },
    {
        "id": 39,
        "name": "告警等级趋势",
        "chart_type": ["line"],
        "fields": [{"name": "time", "title": "时间", "type": "time"}, {"name": "level", "title": "等级", "type": "string"}],
        "rest_api": "alert/get_alert_level_trend",
        "namespaces": ["默认命名空间", "bklite"],
        "query": "alert/get_alert_level_trend",
    },
]


def _line_proposal(source_id, *, ident=None):
    item = {
        "name": "告警等级趋势折线图",
        "valueConfig": {"chartType": "line", "dataSource": source_id, "dimensionField": "time", "valueField": "level"},
    }
    if ident:
        item["i"] = ident
    return {"schemaVersion": "1.0", "layout": [item], "filters": []}


def test_specified_nats_source_is_not_written_before_the_user_chooses():
    blocked = prepare_dashboard_proposal(_line_proposal(39), _NATS_BRIEFS, utterance=_NATS_LINE)
    also = prepare_dashboard_proposal(_line_proposal(10), _NATS_BRIEFS, utterance=_NATS_LINE)
    assert blocked["ok"] is False
    assert blocked["reason"] == "awaiting_choice"
    assert "proposal" not in blocked
    assert also["reason"] == "awaiting_choice"


def test_selecting_source_10_rewrites_the_wrong_line_instead_of_adding_another():
    canvas = {"widgets": [{"i": "wrong-39", "name": "告警等级趋势折线图", "dataSource": 39}]}
    spoken = _NATS_LINE + "\n数据源 10：近7日告警等级趋势（支持折线图）"
    prepared = prepare_dashboard_proposal(
        _line_proposal(10),
        _NATS_BRIEFS,
        utterance=spoken,
        current_utterance="数据源 10：近7日告警等级趋势（支持折线图）",
        canvas=canvas,
    )
    assert prepared["ok"] is True, prepared
    layout = prepared["proposal"]["layout"]
    kept = [item for item in layout if item.get("removed") is not True]
    assert len(kept) == 1
    assert kept[0]["i"] == "wrong-39"
    assert kept[0]["valueConfig"]["dataSource"] == 10
    assert kept[0]["valueConfig"]["chartType"] == "line"


def test_two_requested_charts_stay_two_after_selection():
    utterance = "加两个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {"name": "甲", "valueConfig": {"chartType": "line", "dataSource": 10, "dimensionField": "time", "valueField": "level"}},
            {"name": "乙", "valueConfig": {"chartType": "line", "dataSource": 10, "dimensionField": "time", "valueField": "level"}},
        ],
        "filters": [],
    }
    prepared = prepare_dashboard_proposal(
        proposal,
        _NATS_BRIEFS,
        utterance=utterance + "\n数据源 10：近7日告警等级趋势",
        current_utterance="数据源 10：近7日告警等级趋势",
    )
    assert prepared["ok"] is True, prepared
    kept = [item for item in prepared["proposal"]["layout"] if item.get("removed") is not True]
    assert len(kept) == 2
    assert {item["valueConfig"]["dataSource"] for item in kept} == {10}


def test_extra_wrong_widgets_are_removed_and_the_original_widget_stays():
    canvas = {
        "widgets": [
            {"i": "original", "name": "原有卡片", "dataSource": 224},
            {"i": "wrong-a", "name": "误写入甲", "dataSource": 39},
            {"i": "wrong-b", "name": "误写入乙", "dataSource": 39},
        ]
    }
    prepared = prepare_dashboard_proposal(
        _line_proposal(10),
        _NATS_BRIEFS,
        utterance=_NATS_LINE + "\n第一个",
        current_utterance="第一个",
        canvas=canvas,
    )
    assert prepared["ok"] is True, prepared
    layout = prepared["proposal"]["layout"]
    assert not any(item.get("i") == "original" and item.get("removed") is True for item in layout)
    removed = [item["i"] for item in layout if item.get("removed") is True]
    kept = [item for item in layout if item.get("removed") is not True]
    assert removed == ["wrong-b"]
    assert len(kept) == 1
    assert kept[0]["i"] == "wrong-a"
    assert kept[0]["valueConfig"]["dataSource"] == 10


def test_digits_inside_the_original_request_are_not_a_source_choice():
    from apps.operation_analysis.services.dashboard_proposal_service import origin_decision

    briefs = [
        {**_NATS_BRIEFS[0], "id": 7, "name": "七日趋势"},
        *_NATS_BRIEFS,
    ]
    utterance = "加一个折线图，看近7日告警，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
    decision = origin_decision(utterance, utterance, briefs)
    assert decision["status"] == "wait", decision
    assert decision["selected"] is None
    named = origin_decision(
        "加一个折线图，用数据源 10，NATS，默认命名空间，接口 alert/get_alert_level_trend",
        "加一个折线图，用数据源 10，NATS，默认命名空间，接口 alert/get_alert_level_trend",
        briefs,
    )
    assert named["status"] == "selected", named
    assert named["selected"]["id"] == 10


def test_widget_count_ignores_numbers_that_describe_the_data():
    from apps.operation_analysis.services.dashboard_proposal_service import requested_widget_count

    assert requested_widget_count("加1个折线图，看最近3个级别") == 1
    assert requested_widget_count("加一个折线图") == 1
    assert requested_widget_count("加两个折线图") == 2
    assert requested_widget_count("加一个折线图和一个柱状图") == 2
    assert requested_widget_count("第一个") == 1


def test_sql_match_excludes_other_sources_at_the_same_address():
    from apps.operation_analysis.services.dashboard_proposal_service import origin_decision, specified_origin_matches

    briefs = [
        {
            "id": 1,
            "name": "订单",
            "sql": "select id from orders",
            "query": "select id from orders",
            "address": "db.local:5432/app",
            "chart_type": ["table"],
            "fields": [{"name": "id", "title": "编号", "type": "string"}],
        },
        {
            "id": 2,
            "name": "用户",
            "sql": "select id from users",
            "query": "select id from users",
            "address": "db.local:5432/app",
            "chart_type": ["table"],
            "fields": [{"name": "id", "title": "编号", "type": "string"}],
        },
    ]
    utterance = "用 db.local:5432/app 的 select id from orders 加一个表格"
    assert [item["id"] for item in specified_origin_matches(utterance, briefs)] == [1]
    assert origin_decision(utterance, utterance, briefs)["status"] == "single"
    address_only = "用 db.local:5432/app 加一个表格"
    assert {item["id"] for item in specified_origin_matches(address_only, briefs)} == {1, 2}


def test_rest_path_waits_before_writing_and_a_vague_request_still_writes():
    briefs = [
        {
            "id": 1,
            "name": "告警趋势甲",
            "query": "/api/alerts/trend",
            "chart_type": ["line"],
            "fields": [{"name": "time", "title": "时间", "type": "time"}, {"name": "level", "title": "等级", "type": "string"}],
        },
        {
            "id": 2,
            "name": "告警趋势乙",
            "query": "/api/alerts/trend",
            "chart_type": ["line"],
            "fields": [{"name": "time", "title": "时间", "type": "time"}, {"name": "level", "title": "等级", "type": "string"}],
        },
    ]
    blocked = prepare_dashboard_proposal(_line_proposal(1), briefs, utterance="用 /api/alerts/trend 加一个折线图")
    assert blocked["ok"] is False
    assert blocked["reason"] == "awaiting_choice"
    assert "proposal" not in blocked
    vague = prepare_dashboard_proposal(_line_proposal(1), briefs, utterance="用 PostgreSQL 的数据加一个表格")
    assert vague["ok"] is True, vague


def test_widgets_present_before_the_question_are_not_rewritten():
    from django.core.cache import cache
    from django.test import override_settings

    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "origin-canvas-baseline"}}
    caller = {"user": "alice", "team": 1}
    before = {"widgets": [{"i": "old", "name": "原有趋势", "dataSource": 39}]}
    after = {
        "widgets": [
            {"i": "old", "name": "原有趋势", "dataSource": 39},
            {"i": "wrong-39", "name": "告警等级趋势折线图", "dataSource": 39},
            {"i": "wrong-extra", "name": "多写的", "dataSource": 39},
        ]
    }
    with override_settings(CACHES=locmem):
        cache.clear()
        blocked = prepare_dashboard_proposal(
            _line_proposal(39),
            _NATS_BRIEFS,
            utterance=_NATS_LINE,
            canvas=before,
            conversation_key="conv-103",
            user_info=caller,
        )
        assert blocked["reason"] == "awaiting_choice"
        prepared = prepare_dashboard_proposal(
            _line_proposal(10),
            _NATS_BRIEFS,
            utterance=_NATS_LINE + "\n数据源 10：近7日告警等级趋势（支持折线图）",
            current_utterance="数据源 10：近7日告警等级趋势（支持折线图）",
            canvas=after,
            conversation_key="conv-103",
            user_info=caller,
        )
    assert prepared["ok"] is True, prepared
    layout = prepared["proposal"]["layout"]
    assert not any(item.get("i") == "old" for item in layout)
    removed = [item["i"] for item in layout if item.get("removed") is True]
    kept = [item for item in layout if item.get("removed") is not True]
    assert removed == ["wrong-extra"]
    assert len(kept) == 1
    assert kept[0]["i"] == "wrong-39"
    assert kept[0]["valueConfig"]["dataSource"] == 10


def test_canvas_baseline_cache_failure_keeps_the_choice_and_omits_the_error_text(monkeypatch, caplog):
    import logging

    secret = "canvas-secret-must-stay-out"

    class BrokenCache:
        def get(self, key):
            raise RuntimeError(secret)

        def set(self, key, value, timeout=None):
            raise RuntimeError(secret)

    monkeypatch.setattr("django.core.cache.cache", BrokenCache())
    caller = {"user": "alice", "team": 1}
    canvas = {"widgets": [{"i": "old", "name": "原有趋势", "dataSource": 39}]}
    store_template = "event=dashboard_origin_canvas_store_failed failed_stage=cache error_type=%s"
    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        blocked = prepare_dashboard_proposal(
            _line_proposal(39),
            _NATS_BRIEFS,
            utterance=_NATS_LINE,
            canvas=canvas,
            conversation_key="conv-log",
            user_info=caller,
        )
    assert blocked["ok"] is False
    assert blocked["reason"] == "awaiting_choice"
    assert "proposal" not in blocked
    store_records = [record for record in caplog.records if record.msg == store_template]
    assert len(store_records) == 1
    assert store_records[0].args == ("RuntimeError",)
    assert store_records[0].exc_info is None
    assert store_records[0].getMessage() == "event=dashboard_origin_canvas_store_failed failed_stage=cache error_type=RuntimeError"
    assert secret not in caplog.text
    caplog.clear()
    load_template = "event=dashboard_origin_canvas_load_failed failed_stage=cache error_type=%s"
    with caplog.at_level(logging.ERROR, logger="operation_analysis"):
        prepared = prepare_dashboard_proposal(
            _line_proposal(10),
            _NATS_BRIEFS,
            utterance=_NATS_LINE + "\n数据源 10：近7日告警等级趋势（支持折线图）",
            current_utterance="数据源 10：近7日告警等级趋势（支持折线图）",
            canvas=canvas,
            conversation_key="conv-log",
            user_info=caller,
        )
    assert prepared["ok"] is True, prepared
    kept = [item for item in prepared["proposal"]["layout"] if item.get("removed") is not True]
    assert [item["i"] for item in kept] == ["old"]
    assert kept[0]["valueConfig"]["dataSource"] == 10
    load_records = [record for record in caplog.records if record.msg == load_template]
    assert len(load_records) == 1
    assert load_records[0].args == ("RuntimeError",)
    assert load_records[0].exc_info is None
    assert load_records[0].getMessage() == "event=dashboard_origin_canvas_load_failed failed_stage=cache error_type=RuntimeError"
    assert secret not in caplog.text


def test_vague_dashboard_request_can_still_be_written():
    briefs = [
        {
            "id": 3,
            "name": "主机状态",
            "chart_type": ["line"],
            "fields": [{"name": "time", "title": "时间", "type": "time"}, {"name": "level", "title": "等级", "type": "string"}],
        },
        {
            "id": 4,
            "name": "告警列表",
            "chart_type": ["line"],
            "fields": [{"name": "time", "title": "时间", "type": "time"}, {"name": "level", "title": "等级", "type": "string"}],
        },
    ]
    for utterance in ("搭建一个监控主机实例、状态、告警的仪表盘", "用 PostgreSQL 的数据加一个表格"):
        prepared = prepare_dashboard_proposal(_line_proposal(3), briefs, utterance=utterance)
        assert prepared["ok"] is True, prepared


def test_named_nats_interface_is_not_crowded_out():
    others = [
        {
            "id": 100 + index,
            "name": f"NATS告警{index}",
            "chart_type": ["line"],
            "tags": ["告警"],
            "fields": [{"name": "count", "title": "数量"}],
            "rest_api": f"alert/other_{index}",
            "namespaces": ["默认命名空间"],
        }
        for index in range(6)
    ]
    same_api = [
        {
            "id": 10,
            "name": "近7日告警等级趋势",
            "chart_type": ["line"],
            "fields": [{"name": "level", "title": "等级"}],
            "rest_api": "alert/get_alert_level_trend",
            "namespaces": ["默认命名空间", "bklite"],
        },
        {
            "id": 39,
            "name": "告警等级趋势",
            "chart_type": ["line"],
            "fields": [{"name": "level", "title": "等级"}],
            "rest_api": "alert/get_alert_level_trend",
            "namespaces": ["默认命名空间", "bklite"],
        },
    ]
    other_namespace = {
        "id": 40,
        "name": "别的空间趋势",
        "chart_type": ["line"],
        "fields": [{"name": "level", "title": "等级"}],
        "rest_api": "alert/get_alert_level_trend",
        "namespaces": ["订单空间"],
    }
    found = search_briefs(
        [{"keyword": "NATS", "purpose": "visualization"}],
        others + [other_namespace, *same_api],
        utterance="加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend",
    )
    ids = [item["id"] for item in found]

    assert 10 in ids
    assert 39 in ids
    assert 40 not in ids


def test_search_returns_matching_visualization_candidates():
    briefs = [
        brief_from_source(
            {
                "id": 2,
                "name": "资产统计",
                "chart_type": ["single"],
                "field_schema": [{"name": "value"}],
            }
        ),
        brief_from_source(
            {
                "id": 3,
                "name": "组织列表",
                "chart_type": [],
                "field_schema": [{"name": "id"}, {"name": "name"}],
            }
        ),
    ]
    found = search_briefs([{"text": "资产总数", "purpose": "visualization", "chartType": "single"}], briefs)
    assert [item["id"] for item in found] == [2]
    titled = brief_from_source(
        {
            "id": 8,
            "name": "CMDB实例",
            "chart_type": ["table"],
            "field_schema": [{"key": "bk_host_name", "title": "主机名", "value_type": "string"}],
        }
    )
    by_title = search_briefs([{"text": "主机名", "purpose": "visualization", "chartType": "table"}], [titled])
    assert [item["id"] for item in by_title] == [8]


def test_overlay_chart_request_keeps_the_named_line_source():
    briefs = [
        {
            "id": 224,
            "name": "叠加图验收",
            "tags": [],
            "chart_type": ["line", "bar", "table"],
            "fields": [{"name": "月份", "type": "string"}],
            "params": [],
        },
        {
            "id": 3,
            "name": "告警分布",
            "tags": ["告警"],
            "chart_type": ["pie"],
            "fields": [{"name": "count", "type": "number"}],
            "params": [],
        },
    ]
    text = '"叠加图验收"用这个数据源搭建一下折线图和柱状图叠加的图表给我'
    for chart_type in ("composedLineBar", "overlay", "折线图和柱状图", ["line", "bar"]):
        found = search_briefs([{"text": text, "purpose": "visualization", "chartType": chart_type}], briefs)
        assert [item["id"] for item in found] == [224], chart_type

    pie_only = search_briefs([{"text": "告警分布", "purpose": "visualization", "chartType": "pie"}], briefs)
    assert [item["id"] for item in pie_only] == [3]
    unknown = search_briefs([{"text": text, "purpose": "visualization", "chartType": "not-a-chart"}], briefs)
    assert [item["id"] for item in unknown] == [224]
    named_in_keyword = search_briefs(
        [{"keyword": "叠加图验收", "intent": "定位名为叠加图验收的数据源，用于搭建折线图+柱状图叠加图表"}],
        briefs,
    )
    assert [item["id"] for item in named_in_keyword] == [224]


def test_log_overview_search_is_scoped_to_the_log_semantic_domain():
    requirements = [
        {
            "text": "帮我搭建一个日志情况概览的仪表盘",
            "purpose": "visualization",
            "domain": "CMDB",  # 模型提出错误领域时，用户原话仍是主证据。
        }
    ]
    briefs = [
        {
            "id": 192,
            "name": "日志命中数",
            "tags": ["日志"],
            "chart_type": ["line", "single"],
            "fields": [],
            "params": [],
        },
        {
            "id": 218,
            "name": "CMDB 覆盖概览",
            "tags": ["CMDB"],
            "chart_type": ["single", "gauge"],
            "fields": [{"name": "model_count", "type": "number", "desc": "模型数量"}],
            "params": [],
        },
        {
            "id": 232,
            "name": "数据治理健康度概览",
            "tags": ["CMDB"],
            "chart_type": ["single", "gauge"],
            "fields": [{"name": "total_health_score", "type": "number", "desc": "健康度"}],
            "params": [],
        },
        {
            "id": 264,
            "name": "日志用法总览",
            "desc": "日志采集实例、提取规则和告警规则概览",
            "tags": ["日志"],
            "chart_type": ["single", "gauge"],
            "fields": [{"name": "collect_instance_count", "type": "number", "desc": "日志采集实例数"}],
            "params": [],
        },
    ]

    found = search_briefs(requirements, briefs)

    assert found[0]["id"] == 264
    assert {tag for item in found for tag in item["tags"]} == {"日志"}
    assert {item["id"] for item in found}.isdisjoint({218, 232})


def test_unknown_overview_does_not_match_an_unrelated_overview_source():
    found = search_briefs(
        [{"text": "订单收入概览", "purpose": "visualization", "analysisType": "overview"}],
        [
            {
                "id": 218,
                "name": "CMDB 覆盖概览",
                "tags": ["CMDB"],
                "chart_type": ["single"],
                "fields": [{"name": "model_count", "type": "number", "desc": "模型数量"}],
                "params": [],
            }
        ],
    )

    assert found == []


def test_prepare_drops_alias_used_as_param_value_and_marks_table_columns_visible():
    briefs = [
        brief_from_source(
            {
                "id": 197,
                "name": "主机资源使用率Top10",
                "chart_type": ["table", "topN"],
                "field_schema": [{"key": "rank"}, {"key": "display_name"}],
                "params": [
                    {"name": "metric_type", "alias_name": "指标类型", "filterType": "fixed", "value": "cpu"},
                    {"name": "instance_ids", "alias_name": "主机", "type": "string", "filterType": "filter"},
                ],
            }
        )
    ]
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "ai-197",
                    "valueConfig": {
                        "chartType": "table",
                        "dataSource": 197,
                        "dataSourceParams": [{"name": "instance_ids", "value": "主机"}],
                        "tableConfig": {"columns": [{"key": "rank"}, {"key": "display_name"}]},
                    },
                },
                {
                    "i": "ai-197-list",
                    "valueConfig": {
                        "chartType": "topN",
                        "dataSource": 197,
                        "dataSourceParams": [{"name": "instance_ids", "value": ["主机"]}],
                    },
                },
            ],
            "filters": [],
        },
        briefs,
    )
    assert prepared["ok"] is True
    params = {item["name"]: item for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert params["instance_ids"].get("value") in (None, "")
    list_params = {item["name"]: item for item in prepared["proposal"]["layout"][1]["valueConfig"]["dataSourceParams"]}
    assert "value" not in list_params["instance_ids"]
    assert params["metric_type"]["value"] == "cpu"
    columns = prepared["proposal"]["layout"][0]["valueConfig"]["tableConfig"]["columns"]
    assert columns[0]["visible"] is True
    assert columns[0]["title"] == "rank"
    assert columns[1]["order"] == 1


def test_prepare_accepts_list_param_value_on_second_pass():
    brief = brief_from_source(
        {
            "id": 267,
            "name": "主机资源快照",
            "chart_type": ["single"],
            "field_schema": [{"key": "host_count", "value_type": "number", "title": "主机数"}],
            "params": [{"name": "instance_ids", "alias_name": "主机", "filterType": "filter", "value": []}],
        }
    )
    first = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "ai-267", "name": "主机数", "valueConfig": {"chartType": "single", "dataSource": 267, "selectedFields": ["host_count"]}}],
            "filters": [],
        },
        [brief],
    )
    assert first["ok"] is True
    second = prepare_dashboard_proposal(first["proposal"], [brief])
    assert second["ok"] is True


def test_prepare_fills_fixed_default_and_rejects_unknown_chart():
    briefs = [
        brief_from_source(
            {
                "id": 2,
                "name": "资产统计",
                "chart_type": ["single"],
                "field_schema": [{"name": "value"}],
                "params": [{"name": "organization_id", "filterType": "fixed", "value": "org-001", "required": True}],
            }
        )
    ]
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "card-1", "valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["value"]}}],
            "filters": [],
        },
        briefs,
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "org-001"

    quoted = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "card-1", "valueConfig": {"chartType": "single", "dataSource": "2", "selectedFields": ["value"]}}],
            "filters": [],
        },
        briefs,
    )
    assert quoted["ok"] is True
    assert quoted["proposal"]["layout"][0]["valueConfig"]["dataSource"] == 2

    rejected = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"valueConfig": {"chartType": "networkStatusTopology", "dataSource": 2}}], "filters": []},
        briefs,
    )
    assert rejected["ok"] is False
    assert rejected["reason"] == "chart_type"

    mixed = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "topo-1", "valueConfig": {"chartType": "networkStatusTopology"}},
                {"i": "card-1", "valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["value"]}},
            ],
            "filters": [],
        },
        briefs,
    )
    assert mixed["ok"] is True
    assert [item["i"] for item in mixed["proposal"]["layout"]] == ["card-1"]

    missing = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "topo-1", "valueConfig": {"chartType": "networkStatusTopology"}},
                {"i": "card-2", "valueConfig": {"chartType": "single", "dataSource": 99, "selectedFields": ["value"]}},
            ],
            "filters": [],
        },
        briefs,
    )
    assert missing["ok"] is False
    assert missing["reason"] == "pending"
    assert missing["pending"][0]["reason"] == "datasource_not_found"
    assert missing["sources"][0]["id"] == 2
    assert missing["sources"][0]["fields"] == ["value"]

    unknown = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["instance_total"]}}],
            "filters": [],
        },
        briefs,
    )
    assert unknown["reason"] == "unknown_field"
    assert unknown["pending"][0]["allowedFields"] == ["value"]
    assert missing["sources"][0]["id"] == 2
    assert missing["sources"][0]["fields"] == ["value"]

    unknown = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["instance_total"]}}],
            "filters": [],
        },
        briefs,
    )
    assert unknown["reason"] == "unknown_field"
    assert unknown["pending"][0]["allowedFields"] == ["value"]


def test_overview_search_keeps_trend_share_and_table():
    briefs = [
        {
            "id": 218,
            "name": "CMDB 覆盖概览",
            "tags": ["CMDB"],
            "chart_type": ["single", "gauge"],
            "fields": [{"name": "instance_count", "type": "number", "desc": "实例"}],
            "params": [],
        },
        {
            "id": 232,
            "name": "数据治理健康度概览",
            "tags": ["CMDB"],
            "chart_type": ["single", "gauge"],
            "fields": [{"name": "score", "type": "number", "desc": "健康度"}],
            "params": [],
        },
        {
            "id": 216,
            "name": "CMDB 采集任务状态",
            "tags": ["CMDB"],
            "chart_type": ["single"],
            "fields": [{"name": "task_count", "type": "number", "desc": "任务"}],
            "params": [],
        },
        {
            "id": 208,
            "name": "CMDB 变更趋势",
            "tags": ["CMDB"],
            "chart_type": ["line", "bar"],
            "fields": [{"name": "count", "type": "number", "desc": "次数"}],
            "params": [],
        },
        {
            "id": 215,
            "name": "CMDB 实例排行",
            "tags": ["CMDB"],
            "chart_type": ["table", "topN"],
            "fields": [{"name": "count", "type": "number", "desc": "实例数"}],
            "params": [],
        },
        {
            "id": 217,
            "name": "主机操作系统分布",
            "tags": ["CMDB"],
            "chart_type": ["pie"],
            "fields": [{"name": "name", "type": "string", "desc": "系统"}],
            "params": [],
        },
    ]

    found = search_briefs([{"text": "cmdb数据概览", "purpose": "visualization"}], briefs)

    families = {tuple(item["chart_type"]) for item in found}
    assert ("line", "bar") in families
    assert ("table", "topN") in families
    assert ("pie",) in families
    assert found[0]["id"] == 218


def test_prepare_labels_widget_with_field_title_and_keeps_unsupported_chart():
    briefs = [
        brief_from_source(
            {
                "id": 218,
                "name": "CMDB 覆盖概览",
                "desc": "分类、模型、实例总数",
                "chart_type": ["single", "gauge"],
                "field_schema": [
                    {"key": "instance_count", "title": "实例总数", "description": "当前可见实例总量", "value_type": "number"},
                ],
            }
        )
    ]
    labeled = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "name": "instance_count",
                    "valueConfig": {"chartType": "single", "dataSource": 218, "selectedFields": ["instance_count"]},
                }
            ],
            "filters": [],
        },
        briefs,
    )
    widget = labeled["proposal"]["layout"][0]
    assert widget["name"] == "实例总数"
    assert widget["description"] == "当前可见实例总量"

    rejected = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "table", "dataSource": 218, "selectedFields": ["instance_count"]}}],
            "filters": [],
        },
        briefs,
    )
    assert rejected["ok"] is False
    assert rejected["reason"] == "chart_type_mismatch"


def test_new_widget_accepts_chart_type_written_as_type():
    briefs = [
        brief_from_source(
            {
                "id": 217,
                "name": "MySQL测试",
                "chart_type": ["single"],
                "field_schema": [{"key": "amount", "title": "金额", "value_type": "number"}],
            }
        )
    ]
    canvas = {"widgets": [{"i": "old", "name": "原有趋势", "dataSource": 3}], "groups": []}
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "amount_card", "type": "single", "dataSource": 217, "selectedFields": ["amount"]}],
        },
        briefs,
        utterance="加一个指标卡",
        canvas=canvas,
    )
    assert prepared["ok"] is True, prepared
    widget = prepared["proposal"]["layout"][0]
    assert widget["i"] == "amount_card"
    assert widget["valueConfig"]["chartType"] == "single"
    assert widget["valueConfig"]["dataSource"] == 217
    assert "old" not in {item.get("i") for item in prepared["proposal"]["layout"]}
    blocked = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "amount_card", "dataSource": 217, "selectedFields": ["amount"]}]},
        briefs,
        utterance="加一个指标卡",
        canvas=canvas,
    )
    assert blocked["reason"] == "canvas_target"
    missed = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "not-on-canvas", "removed": True}]},
        briefs,
        utterance="删掉不存在的图",
        canvas=canvas,
    )
    assert missed["reason"] == "canvas_target"


def test_prepare_accepts_root_level_chart_fields():
    briefs = [
        brief_from_source(
            {
                "id": 218,
                "name": "CMDB 覆盖概览",
                "chart_type": ["single", "gauge"],
                "field_schema": [{"key": "model_count", "title": "模型总数", "value_type": "number"}],
            }
        )
    ]
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "id": "kpi_model_count",
                    "type": "single",
                    "dataSourceId": 218,
                    "chartType": "single",
                    "selectedFields": ["model_count"],
                    "x": 0,
                    "y": 0,
                    "w": 3,
                    "h": 4,
                }
            ],
            "filters": [],
        },
        briefs,
    )

    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    assert widget["valueConfig"]["dataSource"] == 218
    assert widget["valueConfig"]["chartType"] == "single"
    assert widget["name"] == "模型总数"


def test_capabilities_cover_datasource_widgets_and_exclude_scene_widgets():
    from apps.operation_analysis.services.dashboard_proposal_service import AI_CHART_TYPES, load_widget_capabilities

    payload = load_widget_capabilities()
    assert payload["schemaVersion"] == "1.0"
    assert "single" in AI_CHART_TYPES
    assert "topologyMap" in AI_CHART_TYPES
    assert "composedLineBar" in AI_CHART_TYPES
    assert "networkStatusTopology" not in AI_CHART_TYPES
    assert payload["gridColumns"] == 24
    assert len(AI_CHART_TYPES) == 15


def test_list_visible_briefs_keeps_only_current_org(monkeypatch):
    class Tags:
        def all(self):
            return []

    class Source:
        def __init__(self, source_id, groups):
            self.id = source_id
            self.name = "资产统计" if source_id == 2 else "其他组织"
            self.desc = ""
            self.chart_type = ["single"]
            self.params = [{"name": "organization_id", "filterType": "fixed", "value": "org-001", "required": True}]
            self.field_schema = [{"name": "value"}]
            self.rest_api = ""
            self.groups = groups
            self.is_build_in = False
            self.tag = Tags()

    class Query:
        def __init__(self):
            self.sources = [
                Source(2, [7]),
                Source(3, [8]),
                Source(4, []),
            ]
            self.sources[2].is_build_in = True
            self.sources[2].name = "内置概览"
            self.filtered = False
            self.limited = None

        def filter(self, query):
            self.filtered = True
            text = str(query)
            assert "groups__contains" in text
            assert "is_build_in" in text
            return self

        def select_related(self, *fields):
            assert fields == ("connection",)
            return self

        def only(self, *fields):
            assert fields == (
                "id",
                "name",
                "desc",
                "chart_type",
                "params",
                "field_schema",
                "rest_api",
                "source_type",
                "query_config",
                "connection_config",
                "connection_overrides",
                "connection",
            )
            return self

        def prefetch_related(self, *_args):
            return self

        def order_by(self, *fields):
            assert fields == ("id",)
            return self

        def __getitem__(self, item):
            from apps.operation_analysis.services.dashboard_proposal_service import VISIBLE_BRIEF_LIMIT

            assert item == slice(None, VISIBLE_BRIEF_LIMIT)
            self.limited = item.stop
            return self

        def __iter__(self):
            assert self.filtered
            assert self.limited == 500
            from apps.operation_analysis.common.datasource_visibility import can_access_datasource_in_org

            return iter(source for source in self.sources if can_access_datasource_in_org(source, 7))

    class Model:
        objects = Query()

    monkeypatch.setattr(
        "apps.operation_analysis.models.datasource_models.DataSourceAPIModel",
        Model,
    )
    from apps.operation_analysis.services.dashboard_proposal_service import list_visible_briefs

    briefs = list_visible_briefs(7)
    assert [item["id"] for item in briefs] == [2, 4]
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "card-1",
                    "valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["value"]},
                }
            ],
            "filters": [],
        },
        briefs,
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "org-001"


def test_prepare_fills_empty_topn_and_pie_roles_from_declared_types():
    ranking = brief_from_source(
        {
            "id": 215,
            "name": "CMDB 实例排行",
            "chart_type": ["table", "topN"],
            "field_schema": [
                {"key": "model_id", "title": "模型ID", "value_type": "string"},
                {"key": "model", "title": "模型名称", "value_type": "string"},
                {"key": "count", "title": "实例数", "value_type": "number"},
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"name": "实例排行", "valueConfig": {"chartType": "topN", "dataSource": 215}}],
            "filters": [],
        },
        [ranking],
    )
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert prepared["ok"] is True
    assert config["topNLabelField"] == "model"
    assert config["topNValueField"] == "count"

    kept = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "valueConfig": {
                        "chartType": "topN",
                        "dataSource": 215,
                        "topNLabelField": "model_id",
                        "topNValueField": "count",
                    }
                }
            ],
            "filters": [],
        },
        [ranking],
    )
    kept_config = kept["proposal"]["layout"][0]["valueConfig"]
    assert kept_config["topNLabelField"] == "model_id"
    assert kept_config["topNValueField"] == "count"

    pie = brief_from_source(
        {
            "id": 217,
            "name": "主机操作系统分布",
            "chart_type": ["pie"],
            "field_schema": [
                {"key": "name", "title": "操作系统", "value_type": "string"},
                {"key": "value", "title": "实例数", "value_type": "number"},
            ],
        }
    )
    pie_prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "pie", "dataSource": 217}}],
            "filters": [],
        },
        [pie],
    )
    pie_config = pie_prepared["proposal"]["layout"][0]["valueConfig"]
    assert pie_config["dimensionField"] == "name"
    assert pie_config["valueField"] == "value"

    trend = brief_from_source(
        {
            "id": 208,
            "name": "CMDB 变更趋势",
            "chart_type": ["line", "bar"],
            "field_schema": [
                {"key": "date", "title": "日期", "value_type": "string"},
                {"key": "count", "title": "次数", "value_type": "number"},
            ],
        }
    )
    trend_prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "line", "dataSource": 208}}],
            "filters": [],
        },
        [trend],
    )
    trend_config = trend_prepared["proposal"]["layout"][0]["valueConfig"]
    assert "dimensionField" not in trend_config
    assert "valueField" not in trend_config

    undeclared = brief_from_source(
        {
            "id": 300,
            "name": "未声明字段",
            "chart_type": ["topN"],
            "field_schema": [{"key": "placeholder", "value_type": "string"}],
        }
    )
    undeclared["fields"] = []
    empty = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "topN", "dataSource": 300}}],
            "filters": [],
        },
        [undeclared],
    )
    empty_config = empty["proposal"]["layout"][0]["valueConfig"]
    assert empty["ok"] is True
    assert "topNLabelField" not in empty_config
    assert "topNValueField" not in empty_config

    unrelated = brief_from_source(
        {
            "id": 301,
            "name": "备注表",
            "chart_type": ["topN"],
            "field_schema": [
                {"key": "remark", "title": "备注", "value_type": "string"},
                {"key": "updated_at", "title": "更新时间", "value_type": "time"},
            ],
        }
    )
    unrelated_prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "topN", "dataSource": 301}}],
            "filters": [],
        },
        [unrelated],
    )
    unrelated_config = unrelated_prepared["proposal"]["layout"][0]["valueConfig"]
    assert unrelated_prepared["ok"] is True
    assert "topNLabelField" not in unrelated_config
    assert "topNValueField" not in unrelated_config

    cost = brief_from_source(
        {
            "id": 205,
            "name": "云资源费用分布",
            "chart_type": ["topN"],
            "field_schema": [
                {"key": "key", "title": "分组值", "value_type": "string"},
                {"key": "total_cost", "title": "费用合计(元)", "value_type": "number"},
                {"key": "instance_count", "title": "实例数", "value_type": "number"},
                {"key": "pct", "title": "费用占比(%)", "value_type": "number"},
            ],
        }
    )
    listed = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "valueConfig": {
                        "chartType": "topN",
                        "dataSource": 205,
                        "selectedFields": ["key", "total_cost", "pct"],
                    }
                }
            ],
            "filters": [],
        },
        [cost],
    )
    listed_config = listed["proposal"]["layout"][0]["valueConfig"]
    assert listed_config["topNLabelField"] == "key"
    assert listed_config["topNValueField"] == "total_cost"

    typed_against_role = brief_from_source(
        {
            "id": 401,
            "name": "费用排行",
            "chart_type": ["topN"],
            "field_schema": [
                {"key": "group_name", "title": "分组名称", "value_type": "number"},
                {"key": "fee_text", "title": "费用合计", "value_type": "string"},
            ],
        }
    )
    ignored_type = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "topN", "dataSource": 401}}],
            "filters": [],
        },
        [typed_against_role],
    )
    ignored_config = ignored_type["proposal"]["layout"][0]["valueConfig"]
    assert ignored_config["topNLabelField"] == "group_name"
    assert ignored_config["topNValueField"] == "fee_text"


def test_topn_picks_label_and_metric_not_schema_order():
    from apps.operation_analysis.services.dashboard_widget_draft import draft_proposal_from_candidates

    draft = draft_proposal_from_candidates(
        [
            {
                "id": 197,
                "name": "主机资源使用率Top10",
                "chart_type": ["topN"],
                "fields": [
                    {"name": "rank", "type": "integer", "desc": "排名"},
                    {"name": "display_name", "type": "string", "desc": "主机"},
                    {"name": "usage_percent", "type": "number", "desc": "使用率"},
                ],
                "params": [],
            }
        ]
    )
    config = draft["layout"][0]["valueConfig"]
    assert config["topNLabelField"] == "display_name"
    assert config["topNValueField"] == "usage_percent"
    assert draft["layout"][0]["w"] == 4
    assert draft["layout"][0]["h"] == 3
    assert draft["filters"] == []


def test_line_does_not_split_metric_type_into_multiple_widgets():
    from apps.operation_analysis.services.dashboard_widget_draft import draft_proposal_from_candidates

    draft = draft_proposal_from_candidates(
        [
            {
                "id": 19,
                "name": "主机指标趋势",
                "chart_type": ["line", "bar"],
                "fields": [],
                "params": [
                    {
                        "name": "metric_type",
                        "inputConfig": {
                            "control": "select",
                            "optionsSource": {
                                "type": "static",
                                "staticItems": [
                                    {"label": "CPU", "value": "cpu"},
                                    {"label": "内存", "value": "mem"},
                                ],
                            },
                        },
                    }
                ],
            }
        ]
    )
    assert len(draft["layout"]) == 1
    assert draft["layout"][0]["valueConfig"]["chartType"] == "line"
    assert "dataSourceParams" not in draft["layout"][0]["valueConfig"]


def test_drop_named_widget_keeps_other_ids():
    from apps.operation_analysis.services.dashboard_widget_draft import drop_named_widgets

    revised = drop_named_widgets(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "ai-267-host_count", "name": "主机资源快照 主机数", "valueConfig": {"chartType": "single"}},
                {"i": "ai-267-avg_cpu", "name": "主机资源快照 平均CPU(%)", "valueConfig": {"chartType": "single"}},
            ],
            "filters": [{"id": "department__string", "name": "使用部门"}],
        },
        "去掉主机资源快照 主机数这个单值组件",
    )
    assert [item["i"] for item in revised["layout"]] == ["ai-267-avg_cpu"]
    assert revised["filters"] == [{"id": "department__string", "name": "使用部门"}]
    assert revised["layout"][0].get("x") is None


def test_edit_state_round_trips_widget_ids():
    from apps.operation_analysis.services.dashboard_widget_draft import proposal_from_edit_state

    proposal = proposal_from_edit_state(
        "去掉主机数\n## 仪表盘编辑状态\ndashboardId: 424\nname: 1\nwidgets:\n"
        "- id=ai-267-host_count name=主机资源快照 主机数 chart=single dataSource=267 fields=selected:host_count params=instance_ids= bindings= pos=0,0,6,4\n"
        "- id=ai-267-avg_cpu name=主机资源快照 平均CPU(%) chart=single dataSource=267 fields=selected:avg_cpu params=instance_ids= bindings= pos=4,0,6,4\n"
        "scenes:\n- none\n"
    )
    assert [item["i"] for item in proposal["layout"]] == ["ai-267-host_count", "ai-267-avg_cpu"]
    assert proposal["layout"][0]["valueConfig"]["selectedFields"] == ["host_count"]
    assert proposal["layout"][1]["x"] == 4


def test_draft_packs_three_widgets_per_row_and_keeps_source_description():
    from apps.operation_analysis.services.dashboard_widget_draft import draft_proposal_from_candidates, format_proposal_inventory

    draft = draft_proposal_from_candidates(
        [
            {
                "id": 11,
                "name": "告警趋势A",
                "desc": "当前告警数量随时间变化",
                "chart_type": ["line"],
                "fields": [],
                "params": [],
            },
            {
                "id": 12,
                "name": "告警趋势B",
                "desc": "告警等级随时间变化",
                "chart_type": ["line"],
                "fields": [],
                "params": [],
            },
            {
                "id": 13,
                "name": "告警趋势C",
                "desc": "告警处理健康度",
                "chart_type": ["line"],
                "fields": [],
                "params": [],
            },
            {
                "id": 14,
                "name": "告警来源分布",
                "desc": "按来源查看告警占比",
                "chart_type": ["pie"],
                "fields": [
                    {"name": "name", "type": "string", "desc": "来源"},
                    {"name": "value", "type": "number", "desc": "数量"},
                ],
                "params": [],
            },
        ]
    )
    assert [(item["x"], item["y"], item["w"], item["h"]) for item in draft["layout"]] == [
        (0, 0, 4, 3),
        (4, 0, 4, 3),
        (8, 0, 4, 3),
        (0, 3, 4, 3),
    ]
    assert draft["layout"][0]["description"] == "当前告警数量随时间变化"
    text = format_proposal_inventory(draft)
    assert "组件清单" in text
    assert "说明: 当前告警数量随时间变化" in text
    assert "图表类型: line" in text
    assert "数据源: 11" in text
    assert "告警来源分布" in text
    assert "字段: name、value" in text


def test_prepare_keeps_a_renamed_widget_position_and_width():
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal

    renamed = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "card-1",
                "name": "今日资产",
                "x": 0,
                "y": 0,
                "w": 6,
                "h": 3,
                "valueConfig": {"chartType": "single", "dataSource": 2, "selectedFields": ["value"]},
            },
            {
                "i": "card-2",
                "name": "资产分布",
                "x": 6,
                "y": 0,
                "w": 6,
                "h": 3,
                "valueConfig": {"chartType": "pie", "dataSource": 3, "selectedFields": ["name"]},
            },
            {
                "i": "card-3",
                "name": "资产明细",
                "x": 0,
                "y": 3,
                "w": 12,
                "h": 3,
                "valueConfig": {
                    "chartType": "table",
                    "dataSource": 4,
                    "selectedFields": ["name"],
                    "tableConfig": {"columns": [{"key": "name"}]},
                },
            },
        ],
        "filters": [{"id": "org", "name": "组织"}],
    }
    prepared = prepare_dashboard_proposal(
        renamed,
        [
            {
                "id": 2,
                "name": "资产统计",
                "chart_type": ["single", "bar"],
                "fields": [{"name": "value"}],
                "params": [],
                "option_ready": False,
            },
            {"id": 3, "name": "分布", "chart_type": ["pie"], "fields": [{"name": "name"}, {"name": "count"}], "params": []},
            {"id": 4, "name": "明细", "chart_type": ["table"], "fields": [{"name": "name"}], "params": []},
        ],
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["name"] == "今日资产"
    assert prepared["proposal"]["layout"][0]["w"] == 6


def test_prepare_defaults_extreme_heights_and_keeps_a_requested_height():
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal

    briefs = [
        {"id": 2, "name": "模型总数", "chart_type": ["single"], "fields": [{"name": "value"}], "params": []},
        {"id": 3, "name": "实例趋势", "chart_type": ["line"], "fields": [{"name": "value"}], "params": []},
        {"id": 4, "name": "模型明细", "chart_type": ["table"], "fields": [{"name": "name"}], "params": []},
    ]

    def widget(name, source_id, chart, x, y, height):
        return {
            "i": name,
            "name": name,
            "x": x,
            "y": y,
            "w": 4,
            "h": height,
            "valueConfig": {
                "chartType": chart,
                "dataSource": source_id,
                **({"tableConfig": {"columns": [{"key": "name"}]}} if chart == "table" else {"selectedFields": ["value"]}),
            },
        }

    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                widget("模型总数", 2, "single", 0, 0, 1),
                widget("实例趋势", 3, "line", 0, 8, 1),
                widget("模型明细", 4, "table", 6, 8, 8),
            ],
            "filters": [],
        },
        briefs,
    )

    assert prepared["ok"] is True
    assert [(item["name"], item["y"], item["h"]) for item in prepared["proposal"]["layout"]] == [
        ("模型总数", 0, 3),
        ("实例趋势", 3, 4),
        ("模型明细", 3, 8),
    ]


def test_overflowing_model_widths_snap_to_the_row_count_and_valid_rows_stay():
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal
    from apps.operation_analysis.services.dashboard_widget_draft import fit_layout_to_grid

    briefs = [
        {"id": 2, "name": "资产统计", "chart_type": ["single"], "fields": [{"name": "value"}], "params": []},
        {"id": 3, "name": "分布", "chart_type": ["single"], "fields": [{"name": "value"}], "params": []},
        {"id": 4, "name": "明细", "chart_type": ["single"], "fields": [{"name": "value"}], "params": []},
    ]

    def widget(index, source_id, x, y, width):
        return {
            "i": f"card-{index}",
            "name": f"组件{index}",
            "x": x,
            "y": y,
            "w": width,
            "h": 3,
            "valueConfig": {"chartType": "single", "dataSource": source_id, "selectedFields": ["value"]},
        }

    overflowing = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                widget(1, 2, 0, 0, 7),
                widget(2, 3, 7, 0, 7),
                widget(3, 4, 14, 0, 6),
            ],
            "filters": [],
        },
        briefs,
    )
    assert overflowing["ok"] is True
    assert [(item["x"], item["y"], item["w"]) for item in overflowing["proposal"]["layout"]] == [(0, 0, 7), (7, 0, 7), (14, 0, 6)]

    wider = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                widget(1, 2, 0, 0, 10),
                widget(2, 3, 10, 0, 10),
                widget(3, 4, 20, 0, 10),
            ],
            "filters": [],
        },
        briefs,
    )
    assert wider["ok"] is True
    assert [(item["x"], item["w"]) for item in wider["proposal"]["layout"]] == [(0, 8), (8, 8), (16, 8)]

    four_wide = fit_layout_to_grid(
        [
            {"i": "a", "x": 0, "y": 0, "w": 7, "h": 3},
            {"i": "b", "x": 7, "y": 0, "w": 7, "h": 3},
            {"i": "c", "x": 14, "y": 0, "w": 7, "h": 3},
            {"i": "d", "x": 21, "y": 0, "w": 7, "h": 3},
        ]
    )
    assert [(item["x"], item["w"]) for item in four_wide] == [(0, 3), (3, 3), (6, 3), (9, 3)]

    uneven = fit_layout_to_grid(
        [
            {"i": "wide", "x": 0, "y": 0, "w": 9, "h": 3},
            {"i": "narrow", "x": 9, "y": 0, "w": 4, "h": 3},
        ]
    )
    assert [(item["x"], item["w"]) for item in uneven] == [(0, 8), (8, 4)]

    five = fit_layout_to_grid([{"i": f"n{index}", "x": index * 7, "y": 0, "w": 7, "h": 3} for index in range(5)])
    assert [item["w"] for item in five] == [3, 3, 2, 2, 2]
    assert sum(item["w"] for item in five) == 12

    kept = fit_layout_to_grid(
        [
            {"i": "a", "x": 0, "y": 0, "w": 4, "h": 3},
            {"i": "b", "x": 4, "y": 0, "w": 4, "h": 4},
            {"i": "c", "x": 8, "y": 0, "w": 4, "h": 3},
            {"i": "d", "x": 0, "y": 4, "w": 4, "h": 3},
        ]
    )
    assert [(item["i"], item["x"], item["y"], item["w"], item["h"]) for item in kept] == [
        ("a", 0, 0, 4, 3),
        ("b", 4, 0, 4, 4),
        ("c", 8, 0, 4, 3),
        ("d", 0, 4, 4, 3),
    ]


def test_inventory_describes_four_columns_when_widget_heights_differ():
    from apps.operation_analysis.services.dashboard_widget_draft import format_proposal_inventory

    current = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "trend",
                "name": "告警趋势",
                "x": 0,
                "y": 0,
                "w": 3,
                "h": 3,
                "valueConfig": {"chartType": "line", "dataSource": 193},
            },
            {
                "i": "source",
                "name": "告警来源分布",
                "x": 3,
                "y": 0,
                "w": 3,
                "h": 6,
                "valueConfig": {"chartType": "pie", "dataSource": 214},
            },
        ],
        "filters": [],
    }

    inventory = format_proposal_inventory(current)

    assert [(item["w"], item["h"]) for item in current["layout"]] == [(3, 3), (3, 6)]
    assert "布局：每行最多 4 个组件，每个宽 3；组件高度保持各自设置。" in inventory
    assert "保留方案中各组件的位置与尺寸" not in inventory


def test_classify_implicit_widget_goal_without_chart_noun():
    from apps.operation_analysis.services.dashboard_proposal_service import classify_dashboard_request

    assert classify_dashboard_request("新增一个cmdb的模型实例分类统计") == "extend"
    assert classify_dashboard_request("帮我新增一个cmdb数据概览的仪表盘") == "build"
    assert classify_dashboard_request("在当前仪表盘上新增一个概览") == "extend"
    assert classify_dashboard_request("新增一个概览图表") == "extend"
    assert classify_dashboard_request("增加告警趋势") == "extend"
    assert classify_dashboard_request("补充主机明细") == "extend"
    assert classify_dashboard_request("新增一个CMDB模型") == "none"
    assert classify_dashboard_request("新增用户") == "none"


def test_prepare_keeps_a_written_static_option_and_page_settings():
    brief = brief_from_source(
        {
            "id": 12,
            "name": "费用占比",
            "chart_type": ["single"],
            "field_schema": [{"key": "pct", "title": "费用占比(%)", "value_type": "number"}],
            "params": [
                {
                    "name": "region",
                    "alias_name": "区域",
                    "type": "string",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [{"label": "华东", "value": "east"}, {"label": "华北", "value": "north"}],
                        },
                    },
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 12,
                        "selectedFields": ["pct"],
                        "dataSourceParams": [{"name": "region", "value": "north"}],
                    }
                }
            ],
            "filters": [],
            "otherConfig": {"displayMode": "compact"},
            "refreshInterval": 60,
        },
        [brief],
    )
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert prepared["ok"] is True
    assert config["dataSourceParams"][0]["value"] == "north"
    assert config["unitId"] == "percent"
    assert config["decimalPlaces"] == 2
    assert prepared["proposal"]["otherConfig"] == {"displayMode": "compact"}
    assert prepared["proposal"]["refreshInterval"] == 60000

    dropped = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 12,
                        "selectedFields": ["pct"],
                        "thresholdColors": "red",
                        "dataSourceParams": [{"name": "region", "value": "north"}],
                    }
                }
            ],
            "filters": [],
            "otherConfig": {},
            "refreshInterval": 15,
        },
        [brief],
    )
    dropped_config = dropped["proposal"]["layout"][0]["valueConfig"]
    assert "thresholdColors" not in dropped_config
    assert "otherConfig" not in dropped["proposal"]
    assert "refreshInterval" not in dropped["proposal"]


def _interface_chart_brief():
    return brief_from_source(
        {
            "id": 58,
            "name": "监控接口最新指标",
            "desc": "按监控实例批量查询接口最新指标",
            "chart_type": ["table"],
            "field_schema": [{"key": "instance_id"}, {"key": "ifDescr"}],
            "params": [{"name": "instance_ids", "type": "string", "alias_name": "实例ID列表", "filterType": "params"}],
        }
    )


def _instance_option_brief(
    *,
    source_id=70,
    rest_api="monitor/get_monitor_instance_list",
    name="监控实例列表（选项）",
    desc="监控实例下拉",
):
    return brief_from_source(
        {
            "id": source_id,
            "name": name,
            "desc": desc,
            "rest_api": rest_api,
            "chart_type": [],
            "field_schema": [
                {"key": "instance_id", "title": "实例ID"},
                {"key": "display_name", "title": "设备"},
            ],
            "params": [],
        }
    )


def _table_proposal():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "valueConfig": {
                    "chartType": "table",
                    "dataSource": 58,
                    "tableConfig": {"columns": [{"key": "instance_id"}]},
                }
            }
        ],
        "filters": [],
    }


def test_prepare_does_not_guess_an_option_source_from_field_names():
    from apps.operation_analysis.services.dashboard_proposal_service import option_list_briefs

    briefs = [
        _interface_chart_brief(),
        _instance_option_brief(),
        _instance_option_brief(source_id=71, name="K8S集群实例", desc="K8S Cluster 实例"),
    ]
    prepared = prepare_dashboard_proposal(_table_proposal(), briefs)

    param = prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]
    assert prepared["ok"] is True
    assert "inputConfig" not in param
    assert [item["id"] for item in option_list_briefs(briefs)] == [70, 71]


def test_prepare_keeps_the_option_source_the_model_chose_and_rejects_unknown_fields():
    proposal = _table_proposal()
    proposal["layout"][0]["valueConfig"]["dataSourceParams"] = [
        {
            "name": "instance_ids",
            "inputConfig": {
                "control": "select",
                "multiple": True,
                "optionsSource": {
                    "type": "dynamic",
                    "sourceId": 71,
                    "valueField": "instance_id",
                    "labelField": "display_name",
                },
            },
        }
    ]
    briefs = [
        _interface_chart_brief(),
        _instance_option_brief(),
        _instance_option_brief(source_id=71, name="K8S集群实例", desc="K8S Cluster 实例"),
    ]
    prepared = prepare_dashboard_proposal(proposal, briefs)
    chosen = prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["inputConfig"]["optionsSource"]
    assert prepared["ok"] is True
    assert chosen["sourceId"] == 71

    proposal["layout"][0]["valueConfig"]["dataSourceParams"][0]["inputConfig"]["optionsSource"]["valueField"] = "missing"
    kept = prepare_dashboard_proposal(proposal, briefs)
    kept_param = kept["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]
    assert kept["ok"] is True
    assert kept_param["inputConfig"]["control"] == "select"
    assert kept_param["inputConfig"]["multiple"] is True
    assert "optionsSource" not in kept_param["inputConfig"]
    assert kept["skipped"][0]["reason"] == "options-source-invalid"
    assert kept["pending"] == []


def test_prepare_keeps_a_declared_option_source():
    declared = brief_from_source(
        {
            "id": 58,
            "name": "监控接口最新指标",
            "chart_type": ["table"],
            "field_schema": [{"key": "instance_id"}],
            "params": [
                {
                    "name": "instance_ids",
                    "type": "string",
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "monitor/get_monitor_instance_list"},
                            "valueField": "instance_id",
                            "labelField": "display_name",
                        },
                    },
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(_table_proposal(), [declared, _instance_option_brief(rest_api="other/list")])
    source = prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["inputConfig"]["optionsSource"]
    assert source["sourceRef"]["value"] == "monitor/get_monitor_instance_list"


def test_catalog_search_lists_monitor_sources_including_option_only():
    briefs = [
        brief_from_source(
            {
                "id": 58,
                "name": "监控接口最新指标",
                "tags": ["监控"],
                "chart_type": ["table"],
                "field_schema": [{"key": "instance_id"}, {"key": "ifDescr"}],
            }
        ),
        brief_from_source(
            {
                "id": 70,
                "name": "监控实例列表（选项）",
                "tags": ["monitor"],
                "chart_type": [],
                "field_schema": [{"key": "instance_id"}, {"key": "display_name"}],
            }
        ),
        brief_from_source(
            {
                "id": 3,
                "name": "资产统计",
                "tags": ["CMDB"],
                "chart_type": ["single"],
                "field_schema": [{"key": "value"}],
            }
        ),
    ]

    found = search_briefs([{"text": "现在有哪些监控的数据源", "purpose": "catalog"}], briefs)
    assert {item["id"] for item in found} == {58, 70}

    visual = search_briefs([{"text": "现在有哪些监控的数据源", "purpose": "visualization"}], briefs)
    assert [item["id"] for item in visual] == [58]


def test_bare_catalog_question_lists_visible_sources():
    from apps.operation_analysis.services.dashboard_proposal_service import is_datasource_catalog_question

    briefs = [
        brief_from_source({"id": 1, "name": "资产统计", "chart_type": ["single"], "field_schema": [{"key": "value"}]}),
        brief_from_source(
            {
                "id": 2,
                "name": "机房列表",
                "chart_type": [],
                "field_schema": [{"key": "id"}, {"key": "name"}],
            }
        ),
    ]
    found = search_briefs([{"text": "现在有哪些数据源", "purpose": "catalog"}], briefs)
    assert {item["id"] for item in found} == {1, 2}
    assert is_datasource_catalog_question("现在有哪些监控的数据源") is True
    assert is_datasource_catalog_question("现在有哪些能监控接口流量的数据源") is True
    assert is_datasource_catalog_question("帮我搭建一个监控仪表盘") is False
    assert is_datasource_catalog_question("加一张接口流量表") is False
    assert is_datasource_catalog_question("这个数据源有哪些字段") is False


def _named_line_brief(source_id, name):
    return {
        "id": source_id,
        "name": name,
        "chart_type": ["line"],
        "fields": [
            {"name": "月份名称", "type": "string"},
            {"name": "新建工单数", "type": "number"},
        ],
        "params": [],
    }


def test_unique_datasource_name_is_resolved_to_its_id():
    briefs = [_named_line_brief(index, f"源{index}") for index in range(1, 30)]
    briefs.append(_named_line_brief(224, "叠加图验收"))
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "valueConfig": {
                        "chartType": "line",
                        "dataSource": "叠加图验收",
                        "dimensionField": "月份名称",
                        "valueField": "新建工单数",
                    }
                }
            ],
        },
        briefs,
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["valueConfig"]["dataSource"] == 224


def test_root_overlay_and_colliding_group_id_reach_the_page_config():
    brief = {
        "id": 224,
        "name": "叠加图验收",
        "desc": "数据源说明",
        "chart_type": ["line", "bar"],
        "fields": [
            {"name": "月份名称", "type": "string"},
            {"name": "新建工单数", "type": "number"},
            {"name": "服务台处理", "type": "number"},
        ],
        "params": [],
    }
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "overlay_line_bar_1",
                    "type": "chart",
                    "chartType": "line",
                    "title": "工单新增与服务台处理（折线+柱状叠加）",
                    "dataSource": 224,
                    "dimensionField": "月份名称",
                    "valueField": "新建工单数",
                    "overlayFields": ["服务台处理"],
                    "w": 12,
                    "h": 4,
                    "x": 0,
                    "y": 0,
                }
            ],
            "groups": [{"i": "overlay_line_bar_1", "name": "图表"}],
        },
        [brief],
    )
    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    assert widget["name"] == "工单新增与服务台处理（折线+柱状叠加）"
    assert widget["valueConfig"]["overlayFields"] == ["服务台处理"]
    assert widget["valueConfig"]["chartType"] == "line"
    group = prepared["proposal"]["groups"][0]
    assert group["name"] == "图表"
    assert group["i"] != widget["i"]
    assert widget["groupId"] == group["i"]


def test_omitted_geometry_stays_absent_and_an_explicit_size_is_kept():
    brief = {
        "id": 224,
        "name": "叠加图验收",
        "chart_type": ["line", "bar"],
        "fields": [
            {"name": "月份名称", "type": "string"},
            {"name": "新建工单数", "type": "number"},
            {"name": "开发修复", "type": "number"},
        ],
        "params": [],
    }
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "chart_overlay_1",
                    "chartType": "line",
                    "dataSource": 224,
                    "dimensionField": "月份名称",
                    "valueField": "新建工单数",
                    "overlayFields": ["开发修复"],
                }
            ],
        },
        [brief],
    )
    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    assert widget["valueConfig"]["overlayFields"] == ["开发修复"]
    assert "x" not in widget
    assert "y" not in widget
    assert "w" not in widget
    assert "h" not in widget

    sized = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "chart_overlay_1",
                    "x": 0,
                    "y": 0,
                    "w": 24,
                    "h": 10,
                    "groupId": "group-1",
                    "chartType": "line",
                    "dataSource": 224,
                    "dimensionField": "月份名称",
                    "valueField": "新建工单数",
                    "overlayFields": ["开发修复"],
                }
            ],
            "groups": [{"i": "group-1", "name": "图表"}],
        },
        [brief],
    )
    assert sized["ok"] is True
    placed = sized["proposal"]["layout"][0]
    assert placed["w"] == 24
    assert placed["h"] == 10
    assert placed["groupId"] == "group-1"


def test_same_datasource_composed_on_the_root_is_not_applied():
    brief = _named_line_brief(224, "叠加图验收")
    brief["chart_type"] = ["line", "bar"]
    brief["fields"].append({"name": "服务台处理", "type": "number"})
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "composed_overlay_1",
                    "type": "composedLineBar",
                    "dataSource": 224,
                    "sources": [
                        {"chartType": "bar", "dataSource": 224, "dimensionField": "月份名称", "valueField": "新建工单数"},
                        {"chartType": "line", "dataSource": 224, "dimensionField": "月份名称", "valueField": "服务台处理"},
                    ],
                }
            ],
        },
        [brief],
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "same_source_composed"
    assert "proposal" not in prepared


def test_duplicate_datasource_name_is_not_guessed_and_stays_in_the_index():
    from apps.operation_analysis.services.dashboard_proposal_service import _source_index_for_missing

    briefs = [_named_line_brief(index, "源" * 12) for index in range(1, 40)]
    briefs.extend([_named_line_brief(224, "叠加图验收"), _named_line_brief(225, "叠加图验收")])
    result = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "valueConfig": {
                        "chartType": "line",
                        "dataSource": "叠加图验收",
                        "dimensionField": "月份名称",
                        "valueField": "新建工单数",
                    }
                }
            ],
        },
        briefs,
    )
    assert result["ok"] is False
    assert result["pending"][0]["reason"] == "datasource_not_found"
    assert [item["id"] for item in result["sources"][:2]] == [224, 225]
    indexed = _source_index_for_missing(briefs, [{"reason": "datasource_not_found", "dataSource": "叠加图验收"}])
    assert [item["id"] for item in indexed[:2]] == [224, 225]


def _count_source():
    return brief_from_source(
        {
            "id": 200,
            "name": "监控实例数量统计",
            "desc": "不选分类就是全部实例",
            "chart_type": ["single"],
            "field_schema": [{"key": "instance_count", "title": "实例数量", "value_type": "number"}],
            "params": [
                {
                    "name": "status",
                    "alias_name": "状态",
                    "desc": "实例状态",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [{"label": "启用", "value": "active"}, {"label": "停用", "value": "inactive"}],
                        },
                    },
                },
                {
                    "name": "monitor_object_type_ids",
                    "alias_name": "分类",
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "monitor/list_monitor_object_type_options"},
                            "valueField": "id",
                            "labelField": "display_name",
                        },
                    },
                },
                {
                    "name": "monitor_object_id",
                    "alias_name": "监控对象",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "monitor/list_monitor_objects_by_type"},
                            "valueField": "id",
                            "labelField": "name",
                            "queryParams": {"monitor_object_type_ids": {"ref": "monitor_object_type_ids"}},
                        },
                    },
                },
            ],
        }
    )


def _count_proposal(params, **root):
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "card-1",
                **root,
                "valueConfig": {
                    "chartType": "single",
                    "dataSource": 200,
                    "selectedFields": ["instance_count"],
                    "dataSourceParams": params,
                },
            }
        ],
    }


def test_param_options_keep_upstream_and_resolve_the_declared_choice():
    source = _count_source()
    monitor_object = next(item for item in source["params"] if item["name"] == "monitor_object_id")
    assert monitor_object["inputConfig"]["optionsSource"]["queryParams"] == {"monitor_object_type_ids": {"ref": "monitor_object_type_ids"}}
    assert next(item for item in source["params"] if item["name"] == "status")["desc"] == "实例状态"

    labeled = prepare_dashboard_proposal(
        _count_proposal([{"name": "status", "value": "启用"}]),
        [source],
    )
    assert labeled["ok"] is True
    status = next(item for item in labeled["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if item["name"] == "status")
    assert status["value"] == "active"

    rejected = prepare_dashboard_proposal(
        _count_proposal([{"name": "status", "value": "不存在"}]),
        [source],
    )
    assert rejected["ok"] is False
    assert rejected["reason"] == "param_option"
    assert rejected["pending"][0]["choices"] == [{"label": "启用", "value": "active"}, {"label": "停用", "value": "inactive"}]

    calls = []

    def option_rows(source_id, source_ref, query):
        calls.append((source_ref, query))
        value = source_ref.get("value") if isinstance(source_ref, dict) else source_ref
        if str(value).endswith("type_options"):
            return [{"id": 3, "display_name": "主机"}]
        assert query["monitor_object_type_ids"] == [3]
        return [{"id": 9, "name": "web"}]

    named = prepare_dashboard_proposal(
        _count_proposal([{"name": "monitor_object_type_ids", "value": ["主机"]}]),
        [source],
        option_rows=option_rows,
    )
    assert named["ok"] is True
    category = next(item for item in named["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if item["name"] == "monitor_object_type_ids")
    assert category["value"] == [3]

    foreign = prepare_dashboard_proposal(
        _count_proposal([{"name": "monitor_object_type_ids", "value": ["25"]}]),
        [source],
        option_rows=option_rows,
    )
    assert foreign["ok"] is False
    assert foreign["pending"][0]["choices"] == [{"label": "主机", "value": 3}]
    assert "proposal" not in foreign

    blocked = prepare_dashboard_proposal(
        _count_proposal([{"name": "monitor_object_id", "value": "web"}]),
        [source],
        option_rows=option_rows,
    )
    assert blocked["ok"] is False
    assert blocked["pending"][0]["missingUpstream"] == "monitor_object_type_ids"
    assert all(not str(ref.get("value") if isinstance(ref, dict) else ref).endswith("objects_by_type") for ref, _query in calls)

    calls.clear()
    both = prepare_dashboard_proposal(
        _count_proposal(
            [
                {"name": "monitor_object_type_ids", "value": ["主机"]},
                {"name": "monitor_object_id", "value": "web"},
            ]
        ),
        [source],
        option_rows=option_rows,
    )
    assert both["ok"] is True
    written = {item["name"]: item["value"] for item in both["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if "value" in item}
    assert written["monitor_object_type_ids"] == [3]
    assert written["monitor_object_id"] == 9
    assert calls[-1][1] == {"monitor_object_type_ids": [3]}


def test_root_chart_config_is_folded_into_value_config():
    source = _count_source()
    prepared = prepare_dashboard_proposal(
        _count_proposal(
            [],
            singleStyle={"showIcon": True, "iconKey": "cc-host", "iconPosition": "left", "iconSize": 48},
            interaction={"kind": "url", "name": "详情", "url": "https://example.test", "openMode": "blank"},
        ),
        [source],
    )
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert prepared["ok"] is True
    assert config["singleStyle"] == {
        "showIcon": True,
        "iconSource": "builtin",
        "iconKey": "cc-host",
        "iconPosition": "left",
    }
    assert config["interaction"]["url"] == "https://example.test"
    assert config["interaction"]["kind"] == "title"
    assert config["interaction"]["openMode"] == "sameTab"
    assert "iconSize" not in config["singleStyle"]


def test_loose_icon_fields_use_a_catalog_id_and_link_open_mode():
    source = _count_source()
    named = prepare_dashboard_proposal(
        _count_proposal(
            [],
            showIcon=True,
            iconKey="cc-host",
            iconPosition="left",
            iconSize="large",
            interaction={"enable": True, "type": "link", "url": "/ops-analysis/view?type=monitor", "openInNewTab": True, "titleLink": True},
        ),
        [source],
    )
    config = named["proposal"]["layout"][0]["valueConfig"]
    assert named["ok"] is True
    assert config["singleStyle"] == {
        "showIcon": True,
        "iconSource": "builtin",
        "iconKey": "cc-host",
        "iconPosition": "left",
        "iconSize": "large",
    }
    assert "iconKey" not in named["proposal"]["layout"][0]
    assert config["interaction"] == {
        "kind": "title",
        "name": "",
        "url": "/ops-analysis/view?type=monitor",
        "openMode": "newTab",
    }

    unnamed = prepare_dashboard_proposal(_count_proposal([], showIcon=True), [source])
    assert unnamed["proposal"]["layout"][0]["valueConfig"]["singleStyle"]["iconKey"] == "cc-default"

    ambiguous = prepare_dashboard_proposal(_count_proposal([], showIcon=True, iconKey="主机"), [source])
    assert ambiguous["ok"] is False
    assert ambiguous["reason"] == "icon_key"
    assert {item["value"] for item in ambiguous["pending"][0]["choices"]} == {"cc-host", "mm-host"}

    rejected = prepare_dashboard_proposal(_count_proposal([], showIcon=True, iconKey="monitor"), [source])
    assert rejected["ok"] is False
    assert rejected["reason"] == "icon_key"
    assert rejected["pending"][0]["iconKey"] == "monitor"
    assert "proposal" not in rejected


def test_sum_uses_the_selected_field_and_unmatched_required_params_are_not_filled():
    source = _count_source()
    summed = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "card-1",
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 200,
                        "selectedFields": ["instance_count"],
                        "scalarCalc": {"method": "sum"},
                    },
                }
            ],
        },
        [source],
    )
    assert summed["ok"] is True
    assert summed["proposal"]["layout"][0]["valueConfig"]["scalarCalc"] == {"method": "sum", "field": "instance_count"}

    region = brief_from_source(
        {
            "id": 126,
            "name": "云区域资源分布",
            "chart_type": ["multiValue"],
            "field_schema": [{"key": "model_name"}, {"key": "value", "value_type": "number"}],
            "params": [
                {
                    "name": "cloud_region_ids",
                    "alias_name": "云区域",
                    "required": True,
                    "filterType": "params",
                    "value": [],
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "cmdb/get_cloud_region_options"},
                            "valueField": "id",
                            "labelField": "name",
                        },
                    },
                },
                {
                    "name": "model_asst_ids",
                    "alias_name": "模型关联",
                    "required": True,
                    "filterType": "params",
                    "value": [],
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "cmdb/get_model_association_options"},
                            "valueField": "model_asst_id",
                            "labelField": "label",
                            "queryParams": {"cloud_region_ids": {"ref": "cloud_region_ids"}},
                        },
                    },
                },
            ],
        }
    )
    calls = []

    def option_rows(source_id, source_ref, query):
        calls.append(query)
        value = source_ref.get("value") if isinstance(source_ref, dict) else source_ref
        if str(value).endswith("region_options"):
            return [{"id": 7, "name": "默认云区域"}]
        assert query["cloud_region_ids"] == [7]
        return [{"model_asst_id": "host_run", "label": "主机"}]

    filled = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "biz",
                    "valueConfig": {
                        "chartType": "multiValue",
                        "dataSource": 126,
                        "multiValueLabelField": "model_name",
                        "multiValueValueField": "value",
                        "dataSourceParams": [
                            {"name": "cloud_region_ids", "value": []},
                            {"name": "model_asst_ids", "value": []},
                        ],
                    },
                }
            ],
        },
        [region],
        option_rows=option_rows,
    )
    assert filled["ok"] is False
    assert filled["reason"] == "pending"
    assert {item.get("name") for item in filled["pending"] if item.get("reason") == "required_param"} == {
        "cloud_region_ids",
        "model_asst_ids",
    }
    written = {item["name"]: item.get("value") for item in filled["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert written["cloud_region_ids"] in (None, "", [])
    assert written["model_asst_ids"] in (None, "", [])
    assert "filledParams" not in filled

    empty = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "biz",
                    "valueConfig": {
                        "chartType": "multiValue",
                        "dataSource": 126,
                        "multiValueLabelField": "model_name",
                        "multiValueValueField": "value",
                    },
                }
            ],
        },
        [region],
        option_rows=lambda source_id, source_ref, query: [],
    )
    assert empty["ok"] is False
    assert empty["reason"] == "param_option"
    assert "proposal" not in empty


def _resource_proposal():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "biz",
                "valueConfig": {
                    "chartType": "multiValue",
                    "dataSource": 126,
                    "multiValueLabelField": "model_name",
                    "multiValueValueField": "value",
                    "dataSourceParams": [
                        {"name": "cloud_region_ids", "value": []},
                        {"name": "model_asst_ids", "value": []},
                    ],
                },
            }
        ],
    }


def test_required_params_follow_a_unique_utterance_match_and_otherwise_ask():
    region = brief_from_source(
        {
            "id": 126,
            "name": "云区域资源分布",
            "desc": "默认看华南的主机运行",
            "chart_type": ["multiValue"],
            "field_schema": [{"key": "model_name"}, {"key": "value", "value_type": "number"}],
            "params": [
                {
                    "name": "cloud_region_ids",
                    "alias_name": "云区域",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "cmdb/get_cloud_region_options"},
                            "valueField": "id",
                            "labelField": "name",
                        },
                    },
                },
                {
                    "name": "model_asst_ids",
                    "alias_name": "模型关联",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "cmdb/get_model_association_options"},
                            "valueField": "model_asst_id",
                            "labelField": "label",
                            "queryParams": {"cloud_region_ids": {"ref": "cloud_region_ids"}},
                        },
                    },
                },
            ],
        }
    )
    queries = []

    def option_rows(source_id, source_ref, query):
        queries.append(dict(query))
        value = source_ref.get("value") if isinstance(source_ref, dict) else source_ref
        if str(value).endswith("region_options"):
            return [{"id": 7, "name": "默认云区域"}, {"id": 8, "name": "华南"}]
        return [
            {"model_asst_id": "host_run", "label": "主机运行"},
            {"model_asst_id": "biz_include", "label": "业务包含"},
        ]

    named = prepare_dashboard_proposal(_resource_proposal(), [region], option_rows=option_rows, utterance="看华南的业务包含")
    assert named["ok"] is True
    named_values = {item["name"]: item["value"] for item in named["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert named_values == {"cloud_region_ids": [8], "model_asst_ids": ["biz_include"]}
    assert queries[-1]["cloud_region_ids"] == [8]
    assert all(item["fromUtterance"] is True for item in named["filledParams"])

    several = prepare_dashboard_proposal(
        _resource_proposal(),
        [region],
        option_rows=option_rows,
        utterance="默认云区域和华南，只要主机运行",
    )
    several_values = {item["name"]: item["value"] for item in several["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert several_values == {"cloud_region_ids": [7, 8], "model_asst_ids": ["host_run"]}
    assert queries[-1]["cloud_region_ids"] == [7, 8]

    fallback = prepare_dashboard_proposal(_resource_proposal(), [region], option_rows=option_rows, utterance="搭一个资源总览")
    assert fallback["ok"] is False
    assert fallback["reason"] == "pending"
    assert {item.get("name") for item in fallback["pending"] if item.get("reason") == "required_param"} == {
        "cloud_region_ids",
        "model_asst_ids",
    }
    fallback_values = {item["name"]: item.get("value") for item in fallback["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert fallback_values["cloud_region_ids"] in (None, "", [])
    assert fallback_values["model_asst_ids"] in (None, "", [])
    assert "filledParams" not in fallback

    status = brief_from_source(
        {
            "id": 11,
            "name": "状态统计",
            "desc": "停用主机",
            "chart_type": ["single"],
            "field_schema": [{"key": "total", "title": "停用", "value_type": "number"}],
            "params": [
                {
                    "name": "status",
                    "alias_name": "状态",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [
                                {"label": "启用", "value": "active"},
                                {"label": "停用", "value": "inactive"},
                            ],
                        },
                    },
                }
            ],
        }
    )

    def status_proposal():
        return {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "status-card",
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 11,
                        "selectedFields": ["total"],
                        "dataSourceParams": [{"name": "status", "value": []}],
                    },
                }
            ],
        }

    picked = prepare_dashboard_proposal(status_proposal(), [status], utterance="看停用的")
    assert picked["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "inactive"
    assert picked["filledParams"] == [
        {"widget": "status-card", "name": "status", "alias": "状态", "label": ["停用"], "value": "inactive", "fromUtterance": True}
    ]
    by_value = prepare_dashboard_proposal(status_proposal(), [status], utterance="用 inactive")
    assert by_value["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "inactive"
    ambiguous = prepare_dashboard_proposal(status_proposal(), [status], utterance="启用和停用都要")
    assert ambiguous["ok"] is False
    assert ambiguous["reason"] == "pending"
    assert ambiguous["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0].get("value") in (None, "", [])
    ignored_desc = prepare_dashboard_proposal(status_proposal(), [status], utterance="看一下数量")
    assert ignored_desc["ok"] is False
    assert ignored_desc["reason"] == "pending"
    assert ignored_desc["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0].get("value") in (None, "", [])


def _live_canvas():
    return {
        "widgets": [
            {"i": "mc-instance-status", "name": "监控实例启用与停用分布"},
            {"i": "mc-plugin-source", "name": "采集插件内置与自定义构成"},
            {"i": "mc-policy-status", "name": "告警策略启用与禁用分布"},
            {"i": "mc-kpi-object", "name": "监控对象总数"},
        ],
        "groups": [{"i": "group-1", "name": "图表"}],
    }


def test_editing_dashboard_id_comes_only_from_the_edit_snapshot():
    from apps.operation_analysis.services.dashboard_proposal_service import editing_dashboard_id_from_page_context
    from apps.opspilot.services.skill_channel_chat_service import _remember_dashboard_canvas

    page = {
        "sections": [
            {"id": "dashboard-canvas-targets", "content": json.dumps({"widgets": [], "groups": []})},
            {"id": "dashboard-edit-state", "content": json.dumps({"dashboardId": "7", "layout": []})},
        ]
    }
    assert editing_dashboard_id_from_page_context(page) == 7
    params = {}
    _remember_dashboard_canvas(params, page)
    assert params["editing_dashboard_id"] == 7
    assert "dashboardId" not in params["dashboard_canvas"]

    short_list = {"sections": [page["sections"][0]]}
    assert editing_dashboard_id_from_page_context(short_list) is None
    overflow = {"sections": [{"id": "dashboard-edit-state", "content": "仪表盘编辑配置过长，已省略。"}]}
    assert editing_dashboard_id_from_page_context(overflow) is None
    unsaved = {"sections": [{"id": "dashboard-edit-state", "content": json.dumps({"dashboardId": "current", "layout": []})}]}
    assert editing_dashboard_id_from_page_context(unsaved) is None

    from apps.operation_analysis.services.dashboard_proposal_service import edit_state_too_long_from_page_context

    too_long = "仪表盘编辑配置过长，本轮无法安全搭盘。请先减少组件后再描述调整。"
    assert edit_state_too_long_from_page_context({"sections": [{"id": "dashboard-edit-state", "content": too_long}]}) is True
    assert edit_state_too_long_from_page_context(overflow) is False
    assert edit_state_too_long_from_page_context(unsaved) is False
    assert edit_state_too_long_from_page_context(short_list) is False
    remembered = {}
    _remember_dashboard_canvas(remembered, {"sections": [{"id": "dashboard-edit-state", "content": too_long}]})
    assert remembered.get("edit_state_too_long") is True
    assert "editing_dashboard_id" not in remembered
    assert "dashboardId" not in remembered.get("dashboard_canvas", {})


def test_canvas_targets_come_from_the_page_snapshot():
    from apps.operation_analysis.services.dashboard_proposal_service import dashboard_canvas_targets

    snapshot = {
        "snapshotVersion": "1.0",
        "layout": [
            {"i": "group-1", "itemType": "group", "name": "图表"},
            {"i": "mc-instance-status", "name": "监控实例启用与停用分布"},
        ],
    }
    targets = dashboard_canvas_targets({"sections": [{"id": "dashboard-edit-state", "content": json.dumps(snapshot, ensure_ascii=False)}]})
    assert targets == {
        "widgets": [{"i": "mc-instance-status", "name": "监控实例启用与停用分布"}],
        "groups": [{"i": "group-1", "name": "图表"}],
    }


def test_canvas_targets_prefer_the_short_list_when_the_snapshot_is_replaced():
    from apps.operation_analysis.services.dashboard_proposal_service import dashboard_canvas_targets

    compact = {
        "widgets": [
            {"i": "mc-instance-status", "name": "监控实例启用与停用分布"},
            {"i": "mc-plugin-source", "name": "采集插件内置与自定义构成"},
            {"i": "mc-policy-status", "name": "告警策略启用与禁用分布"},
        ],
        "groups": [{"i": "group-1", "name": "图表"}],
    }
    page = {
        "sections": [
            {"id": "dashboard-canvas-targets", "content": json.dumps(compact, ensure_ascii=False)},
            {"id": "dashboard-edit-state", "content": "仪表盘编辑配置过长，本轮无法安全搭盘。请先减少组件后再描述调整。"},
        ]
    }
    assert dashboard_canvas_targets(page) == compact
    assert dashboard_canvas_targets({"sections": page["sections"][1:]}) is None


def test_removed_items_with_only_a_name_retarget_from_the_short_canvas_list():
    canvas = _live_canvas()
    deleted = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"name": "监控实例启用与停用分布", "removed": True},
                {"name": "采集插件内置与自定义构成", "removed": True},
                {"name": "告警策略启用与禁用分布", "removed": True},
            ],
        },
        [],
        utterance="删掉这三个饼图",
        canvas=canvas,
    )
    assert deleted["ok"] is True
    assert {item["i"] for item in deleted["proposal"]["layout"]} == {
        "mc-instance-status",
        "mc-plugin-source",
        "mc-policy-status",
    }


def test_named_canvas_items_are_retargeted_and_unnamed_items_stay():
    canvas = _live_canvas()
    deleted = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "comp_inst_pie", "removed": True},
                {"i": "comp_plugin_pie", "removed": True},
                {"i": "comp_policy_pie", "removed": True},
            ],
        },
        [],
        utterance="删掉“监控实例启用与停用分布”“采集插件内置与自定义构成”“告警策略启用与禁用分布”这三个组件，其他保留",
        canvas=canvas,
    )
    assert deleted["ok"] is True
    assert {item["i"] for item in deleted["proposal"]["layout"]} == {
        "mc-instance-status",
        "mc-plugin-source",
        "mc-policy-status",
    }
    assert all(item["removed"] is True for item in deleted["proposal"]["layout"])
    assert "mc-kpi-object" not in {item["i"] for item in deleted["proposal"]["layout"]}

    missed = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "comp_inst_pie", "removed": True}]},
        [],
        utterance="删掉不存在的图",
        canvas=canvas,
    )
    assert missed["ok"] is False
    assert missed["reason"] == "canvas_target"
    assert "proposal" not in missed
    assert {item["i"] for item in missed["widgets"]} == {
        "mc-instance-status",
        "mc-plugin-source",
        "mc-policy-status",
        "mc-kpi-object",
    }

    removed_group = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [], "groups": [{"i": "fake-group", "removed": True}]},
        [],
        utterance="删掉图表分组",
        canvas=canvas,
    )
    assert removed_group["ok"] is True
    assert removed_group["proposal"]["groups"] == [{"i": "group-1", "removed": True}]

    renamed = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [], "groups": [{"i": "fake-group", "name": "趋势"}]},
        [],
        utterance="把图表分组改名为趋势",
        canvas=canvas,
    )
    assert renamed["ok"] is True
    assert renamed["proposal"]["groups"][0]["i"] == "group-1"
    assert renamed["proposal"]["groups"][0]["name"] == "趋势"

    added_group = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [], "groups": [{"i": "new-group", "name": "备注"}]},
        [],
        utterance="新建分组叫备注",
        canvas=canvas,
    )
    assert added_group["proposal"]["groups"][0]["i"] == "new-group"

    edited = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "comp_inst_pie",
                    "name": "监控实例启用与停用分布",
                    "h": 20,
                    "groupId": "图表",
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 200,
                        "selectedFields": ["instance_count"],
                    },
                }
            ],
        },
        [_count_source()],
        utterance="把监控实例启用与停用分布放进图表分组，高度改成20",
        canvas=canvas,
    )
    assert edited["ok"] is True
    widget = edited["proposal"]["layout"][0]
    assert widget["i"] == "mc-instance-status"
    assert widget["h"] == 20
    assert widget["groupId"] == "group-1"

    added = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "new-card",
                    "name": "实例数量",
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 200,
                        "selectedFields": ["instance_count"],
                    },
                }
            ],
        },
        [_count_source()],
        utterance="加一张实例数量",
        canvas=canvas,
    )
    assert added["ok"] is True
    assert added["proposal"]["layout"][0]["i"] == "new-card"


def _new_overview_card(**extra):
    return {
        "i": "card-new",
        "name": "监控对象",
        "valueConfig": {
            "chartType": "single",
            "dataSource": 200,
            "selectedFields": ["instance_count"],
        },
        **extra,
    }


def test_new_widget_group_name_is_rewritten_to_the_new_group_id():
    """groupId 写成这次新建分组的唯一名称时，改成该分组编号。"""
    for canvas in ({"widgets": [], "groups": []}, None):
        prepared = prepare_dashboard_proposal(
            {
                "schemaVersion": "1.0",
                "groups": [{"i": "g1", "name": "总览指标"}],
                "layout": [_new_overview_card(groupId="总览指标")],
            },
            [_count_source()],
            utterance="帮我搭建一个监控中心仪表盘",
            canvas=canvas,
        )
        assert prepared["ok"] is True
        widget = prepared["proposal"]["layout"][0]
        assert widget["i"] == "card-new"
        assert widget["name"] == "监控对象"
        assert widget["valueConfig"]["selectedFields"] == ["instance_count"]
        assert widget["groupId"] == "g1"
        assert not any(item.get("reason") == "group-unmatched" for item in prepared.get("skipped") or [])


def test_widget_group_name_matches_a_group_declared_on_the_layout():
    """分组写在 layout 里时，组件用它的唯一名称，同样改成该分组编号。"""
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "group-1", "type": "group", "name": "旧组"},
                _new_overview_card(groupId="旧组"),
            ],
        },
        [_count_source()],
        utterance="帮我搭建一个监控中心仪表盘",
    )
    assert prepared["ok"] is True
    widget = next(item for item in prepared["proposal"]["layout"] if item.get("i") == "card-new")
    assert widget["groupId"] == "group-1"
    assert {item["i"] for item in prepared["proposal"]["groups"]} == {"group-1"}
    assert not any(item.get("reason") == "group-unmatched" for item in prepared.get("skipped") or [])


def test_unmatched_group_id_keeps_the_widget_and_reports_it_did_not_join():
    """groupId 对不上任何分组时，其余配置仍写入，并说明这个组件没有进组。"""
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "groups": [{"i": "g1", "name": "总览指标"}],
            "layout": [_new_overview_card(groupId="不存在的组")],
        },
        [_count_source()],
        utterance="帮我搭建一个监控中心仪表盘",
        canvas={"widgets": [], "groups": []},
    )
    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    assert widget["name"] == "监控对象"
    assert widget["valueConfig"]["chartType"] == "single"
    assert widget["valueConfig"]["selectedFields"] == ["instance_count"]
    assert "groupId" not in widget
    assert prepared["proposal"]["groups"] == [{"i": "g1", "name": "总览指标"}]
    assert prepared["skipped"] == [{"i": "card-new", "name": "监控对象", "reason": "group-unmatched"}]
    assert not any(item.get("reason") == "group-unmatched" for item in prepared.get("pending") or [])

    ambiguous = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "groups": [{"i": "g1", "name": "总览指标"}, {"i": "g2", "name": "总览指标"}],
            "layout": [_new_overview_card(groupId="总览指标")],
        },
        [_count_source()],
        utterance="帮我搭建一个监控中心仪表盘",
        canvas={"widgets": [], "groups": []},
    )
    assert ambiguous["ok"] is True
    assert "groupId" not in ambiguous["proposal"]["layout"][0]
    assert ambiguous["skipped"] == [{"i": "card-new", "name": "监控对象", "reason": "group-unmatched"}]

    named_in_the_sentence = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [_new_overview_card(groupId="总览指标")],
        },
        [_count_source()],
        utterance="把监控对象放进图表分组",
        canvas={
            "widgets": [],
            "groups": [
                {"i": "g1", "name": "总览指标"},
                {"i": "g2", "name": "总览指标"},
                {"i": "g3", "name": "图表"},
            ],
        },
    )
    assert named_in_the_sentence["ok"] is True
    assert "groupId" not in named_in_the_sentence["proposal"]["layout"][0]
    assert named_in_the_sentence["skipped"] == [{"i": "card-new", "name": "监控对象", "reason": "group-unmatched"}]

    named_only_in_the_sentence = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [_new_overview_card(groupId="不存在的组")],
        },
        [_count_source()],
        utterance="把监控对象放进图表分组",
        canvas=_live_canvas(),
    )
    assert named_only_in_the_sentence["ok"] is True
    assert "groupId" not in named_only_in_the_sentence["proposal"]["layout"][0]
    assert named_only_in_the_sentence["skipped"] == [{"i": "card-new", "name": "监控对象", "reason": "group-unmatched"}]


def test_same_group_listed_on_the_canvas_and_in_the_proposal_still_matches_its_name():
    """画布和方案都写了同一个分组时，名称仍对上这一个编号，不当成对不上。"""
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "groups": [{"i": "group-1", "name": "图表"}],
            "layout": [
                {
                    "i": "mc-instance-status",
                    "name": "监控实例启用与停用分布",
                    "groupId": "图表",
                    "h": 20,
                    "valueConfig": {
                        "chartType": "single",
                        "dataSource": 200,
                        "selectedFields": ["instance_count"],
                    },
                }
            ],
        },
        [_count_source()],
        utterance="高度改成20",
        canvas=_live_canvas(),
    )
    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    assert widget["i"] == "mc-instance-status"
    assert widget["h"] == 20
    assert widget["groupId"] == "group-1"
    assert not any(item.get("reason") == "group-unmatched" for item in prepared.get("skipped") or [])


def test_group_id_follows_a_group_retargeted_onto_the_canvas():
    """方案里的分组编号被改成画布上已有分组后，组件上的同一个编号跟着改。"""
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "groups": [{"i": "g-new", "name": "图表"}],
            "layout": [_new_overview_card(groupId="g-new")],
        },
        [_count_source()],
        utterance="把监控对象放进图表分组",
        canvas=_live_canvas(),
    )
    assert prepared["ok"] is True
    widget = prepared["proposal"]["layout"][0]
    assert widget["i"] == "card-new"
    assert widget["groupId"] == "group-1"
    assert prepared["proposal"]["groups"][0]["i"] == "group-1"
    assert not any(item.get("reason") == "group-unmatched" for item in prepared.get("skipped") or [])


def test_new_groups_written_inside_layout_are_lifted():
    canvas = {
        "dashboardId": "109",
        "widgets": [
            {"i": "draft-1", "name": "CMDB 模型概览｜采集任务状态", "chartType": "single", "dataSource": 25, "h": 10, "groupId": "group-cmdb-overview"},
            {"i": "draft-2", "name": "CMDB 模型实例数 TopN", "chartType": "topN", "dataSource": 24, "h": 10, "groupId": "group-cmdb-overview"},
            {"i": "draft-3", "name": "CMDB 模型实例变更趋势", "chartType": "line", "dataSource": 23, "h": 10, "groupId": "group-cmdb-overview"},
        ],
        "groups": [{"i": "group-cmdb-overview", "name": "CMDB 模型概览"}],
    }
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "draft-1", "groupId": "group-task-status"},
                {"i": "draft-2", "groupId": "group-model-topn"},
                {"i": "draft-3", "groupId": "group-change-trend"},
                {"i": "group-task-status", "itemType": "group", "name": "采集任务状态"},
                {"i": "group-model-topn", "itemType": "group", "name": "模型实例排行"},
                {"i": "group-change-trend", "itemType": "group", "name": "变更趋势"},
                {"i": "group-cmdb-overview", "removed": True},
            ],
        },
        [],
        utterance="把它们分成3个不一样的分组吧",
        canvas=canvas,
    )
    assert prepared["ok"] is True, prepared
    groups = {item["i"]: item for item in prepared["proposal"]["groups"]}
    assert groups["group-task-status"]["name"] == "采集任务状态"
    assert groups["group-model-topn"]["name"] == "模型实例排行"
    assert groups["group-change-trend"]["name"] == "变更趋势"
    membership = {item["i"]: item.get("groupId") for item in prepared["proposal"]["layout"] if item.get("removed") is not True}
    assert membership == {
        "draft-1": "group-task-status",
        "draft-2": "group-model-topn",
        "draft-3": "group-change-trend",
    }


def test_existing_group_renamed_from_layout_item_still_prepares():
    canvas = {
        "dashboardId": "109",
        "widgets": [
            {"i": "draft-1", "name": "采集任务状态", "chartType": "single", "dataSource": 25, "h": 10, "groupId": "group-cmdb-overview"},
        ],
        "groups": [{"i": "group-cmdb-overview", "name": "CMDB 模型概览"}],
    }
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "group-cmdb-overview", "itemType": "group", "name": "概览"}]},
        [],
        utterance="把分组改名为概览",
        canvas=canvas,
    )
    assert prepared["ok"] is True, prepared
    assert prepared["proposal"]["groups"][0]["i"] == "group-cmdb-overview"
    assert prepared["proposal"]["groups"][0]["name"] == "概览"


def test_new_groups_without_members_are_still_applied():
    """只新建分组、没有组件入组时，不因此拒绝整份方案。"""
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "groups": [{"i": "g1", "name": "总览指标"}, {"i": "g2", "name": "实例分布"}],
            "layout": [_new_overview_card()],
        },
        [_count_source()],
        utterance="帮我搭建一个监控中心仪表盘",
        canvas={"widgets": [], "groups": []},
    )
    assert prepared["ok"] is True
    assert [item["name"] for item in prepared["proposal"]["groups"]] == ["总览指标", "实例分布"]
    widget = prepared["proposal"]["layout"][0]
    assert widget["i"] == "card-new"
    assert "groupId" not in widget
    assert not any(item.get("reason") == "group-unmatched" for item in prepared.get("skipped") or [])

    only_groups = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "groups": [{"i": "g1", "name": "总览指标"}], "layout": []},
        [],
        utterance="新建一个总览指标分组",
        canvas={"widgets": [], "groups": []},
    )
    assert only_groups["ok"] is True
    assert only_groups["proposal"]["groups"][0]["name"] == "总览指标"


def _status_items():
    return [{"label": "启用", "value": "active"}, {"label": "停用", "value": "inactive"}]


def _status_brief(*, required, default=None, filter_type="params", items=_status_items(), desc=""):
    param = {
        "name": "status",
        "alias_name": "状态",
        "required": required,
        "filterType": filter_type,
        "inputConfig": {
            "control": "select",
            "optionsSource": {"type": "static", "staticItems": items},
        },
    }
    if default is not None:
        param["default"] = default
    if desc:
        param["desc"] = desc
    return brief_from_source(
        {
            "id": 11,
            "name": "状态统计",
            "desc": desc,
            "chart_type": ["single"],
            "field_schema": [{"key": "total", "title": "数量", "value_type": "number"}],
            "params": [param],
        }
    )


def _status_card(params=None):
    config = {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}
    if params is not None:
        config["dataSourceParams"] = params
    return {"schemaVersion": "1.0", "layout": [{"i": "status-card", "valueConfig": config}]}


def _param_by_name(result, name):
    params = result["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]
    return next(item for item in params if item["name"] == name)


def test_optional_static_param_stays_empty_when_the_utterance_does_not_name_it():
    brief = _status_brief(required=False)
    omitted = prepare_dashboard_proposal(_status_card(), [brief], utterance="搭一张数量卡")
    assert omitted["ok"] is True
    assert "value" not in _param_by_name(omitted, "status")
    assert "filledParams" not in omitted

    blank = prepare_dashboard_proposal(_status_card([{"name": "status", "value": ""}]), [brief], utterance="搭一张数量卡")
    assert blank["ok"] is True
    assert _param_by_name(blank, "status").get("value") in (None, "")
    assert "filledParams" not in blank

    written = prepare_dashboard_proposal(_status_card([{"name": "status", "value": "inactive"}]), [brief], utterance="搭一张数量卡")
    assert written["ok"] is True
    assert _param_by_name(written, "status")["value"] == "inactive"


def test_optional_declared_default_is_not_written_when_the_utterance_does_not_name_it():
    brief = _status_brief(required=False, default="inactive")
    prepared = prepare_dashboard_proposal(_status_card(), [brief], utterance="搭一张数量卡")
    assert prepared["ok"] is True
    assert "value" not in _param_by_name(prepared, "status")
    assert "filledParams" not in prepared


def test_required_param_uses_the_only_option_named_in_the_utterance():
    brief = _status_brief(required=True, default="active")
    prepared = prepare_dashboard_proposal(_status_card(), [brief], utterance="看停用的")
    assert prepared["ok"] is True
    assert _param_by_name(prepared, "status")["value"] == "inactive"
    assert prepared["filledParams"] == [
        {"widget": "status-card", "name": "status", "alias": "状态", "label": ["停用"], "value": "inactive", "fromUtterance": True}
    ]


def test_required_param_without_a_match_or_declared_default_asks_instead_of_the_first_option():
    brief = _status_brief(required=True)
    missed = prepare_dashboard_proposal(_status_card(), [brief], utterance="看一下数量")
    assert missed["ok"] is False
    assert missed["reason"] == "pending"
    assert missed["pending"][0]["reason"] == "required_param"
    assert missed["pending"][0]["name"] == "status"
    assert _param_by_name(missed, "status").get("value") in (None, "", [])
    assert "filledParams" not in missed

    ambiguous = prepare_dashboard_proposal(_status_card(), [brief], utterance="启用和停用都要")
    assert ambiguous["ok"] is False
    assert ambiguous["reason"] == "pending"
    assert any(item.get("reason") == "required_param" and item.get("name") == "status" for item in ambiguous["pending"])
    assert _param_by_name(ambiguous, "status").get("value") in (None, "", [])


def test_required_param_uses_the_declared_default_when_the_utterance_does_not_match():
    brief = _status_brief(required=True, default="inactive")
    prepared = prepare_dashboard_proposal(_status_card(), [brief], utterance="看一下数量")
    assert prepared["ok"] is True
    assert _param_by_name(prepared, "status")["value"] == "inactive"
    assert prepared["filledParams"] == [
        {"widget": "status-card", "name": "status", "alias": "状态", "label": ["停用"], "value": "inactive", "fromUtterance": False}
    ]

    ambiguous = prepare_dashboard_proposal(_status_card(), [brief], utterance="启用和停用都要")
    assert ambiguous["ok"] is True
    assert _param_by_name(ambiguous, "status")["value"] == "inactive"
    assert ambiguous["filledParams"][0]["fromUtterance"] is False


def test_later_ambiguous_sentence_keeps_the_earlier_unique_choice():
    with_default = prepare_dashboard_proposal(
        _status_card(),
        [_status_brief(required=True, default="inactive")],
        utterance="状态用启用。再看看启用和停用",
    )
    assert with_default["ok"] is True
    assert _param_by_name(with_default, "status")["value"] == "active"
    assert with_default["filledParams"][0]["fromUtterance"] is True
    assert with_default["filledParams"][0]["value"] == "active"

    without_default = prepare_dashboard_proposal(
        _status_card(),
        [_status_brief(required=True)],
        utterance="状态用启用。再看看启用和停用",
    )
    assert without_default["ok"] is True
    assert _param_by_name(without_default, "status")["value"] == "active"
    assert not any(item.get("reason") == "required_param" for item in without_default.get("pending") or [])


def test_later_unique_choice_still_overrides_the_earlier_one():
    prepared = prepare_dashboard_proposal(
        _status_card(),
        [_status_brief(required=True, default="active")],
        utterance="状态用启用。状态用停用",
    )
    assert prepared["ok"] is True
    assert _param_by_name(prepared, "status")["value"] == "inactive"
    assert prepared["filledParams"][0]["fromUtterance"] is True


def test_later_explicit_rejection_still_wins_over_an_earlier_choice():
    prepared = prepare_dashboard_proposal(
        _status_card(),
        [_status_brief(required=True, default="inactive")],
        utterance="状态用启用。状态用火星",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "param_value_rejected"
    assert prepared["pending"][0]["rejected"] == "火星"


def test_required_filter_param_still_accepts_an_empty_value():
    brief = _status_brief(required=True, filter_type="filter")
    prepared = prepare_dashboard_proposal(_status_card(), [brief], utterance="看一下数量")
    assert prepared["ok"] is True
    assert _param_by_name(prepared, "status")["value"] == "active"
    assert "filledParams" not in prepared


def test_description_rules_are_not_enforced_by_the_proposal_service():
    brief = brief_from_source(
        {
            "id": 19,
            "name": "告警趋势",
            "desc": "必须同时填写时间字段和时间范围，时间都空表示不按时间过滤",
            "chart_type": ["line"],
            "field_schema": [{"key": "count", "title": "数量", "value_type": "number"}],
            "params": [
                {
                    "name": "time_field",
                    "alias_name": "时间字段",
                    "required": False,
                    "filterType": "params",
                    "desc": "必须同时填写时间字段和时间范围，时间都空表示不按时间过滤",
                },
                {"name": "time_range", "alias_name": "时间范围", "type": "timeRange", "required": False, "filterType": "params"},
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "trend",
                    "valueConfig": {"chartType": "line", "dataSource": 19, "dimensionField": "count", "valueField": "count"},
                }
            ],
        },
        [brief],
        utterance="看告警趋势",
    )
    assert prepared["ok"] is True
    params = {item["name"]: item for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert "value" not in params["time_field"]
    assert "value" not in params["time_range"]
    assert "filledParams" not in prepared


def _region_brief(*, downstream_default=None):
    downstream = {
        "name": "model_asst_ids",
        "alias_name": "模型关联",
        "required": True,
        "filterType": "params",
        "inputConfig": {
            "control": "select",
            "multiple": True,
            "optionsSource": {
                "type": "dynamic",
                "sourceRef": {"type": "rest_api", "value": "cmdb/get_model_association_options"},
                "valueField": "model_asst_id",
                "labelField": "label",
                "queryParams": {"cloud_region_ids": {"ref": "cloud_region_ids"}},
            },
        },
    }
    if downstream_default is not None:
        downstream["default"] = downstream_default
    return brief_from_source(
        {
            "id": 126,
            "name": "云区域资源分布",
            "chart_type": ["multiValue"],
            "field_schema": [{"key": "model_name"}, {"key": "value", "value_type": "number"}],
            "params": [
                {
                    "name": "cloud_region_ids",
                    "alias_name": "云区域",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "multiple": True,
                        "optionsSource": {
                            "type": "dynamic",
                            "sourceRef": {"type": "rest_api", "value": "cmdb/get_cloud_region_options"},
                            "valueField": "id",
                            "labelField": "name",
                        },
                    },
                },
                downstream,
            ],
        }
    )


def _region_rows(calls):
    def option_rows(source_id, source_ref, query):
        value = source_ref.get("value") if isinstance(source_ref, dict) else source_ref
        calls.append((value, dict(query)))
        if str(value).endswith("region_options"):
            return [{"id": 7, "name": "默认云区域"}, {"id": 8, "name": "华南"}]
        return [
            {"model_asst_id": "host_run", "label": "主机运行"},
            {"model_asst_id": "biz_include", "label": "业务包含"},
        ]

    return option_rows


def _region_proposal():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "biz",
                "valueConfig": {
                    "chartType": "multiValue",
                    "dataSource": 126,
                    "multiValueLabelField": "model_name",
                    "multiValueValueField": "value",
                },
            }
        ],
    }


def test_required_dynamic_params_follow_upstream_and_do_not_use_the_first_option():
    calls = []
    missed = prepare_dashboard_proposal(
        _region_proposal(),
        [_region_brief()],
        option_rows=_region_rows(calls),
        utterance="搭一个资源总览",
    )
    assert missed["ok"] is False
    assert missed["reason"] == "pending"
    assert {item.get("name") for item in missed["pending"] if item.get("reason") == "required_param"} == {
        "cloud_region_ids",
        "model_asst_ids",
    }
    asked = {item["name"]: item for item in missed["pending"] if item.get("reason") == "required_param"}
    assert asked["cloud_region_ids"]["choices"] == [{"label": "默认云区域", "value": 7}, {"label": "华南", "value": 8}]
    assert asked["model_asst_ids"]["missingUpstream"] == "cloud_region_ids"
    assert "choices" not in asked["model_asst_ids"]
    written = {item["name"]: item.get("value") for item in missed["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert written["cloud_region_ids"] in (None, "", [])
    assert written["model_asst_ids"] in (None, "", [])
    assert all(query.get("cloud_region_ids") != [7] for _ref, query in calls)

    calls.clear()
    prepared = prepare_dashboard_proposal(
        _region_proposal(),
        [_region_brief(downstream_default="biz_include")],
        option_rows=_region_rows(calls),
        utterance="看华南的资源",
    )
    assert prepared["ok"] is True
    values = {item["name"]: item["value"] for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert values == {"cloud_region_ids": [8], "model_asst_ids": ["biz_include"]}
    assert calls[-1][1]["cloud_region_ids"] == [8]
    noted = {item["name"]: item["fromUtterance"] for item in prepared["filledParams"]}
    assert noted == {"cloud_region_ids": True, "model_asst_ids": False}


_TIME_RANGE_PRESETS = [
    {"label": "最近15分钟", "value": 15},
    {"label": "最近30分钟", "value": 30},
    {"label": "最近1小时", "value": 60},
    {"label": "最近6小时", "value": 360},
    {"label": "最近12小时", "value": 720},
    {"label": "最近1天", "value": 1440},
    {"label": "最近7天", "value": 10080},
    {"label": "最近30天", "value": 43200},
]

_DATE_RANGE_PRESETS = [
    {"label": "今天", "value": {"rangeType": "today"}},
    {"label": "昨天", "value": {"rangeType": "yesterday"}},
    {"label": "本周", "value": {"rangeType": "this_week"}},
    {"label": "上周", "value": {"rangeType": "last_week"}},
    {"label": "本月", "value": {"rangeType": "this_month"}},
    {"label": "上月", "value": {"rangeType": "last_month"}},
    {"label": "最近7天", "value": {"rangeType": "last_7_days"}},
    {"label": "最近30天", "value": {"rangeType": "last_30_days"}},
    {"label": "最近90天", "value": {"rangeType": "last_90_days"}},
]


def _alarm_distribution_brief():
    def static_param(name, alias, items):
        return {
            "name": name,
            "alias_name": alias,
            "required": True,
            "filterType": "params",
            "inputConfig": {"control": "select", "optionsSource": {"type": "static", "staticItems": items}},
        }

    return brief_from_source(
        {
            "id": 178,
            "name": "告警中心分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name", "title": "名称"}, {"key": "count", "title": "数量", "value_type": "number"}],
            "params": [
                static_param(
                    "group_by",
                    "分组",
                    [
                        {"label": "级别", "value": "level"},
                        {"label": "状态", "value": "status"},
                        {"label": "来源名称", "value": "source_name"},
                    ],
                ),
                static_param(
                    "time_field",
                    "时间字段",
                    [
                        {"label": "创建时间", "value": "created_at"},
                        {"label": "更新时间", "value": "updated_at"},
                        {"label": "首次事件时间", "value": "first_event_at"},
                        {"label": "最近事件时间", "value": "last_event_at"},
                        {"label": "关闭时间", "value": "closed_at"},
                        {"label": "接收时间", "value": "received_at"},
                        {"label": "开始时间", "value": "started_at"},
                        {"label": "结束时间", "value": "ended_at"},
                    ],
                ),
                {
                    "name": "time_range",
                    "alias_name": "时间范围",
                    "type": "timeRange",
                    "required": True,
                    "filterType": "params",
                    "desc": "时间范围必填，最长 90 天",
                },
            ],
        }
    )


def _alarm_bar_proposal():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "alarm-bar",
                "name": "告警中心分布",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 178,
                    "dimensionField": "name",
                    "valueField": "count",
                },
            }
        ],
    }


def test_alarm_distribution_asks_only_unresolved_params_with_their_own_choices():
    utterance = "用「告警中心分布」加一张柱状图，按状态分组。"
    prepared = prepare_dashboard_proposal(_alarm_bar_proposal(), [_alarm_distribution_brief()], utterance=utterance)
    assert prepared["ok"] is False
    assert prepared["reason"] == "pending"
    asked = [item for item in prepared["pending"] if item.get("reason") == "required_param"]
    assert [item["name"] for item in asked] == ["time_field", "time_range"]
    time_field = asked[0]
    assert time_field["alias"] == "时间字段"
    assert time_field["choices"] == [
        {"label": "创建时间", "value": "created_at"},
        {"label": "更新时间", "value": "updated_at"},
        {"label": "首次事件时间", "value": "first_event_at"},
        {"label": "最近事件时间", "value": "last_event_at"},
        {"label": "关闭时间", "value": "closed_at"},
        {"label": "接收时间", "value": "received_at"},
        {"label": "开始时间", "value": "started_at"},
        {"label": "结束时间", "value": "ended_at"},
    ]
    assert {"gmt_create", "create_time", "event_time"} & {item["value"] for item in time_field["choices"]} == set()
    time_range = asked[1]
    assert time_range["alias"] == "时间范围"
    assert time_range["choices"] == _TIME_RANGE_PRESETS
    assert 0 not in {item["value"] for item in time_range["choices"]}
    assert {"7d", "168h"} & {item["value"] for item in time_range["choices"]} == set()
    assert prepared["filledParams"] == [
        {
            "widget": "alarm-bar",
            "name": "group_by",
            "alias": "分组",
            "label": ["状态"],
            "value": "status",
            "fromUtterance": True,
        }
    ]
    params = {item["name"]: item for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert params["group_by"]["value"] == "status"
    assert "value" not in params["time_field"]
    assert "value" not in params["time_range"]


def test_required_date_range_asks_with_page_presets_and_not_custom():
    brief = brief_from_source(
        {
            "id": 179,
            "name": "告警日期分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "date_range",
                    "alias_name": "日期范围",
                    "type": "dateRange",
                    "required": True,
                    "filterType": "params",
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "dates",
                    "valueConfig": {"chartType": "bar", "dataSource": 179, "dimensionField": "name", "valueField": "count"},
                }
            ],
        },
        [brief],
        utterance="加一张柱状图",
    )
    assert prepared["ok"] is False
    asked = next(item for item in prepared["pending"] if item.get("name") == "date_range")
    assert asked["choices"] == _DATE_RANGE_PRESETS
    values = [item["value"] for item in asked["choices"]]
    assert "custom" not in values
    assert {"rangeType": "custom"} not in values


def _organization_groups():
    from django.contrib.auth.hashers import make_password

    from apps.system_mgmt.models import Group, Role, User

    company = Group.objects.create(name="AskOrgCompany", parent_id=0)
    ops = Group.objects.create(name="AskOrgOps", parent_id=company.id)
    finance = Group.objects.create(name="AskOrgFinance", parent_id=company.id)
    admin_role = Role.objects.create(name="module_admin", app="ops-analysis", menu_list=[])
    admin = User.objects.create(
        username="ask-org-admin",
        display_name="ask-org-admin",
        email="ask-org-admin@example.com",
        password=make_password("password123"),
        domain="ask-org.example",
        group_list=[ops.id],
        role_list=[admin_role.id],
    )
    member = User.objects.create(
        username="ask-org-member",
        display_name="ask-org-member",
        email="ask-org-member@example.com",
        password=make_password("password123"),
        domain="ask-org.example",
        group_list=[ops.id],
        role_list=[],
    )
    return company, ops, finance, admin, member


def _organization_brief(*, required):
    return brief_from_source(
        {
            "id": 180,
            "name": "组织数量",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "organization",
                    "alias_name": "组织",
                    "required": required,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "organization",
                        "optionsSource": {"type": "static", "staticItems": [{"label": "全部", "value": "all"}]},
                    },
                }
            ],
        }
    )


def _organization_proposal():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "org-bar",
                "valueConfig": {"chartType": "bar", "dataSource": 180, "dimensionField": "name", "valueField": "count"},
            }
        ],
    }


@pytest.mark.django_db
def test_required_organization_asks_with_page_operable_groups_not_the_current_team():
    from apps.system_mgmt.nats.users import get_authorized_groups_scoped

    company, ops, finance, admin, member = _organization_groups()
    admin_result = prepare_dashboard_proposal(
        _organization_proposal(),
        [_organization_brief(required=True)],
        utterance="加一张柱状图",
        user_info={"user": admin.username, "domain": admin.domain},
    )
    assert admin_result["ok"] is False
    asked = next(item for item in admin_result["pending"] if item.get("name") == "organization")
    labels = {item["label"] for item in asked["choices"]}
    values = {item["value"] for item in asked["choices"]}
    assert {"AskOrgCompany", "AskOrgOps", "AskOrgFinance"} <= labels
    assert "全部" not in labels
    assert "all" not in values
    scoped = get_authorized_groups_scoped(
        {"username": admin.username, "domain": admin.domain, "current_team": ops.id, "app": "ops-analysis"},
        include_children=False,
    )
    assert scoped["data"] == [ops.id]
    assert values != set(scoped["data"])
    assert finance.id in values

    member_result = prepare_dashboard_proposal(
        _organization_proposal(),
        [_organization_brief(required=True)],
        utterance="加一张柱状图",
        user_info={"user": member.username, "domain": member.domain},
    )
    member_asked = next(item for item in member_result["pending"] if item.get("name") == "organization")
    member_values = {item["value"] for item in member_asked["choices"]}
    assert member_values == {ops.id}
    assert company.id not in member_values
    assert finance.id not in member_values


@pytest.mark.django_db
def test_optional_organization_stays_empty_when_the_utterance_does_not_name_it():
    _company, _ops, _finance, admin, _member = _organization_groups()
    prepared = prepare_dashboard_proposal(
        _organization_proposal(),
        [_organization_brief(required=False)],
        utterance="加一张柱状图",
        user_info={"user": admin.username, "domain": admin.domain},
    )
    assert prepared["ok"] is True
    param = _param_by_name(prepared, "organization")
    assert "value" not in param
    assert not any(item.get("name") == "organization" and item.get("reason") == "required_param" for item in prepared.get("pending") or [])


def _alarm_brief_with_query_object():
    brief = _alarm_distribution_brief()
    brief["params"] = [
        {
            "name": "query_object",
            "alias_name": "查询对象",
            "type": "string",
            "filterType": "params",
            "required": True,
            "default": "alert",
            "inputConfig": {
                "control": "select",
                "optionsSource": {"type": "static", "staticItems": [{"label": "告警", "value": "alert"}]},
            },
        },
        *brief["params"],
    ]
    return brief


_ALARM_OBJECT_PARAMS = {
    "query_object": "alert",
    "time_field": "created_at",
    "time_range": 43200,
    "group_by": "status",
}


def _alarm_widget(**extra):
    widget = {
        "i": "alarm-bar",
        "name": "告警中心分布",
        "valueConfig": {
            "chartType": "bar",
            "dataSource": 178,
            "dimensionField": "name",
            "valueField": "count",
        },
    }
    widget.update(extra)
    return widget


def _written_param_values(prepared):
    params = prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]
    assert isinstance(params, list)
    return {item["name"]: item.get("value") for item in params}


@pytest.mark.parametrize("placement", ["value_config", "root", "snake_root", "snake_value_config"])
def test_object_form_alarm_params_are_read_and_the_proposal_is_ok(placement):
    widget = _alarm_widget()
    if placement == "value_config":
        widget["valueConfig"]["dataSourceParams"] = dict(_ALARM_OBJECT_PARAMS)
    elif placement == "root":
        widget["dataSourceParams"] = dict(_ALARM_OBJECT_PARAMS)
    elif placement == "snake_root":
        widget["data_source_params"] = dict(_ALARM_OBJECT_PARAMS)
    else:
        widget["valueConfig"]["data_source_params"] = dict(_ALARM_OBJECT_PARAMS)
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [widget]},
        [_alarm_brief_with_query_object()],
        utterance="创建时间",
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared) == _ALARM_OBJECT_PARAMS
    assert not any(item.get("reason") == "required_param" for item in prepared.get("pending") or [])


def test_single_param_object_is_not_split_into_its_own_keys():
    widget = _alarm_widget()
    widget["valueConfig"]["dataSourceParams"] = {"name": "group_by", "value": "status"}
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [widget]},
        [_alarm_distribution_brief()],
        utterance="创建时间",
    )
    values = _written_param_values(prepared)
    assert values["group_by"] == "status"
    assert "value" not in values


def test_array_form_alarm_params_stay_an_array():
    array = [{"name": name, "value": value} for name, value in _ALARM_OBJECT_PARAMS.items()]
    widget = _alarm_widget()
    widget["valueConfig"]["dataSourceParams"] = array
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [widget]},
        [_alarm_brief_with_query_object()],
        utterance="创建时间",
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared) == _ALARM_OBJECT_PARAMS


@pytest.mark.parametrize("key", ["dataSourceParams", "data_source_params"])
def test_composed_source_object_params_are_read(key):
    other = brief_from_source(
        {
            "id": 179,
            "name": "告警数量",
            "chart_type": ["line"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
        }
    )
    bar_source = {
        "chartType": "bar",
        "dataSource": 178,
        "dimensionField": "name",
        "valueField": "count",
        key: {"group_by": "status", "time_field": "created_at", "time_range": 43200},
    }
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "composed",
                    "type": "composedLineBar",
                    "sources": [
                        bar_source,
                        {"chartType": "line", "dataSource": 179, "dimensionField": "name", "valueField": "count"},
                    ],
                }
            ],
        },
        [_alarm_distribution_brief(), other],
        utterance="加一张叠加图",
    )
    assert prepared["ok"] is True
    sources = prepared["proposal"]["layout"][0]["valueConfig"]["sources"]
    written = sources[0]["dataSourceParams"]
    assert isinstance(written, list)
    assert {item["name"]: item.get("value") for item in written} == {
        "group_by": "status",
        "time_field": "created_at",
        "time_range": 43200,
    }


def test_follow_up_utterance_fills_status_and_last_30_days_when_the_proposal_omits_them():
    brief = _alarm_distribution_brief()
    brief["params"].append(
        {
            "name": "chart_note",
            "alias_name": "柱状图备注",
            "type": "string",
            "filterType": "params",
            "required": False,
            "inputConfig": {
                "control": "select",
                "optionsSource": {"type": "static", "staticItems": [{"label": "柱状图", "value": "bar"}]},
            },
        }
    )
    prepared = prepare_dashboard_proposal(
        _alarm_bar_proposal(),
        [brief],
        utterance="用「告警中心分布」加一张柱状图，按状态分组。\n最近30天\n创建时间",
    )
    assert prepared["ok"] is True
    values = _written_param_values(prepared)
    assert values["group_by"] == "status"
    assert values["time_field"] == "created_at"
    assert values["time_range"] == 43200
    assert "value" not in next(item for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if item["name"] == "chart_note")
    noted = {item["name"]: item["fromUtterance"] for item in prepared["filledParams"]}
    assert noted["group_by"] is True
    assert noted["time_range"] is True
    assert noted["time_field"] is True


def test_required_date_range_fills_only_the_preset_the_user_named():
    brief = brief_from_source(
        {
            "id": 179,
            "name": "告警日期分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "date_range",
                    "alias_name": "日期范围",
                    "type": "dateRange",
                    "required": True,
                    "filterType": "params",
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "dates",
                    "valueConfig": {"chartType": "bar", "dataSource": 179, "dimensionField": "name", "valueField": "count"},
                }
            ],
        },
        [brief],
        utterance="加一张柱状图，看今天",
    )
    assert prepared["ok"] is True
    assert _param_by_name(prepared, "date_range")["value"] == {"rangeType": "today"}
    assert prepared["filledParams"][0]["fromUtterance"] is True


def test_object_form_date_range_value_is_kept_and_not_split_into_keys():
    brief = brief_from_source(
        {
            "id": 179,
            "name": "告警日期分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "date_range",
                    "alias_name": "日期范围",
                    "type": "dateRange",
                    "required": True,
                    "filterType": "params",
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "dates",
                    "valueConfig": {
                        "chartType": "bar",
                        "dataSource": 179,
                        "dimensionField": "name",
                        "valueField": "count",
                        "dataSourceParams": {"date_range": {"rangeType": "yesterday"}},
                    },
                }
            ],
        },
        [brief],
        utterance="今天",
    )
    assert prepared["ok"] is True
    values = _written_param_values(prepared)
    assert values == {"date_range": {"rangeType": "today"}}
    assert "rangeType" not in values
    assert prepared["filledParams"][0]["fromUtterance"] is True


def test_written_date_preset_stays_when_the_user_does_not_name_one():
    brief = brief_from_source(
        {
            "id": 179,
            "name": "告警日期分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "date_range",
                    "alias_name": "日期范围",
                    "type": "dateRange",
                    "required": True,
                    "filterType": "params",
                }
            ],
        }
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "dates",
                    "valueConfig": {
                        "chartType": "bar",
                        "dataSource": 179,
                        "dimensionField": "name",
                        "valueField": "count",
                        "dataSourceParams": {"date_range": {"rangeType": "yesterday"}},
                    },
                }
            ],
        },
        [brief],
        utterance="加一张柱状图",
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared) == {"date_range": {"rangeType": "yesterday"}}


def test_user_time_preset_overrides_a_written_preset():
    widget = _alarm_widget()
    widget["valueConfig"]["dataSourceParams"] = [
        {"name": "group_by", "value": "status"},
        {"name": "time_field", "value": "created_at"},
        {"name": "time_range", "value": 10080},
    ]
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [widget]},
        [_alarm_distribution_brief()],
        utterance="最近30天",
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared)["time_range"] == 43200
    noted = next(item for item in prepared["filledParams"] if item["name"] == "time_range")
    assert noted["fromUtterance"] is True
    assert noted["value"] == 43200


def test_custom_zero_is_not_a_writable_time_range():
    widget = _alarm_widget()
    widget["valueConfig"]["dataSourceParams"] = [
        {"name": "group_by", "value": "status"},
        {"name": "time_field", "value": "created_at"},
        {"name": "time_range", "value": 0},
    ]
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [widget]},
        [_alarm_distribution_brief()],
        utterance="创建时间",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "param_option"
    assert prepared["pending"][0]["name"] == "time_range"


def _alarm_with_optional_note():
    brief = _alarm_distribution_brief()
    brief["params"].append(
        {
            "name": "chart_note",
            "alias_name": "柱状图备注",
            "type": "string",
            "filterType": "params",
            "required": False,
            "inputConfig": {
                "control": "select",
                "optionsSource": {"type": "static", "staticItems": [{"label": "柱状图", "value": "bar"}]},
            },
        }
    )
    return brief


def _written_alarm_time(time_value):
    widget = _alarm_widget()
    widget["valueConfig"]["dataSourceParams"] = [
        {"name": "group_by", "value": "status"},
        {"name": "time_field", "value": "created_at"},
        {"name": "time_range", "value": time_value},
    ]
    return {"schemaVersion": "1.0", "layout": [widget]}


def test_written_time_preset_stays_when_the_user_does_not_name_one():
    prepared = prepare_dashboard_proposal(
        _written_alarm_time(10080),
        [_alarm_with_optional_note()],
        utterance="创建时间",
    )
    assert prepared["ok"] is True
    values = _written_param_values(prepared)
    assert values["time_range"] == 10080
    assert "value" not in next(item for item in prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if item["name"] == "chart_note")
    assert not any(item.get("name") == "time_range" for item in prepared.get("filledParams") or [])


def test_later_user_time_preset_wins_over_the_earlier_one():
    prepared = prepare_dashboard_proposal(
        _written_alarm_time(15),
        [_alarm_distribution_brief()],
        utterance="最近7天\n最近30天",
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared)["time_range"] == 43200


def test_unlisted_user_time_value_is_not_applied():
    prepared = prepare_dashboard_proposal(
        _written_alarm_time(10080),
        [_alarm_distribution_brief()],
        utterance="最近7天\n时间范围用下个世纪",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "param_value_rejected"
    assert "proposal" not in prepared
    pending = prepared["pending"][0]
    assert pending["name"] == "time_range"
    assert pending["alias"] == "时间范围"
    assert pending["rejected"] == "下个世纪"
    assert {"label": "最近30天", "value": 43200} in pending["choices"]
    assert 0 not in {item["value"] for item in pending["choices"]}
    assert pending["customChoice"] == {"label": "自定义", "requires": "start_end"}


def test_custom_time_bounds_are_accepted():
    bounds = [1767225600000, 1767312000000]
    kept = prepare_dashboard_proposal(
        _written_alarm_time(bounds),
        [_alarm_distribution_brief()],
        utterance="创建时间",
    )
    assert kept["ok"] is True
    assert _written_param_values(kept)["time_range"] == bounds

    spoken = prepare_dashboard_proposal(
        _written_alarm_time(10080),
        [_alarm_distribution_brief()],
        utterance="时间范围从 2026-01-01 00:00:00 到 2026-01-02 00:00:00",
    )
    assert spoken["ok"] is True
    assert _written_param_values(spoken)["time_range"] == bounds


def test_custom_date_bounds_are_accepted():
    brief = brief_from_source(
        {
            "id": 179,
            "name": "告警日期分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "date_range",
                    "alias_name": "日期范围",
                    "type": "dateRange",
                    "required": True,
                    "filterType": "params",
                }
            ],
        }
    )
    custom = {"rangeType": "custom", "startDate": "2026-01-01", "endDate": "2026-01-31"}
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "dates",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 179,
                    "dimensionField": "name",
                    "valueField": "count",
                    "dataSourceParams": [{"name": "date_range", "value": custom}],
                },
            }
        ],
    }
    kept = prepare_dashboard_proposal(proposal, [brief], utterance="加一张柱状图")
    assert kept["ok"] is True
    assert _written_param_values(kept)["date_range"] == custom

    spoken = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "dates",
                    "valueConfig": {"chartType": "bar", "dataSource": 179, "dimensionField": "name", "valueField": "count"},
                }
            ],
        },
        [brief],
        utterance="日期范围从 2026-01-01 到 2026-01-31",
    )
    assert spoken["ok"] is True
    assert _written_param_values(spoken)["date_range"] == custom


def test_custom_without_bounds_asks_and_does_not_write_zero():
    prepared = prepare_dashboard_proposal(
        _written_alarm_time(10080),
        [_alarm_distribution_brief()],
        utterance="时间范围自定义",
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "param_value_rejected"
    assert "proposal" not in prepared
    pending = prepared["pending"][0]
    assert pending["rejected"] == "自定义"
    assert pending["needRange"] is True
    assert {"label": "最近7天", "value": 10080} in pending["choices"]
    assert 0 not in {item["value"] for item in pending["choices"]}
    assert pending["customChoice"]["label"] == "自定义"


def test_widget_title_containing_custom_does_not_reject_a_written_time_preset():
    prepared = prepare_dashboard_proposal(
        _written_alarm_time(10080),
        [_alarm_distribution_brief()],
        utterance="删掉采集插件内置与自定义构成",
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared)["time_range"] == 10080


def _canvas_from_short_list(widgets, groups=None):
    from apps.operation_analysis.services.dashboard_proposal_service import dashboard_canvas_targets

    page = {
        "sections": [
            {
                "id": "dashboard-canvas-targets",
                "content": json.dumps({"widgets": widgets, "groups": groups or []}, ensure_ascii=False),
            }
        ]
    }
    return dashboard_canvas_targets(page)


def _saved_alarm_widget(*, ident="alarm-saved", data_source=178, params=None, sources=None):
    widget = {
        "i": ident,
        "name": "告警中心分布",
        "dataSource": data_source,
        "params": [{"name": name, "value": value} for name, value in (params or {}).items()],
    }
    if sources is not None:
        widget["sources"] = sources
    return widget


def _saved_alarm_params():
    return {"time_field": "created_at", "time_range": 10080, "group_by": "level"}


def _group_status_proposal(*, ident="alarm-saved", data_source=178, chart="bar", params=None):
    written = [{"name": "group_by", "value": "status"}]
    if params:
        written = params
    value = {
        "chartType": chart,
        "dimensionField": "name",
        "valueField": "count",
        "dataSourceParams": written,
    }
    if data_source is not None:
        value["dataSource"] = data_source
    return {
        "schemaVersion": "1.0",
        "layout": [{"i": ident, "name": "告警中心分布", "valueConfig": value}],
    }


def _assert_no_empty_param_value(prepared):
    params = prepared["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]
    for item in params:
        assert item.get("value") not in (None, "", [])


def test_short_list_keeps_saved_datasource_and_param_values():
    from apps.operation_analysis.services.dashboard_proposal_service import dashboard_canvas_targets

    saved = _saved_alarm_widget(params=_saved_alarm_params())
    canvas = _canvas_from_short_list([saved])
    assert canvas["widgets"][0]["dataSource"] == 178
    assert canvas["widgets"][0]["params"] == saved["params"]

    snapshot = {
        "snapshotVersion": "1.0",
        "layout": [
            {
                "i": "alarm-saved",
                "name": "告警中心分布",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 178,
                    "dataSourceParams": [
                        {"name": "time_field", "value": "created_at", "alias_name": "时间字段"},
                        {"name": "time_range", "value": 10080},
                        {"name": "empty_note", "value": ""},
                    ],
                    "selectedFields": ["name"],
                },
            }
        ],
    }
    from_snapshot = dashboard_canvas_targets({"sections": [{"id": "dashboard-edit-state", "content": json.dumps(snapshot, ensure_ascii=False)}]})
    widget = from_snapshot["widgets"][0]
    assert widget["chartType"] == "bar"
    assert widget["dataSource"] == 178
    assert widget["params"] == [
        {"name": "time_field", "value": "created_at", "alias_name": "时间字段"},
        {"name": "time_range", "value": 10080},
    ]
    assert "selectedFields" not in widget
    assert "valueConfig" not in widget


def test_canvas_targets_keep_widget_geometry_baseline():
    from apps.operation_analysis.services.dashboard_proposal_service import dashboard_canvas_targets

    compact = _canvas_from_short_list([{"i": "w1", "name": "模型总数", "x": 0, "y": 0, "w": 6, "h": 3, "chartType": "single", "dataSource": 27}])
    assert compact["widgets"][0]["h"] == 3
    assert compact["widgets"][0]["w"] == 6

    snapshot = {
        "snapshotVersion": "1.0",
        "layout": [{"i": "w1", "name": "模型总数", "x": 0, "y": 0, "w": 6, "h": 3, "valueConfig": {"chartType": "single", "dataSource": 27}}],
    }
    from_snapshot = dashboard_canvas_targets({"sections": [{"id": "dashboard-edit-state", "content": json.dumps(snapshot, ensure_ascii=False)}]})
    assert from_snapshot["widgets"][0] == {"i": "w1", "name": "模型总数", "x": 0, "y": 0, "w": 6, "h": 3, "chartType": "single", "dataSource": 27}


def test_saved_required_params_are_kept_when_only_the_group_changes():
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(),
        [_alarm_distribution_brief()],
        utterance="把「告警中心分布」的分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert not any(item.get("reason") == "required_param" for item in prepared.get("pending") or [])
    values = _written_param_values(prepared)
    assert values["group_by"] == "status"
    assert values["time_field"] == "created_at"
    assert values["time_range"] == 10080
    _assert_no_empty_param_value(prepared)


def test_missing_saved_required_param_is_still_asked():
    canvas = _canvas_from_short_list([_saved_alarm_widget(params={"time_field": "created_at", "group_by": "level"})])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(),
        [_alarm_distribution_brief()],
        utterance="把「告警中心分布」的分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is False
    asked = [item["name"] for item in prepared["pending"] if item.get("reason") == "required_param"]
    assert asked == ["time_range"]


def test_new_widget_without_saved_params_still_asks():
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "fresh",
                    "name": "新图",
                    "valueConfig": {
                        "chartType": "bar",
                        "dataSource": 178,
                        "dimensionField": "name",
                        "valueField": "count",
                    },
                }
            ],
        },
        [_alarm_distribution_brief()],
        utterance="加一张柱状图",
        canvas=canvas,
    )
    assert prepared["ok"] is False
    asked = [item["name"] for item in prepared["pending"] if item.get("reason") == "required_param"]
    assert asked == ["group_by", "time_field", "time_range"]


def test_changed_datasource_does_not_reuse_saved_params():
    other = brief_from_source(
        {
            "id": 179,
            "name": "另一分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "region",
                    "alias_name": "区域",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {"type": "static", "staticItems": [{"label": "华南", "value": "south"}]},
                    },
                }
            ],
        }
    )
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(data_source=179, params=[]),
        [_alarm_distribution_brief(), other],
        utterance="把「告警中心分布」换成另一分布",
        canvas=canvas,
    )
    assert prepared["ok"] is False
    assert [item["name"] for item in prepared["pending"] if item.get("reason") == "required_param"] == ["region"]
    values = _written_param_values(prepared)
    assert values.get("time_field") != "created_at"
    assert values.get("region") in (None, "")


def test_user_specified_value_overrides_the_saved_value():
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(),
        [_alarm_distribution_brief()],
        utterance="把分组改成状态，时间范围用最近30天",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    values = _written_param_values(prepared)
    assert values["time_range"] == 43200
    assert values["time_field"] == "created_at"
    assert values["group_by"] == "status"


def test_written_proposal_value_beats_the_saved_value():
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(
            params=[
                {"name": "group_by", "value": "status"},
                {"name": "time_range", "value": 15},
            ]
        ),
        [_alarm_distribution_brief()],
        utterance="把分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    values = _written_param_values(prepared)
    assert values["time_range"] == 15
    assert values["time_field"] == "created_at"


def test_saved_value_beats_the_declared_default():
    brief = _alarm_brief_with_query_object()
    brief["params"][0]["inputConfig"]["optionsSource"]["staticItems"] = [
        {"label": "告警", "value": "alert"},
        {"label": "事件", "value": "incident"},
    ]
    params = {**_saved_alarm_params(), "query_object": "incident"}
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=params)])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(),
        [brief],
        utterance="把分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared)["query_object"] == "incident"
    assert not any(item.get("name") == "query_object" and item.get("value") == "alert" for item in prepared.get("filledParams") or [])


def test_saved_params_apply_after_the_widget_name_is_retargeted():
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(ident="draft-1"),
        [_alarm_distribution_brief()],
        utterance="把「告警中心分布」的分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["i"] == "alarm-saved"
    values = _written_param_values(prepared)
    assert values["time_field"] == "created_at"
    assert values["time_range"] == 10080
    assert values["group_by"] == "status"


def test_omitted_datasource_inherits_the_current_card_and_writes_only_the_submission():
    saved = _saved_alarm_widget(params=_saved_alarm_params())
    saved["chartType"] = "bar"
    canvas = _canvas_from_short_list([saved])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(data_source=None),
        [_alarm_distribution_brief()],
        utterance="把分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True, prepared
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert "dataSource" not in config
    assert {item["name"]: item.get("value") for item in config["dataSourceParams"]} == {"group_by": "status"}
    assert not any(item.get("reason") == "required_param" for item in prepared.get("pending") or [])


def test_chart_type_change_keeps_saved_params_for_the_same_datasource():
    brief = _alarm_distribution_brief()
    brief["chart_type"] = ["bar", "line"]
    canvas = _canvas_from_short_list([_saved_alarm_widget(params=_saved_alarm_params())])
    prepared = prepare_dashboard_proposal(
        _group_status_proposal(chart="line"),
        [brief],
        utterance="把分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["valueConfig"]["chartType"] == "line"
    values = _written_param_values(prepared)
    assert values["time_field"] == "created_at"
    assert values["time_range"] == 10080


def test_saved_value_stays_when_its_option_source_fails_to_load():
    brief = brief_from_source(
        {
            "id": 180,
            "name": "区域分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "region",
                    "alias_name": "区域",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {"type": "dynamic", "sourceId": 9, "valueField": "id", "labelField": "name"},
                    },
                }
            ],
        }
    )

    def explode(*_args, **_kwargs):
        raise RuntimeError("option source down")

    canvas = _canvas_from_short_list(
        [
            {
                "i": "region-card",
                "name": "区域分布",
                "dataSource": 180,
                "params": [{"name": "region", "value": "south"}],
            }
        ]
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "region-card",
                    "name": "区域分布",
                    "valueConfig": {"chartType": "bar", "dataSource": 180, "dimensionField": "name", "valueField": "count"},
                }
            ],
        },
        [brief],
        option_rows=explode,
        utterance="看一下区域分布",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert _written_param_values(prepared)["region"] == "south"
    assert not any(item.get("reason") == "required_param" for item in prepared.get("pending") or [])


def test_saved_value_outside_options_is_not_replaced():
    brief = brief_from_source(
        {
            "id": 181,
            "name": "区域分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "region",
                    "alias_name": "区域",
                    "required": True,
                    "filterType": "params",
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [{"label": "华南", "value": "south"}, {"label": "华北", "value": "north"}],
                        },
                    },
                }
            ],
        }
    )
    canvas = _canvas_from_short_list(
        [
            {
                "i": "region-card",
                "name": "区域分布",
                "dataSource": 181,
                "params": [{"name": "region", "value": "zzz"}],
            }
        ]
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "region-card",
                    "name": "区域分布",
                    "valueConfig": {"chartType": "bar", "dataSource": 181, "dimensionField": "name", "valueField": "count"},
                }
            ],
        },
        [brief],
        utterance="看一下区域分布",
        canvas=canvas,
    )
    assert prepared["ok"] is False
    assert prepared["reason"] == "param_option"
    assert prepared["pending"][0]["name"] == "region"
    assert prepared.get("proposal", {}).get("layout", [{}])[0].get("valueConfig", {}).get("dataSourceParams", [{}])[0].get("value") != "south"


def test_composed_source_reuses_saved_params_for_the_same_datasource():
    other = brief_from_source(
        {
            "id": 182,
            "name": "数量",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [],
        }
    )
    canvas = _canvas_from_short_list(
        [
            _saved_alarm_widget(
                params={},
                sources=[
                    {"dataSource": 178, "params": [{"name": name, "value": value} for name, value in _saved_alarm_params().items()]},
                    {"dataSource": 182, "params": []},
                ],
            )
        ]
    )
    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "alarm-saved",
                    "name": "告警中心分布",
                    "valueConfig": {
                        "chartType": "composedLineBar",
                        "sources": [
                            {
                                "chartType": "bar",
                                "dataSource": 178,
                                "dimensionField": "name",
                                "valueField": "count",
                                "dataSourceParams": [{"name": "group_by", "value": "status"}],
                            },
                            {"chartType": "bar", "dataSource": 182, "dimensionField": "name", "valueField": "count"},
                        ],
                    },
                }
            ],
        },
        [_alarm_distribution_brief(), other],
        utterance="把分组改成状态",
        canvas=canvas,
    )
    assert prepared["ok"] is True
    source = prepared["proposal"]["layout"][0]["valueConfig"]["sources"][0]
    values = {item["name"]: item.get("value") for item in source["dataSourceParams"]}
    assert values["group_by"] == "status"
    assert values["time_field"] == "created_at"
    assert values["time_range"] == 10080
    assert all(value not in (None, "", []) for value in values.values())


def test_metric_query_proposal_fills_time_filter_default():
    from pathlib import Path

    seed = Path(__file__).resolve().parents[1] / "support-files" / "source_api.json"
    raw = next(item for item in json.loads(seed.read_text(encoding="utf-8")) if item.get("rest_api") == "monitor/query_monitor_metric")
    brief = brief_from_source({**raw, "id": 901, "tags": list(raw.get("tag") or [])})
    assert brief is not None
    time_param = next(item for item in brief["params"] if item["name"] == "time")
    assert time_param["filterType"] == "filter"
    assert time_param["default"] == 360

    prepared = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "metric",
                    "name": "CPU",
                    "valueConfig": {"chartType": "line", "dataSource": 901, "dimensionField": "time", "valueField": "value"},
                }
            ],
        },
        [brief],
        utterance="",
    )
    proposal = prepared.get("proposal") or {}
    layout = proposal.get("layout") or []
    assert layout, prepared
    values = {item["name"]: item.get("value") for item in layout[0]["valueConfig"]["dataSourceParams"]}
    assert values.get("time") == 360
