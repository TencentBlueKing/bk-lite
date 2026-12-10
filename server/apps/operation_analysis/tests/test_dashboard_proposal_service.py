import json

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
    assert list_params["instance_ids"].get("value") == []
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

        def only(self, *fields):
            assert fields == ("id", "name", "desc", "chart_type", "params", "field_schema", "rest_api")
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


def test_revise_renames_keeps_position_and_reflows_width():
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal, revise_dashboard_proposal
    from apps.operation_analysis.services.dashboard_widget_draft import format_proposal_inventory

    current = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "card-1",
                "name": "资产总数",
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
    renamed = revise_dashboard_proposal(current, "把资产总数的标题改成今日资产")
    assert renamed["layout"][0]["name"] == "今日资产"
    assert renamed["layout"][0]["x"] == 0
    assert renamed["layout"][0]["w"] == 6
    assert renamed["filters"][0]["id"] == "org"
    widened = revise_dashboard_proposal(current, "把布局改成每行的宽度为4")
    assert [item["w"] for item in widened["layout"]] == [4, 4, 4]
    assert widened["layout"][1]["x"] == 4
    two_per_row = revise_dashboard_proposal(current, "调整成一行两个组件")
    assert [item["w"] for item in two_per_row["layout"]] == [6, 6, 6]
    assert [(item["x"], item["y"]) for item in two_per_row["layout"]] == [(0, 0), (6, 0), (0, 3)]
    four_per_row = revise_dashboard_proposal(current, "调整布局 一行四个组件")
    assert [item["w"] for item in four_per_row["layout"]] == [3, 3, 3]
    inventory = format_proposal_inventory(four_per_row)
    assert "布局：每行最多 4 个组件，每个宽 3、高 3。" in inventory
    brief = {
        "id": 2,
        "name": "资产统计",
        "chart_type": ["single", "bar"],
        "fields": [{"name": "value"}],
        "params": [],
        "option_ready": False,
    }
    prepared = prepare_dashboard_proposal(
        renamed,
        [
            brief,
            {"id": 3, "name": "分布", "chart_type": ["pie"], "fields": [{"name": "name"}, {"name": "count"}], "params": []},
            {"id": 4, "name": "明细", "chart_type": ["table"], "fields": [{"name": "name"}], "params": []},
        ],
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["layout"][0]["w"] == 6
    chart = revise_dashboard_proposal(current, "把资产总数改成柱状图")
    assert chart["layout"][0]["valueConfig"]["chartType"] == "bar"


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


def test_revise_accepts_column_count_as_well_as_widget_count():
    from apps.operation_analysis.services.dashboard_proposal_service import revise_dashboard_proposal

    current = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "card-1", "name": "资产总数", "x": 0, "y": 0, "w": 6, "h": 3, "valueConfig": {"chartType": "single"}},
            {"i": "card-2", "name": "资产分布", "x": 6, "y": 0, "w": 6, "h": 3, "valueConfig": {"chartType": "pie"}},
            {"i": "card-3", "name": "资产明细", "x": 0, "y": 3, "w": 12, "h": 3, "valueConfig": {"chartType": "table"}},
        ],
        "filters": [],
    }
    three = revise_dashboard_proposal(current, "调整成一行三列")
    assert [item["w"] for item in three["layout"]] == [4, 4, 4]
    four = revise_dashboard_proposal(current, "调整成一行四列")
    assert [item["w"] for item in four["layout"]] == [3, 3, 3]


def test_inventory_describes_four_columns_when_widget_heights_differ():
    from apps.operation_analysis.services.dashboard_proposal_service import revise_dashboard_proposal
    from apps.operation_analysis.services.dashboard_widget_draft import format_proposal_inventory

    current = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "trend",
                "name": "告警趋势",
                "x": 0,
                "y": 0,
                "w": 4,
                "h": 3,
                "valueConfig": {"chartType": "line", "dataSource": 193},
            },
            {
                "i": "source",
                "name": "告警来源分布",
                "x": 4,
                "y": 0,
                "w": 4,
                "h": 6,
                "valueConfig": {"chartType": "pie", "dataSource": 214},
            },
        ],
        "filters": [],
    }

    revised = revise_dashboard_proposal(current, "调整当前仪表盘为一行四个组件")
    inventory = format_proposal_inventory(revised)

    assert [(item["w"], item["h"]) for item in revised["layout"]] == [(3, 3), (3, 6)]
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


def test_required_param_uses_a_matching_choice_and_otherwise_asks():
    from apps.operation_analysis.services.dashboard_proposal_service import fill_confirmed_param_values, proposal_has_param_gaps

    brief = {
        "id": 9,
        "params": [
            {
                "name": "bucket",
                "alias_name": "统计口径",
                "required": True,
                "filterType": "params",
                "inputConfig": {
                    "optionsSource": {
                        "type": "static",
                        "staticItems": [
                            {"label": "按模型", "value": "model"},
                            {"label": "按分类", "value": "classification"},
                        ],
                    }
                },
            }
        ],
    }
    proposal = {
        "schemaVersion": "1.0",
        "layout": [{"i": "a", "name": "数量图", "valueConfig": {"chartType": "multiValue", "dataSource": 9}}],
        "filters": [],
    }
    filled, gaps, notes = fill_confirmed_param_values(proposal, [brief], "确认")
    assert gaps == []
    assert filled["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "model"
    chosen, gaps, notes = fill_confirmed_param_values(proposal, [brief], "按分类")
    assert gaps == []
    assert chosen["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "classification"

    second = {
        "id": 10,
        "params": [{"name": "region", "alias_name": "地区", "required": True, "filterType": "params"}],
    }
    both = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "a", "name": "数量图", "valueConfig": {"chartType": "multiValue", "dataSource": 9}},
            {"i": "b", "name": "地区图", "valueConfig": {"chartType": "multiValue", "dataSource": 10}},
        ],
        "filters": [],
    }
    partial, gaps, notes = fill_confirmed_param_values(both, [brief, second], "华东")
    assert gaps == []
    assert partial["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "model"
    assert partial["layout"][1]["valueConfig"]["dataSourceParams"][0]["value"] == "华东"
    assert proposal_has_param_gaps(partial) is False


def test_explicit_relative_time_overrides_the_datasource_default():
    from apps.operation_analysis.services.dashboard_proposal_service import fill_confirmed_param_values

    brief = {
        "id": 193,
        "params": [
            {
                "name": "time",
                "alias_name": "时间范围",
                "type": "timeRange",
                "filterType": "filter",
                "required": False,
                "default": 10080,
            }
        ],
    }
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "alarm-trend",
                "name": "告警数量趋势",
                "valueConfig": {
                    "chartType": "line",
                    "dataSource": 193,
                    "dataSourceParams": [{"name": "time", "type": "timeRange", "value": 10080}],
                },
            }
        ],
        "filters": [],
    }

    filled, gaps, notes = fill_confirmed_param_values(
        proposal,
        [brief],
        "我希望新增一个可以按时间范围查看告警数的仪表盘，默认时间为30天",
    )

    assert gaps == []
    assert filled["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == 43200
    assert any("30天" in note for note in notes)


def test_removal_ignores_the_explanation_after_the_title():
    from apps.operation_analysis.services.dashboard_proposal_service import revise_dashboard_proposal

    current = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "a", "name": "告警趋势", "valueConfig": {"chartType": "line"}},
            {"i": "b", "name": "数据治理健康度趋势", "valueConfig": {"chartType": "line"}},
        ],
        "filters": [{"id": "org", "name": "组织"}],
    }
    revised = revise_dashboard_proposal(current, "去掉数据治理健康度趋势，这不是告警的数据")
    assert [item["name"] for item in revised["layout"]] == ["告警趋势"]
    assert revised["filters"][0]["id"] == "org"


def test_prepare_uses_first_static_option_and_keeps_display_and_page_settings():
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
            "layout": [{"valueConfig": {"chartType": "single", "dataSource": 12, "selectedFields": ["pct"]}}],
            "filters": [],
            "otherConfig": {"displayMode": "compact"},
            "refreshInterval": 60,
        },
        [brief],
    )
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert prepared["ok"] is True
    assert config["dataSourceParams"][0]["value"] == "east"
    assert config["unitId"] == "percent"
    assert config["decimalPlaces"] == 2
    assert prepared["proposal"]["otherConfig"] == {"displayMode": "compact"}
    assert prepared["proposal"]["refreshInterval"] == 60000

    dropped = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "single", "dataSource": 12, "selectedFields": ["pct"], "thresholdColors": "red"}}],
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
    written = {item["name"]: item["value"] for item in both["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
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


def test_sum_uses_the_selected_field_and_required_options_follow_upstream():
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
    assert filled["ok"] is True
    written = {item["name"]: item["value"] for item in filled["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert written["cloud_region_ids"] == [7]
    assert written["model_asst_ids"] == ["host_run"]
    assert calls[-1]["cloud_region_ids"] == [7]
    assert {(item["name"], item["fromUtterance"], tuple(item["label"])) for item in filled["filledParams"]} == {
        ("cloud_region_ids", False, ("默认云区域",)),
        ("model_asst_ids", False, ("主机",)),
    }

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


def test_required_empty_params_follow_the_user_sentence_before_the_first_item():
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
    fallback_values = {item["name"]: item["value"] for item in fallback["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert fallback_values == {"cloud_region_ids": [7], "model_asst_ids": ["host_run"]}
    assert {(item["alias"], item["fromUtterance"]) for item in fallback["filledParams"]} == {("云区域", False), ("模型关联", False)}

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
    assert ambiguous["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "active"
    assert ambiguous["filledParams"][0]["fromUtterance"] is False
    ignored_desc = prepare_dashboard_proposal(status_proposal(), [status], utterance="看一下数量")
    assert ignored_desc["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"][0]["value"] == "active"
    assert ignored_desc["filledParams"][0]["fromUtterance"] is False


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
