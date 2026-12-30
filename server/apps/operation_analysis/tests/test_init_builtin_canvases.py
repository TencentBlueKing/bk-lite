"""init_builtin_canvases 管理命令覆盖测试。

对照 specs/capabilities/legacy-prd-运营分析-运营分析.md：内置画布从 YAML 导入并标记为内置只读对象。
"""

import copy
import json
from pathlib import Path

import pytest
import yaml
from django.core.management import call_command

from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
from apps.operation_analysis.models.models import Dashboard, Directory, Screen, Topology

BUILTIN_CANVASES_PATH = Path(__file__).resolve().parents[1] / "support-files" / "builtin_canvases.yaml"
WEOPSX_DASHBOARD_PATH = Path(__file__).resolve().parents[1] / "support-files" / "weopsx_platform_usage_dashboard.yaml"
LANGUAGE_DIR = Path(__file__).resolve().parents[1] / "language"
NETWORK_TOPOLOGY_SCREEN_PATH = Path(__file__).resolve().parents[1] / "support-files" / "builtin_network_topology_screen.yaml"
SOURCE_API_PATH = Path(__file__).resolve().parents[1] / "support-files" / "source_api.json"


def _load_builtin_alert_screen():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    return next(screen for screen in payload["screens"] if screen.get("name", "").startswith("告警运营大屏"))


def _load_builtin_room3d_screen():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    return next(screen for screen in payload["screens"] if screen["key"] == "screen::3D机房大屏_内置")


def _load_builtin_alert_dashboard():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    return next(dashboard for dashboard in payload["dashboards"] if dashboard["name"] == "统一告警中心仪表盘")


ALERT_DATA_LINK = {
    "kind": "data",
    "name": "查看告警",
    "url": "/alarm/alarms?alert_id=$__data.fields.alert_id$",
    "openMode": "newTab",
}
# 资产列表页读取 modelId / classificationId。明细行没有 classification_id。
CMDB_MODEL_TOP_LINK = {
    "kind": "data",
    "name": "查看模型",
    "url": "/cmdb/assetData?modelId=$__data.fields.model_id$&classificationId=$__data.fields.classification_id$",
    "openMode": "newTab",
}
CMDB_MODEL_TABLE_LINK = {
    "kind": "data",
    "name": "查看模型",
    "url": "/cmdb/assetData?modelId=$__data.fields.model_id$",
    "openMode": "newTab",
}
# 实例详情页读取 model_id / inst_uuid / inst_name。
SCENE_CMDB_DETAIL_LINK = {
    "kind": "data",
    "name": "查看 CMDB 详情",
    "url": (
        "/cmdb/assetData/detail/baseInfo?model_id=$__data.fields.object.model_id$"
        "&inst_uuid=$__data.fields.object.id$&inst_name=$__data.fields.object.name$"
    ),
    "openMode": "newTab",
}


def _title_link(name, url):
    return {"kind": "title", "name": name, "url": url, "openMode": "newTab"}


ALERT_SOURCE_TITLE_LINK = _title_link("查看告警源", "/alarm/integration")
COLLECT_TASK_TITLE_LINK = _title_link("查看采集", "/cmdb/assetManage/autoDiscovery/collection?view=tasks")
INSTANCE_SCALE_TITLE_LINK = _title_link("查看实例规模", "/cmdb/assetOverview")
MODEL_MANAGE_TITLE_LINK = _title_link("查看模型", "/cmdb/assetManage/management")
# 主机模型实际分类是 host_manage。资产列表缺 classificationId 时会落到第一个分类。
HOST_LIST_TITLE_LINK = _title_link(
    "查看主机",
    "/cmdb/assetData?modelId=host&classificationId=host_manage",
)
MONITOR_OBJECT_TITLE_LINK = _title_link("查看监控对象", "/monitor/integration/object")
MONITOR_PLUGIN_TITLE_LINK = _title_link("查看插件", "/monitor/integration/list")
# 比率按 0–100 计。≥90 绿、≥70 黄、其余红：90 为健康线，70 沿用原高位作为警告线。
RATE_THRESHOLD_COLORS = [
    {"color": "#67a567", "value": "90"},
    {"color": "#EAB839", "value": "70"},
    {"color": "#fd666d", "value": "0"},
]
TREND_TITLE_SUFFIX = "（$time$）"
ALERT_SCREEN_DESC = "今日已产生和今日已关闭按当天统计；待响应、处理中和活跃告警按当前状态统计。新增事故、关联事件、通知成功率和趋势图跟随所选时段。"


def _count_nested_key(value, target_key):
    if isinstance(value, list):
        return sum(_count_nested_key(item, target_key) for item in value)
    if isinstance(value, dict):
        return (1 if target_key in value else 0) + sum(_count_nested_key(item, target_key) for item in value.values())
    return 0


def test_builtin_yaml_contains_alert_room3d_and_application3d_screens():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))

    assert payload["meta"]["object_counts"]["screens"] == 6
    assert payload["meta"]["object_counts"]["topologies"] == 0
    assert [screen["key"] for screen in payload["screens"]] == [
        "screen::告警运营大屏_内置",
        "screen::3D机房大屏_内置",
        "screen::3D应用大屏_内置",
        "screen::应用拓扑大屏_内置",
        "screen::监控值班总览_内置",
        "screen::网络设备运行汇总_内置",
    ]
    assert [screen["name"] for screen in payload["screens"]] == [
        "告警运营大屏",
        "3D机房大屏",
        "3D应用大屏",
        "应用拓扑大屏",
        "监控概况大屏",
        "网络设备运行汇总",
    ]
    duty = next(screen for screen in payload["screens"] if screen["key"] == "screen::监控值班总览_内置")
    network = next(screen for screen in payload["screens"] if screen["key"] == "screen::网络设备运行汇总_内置")
    for screen in (duty, network):
        organization = next(item for item in screen["view_sets"]["filters"] if item["key"] == "organization")
        assert organization["defaultValue"] in ("", None)
        assert all(
            isinstance(item.get("valueConfig", {}).get("dataSource", ""), str)
            for item in screen["view_sets"]["items"]
            if item.get("kind") == "widget"
        )
    assert "基础资源态势大屏_内置" not in BUILTIN_CANVASES_PATH.read_text(encoding="utf-8")
    assert "运营健康拓扑_内置" not in BUILTIN_CANVASES_PATH.read_text(encoding="utf-8")


NETWORK_CATEGORY_OBJECT_PARAMS = {
    "网络设备总数": "monitor_object_id",
    "网络失联设备数": "monitor_object_id",
    "Down 接口数": "monitor_object_id",
    "有错包接口数": "monitor_object_id",
    "当前未关闭告警数": "monitor_object_id",
    "设备类型分布（设备数）": "monitor_object_ids",
    "接口列表（当前）": "monitor_object_id",
    "网络设备未关闭告警（当前）": "monitor_object_id",
}


def test_builtin_network_device_screen_counts_the_whole_category():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    screen = next(screen for screen in payload["screens"] if screen["key"] == "screen::网络设备运行汇总_内置")
    items = screen["view_sets"]["items"]
    widgets = {item["title"]: item for item in items if item.get("kind") == "widget"}

    assert screen["desc"] == "基于当前监控数据快照，汇总网络设备的运行情况。总数、失联、采集失败和接口按整个网络设备分类统计。"
    subtitle = next(item["content"] for item in items if item.get("kind") == "text" and item.get("y") == 62)
    assert subtitle == "基于当前监控数据快照，按整个网络设备分类汇总运行情况。"
    assert widgets["设备类型分布（设备数）"]["valueConfig"]["description"] == "统计该分类下实际有实例的对象。"
    assert widgets["网络设备总数"]["valueConfig"]["description"] == "分类为网络设备的全部实例，比交换机、路由器、防火墙、负载均衡更宽。"

    for title, param_name in NETWORK_CATEGORY_OBJECT_PARAMS.items():
        params = {item["name"]: item for item in widgets[title]["valueConfig"]["dataSourceParams"]}
        assert params["monitor_object_type_ids"]["value"] == ["Network Device"]
        assert params[param_name]["value"] == []

    ranking = {item["name"]: item for item in widgets["网络设备资源排行（当前值）"]["valueConfig"]["dataSourceParams"]}
    assert "monitor_object_id" not in ranking
    assert "monitor_object_ids" not in ranking


def test_builtin_application_topology_screen_filter_uses_canvas_contract():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    screen = next(screen for screen in payload["screens"] if screen["key"] == "screen::应用拓扑大屏_内置")
    widget = next(item for item in screen["view_sets"]["items"] if item["id"] == "builtin-application-topology-main")

    clock = next(item for item in screen["view_sets"]["items"] if item["id"] == "legacy-clock")
    assert clock == {
        "h": 56,
        "w": 360,
        "x": 1528,
        "y": 20,
        "id": "legacy-clock",
        "kind": "clock",
        "format": "YYYY-MM-DD HH:mm:ss",
        "zIndex": 3,
        "textStyle": {"color": "canvas", "fontSize": 25, "fontWeight": 600},
    }
    assert widget["valueConfig"]["applicationTopology"] == {"depth": 3}
    assert widget["valueConfig"]["interaction"] == SCENE_CMDB_DETAIL_LINK
    assert widget["valueConfig"]["filterBindings"] == {
        "application_system_id__string": True,
        "application_topology_depth__string": True,
    }
    assert screen["view_sets"]["filters"] == [
        {
            "id": "application_system_id__string",
            "key": "application_system_id",
            "name": "应用系统",
            "type": "string",
            "order": 0,
            "enabled": True,
            "defaultValue": None,
            "inputConfig": {
                "control": "select",
                "optionsSource": {
                    "type": "dynamic",
                    "sourceRef": {"type": "rest_api", "value": "应用系统::cmdb/list_application_systems"},
                    "valueField": "inst_uuid",
                    "labelField": "inst_name",
                },
            },
        },
        {
            "id": "application_topology_depth__string",
            "key": "application_topology_depth",
            "name": "展开层级",
            "type": "string",
            "order": 1,
            "enabled": True,
            "defaultValue": "3",
            "inputConfig": {
                "control": "select",
                "optionsSource": {
                    "type": "static",
                    "staticItems": [
                        {"label": "1", "value": "1"},
                        {"label": "2", "value": "2"},
                        {"label": "3", "value": "3"},
                        {"label": "4", "value": "4"},
                        {"label": "5", "value": "5"},
                    ],
                },
            },
        },
    ]
    assert "应用系统::cmdb/list_application_systems" in screen["refs"]["datasource_keys"]


def test_builtin_application3d_screen_yaml_contains_only_the_self_fetch_scene_widget():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    screen = next(screen for screen in payload["screens"] if screen["key"] == "screen::3D应用大屏_内置")

    assert screen["view_sets"]["viewport"] == {
        "theme": "screen-dark",
        "width": 1920,
        "height": 1080,
        "background": {"key": "tech-grid", "type": "builtIn"},
    }
    assert screen["view_sets"]["decorations"] == {"title": "全景应用墙", "showClock": False, "showTitle": False}
    assert screen["refs"] == {"datasource_keys": [], "namespace_keys": []}

    assert screen["view_sets"]["items"] == [
        {
            "h": 96,
            "w": 1919,
            "x": 1,
            "y": 1,
            "id": "legacy-title-frame",
            "kind": "titleFrame",
            "preset": "hero-6",
            "zIndex": 2,
            "content": "全景应用墙",
            "textStyle": {"fontSize": 40},
        },
        {
            "h": 56,
            "w": 360,
            "x": 1528,
            "y": 20,
            "id": "legacy-clock",
            "kind": "clock",
            "format": "YYYY-MM-DD HH:mm:ss",
            "zIndex": 3,
            "textStyle": {"color": "canvas", "fontSize": 25, "fontWeight": 600},
        },
        {
            "h": 1000,
            "w": 1920,
            "x": 0,
            "y": 80,
            "id": "builtin-application3d-main",
            "type": "widget",
            "title": "3D应用",
            "zIndex": 1,
            "chartType": "application3D",
            "valueConfig": {
                "chartType": "application3D",
                "sceneWidgetType": "application3D",
                "interaction": SCENE_CMDB_DETAIL_LINK,
                "application3DWall": {"pageSize": 25, "autoPageEnabled": True},
                "appearance": {"frame": "bare"},
            },
        },
    ]


def test_builtin_room3d_screen_yaml_is_self_fetch_scene():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    screen = _load_builtin_room3d_screen()
    viewport = screen["view_sets"]["viewport"]
    assert viewport["theme"] == "screen-dark"
    assert viewport["width"] == 1920
    assert viewport["height"] == 1080
    assert viewport["adapter"] == "fill"
    assert viewport["background"] == {"type": "color", "color": "#09233C"}
    assert screen["view_sets"]["decorations"] == {"title": "机房运行总览", "showClock": False, "showTitle": False}
    assert screen["refs"]["namespace_keys"] == []
    assert set(screen["refs"]["datasource_keys"]) == {
        "机房机柜容量::cmdb/get_room_rack_capacity",
        "机房设备类型分布::cmdb/get_room_device_type_distribution",
        "机房活跃告警::cmdb/get_room_active_alarms",
        "CMDB 机房列表::cmdb/get_room_list",
    }
    items = screen["view_sets"]["items"]
    assert screen["view_sets"]["filters"] == [
        {
            "id": "server_room_id__string",
            "key": "server_room_id",
            "name": "机房",
            "type": "string",
            "order": 0,
            "enabled": True,
            "defaultValue": None,
            "inputConfig": {
                "control": "select",
                "optionsSource": {
                    "type": "dynamic",
                    "sourceRef": {"type": "rest_api", "value": "CMDB 机房列表::cmdb/get_room_list"},
                    "valueField": "inst_uuid",
                    "labelField": "inst_name",
                },
            },
        }
    ]
    title = next(item for item in items if item["id"] == "legacy-title-frame")
    clock = next(item for item in items if item["id"] == "legacy-clock")
    widget = next(item for item in items if item["id"] == "builtin-room3d-main")
    widgets = [item for item in items if item.get("type") == "widget"]
    chart_widgets = [item for item in widgets if item["id"] != "builtin-room3d-main"]
    # 机房概况 3 张单值，U 位已用/总计 2 张单值，其余 7 个图表。
    assert len(chart_widgets) == 12
    assert {item["chartType"] for item in chart_widgets} == {"single", "gauge", "pie", "topN", "table"}
    assert all(item["valueConfig"]["filterBindings"] == {"server_room_id__string": True} for item in widgets)
    assert all(item["valueConfig"]["appearance"]["frame"] == "bare" for item in widgets)
    assert all(item.get("chartType") != "multiValue" for item in widgets)
    singles = [item for item in chart_widgets if item["chartType"] == "single"]
    assert [item["valueConfig"]["selectedFields"] for item in singles] == [
        ["rack_count"],
        ["device_count"],
        ["unracked_device_count"],
        ["used_u"],
        ["total_u"],
    ]
    assert widget["x"] > singles[0]["x"]
    assert widget["x"] + widget["w"] < next(item["x"] for item in chart_widgets if item["id"] == "room-coverage")
    assert title == {
        "h": 87,
        "w": 1479,
        "x": 231,
        "y": 1,
        "id": "legacy-title-frame",
        "kind": "titleFrame",
        "preset": "hero-3",
        "zIndex": 37,
        "content": "机房运行总览",
        "textStyle": {"color": "#E6F3FF", "fontSize": 30, "fontWeight": 700},
    }
    assert clock == {
        "h": 50,
        "w": 295,
        "x": 1620,
        "y": 4,
        "id": "legacy-clock",
        "kind": "clock",
        "format": "YYYY-MM-DD HH:mm:ss",
        "zIndex": 38,
        "textStyle": {"color": "#91AFC6", "fontSize": 23, "fontWeight": 600},
    }
    section_titles = [item for item in items if item.get("kind") == "titleFrame" and item["id"] != "legacy-title-frame"]
    assert {item["preset"] for item in section_titles} == {"section-3"}
    assert [item["content"] for item in section_titles] == [
        "机房规模",
        "U 使用率",
        "机柜 U 占用 TOP5",
        "设备类型",
        "监控状态",
        "告警等级",
        "机柜告警 TOP5",
        "告警设备",
    ]
    assert [item["content"] for item in items if item.get("kind") == "text"] == [
        "机柜总数",
        "设备总数",
        "未落位",
        "已用 U",
        "总 U",
    ]
    scale_singles = [item for item in singles if item["id"].startswith("room-kpi-")]
    assert len({item["w"] for item in scale_singles}) == 1
    assert [item["x"] for item in scale_singles] == [39, 148, 257]
    scale_captions = [
        item
        for item in items
        if item.get("id", "").startswith("caption-room-") and item["id"] in {"caption-room-racks", "caption-room-devices", "caption-room-unracked"}
    ]
    assert [(item["x"], item["w"]) for item in scale_captions] == [(item["x"], item["w"]) for item in scale_singles]
    assert widget["chartType"] == "room3D"
    assert widget["w"] < 1920
    assert widget["valueConfig"]["chartType"] == "room3D"
    assert widget["valueConfig"]["sceneWidgetType"] == "room3D"
    assert widget["valueConfig"]["appearance"] == {"frame": "bare"}
    assert "dataSource" not in widget["valueConfig"]
    assert all(item["key"] != "CMDB 3D机房布局::cmdb/get_room3d_layout" for item in payload["datasources"])
    assert all(item.get("rest_api") != "cmdb/get_room_list" for item in payload["datasources"])


@pytest.mark.unit
def test_cmdb_model_instance_top_limit_is_component_configurable():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    datasource_key = "CMDB模型实例TOPN::cmdb/get_cmdb_model_instance_top"

    datasource = next(item for item in payload["datasources"] if item["key"] == datasource_key)
    datasource_limit = next(param for param in datasource["params"] if param["name"] == "limit")

    dashboard = next(item for item in payload["dashboards"] if item["name"] == "CMDB仪表盘")
    widget = next(item for item in dashboard["view_sets"] if item["name"] == "模型实例 TOP 5")
    widget_limit = next(param for param in widget["valueConfig"]["dataSourceParams"] if param["name"] == "limit")

    assert datasource_limit["value"] == 5
    assert datasource_limit["filterType"] == "params"
    assert widget_limit["value"] == 5
    assert widget_limit["filterType"] == "params"


@pytest.mark.unit
def test_builtin_alert_cmdb_datasource_contracts_are_complete():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    source_api = json.loads(SOURCE_API_PATH.read_text(encoding="utf-8"))
    datasources = source_api + payload["datasources"]
    by_api = {item["rest_api"]: item for item in datasources}

    assert "get_alert_trend_data" not in by_api
    assert "alert/get_alert_statistics" not in by_api
    assert by_api["alert/get_alert_trend_data"]["chart_type"] == ["line", "bar"]

    numeric_fields = {
        "alert/get_alert_period_statistics": {
            "new_alert_count",
            "linked_event_count",
            "affected_alert_count",
            "new_incident_count",
            "session_alert_count",
            "session_alert_rate",
            "aggregation_ratio",
            "closed_alert_count",
            "closed_loop_rate",
        },
        "alert/get_alert_snapshot_statistics": {
            "active_count",
            "unassigned_count",
            "pending_count",
            "processing_count",
            "auto_recovery_count",
            "auto_recovery_rate",
            "severe_active_count",
        },
    }
    for rest_api, expected_fields in numeric_fields.items():
        fields = {field["key"]: field for field in by_api[rest_api]["field_schema"]}
        assert set(fields) == expected_fields
        assert {field["value_type"] for field in fields.values()} == {"number"}
        assert all(field["description"] for field in fields.values())

    source_stats = by_api["alert/get_alert_source_statistics"]
    assert {field["key"] for field in source_stats["field_schema"]} == {
        "total_count",
        "enabled_count",
        "enabled_rate",
        "active_count",
    }
    channel_stats = by_api["alert/get_notification_channel_stats"]
    assert {field["key"] for field in channel_stats["field_schema"]} == {"name", "value"}
    quality = by_api["alert/get_alert_data_quality"]
    assert len(quality["field_schema"]) == 12

    collect_stats = by_api["cmdb/get_cmdb_collect_statistics"]
    assert "partial_success_count" in {field["key"] for field in collect_stats["field_schema"]}
    change_trend = by_api["cmdb/get_change_trend"]
    assert {param["name"] for param in change_trend["params"]} == {"time", "model_id"}
    for rest_api in ("alert/get_alert_trend_data", "alert/get_alert_open_close_trend", "alert/get_alert_level_trend", "cmdb/get_change_trend"):
        assert all(param.get("name") != "group_by" for param in by_api[rest_api]["params"])
    assert {param["name"] for param in by_api["alert/get_alert_trend_data"]["params"]} == {"time", "organization"}
    open_close = by_api["alert/get_alert_open_close_trend"]
    assert open_close["key"] == "告警新增与关闭趋势::alert/get_alert_open_close_trend"
    assert open_close["chart_type"] == ["line", "bar"]
    assert {param["name"] for param in open_close["params"]} == {"time", "organization"}
    assert all(param["name"] not in {"bucket", "series", "include_closed"} for param in open_close["params"])
    assert all(
        item.get("desc")
        for item in datasources
        if item.get("rest_api", "").startswith(("alert/", "cmdb/"))
        or item.get("rest_api") in {"get_alert_level_distribution", "get_active_alert_top", "get_instance_group_by", "get_model_inst_statistics"}
    )

    expected_names = {
        "alert/get_alert_period_statistics": "告警与事件汇总",
        "alert/get_alert_snapshot_statistics": "活跃告警状态快照",
        "alert/get_alert_data_quality": "告警与事件字段缺失率",
        "alert/get_alert_source_statistics": "告警源配置与活跃数",
        "alert/get_alert_source_distribution": "告警按来源分布",
        "alert/get_alert_source_event_top": "告警关联事件来源 TOP",
        "alert/get_alert_status_distribution": "活跃告警状态分布",
        "alert/get_alert_today_status_summary": "今日产生关闭与当前处理中",
        "alert/get_notification_statistics": "通知发送汇总",
        "alert/get_notification_channel_stats": "渠道通知成功率",
        "alert/get_alert_trend_data": "告警与关联事件趋势",
        "alert/get_alert_open_close_trend": "告警新增与关闭趋势",
        "alert/get_alert_level_trend": "告警等级趋势",
        "cmdb/get_cmdb_statistics": "CMDB 覆盖概览",
        "get_model_inst_statistics": "CMDB 模型实例明细",
        "cmdb/get_cmdb_model_instance_top": "CMDB 实例排行（按模型/分类）",
        "cmdb/get_classification_model_instance_counts": "分类下模型实例数",
        "cmdb/get_region_resource_overview": "地区分类实例数",
        "cmdb/get_cmdb_collect_statistics": "CMDB 采集任务状态",
        "get_instance_group_by": "主机操作系统分布",
        "cmdb/get_model_classification_options": "CMDB 模型分类列表（选项）",
        "cmdb/get_region_options": "CMDB 地区列表（选项）",
        "cmdb/get_room_list": "CMDB 机房列表（选项）",
        "cmdb/get_change_trend": "CMDB 变更趋势",
    }
    for rest_api, expected_name in expected_names.items():
        assert by_api[rest_api]["name"] == expected_name
    assert "cmdb/get_room3d_layout" not in by_api
    room_list = by_api["cmdb/get_room_list"]
    assert room_list["key"] == "CMDB 机房列表::cmdb/get_room_list"
    assert room_list["chart_type"] == []
    assert {field["key"] for field in room_list["field_schema"]} == {"inst_uuid", "inst_name"}
    source_api_by_rest = {item["rest_api"]: item for item in source_api}
    assert source_api_by_rest["alert/get_alert_trend_data"]["key"] == "告警趋势::alert/get_alert_trend_data"
    assert source_api_by_rest["alert/get_alert_source_distribution"]["key"] == "告警来源分布::alert/get_alert_source_distribution"


@pytest.mark.unit
def test_all_builtin_canvas_datasource_references_resolve_after_merge():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    source_api = json.loads(SOURCE_API_PATH.read_text(encoding="utf-8"))
    available_keys = {item.get("key") or f'{item["name"]}::{item["rest_api"]}' for item in source_api + payload["datasources"]}

    referenced_keys = set()
    configured_keys = set()
    for canvas_type in ("dashboards", "screens"):
        for canvas in payload[canvas_type]:
            referenced_keys.update(canvas.get("refs", {}).get("datasource_keys", []))
            view_sets = canvas.get("view_sets", [])
            views = view_sets if isinstance(view_sets, list) else view_sets.get("items", [])
            configured_keys.update(view["valueConfig"]["dataSource"] for view in views if view.get("valueConfig", {}).get("dataSource"))

    assert referenced_keys <= available_keys
    assert configured_keys <= available_keys


@pytest.mark.unit
def test_builtin_network_topology_screen_refs_monitor_overlay_datasources():
    payload = yaml.safe_load(NETWORK_TOPOLOGY_SCREEN_PATH.read_text(encoding="utf-8"))
    source_api = json.loads(SOURCE_API_PATH.read_text(encoding="utf-8"))
    screens = {item["key"]: item for item in payload["screens"]}
    screen = screens["screen::网络状态拓扑大屏_内置"]
    overlay_keys = {
        "CMDB 实例监控ID映射::cmdb/get_monitor_ids_by_inst_uuids",
        "监控活跃告警::monitor/query_latest_active_alerts",
        "监控接口最新指标::monitor/query_latest_interface_metrics",
    }
    assert set(screen["refs"]["datasource_keys"]) == overlay_keys
    widget = screen["view_sets"]["items"][0]
    assert widget["valueConfig"]["networkStatusTopology"]["instUuids"] == []
    assert widget["valueConfig"]["networkStatusTopology"]["nodeLimit"] == 100
    available_keys = {item.get("key") or f'{item["name"]}::{item["rest_api"]}' for item in source_api}
    assert overlay_keys <= available_keys


def test_builtin_alert_screen_yaml_uses_page_configurable_nodes_only():
    screen = _load_builtin_alert_screen()
    nodes = screen["view_sets"]["items"]
    widgets = [node for node in nodes if node.get("type") == "widget"]
    chart_types = {node.get("valueConfig", {}).get("chartType") for node in widgets}

    assert screen["view_sets"]["viewport"] == {
        "theme": "screen-dark",
        "width": 3840,
        "height": 2160,
        "adapter": "fill",
        "background": {"type": "color", "color": "#03192D"},
    }
    assert screen["view_sets"]["decorations"] == {"title": "告警运营大屏", "showClock": False, "showTitle": False}
    assert "edges" not in screen["view_sets"]
    assert len(nodes) == 49
    assert len(widgets) == 15
    assert all(node["valueConfig"]["appearance"]["frame"] == "bare" for node in widgets)
    assert all(node["type"] == "widget" for node in widgets)
    assert all("valueConfig" in node for node in widgets)
    assert _count_nested_key(widgets, "config") == 0
    assert {"single", "bar", "line", "pie", "topN", "table"} <= chart_types

    datasource_refs = set(screen["refs"]["datasource_keys"])
    assert "今日告警状态总览::alert/get_alert_today_status_summary" in datasource_refs
    assert "告警状态分布::alert/get_alert_status_distribution" in datasource_refs
    assert "告警等级趋势::alert/get_alert_level_trend" in datasource_refs
    assert "告警期间统计::alert/get_alert_period_statistics" in datasource_refs
    assert "告警趋势::alert/get_alert_trend_data" in datasource_refs
    assert "按渠道通知成功率::alert/get_notification_channel_stats" in datasource_refs

    node_by_id = {node["id"]: node for node in nodes}
    assert node_by_id["legacy-title-frame"]["kind"] == "titleFrame"
    assert node_by_id["legacy-title-frame"]["preset"] == "hero-5"
    assert node_by_id["legacy-title-frame"]["textStyle"] == {
        "align": "right",
        "color": "#EAF3FF",
        "fontSize": 56,
        "fontWeight": 700,
    }
    assert node_by_id["legacy-clock"]["kind"] == "clock"
    assert node_by_id["legacy-clock"]["textStyle"] == {"color": "#EAF3FF", "fontSize": 34, "fontWeight": 600}
    kpi_ids = [
        "alert-kpi-created",
        "alert-kpi-closed",
        "alert-kpi-processing",
        "alert-active-total",
        "alert-active-pending",
        "f9156f59-ac47-48b9-b071-da3289f769af",
        "2bdee93c-3a75-49a6-93b2-bd0d448967b3",
    ]
    for node_id in kpi_ids:
        node = node_by_id[node_id]
        assert node["type"] == "widget"
        assert node["chartType"] == "single"
        assert node["valueConfig"]["chartType"] == "single"
        assert node.get("title", "")

    assert node_by_id["alert-source-event-top"]["valueConfig"]["topNLabelField"] == "source_name"
    assert node_by_id["alert-source-event-top"]["valueConfig"]["topNValueField"] == "count"
    filter_bound_node_ids = {
        "alert-level-trend",
        "alert-access-trend",
        "alert-source-event-top",
        "081f2a79-debe-4825-9d4d-1aeb02d9702e",
        "f9156f59-ac47-48b9-b071-da3289f769af",
        "2bdee93c-3a75-49a6-93b2-bd0d448967b3",
    }
    for node_id in filter_bound_node_ids:
        value_config = node_by_id[node_id]["valueConfig"]
        time_param = next(param for param in value_config["dataSourceParams"] if param["name"] == "time")
        assert time_param["value"] == 10080
        assert time_param["filterType"] == "filter"
        assert value_config["filterBindings"] == {"time__timeRange": True}
    assert all("conversionFactor" not in node["valueConfig"] for node in widgets)


@pytest.mark.unit
def test_builtin_canvas_data_links_and_alert_screen_drops_organization_filter():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    screen = _load_builtin_alert_screen()

    assert screen["view_sets"]["filters"] == [
        {
            "id": "time__timeRange",
            "key": "time",
            "name": "时间范围",
            "type": "timeRange",
            "order": 0,
            "enabled": True,
            "defaultValue": {
                "end": "2026-08-04T00:00:00.000Z",
                "start": "2026-07-28T00:00:00.000Z",
                "selectValue": 10080,
            },
        }
    ]
    assert _count_nested_key(screen, "organization__string") == 0
    for widget in screen["view_sets"]["items"]:
        if widget.get("type") != "widget":
            continue
        assert "organization__string" not in (widget["valueConfig"].get("filterBindings") or {})

    node_by_id = {node["id"]: node for node in screen["view_sets"]["items"]}
    assert "interaction" not in node_by_id["alert-active-table"]["valueConfig"]
    assert "interaction" not in node_by_id["alert-duration-top"]["valueConfig"]

    alert_dashboard = next(item for item in payload["dashboards"] if item["name"] == "统一告警中心仪表盘")
    duration_table = next(item for item in alert_dashboard["view_sets"] if item["name"] == "活跃告警持续时长 TOP 10")
    assert duration_table["valueConfig"]["interaction"] == ALERT_DATA_LINK

    cmdb_dashboard = next(item for item in payload["dashboards"] if item["name"] == "CMDB仪表盘")
    model_top = next(item for item in cmdb_dashboard["view_sets"] if item["name"] == "模型实例 TOP 5")
    model_table = next(item for item in cmdb_dashboard["view_sets"] if item["name"] == "模型实例明细")
    assert model_top["valueConfig"]["interaction"] == CMDB_MODEL_TOP_LINK
    assert model_table["valueConfig"]["interaction"] == CMDB_MODEL_TABLE_LINK

    room3d = next(item for item in _load_builtin_room3d_screen()["view_sets"]["items"] if item["id"] == "builtin-room3d-main")
    application_screen = next(item for item in payload["screens"] if item["key"] == "screen::3D应用大屏_内置")
    application3d = next(item for item in application_screen["view_sets"]["items"] if item["id"] == "builtin-application3d-main")
    assert room3d["valueConfig"]["interaction"] == SCENE_CMDB_DETAIL_LINK
    assert application3d["valueConfig"]["interaction"] == SCENE_CMDB_DETAIL_LINK


def _widgets_by_name(nodes):
    found = {}
    for node in nodes or []:
        if isinstance(node, dict) and node.get("name"):
            found[node["name"]] = node
        sub_grid = node.get("subGridOpts") if isinstance(node, dict) else None
        children = sub_grid.get("children") if isinstance(sub_grid, dict) else None
        found.update(_widgets_by_name(children))
    return found


@pytest.mark.unit
def test_builtin_canvas_title_links_and_alert_screen_trend_titles():
    payload = yaml.safe_load(BUILTIN_CANVASES_PATH.read_text(encoding="utf-8"))
    screen_nodes = {node["id"]: node for node in _load_builtin_alert_screen()["view_sets"]["items"]}

    screen_titles = {
        "alert-active-pending": ("label-alert-active-pending", "待响应"),
        "alert-kpi-processing": ("label-alert-kpi-processing", "处理中"),
        "alert-active-total": ("label-alert-active-total", "活跃告警总数"),
    }
    for widget_id, (label_id, content) in screen_titles.items():
        widget = screen_nodes[widget_id]
        label = screen_nodes[label_id]
        assert widget["valueConfig"]["appearance"]["frame"] == "bare"
        assert "interaction" not in widget["valueConfig"]
        assert widget["title"] == content
        assert label["kind"] == "text"
        assert label["content"] == content
        assert "interaction" not in label
        assert label["y"] + label["h"] <= widget["y"]
        assert abs(label["x"] - widget["x"]) <= 8
    incident_widget = screen_nodes["2bdee93c-3a75-49a6-93b2-bd0d448967b3"]
    incident_label = screen_nodes["label-2bdee93c-3a75-49a6-93b2-bd0d448967b3"]
    assert incident_widget["title"] == "新增事故数"
    assert incident_label["content"] == f"新增事故数{TREND_TITLE_SUFFIX}"
    assert screen_nodes["label-f9156f59-ac47-48b9-b071-da3289f769af"]["content"] == f"告警关联事件数{TREND_TITLE_SUFFIX}"
    assert screen_nodes["label-081f2a79-debe-4825-9d4d-1aeb02d9702e"]["content"] == f"渠道通知成功率{TREND_TITLE_SUFFIX}"
    assert screen_nodes["label-alert-source-event-top"]["content"] == f"告警关联事件来源 TOP10{TREND_TITLE_SUFFIX}"
    assert screen_nodes["f9156f59-ac47-48b9-b071-da3289f769af"]["title"] == "告警关联事件数"
    assert screen_nodes["081f2a79-debe-4825-9d4d-1aeb02d9702e"]["title"] == "渠道通知成功率"
    assert screen_nodes["alert-source-event-top"]["title"] == "告警关联事件来源 TOP10"
    assert "interaction" not in incident_widget["valueConfig"]
    assert "interaction" not in incident_label
    assert _load_builtin_alert_screen()["desc"] == ALERT_SCREEN_DESC
    assert screen_nodes["alert-access-trend"]["title"] == f"告警与关联事件趋势{TREND_TITLE_SUFFIX}"
    assert screen_nodes["label-alert-access-trend"]["content"] == f"告警与关联事件趋势{TREND_TITLE_SUFFIX}"
    assert screen_nodes["alert-level-trend"]["title"] == f"告警等级趋势{TREND_TITLE_SUFFIX}"
    assert screen_nodes["label-alert-level-trend"]["content"] == f"告警等级趋势{TREND_TITLE_SUFFIX}"
    assert "interaction" not in screen_nodes["alert-access-trend"]["valueConfig"]
    assert "interaction" not in screen_nodes["alert-level-trend"]["valueConfig"]

    alert_widgets = _widgets_by_name(next(item for item in payload["dashboards"] if item["name"] == "统一告警中心仪表盘")["view_sets"])
    assert "interaction" not in alert_widgets[f"新增事故数{TREND_TITLE_SUFFIX}"]["valueConfig"]
    assert alert_widgets["告警源总数"]["valueConfig"]["interaction"] == ALERT_SOURCE_TITLE_LINK
    assert "organization__string" not in (alert_widgets["告警源总数"]["valueConfig"].get("filterBindings") or {})
    for name in ("已启用告警源数", f"活跃告警源数{TREND_TITLE_SUFFIX}", "告警源启用率"):
        value_config = alert_widgets[name]["valueConfig"]
        assert "interaction" not in value_config
        assert "organization__string" not in (value_config.get("filterBindings") or {})
    assert alert_widgets["告警源启用率"]["valueConfig"]["thresholdColors"] == RATE_THRESHOLD_COLORS
    assert alert_widgets[f"通知成功率{TREND_TITLE_SUFFIX}"]["valueConfig"]["thresholdColors"] == RATE_THRESHOLD_COLORS
    assert alert_widgets[f"通知失败率{TREND_TITLE_SUFFIX}"]["valueConfig"]["thresholdColors"] == [
        {"color": "#fd666d", "value": "70"},
        {"color": "#EAB839", "value": "30"},
        {"color": "#366CE4", "value": "0"},
    ]

    cmdb_widgets = _widgets_by_name(next(item for item in payload["dashboards"] if item["name"] == "CMDB仪表盘")["view_sets"])
    for name in ("模型分类数", "实例数"):
        assert cmdb_widgets[name]["valueConfig"]["interaction"] == INSTANCE_SCALE_TITLE_LINK
    for name in ("非空模型数", "空模型数", "模型覆盖率"):
        assert "interaction" not in cmdb_widgets[name]["valueConfig"]
    assert cmdb_widgets["模型数"]["valueConfig"]["interaction"] == MODEL_MANAGE_TITLE_LINK
    assert cmdb_widgets["主机操作系统分布"]["valueConfig"]["interaction"] == HOST_LIST_TITLE_LINK
    assert cmdb_widgets[f"变更趋势{TREND_TITLE_SUFFIX}"]["valueConfig"]["filterBindings"]["time__timeRange"] is True
    assert cmdb_widgets["采集任务总数"]["valueConfig"]["interaction"] == COLLECT_TASK_TITLE_LINK
    for name in ("周期任务数", "采集成功任务数", "运行中任务数", "超时任务数", "从未执行任务数"):
        assert "interaction" not in cmdb_widgets[name]["valueConfig"]
    assert cmdb_widgets["模型覆盖率"]["valueConfig"]["thresholdColors"] == RATE_THRESHOLD_COLORS

    monitor_widgets = _widgets_by_name(next(item for item in payload["dashboards"] if item["name"] == "监控中心仪表盘")["view_sets"])
    for name in (
        "告警总数",
        "历史告警总数",
        "今日新增告警数",
        "已恢复告警数",
        "已关闭告警数",
        "告警快照总数",
        "监控事件总数",
        "今日新增事件数",
        "告警策略总数",
        "启用策略数",
        "禁用策略数",
        "阈值策略数",
        "无数据策略数",
        "无数据基准总数",
    ):
        assert "interaction" not in monitor_widgets[name]["valueConfig"]
    assert monitor_widgets["监控对象总数"]["valueConfig"]["interaction"] == MONITOR_OBJECT_TITLE_LINK
    assert monitor_widgets["监控对象分类数"]["valueConfig"]["interaction"] == MONITOR_OBJECT_TITLE_LINK
    assert monitor_widgets["监控插件总数"]["valueConfig"]["interaction"] == MONITOR_PLUGIN_TITLE_LINK

    weopsx = yaml.safe_load(WEOPSX_DASHBOARD_PATH.read_text(encoding="utf-8"))
    weopsx_widgets = _widgets_by_name(next(item for item in weopsx["dashboards"] if item["name"] == "WeOpsX 平台使用")["view_sets"])
    class_top = weopsx_widgets["分类实例 TOP"]
    assert "interaction" not in class_top["valueConfig"]
    group_by = next(param for param in class_top["valueConfig"]["dataSourceParams"] if param["name"] == "group_by")
    assert group_by["value"] == "classification"
    assert weopsx_widgets["采集覆盖率"]["valueConfig"]["thresholdColors"] == [
        {"color": "#16a34a", "value": "90"},
        {"color": "#d97706", "value": "70"},
        {"color": "#dc2626", "value": "0"},
    ]

    for language, titles in {
        "zh-Hans": {
            "alert-level-trend": f"告警等级趋势{TREND_TITLE_SUFFIX}",
            "alert-access-trend": f"告警与关联事件趋势{TREND_TITLE_SUFFIX}",
        },
        "en": {
            "alert-level-trend": f"Severity Trend{TREND_TITLE_SUFFIX}",
            "alert-access-trend": f"Alert and Linked Event Trend{TREND_TITLE_SUFFIX}",
        },
    }.items():
        catalog = yaml.safe_load((LANGUAGE_DIR / f"{language}.yaml").read_text(encoding="utf-8"))
        screen_copy = catalog["screens"]["screen::告警运营大屏_内置"]
        widgets = screen_copy["widgets"]
        for widget_id, title in titles.items():
            assert widgets[widget_id]["title"] == title
        expected_desc = {
            "zh-Hans": ALERT_SCREEN_DESC,
            "en": (
                "Created Today and Closed Today use the calendar day. "
                "Pending, processing, and active alerts use the current status. "
                "New incidents, linked events, notification success, and trend charts follow the selected time range."
            ),
        }[language]
        assert screen_copy["desc"] == expected_desc
        dashboards = catalog["dashboards"]
        assert dashboards["dashboard::CMDB仪表盘_内置"]["widgets"]["4df1fa2e-a38d-48e9-b6ca-a16f91f768eb"]["name"].endswith(TREND_TITLE_SUFFIX)
        alert_lang = dashboards["dashboard::统一告警中心仪表盘_内置"]["widgets"]
        for widget_id in (
            "99ff96a3-2055-4932-b882-bc2b896cc1e7",
            "d0a485b5-9f7c-46ae-9c42-717aa5fca81b",
            "8b710945-88a5-42d3-8fdd-a52507f54fe4",
            "586576ee-f427-4c56-9e8a-6777c95c1290",
            "083e3d04-08d6-4100-9d02-6bdb4a4e5a6f",
            "fb51e119-3763-4a99-844f-274fa6c50577",
            "8c4c5cb4-dfd9-4b01-9baa-33a9f758a4b6",
        ):
            assert alert_lang[widget_id]["name"].endswith(TREND_TITLE_SUFFIX)
        assert (
            alert_lang["e7b15832-9734-4eff-ae1b-96dc5148d286"]["name"]
            == {
                "zh-Hans": "告警源总数",
                "en": "Alert Sources",
            }[language]
        )
        assert not alert_lang["02ed505a-d71b-4bbc-82c8-4a5338596c37"]["name"].endswith(TREND_TITLE_SUFFIX)


@pytest.mark.unit
def test_builtin_alert_dashboard_separates_period_and_snapshot_bindings():
    widgets = _load_builtin_alert_dashboard()["view_sets"]
    widget_by_name = {widget["name"]: widget for widget in widgets}

    period_names = {
        f"告警关联事件数{TREND_TITLE_SUFFIX}",
        f"新增告警数{TREND_TITLE_SUFFIX}",
        f"新增事故数{TREND_TITLE_SUFFIX}",
        f"事件聚合倍率{TREND_TITLE_SUFFIX}",
        f"会话告警占比{TREND_TITLE_SUFFIX}",
        f"告警关联事件来源 TOP 5{TREND_TITLE_SUFFIX}",
    }
    snapshot_names = {
        "活跃告警数",
        "自动恢复告警数",
        "自动恢复占比",
        "告警源总数",
        "已启用告警源数",
        "告警源启用率",
    }
    for name in period_names:
        assert widget_by_name[name]["valueConfig"]["filterBindings"]["time__timeRange"] is True
    for name in snapshot_names:
        assert "time__timeRange" not in widget_by_name[name]["valueConfig"].get("filterBindings", {})

    notification_widgets = [widget for widget in widgets if "通知" in widget["name"]]
    assert notification_widgets
    assert all(widget["valueConfig"]["filterBindings"]["time__timeRange"] is True for widget in notification_widgets)
    assert all("conversionFactor" not in widget["valueConfig"] for widget in widgets)
    corrected_percentage_fields = {
        "alert_quality.missing_resource_id_rate",
        "event_quality.missing_item_rate",
    }
    percentage_widgets = [widget for widget in widgets if corrected_percentage_fields.intersection(widget["valueConfig"].get("selectedFields", []))]
    assert len(percentage_widgets) == len(corrected_percentage_fields)
    assert all(
        0 <= float(threshold["value"]) <= 100 for widget in percentage_widgets for threshold in widget["valueConfig"].get("thresholdColors", [])
    )


def _ensure_default_namespace():
    from apps.operation_analysis.models.datasource_models import NameSpace

    namespace, _ = NameSpace.objects.get_or_create(
        name="默认命名空间",
        defaults={
            "domain": "127.0.0.1:4222",
            "namespace": "bklite",
            "account": "admin",
            "enable_tls": False,
            "created_by": "system",
            "updated_by": "system",
        },
    )
    namespace.set_password("test-password")
    namespace.save()
    return namespace


def _configure_minimal_builtin_dashboard(monkeypatch, tmp_path, *, name="Issue 4743 内置仪表盘", desc="初始内容"):
    from apps.operation_analysis.management.commands import init_builtin_canvases as command_module

    yaml_path = tmp_path / "builtin-canvases.yaml"
    yaml_path.write_text(
        yaml.safe_dump(
            {
                "meta": {
                    "object_counts": {
                        "dashboards": 1,
                        "topologies": 0,
                        "architectures": 0,
                        "screens": 0,
                        "reports": 0,
                        "datasources": 0,
                        "namespaces": 0,
                    }
                },
                "dashboards": [
                    {
                        "key": "dashboard::issue-4743",
                        "name": name,
                        "desc": desc,
                        "view_sets": [],
                    }
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(command_module, "_get_builtin_canvas_file_paths", lambda: [yaml_path])
    monkeypatch.setattr(command_module, "_load_source_api_document", lambda: {"datasources": []})
    monkeypatch.setattr(command_module, "_ensure_builtin_tags", lambda: None)
    return yaml_path


def _configure_minimal_builtin_datasource(monkeypatch, tmp_path):
    from apps.operation_analysis.management.commands import init_builtin_canvases as command_module

    yaml_path = tmp_path / "builtin-datasource.yaml"
    yaml_path.write_text(
        yaml.safe_dump(
            {
                "meta": {
                    "object_counts": {
                        "dashboards": 0,
                        "topologies": 0,
                        "architectures": 0,
                        "screens": 0,
                        "reports": 0,
                        "datasources": 1,
                        "namespaces": 0,
                    }
                },
                "datasources": [
                    {
                        "key": "datasource::issue-4743",
                        "name": "Issue 4743 内置数据源",
                        "rest_api": "/issue-4743",
                        "source_type": "rest_api",
                        "desc": "初始内容",
                    }
                ],
                "dashboards": [],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(command_module, "_get_builtin_canvas_file_paths", lambda: [yaml_path])
    monkeypatch.setattr(command_module, "_load_source_api_document", lambda: {"datasources": []})
    monkeypatch.setattr(command_module, "_ensure_builtin_tags", lambda: None)
    return yaml_path


@pytest.mark.django_db
def test_init_builtin_canvases_creates_builtin_directory():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")

    # 命令应创建内置目录
    assert Directory.objects.filter(build_in_key="__builtin__").exists()


@pytest.mark.django_db
def test_init_builtin_canvases_creates_builtin_datasources_without_organization():
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")

    builtin_sources = list(DataSourceAPIModel.objects.filter(is_build_in=True))
    assert builtin_sources
    assert all(source.groups == [] for source in builtin_sources)
    assert set(DataSourceAPIModel.objects.filter(rest_api="get_alert_level_distribution").values_list("required_app", flat=True)) == {"alarm"}
    assert set(DataSourceAPIModel.objects.filter(rest_api="get_active_alert_top").values_list("required_app", flat=True)) == {"alarm"}
    assert set(
        DataSourceAPIModel.objects.filter(rest_api="monitor/get_cmdb_relation_alert_aggregation").values_list(
            "required_app",
            flat=True,
        )
    ) == {"monitor"}
    assert set(DataSourceAPIModel.objects.filter(rest_api="alert/get_alert_trend_data").values_list("required_app", flat=True)) == {"alarm"}
    directory = Directory.objects.get(build_in_key="__builtin__")
    assert directory.groups == [default.pk]


@pytest.mark.django_db
def test_init_builtin_canvases_rerun_is_idempotent():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")
    call_command("init_builtin_canvases")

    # 内置目录唯一
    assert Directory.objects.filter(build_in_key="__builtin__").count() == 1


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_upgrades_required_query_params():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    source = DataSourceAPIModel.objects.create(
        name="主机指标趋势",
        rest_api="monitor/get_host_metric_range",
        build_in_key="主机指标趋势::monitor/get_host_metric_range",
        is_build_in=True,
        params=[{"name": "instance_ids", "filterType": "filter", "value": []}],
    )

    call_command("init_builtin_canvases")

    source.refresh_from_db()
    assert {param["name"] for param in source.params if param.get("required")} == {"instance_ids", "time", "metric_type"}
    for rest_api, expected in (
        ("log/log_hits", {"query", "time_range", "field"}),
        ("cmdb/get_room_rack_capacity", {"server_room_id"}),
        ("monitor/get_host_resource_snapshot", set()),
        ("monitor/get_zombie_host_report", {"system_uuids"}),
        ("monitor/query_metric_range_scoped", {"monitor_object_id", "metric_id", "instance_ids", "time_range", "step"}),
        ("cmdb/get_classification_instance_counts", set()),
        ("alert/get_alert_period_statistics", {"time"}),
        ("alert/get_notification_statistics", set()),
        ("job/get_job_usage_statistics", {"time"}),
    ):
        params = DataSourceAPIModel.objects.get(rest_api=rest_api, is_build_in=True).params
        assert {param["name"] for param in params if param.get("required")} == expected, rest_api


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_rerun_preserves_identity_references_and_visibility(monkeypatch, tmp_path):
    from apps.operation_analysis.models.share_models import DashboardShareLink
    from apps.operation_analysis.models.subscription_models import DashboardReportSubscription
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    extra = Group.objects.create(name="Issue 4743 Extra")
    yaml_path = _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    call_command("init_builtin_canvases")

    dashboard = Dashboard.objects.get(build_in_key="dashboard::issue-4743")
    directory = Directory.objects.get(build_in_key="__builtin__")
    original_id = dashboard.pk
    expected_groups = [default.pk, extra.pk]
    Dashboard.objects.filter(pk=dashboard.pk).update(groups=expected_groups)
    Directory.objects.filter(pk=directory.pk).update(groups=expected_groups)
    share = DashboardShareLink.objects.create(
        dashboard=dashboard,
        dashboard_instance_id=dashboard.pk,
        tenant_domain=dashboard.domain,
        space_id=default.pk,
        sharer_username="tester",
        sharer_domain=dashboard.domain,
    )
    subscription = DashboardReportSubscription.objects.create(
        dashboard=dashboard,
        creator="tester",
        team_id=default.pk,
        name="Issue 4743 订阅",
        recipient_email="tester@example.com",
    )
    yaml_path.write_text(
        yaml.safe_dump(
            {
                "dashboards": [
                    {
                        "key": "dashboard::issue-4743",
                        "name": "Issue 4743 内置仪表盘（新版）",
                        "desc": "新版内容",
                        "view_sets": [],
                    }
                ]
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    call_command("init_builtin_canvases")

    dashboard = Dashboard.objects.get(build_in_key="dashboard::issue-4743")
    directory.refresh_from_db()
    share.refresh_from_db()
    subscription.refresh_from_db()
    assert dashboard.pk == original_id
    assert dashboard.name == "Issue 4743 内置仪表盘（新版）"
    assert dashboard.desc == "新版内容"
    assert set(dashboard.groups) == set(expected_groups)
    assert set(directory.groups) == set(expected_groups)
    assert share.status == DashboardShareLink.Status.ACTIVE
    assert share.dashboard_id == original_id
    assert share.dashboard_instance_id == original_id
    assert subscription.status == DashboardReportSubscription.Status.ACTIVE
    assert subscription.dashboard_id == original_id
    assert subscription.resource_id == original_id


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_rerun_preserves_datasource_identity_and_visibility(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    extra = Group.objects.create(name="Issue 4743 Datasource Extra")
    yaml_path = _configure_minimal_builtin_datasource(monkeypatch, tmp_path)
    call_command("init_builtin_canvases")

    datasource = DataSourceAPIModel.objects.get(build_in_key="datasource::issue-4743")
    original_id = datasource.pk
    expected_groups = [default.pk, extra.pk]
    DataSourceAPIModel.objects.filter(pk=datasource.pk).update(groups=expected_groups)
    yaml_path.write_text(
        yaml.safe_dump(
            {
                "datasources": [
                    {
                        "key": "datasource::issue-4743",
                        "name": "Issue 4743 内置数据源（新版）",
                        "rest_api": "/issue-4743-v2",
                        "source_type": "rest_api",
                        "desc": "新版内容",
                    }
                ],
                "dashboards": [],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    call_command("init_builtin_canvases")

    datasource = DataSourceAPIModel.objects.get(build_in_key="datasource::issue-4743")
    assert datasource.pk == original_id
    assert datasource.name == "Issue 4743 内置数据源（新版）"
    assert datasource.rest_api == "/issue-4743-v2"
    assert datasource.desc == "新版内容"
    assert set(datasource.groups) == set(expected_groups)


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_clears_default_only_builtin_datasource_groups(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _configure_minimal_builtin_datasource(monkeypatch, tmp_path)
    call_command("init_builtin_canvases")

    datasource = DataSourceAPIModel.objects.get(build_in_key="datasource::issue-4743")
    DataSourceAPIModel.objects.filter(pk=datasource.pk).update(groups=[default.pk])

    call_command("init_builtin_canvases")

    datasource.refresh_from_db()
    assert datasource.groups == []


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_preserves_user_canvas_on_name_conflict(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    user_dashboard = Dashboard.objects.create(
        name="Issue 4743 内置仪表盘",
        desc="用户内容",
        groups=[default.pk],
        created_by="tester",
        updated_by="tester",
    )
    _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)

    call_command("init_builtin_canvases")

    user_dashboard.refresh_from_db()
    assert user_dashboard.desc == "用户内容"
    assert user_dashboard.is_build_in is False
    assert user_dashboard.build_in_key is None
    assert not Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_reclaims_renamed_builtin_key_by_name(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    legacy = Dashboard.objects.create(
        name="Issue 4743 内置仪表盘",
        desc="旧版本内容",
        groups=[default.pk],
        is_build_in=True,
        build_in_key="dashboard::issue-4743-old-key",
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases")

    legacy.refresh_from_db()
    assert legacy.build_in_key == "dashboard::issue-4743"
    assert legacy.desc == "初始内容"
    assert Dashboard.objects.filter(name="Issue 4743 内置仪表盘").count() == 1


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_does_not_rebind_another_active_key_with_same_name(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    yaml_path = _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    payload = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    payload["dashboards"].insert(
        0,
        {
            "key": "dashboard::already-active",
            "name": "Issue 4743 内置仪表盘",
            "desc": "活跃定义内容",
            "view_sets": [],
        },
    )
    payload["meta"]["object_counts"]["dashboards"] = 2
    yaml_path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    existing = Dashboard.objects.create(
        name="Issue 4743 内置仪表盘",
        desc="旧内容",
        groups=[default.pk],
        is_build_in=True,
        build_in_key="dashboard::already-active",
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases")

    existing.refresh_from_db()
    assert existing.build_in_key == "dashboard::already-active"
    assert existing.desc == "活跃定义内容"
    assert not Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()


@pytest.mark.django_db
@pytest.mark.integration
@pytest.mark.parametrize("with_extension", [False, True])
def test_init_builtin_canvases_removes_retired_builtin_topology_only(settings, tmp_path, with_extension):
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    retired = Topology.objects.create(
        name="运营健康拓扑_内置",
        is_build_in=True,
        build_in_key="topology::运营健康拓扑_内置",
        created_by="system",
        updated_by="system",
    )
    custom = Topology.objects.create(
        name="用户运营拓扑",
        created_by="user",
        updated_by="user",
    )
    unknown_legacy_builtin = Topology.objects.create(
        name="缺少稳定键的历史内置拓扑",
        is_build_in=True,
        build_in_key=None,
        created_by="system",
        updated_by="system",
    )

    # 测试显式控制完整清单，不能把扩展仍声明的对象视为已退役。
    settings.OPERATION_ANALYSIS_BUILTIN_CANVAS_FILES = []
    if with_extension:
        extension_yaml = tmp_path / "active_topology.yaml"
        extension_yaml.write_text(
            yaml.safe_dump(
                {
                    "meta": {"schema_version": "1.1.0"},
                    "topologies": [{"key": retired.build_in_key, "name": retired.name, "view_sets": {}}],
                }
            ),
            encoding="utf-8",
        )
        settings.OPERATION_ANALYSIS_BUILTIN_CANVAS_FILES = [str(extension_yaml)]

    call_command("init_builtin_canvases")

    assert Topology.objects.filter(pk=retired.pk).exists() is with_extension
    assert Topology.objects.filter(build_in_key="topology::运营健康拓扑_内置").exists() is with_extension
    assert Topology.objects.filter(pk=custom.pk, is_build_in=False).exists()
    assert Topology.objects.filter(pk=unknown_legacy_builtin.pk, is_build_in=True).exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_retires_dashboard_references_explicitly(monkeypatch, tmp_path):
    from apps.operation_analysis.models.share_models import DashboardShareLink
    from apps.operation_analysis.models.subscription_models import DashboardReportSubscription
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    retired = Dashboard.objects.create(
        name="Issue 4743 已退役仪表盘",
        is_build_in=True,
        build_in_key="dashboard::issue-4743-retired",
        groups=[default.pk],
        created_by="system",
        updated_by="system",
    )
    share = DashboardShareLink.objects.create(
        dashboard=retired,
        dashboard_instance_id=retired.pk,
        tenant_domain=retired.domain,
        space_id=default.pk,
        sharer_username="tester",
        sharer_domain=retired.domain,
    )
    subscription = DashboardReportSubscription.objects.create(
        dashboard=retired,
        creator="tester",
        team_id=default.pk,
        name="Issue 4743 退役订阅",
        recipient_email="tester@example.com",
    )

    call_command("init_builtin_canvases")

    share.refresh_from_db()
    subscription.refresh_from_db()
    assert not Dashboard.objects.filter(pk=retired.pk).exists()
    assert share.status == DashboardShareLink.Status.DASHBOARD_INVALID
    assert share.dashboard_id is None
    assert subscription.status == DashboardReportSubscription.Status.TERMINATED
    assert subscription.termination_reason == "dashboard_deleted"
    assert subscription.terminated_by == "system"
    assert subscription.dashboard_id is None


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_skips_retirement_when_definition_file_is_missing(monkeypatch, tmp_path):
    from apps.operation_analysis.management.commands import init_builtin_canvases as command_module
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    yaml_path = _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    missing_path = tmp_path / "temporarily-missing.yaml"
    monkeypatch.setattr(command_module, "_get_builtin_canvas_file_paths", lambda: [yaml_path, missing_path])
    retired_candidate = Dashboard.objects.create(
        name="Issue 4743 缺失文件中的仪表盘",
        is_build_in=True,
        build_in_key="dashboard::from-missing-file",
        groups=[default.pk],
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases")

    assert Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()
    assert Dashboard.objects.filter(pk=retired_candidate.pk).exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_skips_retirement_when_declared_counts_do_not_match(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    yaml_path = _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    payload = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    payload["meta"]["object_counts"]["dashboards"] = 2
    yaml_path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    retired_candidate = Dashboard.objects.create(
        name="Issue 4743 截断快照中的仪表盘",
        is_build_in=True,
        build_in_key="dashboard::from-truncated-snapshot",
        groups=[default.pk],
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases")

    assert Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()
    assert Dashboard.objects.filter(pk=retired_candidate.pk).exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_invalid_section_shape_is_fail_open(monkeypatch, tmp_path):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    yaml_path = _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    payload = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    payload["dashboards"] = 1
    yaml_path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    existing = Dashboard.objects.create(
        name="Issue 4743 结构错误时保留",
        is_build_in=True,
        build_in_key="dashboard::preserved-on-shape-error",
        groups=[default.pk],
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases")

    assert Dashboard.objects.filter(pk=existing.pk).exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_retirement_dry_run_has_no_side_effects(monkeypatch, tmp_path, capsys):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    retired_candidate = Dashboard.objects.create(
        name="Issue 4743 退役预检仪表盘",
        is_build_in=True,
        build_in_key="dashboard::dry-run-candidate",
        groups=[default.pk],
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases", dry_run=True)

    output = capsys.readouterr().out
    assert "预检待退役内置对象" in output
    assert "dashboard::dry-run-candidate" in output
    assert Dashboard.objects.filter(pk=retired_candidate.pk).exists()
    assert not Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_retirement_limit_rolls_back_before_sync(monkeypatch, tmp_path, settings):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    settings.OPERATION_ANALYSIS_BUILTIN_RETIRE_LIMIT = 1
    candidates = [
        Dashboard.objects.create(
            name=f"Issue 4743 超限退役仪表盘 {index}",
            is_build_in=True,
            build_in_key=f"dashboard::over-limit-{index}",
            groups=[default.pk],
            created_by="system",
            updated_by="system",
        )
        for index in range(2)
    ]

    call_command("init_builtin_canvases")

    assert all(Dashboard.objects.filter(pk=item.pk).exists() for item in candidates)
    assert not Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_malformed_yaml_is_fail_open_and_retryable(monkeypatch, tmp_path, capsys):
    from apps.system_mgmt.models.user import Group

    default, _ = Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    yaml_path = _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    existing = Dashboard.objects.create(
        name="Issue 4743 解析失败时保留",
        is_build_in=True,
        build_in_key="dashboard::preserved-on-parse-error",
        groups=[default.pk],
        created_by="system",
        updated_by="system",
    )
    yaml_path.write_text("dashboards: [", encoding="utf-8")

    call_command("init_builtin_canvases")

    assert Dashboard.objects.filter(pk=existing.pk).exists()
    output = capsys.readouterr().out
    assert "ParserError" in output
    assert "expected" in output

    _configure_minimal_builtin_dashboard(monkeypatch, tmp_path)
    call_command("init_builtin_canvases")

    assert Dashboard.objects.filter(build_in_key="dashboard::issue-4743").exists()


@pytest.mark.django_db
def test_init_builtin_canvases_creates_builtin_alert_screen():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")

    assert not Screen.objects.filter(name__startswith="基础资源态势大屏", is_build_in=True).exists()
    screen = Screen.objects.get(name="告警运营大屏", is_build_in=True)
    nodes = screen.view_sets["items"]
    datasource_names = [node.get("valueConfig", {}).get("dataSource") for node in nodes if node.get("valueConfig", {}).get("dataSource")]
    datasource_ids = set(datasource_names)

    assert screen.view_sets["viewport"]["width"] == 3840
    assert screen.view_sets["viewport"]["height"] == 2160
    assert screen.view_sets["viewport"]["theme"] == "screen-dark"
    assert screen.view_sets["decorations"] == {"title": "告警运营大屏", "showClock": False, "showTitle": False}
    assert "edges" not in screen.view_sets
    assert len(nodes) == 49
    assert screen.view_sets["viewport"]["adapter"] == "fill"
    assert screen.view_sets["viewport"]["background"] == {"type": "color", "color": "#03192D"}
    widgets = [node for node in nodes if node.get("type") == "widget"]
    assert len(widgets) == 15
    assert all(node.get("type") == "widget" for node in widgets)
    assert _count_nested_key(widgets, "config") == 0
    assert DataSourceAPIModel.objects.get(name="今日产生关闭与当前处理中").id in datasource_ids
    assert DataSourceAPIModel.objects.get(name="活跃告警状态分布").id in datasource_ids
    assert DataSourceAPIModel.objects.get(name="告警等级趋势").id in datasource_ids

    node_by_id = {node["id"]: node for node in nodes}
    assert node_by_id["legacy-title-frame"]["kind"] == "titleFrame"
    assert node_by_id["legacy-title-frame"]["preset"] == "hero-5"
    assert node_by_id["legacy-title-frame"]["textStyle"] == {
        "align": "right",
        "color": "#EAF3FF",
        "fontSize": 56,
        "fontWeight": 700,
    }
    assert node_by_id["legacy-clock"]["kind"] == "clock"
    assert node_by_id["legacy-clock"]["textStyle"] == {
        "color": "#EAF3FF",
        "fontSize": 34,
        "fontWeight": 600,
    }
    assert screen.view_sets["filters"] == [
        {
            "id": "time__timeRange",
            "key": "time",
            "name": "时间范围",
            "type": "timeRange",
            "order": 0,
            "enabled": True,
            "defaultValue": {
                "start": "2026-07-28T00:00:00.000Z",
                "end": "2026-08-04T00:00:00.000Z",
                "selectValue": 10080,
            },
        },
    ]
    assert _count_nested_key(screen.view_sets, "organization__string") == 0
    assert "interaction" not in node_by_id["alert-active-table"]["valueConfig"]
    assert "interaction" not in node_by_id["alert-duration-top"]["valueConfig"]
    period_node_ids = {
        "alert-level-trend",
        "alert-access-trend",
        "alert-source-event-top",
        "081f2a79-debe-4825-9d4d-1aeb02d9702e",
        "f9156f59-ac47-48b9-b071-da3289f769af",
        "2bdee93c-3a75-49a6-93b2-bd0d448967b3",
    }
    for node_id in period_node_ids:
        value_config = node_by_id[node_id]["valueConfig"]
        assert value_config["filterBindings"] == {"time__timeRange": True}
        time_param = next(param for param in value_config["dataSourceParams"] if param["name"] == "time")
        assert time_param["filterType"] == "filter"

    assert node_by_id["f9156f59-ac47-48b9-b071-da3289f769af"]["valueConfig"]["selectedFields"] == ["linked_event_count"]
    assert node_by_id["2bdee93c-3a75-49a6-93b2-bd0d448967b3"]["valueConfig"]["selectedFields"] == ["new_incident_count"]

    source_top_node = node_by_id["alert-source-event-top"]
    assert source_top_node["valueConfig"]["topNLabelField"] == "source_name"
    assert source_top_node["valueConfig"]["topNValueField"] == "count"

    source_top_datasource = DataSourceAPIModel.objects.get(name="告警关联事件来源 TOP")
    source_top_fields = {field["key"]: field["title"] for field in source_top_datasource.field_schema}
    assert source_top_fields["source_name"] == "告警源"
    assert source_top_fields["count"] == "告警关联事件数"

    room3d_screen = Screen.objects.get(name="3D机房大屏", is_build_in=True)
    assert room3d_screen.build_in_key == "screen::3D机房大屏_内置"
    assert room3d_screen.directory.build_in_key == "__builtin__"
    assert room3d_screen.view_sets["decorations"] == {"title": "机房运行总览", "showClock": False, "showTitle": False}
    room3d_yaml = _load_builtin_room3d_screen()
    imported_items = copy.deepcopy(room3d_screen.view_sets["items"])
    for item in imported_items:
        value_config = item.get("valueConfig") or {}
        data_source = value_config.get("dataSource")
        if isinstance(data_source, int):
            value_config["dataSource"] = DataSourceAPIModel.objects.get(id=data_source).build_in_key

    def _restore_option_identity(value):
        if isinstance(value, list):
            return [_restore_option_identity(item) for item in value]
        if not isinstance(value, dict):
            return value
        restored = {key: _restore_option_identity(item) for key, item in value.items()}
        source_id = restored.get("sourceId")
        if isinstance(source_id, int) and "sourceRef" not in restored:
            row = DataSourceAPIModel.objects.filter(pk=source_id).first()
            restored.pop("sourceId", None)
            restored.pop("builtinKey", None)
            if row is not None and row.build_in_key:
                restored["sourceRef"] = {"type": "rest_api", "value": row.build_in_key}
        return restored

    assert _restore_option_identity(imported_items) == room3d_yaml["view_sets"]["items"]
    assert _restore_option_identity(room3d_screen.view_sets["filters"]) == room3d_yaml["view_sets"]["filters"]
    assert not DataSourceAPIModel.objects.filter(rest_api="cmdb/get_room3d_layout").exists()
    room_list = DataSourceAPIModel.objects.get(rest_api="cmdb/get_room_list", is_build_in=True)
    assert room_list.is_active is True
    assert room_list.name == "CMDB 机房列表（选项）"
    assert room_list.build_in_key == "CMDB 机房列表::cmdb/get_room_list"
    assert room_list.chart_type == []

    application3d_screen = Screen.objects.get(name="3D应用大屏", is_build_in=True)
    assert application3d_screen.build_in_key == "screen::3D应用大屏_内置"
    assert application3d_screen.directory.build_in_key == "__builtin__"
    assert application3d_screen.view_sets["decorations"] == {"title": "全景应用墙", "showClock": False, "showTitle": False}
    assert application3d_screen.view_sets["items"] == [
        {
            "h": 96,
            "w": 1919,
            "x": 1,
            "y": 1,
            "id": "legacy-title-frame",
            "kind": "titleFrame",
            "preset": "hero-6",
            "zIndex": 2,
            "content": "全景应用墙",
            "textStyle": {"fontSize": 40},
        },
        {
            "h": 56,
            "w": 360,
            "x": 1528,
            "y": 20,
            "id": "legacy-clock",
            "kind": "clock",
            "format": "YYYY-MM-DD HH:mm:ss",
            "zIndex": 3,
            "textStyle": {"color": "canvas", "fontSize": 25, "fontWeight": 600},
        },
        {
            "h": 1000,
            "w": 1920,
            "x": 0,
            "y": 80,
            "id": "builtin-application3d-main",
            "type": "widget",
            "title": "3D应用",
            "zIndex": 1,
            "chartType": "application3D",
            "valueConfig": {
                "chartType": "application3D",
                "sceneWidgetType": "application3D",
                "interaction": SCENE_CMDB_DETAIL_LINK,
                "application3DWall": {"pageSize": 25, "autoPageEnabled": True},
                "appearance": {"frame": "bare"},
            },
        },
    ]

    alert_dashboard = Dashboard.objects.get(name="统一告警中心仪表盘", is_build_in=True)
    dashboard_widget_by_id = {widget["id"]: widget for widget in alert_dashboard.view_sets}
    dashboard_source_top_widget = dashboard_widget_by_id["ad522899-2fc5-4b7a-875e-19004c33a425"]
    assert dashboard_source_top_widget["valueConfig"]["topNLabelField"] == "source_name"
    assert dashboard_source_top_widget["valueConfig"]["topNValueField"] == "count"
    assert dashboard_source_top_widget["valueConfig"]["filterBindings"] == {"time__timeRange": True}
    dashboard_source_top_time = next(param for param in dashboard_source_top_widget["valueConfig"]["dataSourceParams"] if param["name"] == "time")
    assert dashboard_source_top_time["filterType"] == "filter"


@pytest.mark.django_db
def test_init_builtin_canvases_marks_existing_directory_builtin():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    extra = Group.objects.create(name="Custom Org")
    _ensure_default_namespace()
    # 预先存在同名根目录（非内置），已配置组织可见性
    existing = Directory.objects.create(name="内置目录", parent=None, groups=[extra.pk], created_by="u")
    call_command("init_builtin_canvases")

    existing.refresh_from_db()
    assert existing.is_build_in is True
    assert existing.build_in_key == "__builtin__"
    assert existing.groups == [extra.pk]


@pytest.mark.django_db
def test_init_builtin_canvases_creates_flow_dashboard():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")

    dashboard = Dashboard.objects.get(name="Flow 网络流量分析仪表盘", is_build_in=True)
    assert dashboard.build_in_key == "dashboard::Flow网络流量分析仪表盘"
    assert dashboard.directory.build_in_key == "__builtin__"
    widget_ids = {
        child["id"]
        for group in dashboard.view_sets
        if group.get("itemType") == "group"
        for child in (group.get("subGridOpts") or {}).get("children") or []
    }
    assert "flow-node-graph-ip" in widget_ids
    assert "flow-topn" in widget_ids


@pytest.mark.django_db
def test_init_builtin_canvases_creates_weopsx_platform_usage_dashboard():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")

    dashboard = Dashboard.objects.get(name="WeOpsX 平台使用", is_build_in=True)
    assert dashboard.build_in_key == "dashboard::WeOpsX平台使用_内置"
    assert dashboard.directory.build_in_key == "__builtin__"
    filter_keys = {item["key"] for item in dashboard.filters}
    assert filter_keys == {"organization", "time"}
    org_filter = next(item for item in dashboard.filters if item["key"] == "organization")
    assert org_filter["type"] == "string"
    assert (org_filter.get("inputConfig") or {}).get("control") == "organization"
    assert "inputMode" not in org_filter
    assert org_filter.get("defaultValue") in (None, "", {})
    time_filter = next(item for item in dashboard.filters if item["key"] == "time")
    assert time_filter["defaultValue"]["selectValue"] == 10080
    widget_ids = {
        child["id"]
        for group in dashboard.view_sets
        if group.get("itemType") == "group"
        for child in (group.get("subGridOpts") or {}).get("children") or []
    }
    assert "weopsx-kpi-cmdb-instances" in widget_ids
    assert "weopsx-alert-loop" in widget_ids
    assert "weopsx-sys-enabled" in widget_ids
    assert DataSourceAPIModel.objects.filter(build_in_key="日志用法总览::log/get_log_usage_statistics", is_build_in=True).exists()


@pytest.mark.django_db
def test_init_builtin_canvases_merges_extra_yaml_files(tmp_path, settings, monkeypatch):
    from apps.operation_analysis.management.commands import init_builtin_canvases
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    base_yaml = tmp_path / "builtin_canvases.yaml"
    enterprise_yaml = tmp_path / "enterprise_builtin_canvases.yaml"
    missing_yaml = tmp_path / "missing.yaml"

    base_yaml.write_text(
        """
meta:
  schema_version: 1.1.0
dashboards:
- key: dashboard::社区内置仪表盘
  name: 社区内置仪表盘
  view_sets: []
  filters: []
datasources: []
namespaces:
- key: 默认命名空间
  name: 默认命名空间
  domain: 127.0.0.1:4222
  namespace: bklite
  account: admin
  password: test-password
  enable_tls: false
topologies: []
architectures: []
""",
        encoding="utf-8",
    )
    enterprise_yaml.write_text(
        """
meta:
  schema_version: 1.1.0
dashboards:
- key: dashboard::企业内置仪表盘
  name: 企业内置仪表盘
  view_sets: []
  filters: []
datasources: []
namespaces:
- key: 默认命名空间
  name: 默认命名空间
  domain: 127.0.0.1:4222
  namespace: bklite
  account: admin
  password: test-password
  enable_tls: false
topologies: []
architectures: []
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(init_builtin_canvases, "YAML_FILE_PATH", str(base_yaml))
    monkeypatch.setattr(init_builtin_canvases, "FLOW_DASHBOARD_YAML_PATH", str(missing_yaml))
    monkeypatch.setattr(init_builtin_canvases, "WEOPSX_PLATFORM_USAGE_YAML_PATH", str(missing_yaml))
    monkeypatch.setattr(init_builtin_canvases, "ZOMBIE_HOST_REPORT_YAML_PATH", str(missing_yaml))
    settings.OPERATION_ANALYSIS_BUILTIN_CANVAS_FILES = [str(enterprise_yaml), str(missing_yaml)]

    call_command("init_builtin_canvases")

    assert Dashboard.objects.filter(name="社区内置仪表盘", is_build_in=True).exists()
    assert Dashboard.objects.filter(name="企业内置仪表盘", is_build_in=True).exists()


@pytest.mark.unit
def test_merge_builtin_datasource_definitions_rejects_drift():
    from apps.operation_analysis.management.commands.init_builtin_canvases import _merge_yaml_documents

    base = {"datasources": [{"key": "source-key", "name": "source", "rest_api": "alert/query", "params": []}]}
    drifted = {
        "datasources": [
            {
                "key": "source-key",
                "name": "source",
                "rest_api": "alert/query",
                "params": [{"name": "time", "type": "timeRange", "filterType": "filter"}],
            }
        ]
    }

    with pytest.raises(ValueError, match="source-key"):
        _merge_yaml_documents([base, drifted])


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_overwrites_and_prunes_only_builtin_datasources(settings):
    settings.OPERATION_ANALYSIS_BUILTIN_CANVAS_FILES = []

    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    legacy = DataSourceAPIModel.objects.create(
        name="告警状态分布",
        rest_api="alert/get_alert_status_distribution",
        params=[{"name": "legacy"}],
        created_by="system",
        updated_by="system",
    )
    stale = DataSourceAPIModel.objects.create(
        name="removed builtin",
        rest_api="removed/query",
        is_build_in=True,
        build_in_key="removed::removed/query",
        created_by="system",
        updated_by="system",
    )
    retired_raw_queries = [
        DataSourceAPIModel.objects.create(
            name=name,
            rest_api=rest_api,
            source_type="nats",
            is_build_in=True,
            build_in_key=f"{name}::{rest_api}",
            created_by="system",
            updated_by="system",
        )
        for name, rest_api in (
            ("查询时间范围内的指标数据", "monitor/mm_query_range"),
            ("查询单个指标数据", "monitor/mm_query"),
        )
    ]
    unknown_legacy_builtin = DataSourceAPIModel.objects.create(
        name="unknown legacy builtin",
        rest_api="unknown/legacy/query",
        is_build_in=True,
        build_in_key=None,
        created_by="system",
        updated_by="system",
    )
    custom = DataSourceAPIModel.objects.create(
        name="custom",
        rest_api="custom/query",
        created_by="user",
        updated_by="user",
    )

    call_command("init_builtin_canvases")

    legacy.refresh_from_db()
    assert legacy.is_build_in is True
    assert legacy.build_in_key == "告警状态分布::alert/get_alert_status_distribution"
    assert legacy.params != [{"name": "legacy"}]
    assert not DataSourceAPIModel.objects.filter(pk=stale.pk).exists()
    assert all(not DataSourceAPIModel.objects.filter(pk=item.pk).exists() for item in retired_raw_queries)
    assert DataSourceAPIModel.objects.filter(pk=unknown_legacy_builtin.pk, is_build_in=True).exists()
    assert DataSourceAPIModel.objects.filter(pk=custom.pk, is_build_in=False).exists()


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_reclaims_exact_legacy_identity_regardless_of_creator():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    legacy = DataSourceAPIModel.objects.create(
        name="CMDB 变更趋势",
        rest_api="cmdb/get_change_trend",
        desc="曾由管理员编辑的旧内置数据源",
        created_by="admin",
        updated_by="admin",
    )

    call_command("init_builtin_canvases")

    legacy.refresh_from_db()
    assert legacy.is_build_in is True
    assert legacy.build_in_key == "CMDB 变更趋势::cmdb/get_change_trend"
    assert legacy.updated_by == "system"
    assert legacy.desc != "曾由管理员编辑的旧内置数据源"


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_reclaims_renamed_source_via_stable_key_legacy_name():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    legacy = DataSourceAPIModel.objects.create(
        name="告警趋势",
        rest_api="alert/get_alert_trend_data",
        params=[{"name": "legacy"}],
        created_by="system",
        updated_by="system",
    )

    call_command("init_builtin_canvases")

    legacy.refresh_from_db()
    assert legacy.is_build_in is True
    assert legacy.name == "告警与关联事件趋势"
    assert legacy.build_in_key == "告警趋势::alert/get_alert_trend_data"
    assert legacy.params != [{"name": "legacy"}]


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_does_not_claim_custom_source_with_same_rest_api_only():
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    custom = DataSourceAPIModel.objects.create(
        name="我的告警状态统计",
        rest_api="alert/get_alert_status_distribution",
        desc="用户自定义同接口数据源",
        created_by="user",
        updated_by="user",
    )

    call_command("init_builtin_canvases")

    custom.refresh_from_db()
    assert custom.is_build_in is False
    assert custom.build_in_key in (None, "")
    assert custom.name == "我的告警状态统计"
    assert custom.desc == "用户自定义同接口数据源"
    builtin = DataSourceAPIModel.objects.get(build_in_key="告警状态分布::alert/get_alert_status_distribution")
    assert builtin.pk != custom.pk
    assert builtin.name == "活跃告警状态分布"


@pytest.mark.unit
def test_legacy_name_from_stable_key_parses_history_name():
    from apps.operation_analysis.common.builtin_datasource_identity import legacy_name_from_stable_key

    assert legacy_name_from_stable_key("告警趋势::alert/get_alert_trend_data", "alert/get_alert_trend_data") == "告警趋势"
    assert legacy_name_from_stable_key("告警与关联事件趋势::alert/get_alert_trend_data", "alert/get_alert_trend_data") == "告警与关联事件趋势"
    assert legacy_name_from_stable_key("unrelated", "alert/get_alert_trend_data") is None
    assert legacy_name_from_stable_key("::alert/get_alert_trend_data", "alert/get_alert_trend_data") is None


@pytest.mark.django_db
@pytest.mark.integration
def test_init_builtin_canvases_rolls_back_canvas_and_datasource_sync_on_failure(monkeypatch):
    from apps.operation_analysis.services.import_export.import_service import ImportService
    from apps.system_mgmt.models.user import Group

    Group.objects.get_or_create(name="Default", defaults={"parent_id": 0, "is_builtin": True})
    _ensure_default_namespace()
    call_command("init_builtin_canvases")
    screen = Screen.objects.get(build_in_key="screen::告警运营大屏_内置")
    datasource = DataSourceAPIModel.objects.get(build_in_key="告警状态分布::alert/get_alert_status_distribution")
    screen_id = screen.pk
    original_params = datasource.params

    monkeypatch.setattr(ImportService, "execute", lambda self: (_ for _ in ()).throw(RuntimeError("forced failure")))

    call_command("init_builtin_canvases")

    assert Screen.objects.filter(pk=screen_id, build_in_key="screen::告警运营大屏_内置").exists()
    datasource.refresh_from_db()
    assert datasource.params == original_params
