# -- coding: utf-8 --
# @File: init_data.py
# @Time: 2026/2/6 14:42
# @Author: windyzhao
from copy import deepcopy

from apps.alerts.common.source_adapter.cloud_catalog import catalog_text
from apps.alerts.common.source_adapter.constants import (
    DEFAULT_SOURCE_CONFIG,
    build_cloud_source_config,
    build_nats_source_config,
    build_prometheus_source_config,
    build_zabbix_source_config,
)
from apps.alerts.constants.constants import AlertAccessType, AlertsSourceTypes, LevelType

DEFAULT_LEVEL = [
    {
        "level_type": LevelType.EVENT,
        "level_id": 0,
        "level_name": "Critical",
        "level_display_name": "严重",
        "color": "#F43B2C",
        "icon": "huoyanhuodongtuijian",
        "description": "",
    },
    {
        "level_type": LevelType.EVENT,
        "level_id": 1,
        "level_name": "Error",
        "level_display_name": "错误",
        "color": "#D97007",
        "icon": "weiwangguanicon-defuben-",
        "description": "",
    },
    {
        "level_type": LevelType.EVENT,
        "level_id": 2,
        "level_name": "Warning",
        "level_display_name": "警告",
        "color": "#FFAD42",
        "icon": "gantanhao1",
        "description": "",
    },
    {
        "level_type": LevelType.EVENT,
        "level_id": 3,
        "level_name": "Info",
        "level_display_name": "提醒",
        "color": "#FBBF24",
        "icon": "tixing",
        "description": "",
    },
    {
        "level_type": LevelType.ALERT,
        "level_id": 0,
        "level_name": "Critical",
        "level_display_name": "严重",
        "color": "#F43B2C",
        "icon": "huoyanhuodongtuijian",
        "description": "",
    },
    {
        "level_type": LevelType.ALERT,
        "level_id": 1,
        "level_name": "Error",
        "level_display_name": "错误",
        "color": "#D97007",
        "icon": "weiwangguanicon-defuben-",
        "description": "",
    },
    {
        "level_type": LevelType.ALERT,
        "level_id": 2,
        "level_name": "Warning",
        "level_display_name": "警告",
        "color": "#FFAD42",
        "icon": "gantanhao1",
        "description": "",
    },
    {
        "level_type": LevelType.INCIDENT,
        "level_id": 0,
        "level_name": "Critical",
        "level_display_name": "严重",
        "color": "#F43B2C",
        "icon": "huoyanhuodongtuijian",
        "description": "",
    },
    {
        "level_type": LevelType.INCIDENT,
        "level_id": 1,
        "level_name": "Error",
        "level_display_name": "错误",
        "color": "#D97007",
        "icon": "weiwangguanicon-defuben-",
        "description": "",
    },
    {
        "level_type": LevelType.INCIDENT,
        "level_id": 2,
        "level_name": "Warning",
        "level_display_name": "警告",
        "color": "#FFAD42",
        "icon": "gantanhao1",
        "description": "",
    },
]

# 系统设置
SYSTEM_SETTINGS = [
    {
        "key": "no_dispatch_alert_notice",
        "value": {"notify_every": 60, "notify_people": [], "notify_channel": []},
        "description": " 未分派告警通知设置",
        "is_activate": False,
        "is_build": True,
    },
]


def build_k8s_source_config():
    config = deepcopy(DEFAULT_SOURCE_CONFIG)
    config["params"]["source_id"] = "k8s"
    config["examples"]["CURL"] = config["examples"]["CURL"].replace('"source_id": "restful"', '"source_id": "k8s"')
    config["examples"]["Python"] = config["examples"]["Python"].replace('"source_id": "restful"', '"source_id": "k8s"')
    config["examples"]["CURL"] = config["examples"]["CURL"].replace('"push_source_id": "zabbix"', '"push_source_id": "k8s"')
    config["examples"]["Python"] = config["examples"]["Python"].replace('"push_source_id": "zabbix"', '"push_source_id": "k8s"')
    config["event_fields_desc_mapping"]["push_source_id"] = "监控源 | 类型: string | 必填: 否(默认k8s) | 说明: 在接入指南中填写，写入 YAML 的 BK_LITE_PUSH_SOURCE_ID，默认 k8s"
    return config


def build_snmp_trap_source_config():
    # SNMP Trap 不单独新增一套 receiver，而是复用现有 source-specific webhook。
    # 这样 bridge 只需要产出标准 `events` 列表，就能接入 alerts 现有生命周期。
    config = deepcopy(DEFAULT_SOURCE_CONFIG)
    config.update(
        {
            "url": "/api/v1/alerts/api/source/snmp_trap/webhook/",
            "headers": {"SECRET": "your_source_secret"},
            "params": {
                "events": [
                    {
                        "push_source_id": "snmp_trap_bridge",
                        "title": "交换机 GE1/0/3 端口 down",
                        "description": "SNMP Trap bridge 转发事件",
                        "item": "snmp_trap:link_down",
                        "level": "2",
                        "action": "created",
                        "start_time": "1719912000",
                        "external_id": "baf7a5cc9e0b8b7d9c1e3a0d8a2af001",
                        "resource_id": "10.0.0.8",
                        "resource_name": "10.0.0.8",
                        "resource_type": "network_device",
                        "labels": {
                            "collect_type": "snmp_trap",
                            "event_type": "snmp_trap",
                            "trap_oid": "1.3.6.1.6.3.1.1.5.3",
                            "node_ip": "10.0.0.8",
                            "normalized_key": "link_down",
                            "raw_message": "SNMPv2-MIB::snmpTrapOID.0=SNMPv2-MIB::linkDown ifIndex=3 ifName=GE1/0/3",
                        },
                    }
                ]
            },
            "examples": {
                "CURL": """
        curl --location --request POST '{url}/api/v1/alerts/api/source/snmp_trap/webhook/' \
        --header 'SECRET: {SECRET}' \
        --header 'Content-Type: application/json' \
        --data-raw '{
          "events": [
            {
              "push_source_id": "snmp_trap_bridge",
              "title": "交换机 GE1/0/3 端口 down",
              "description": "SNMP Trap bridge 转发事件",
              "item": "snmp_trap:link_down",
              "level": "2",
              "action": "created",
              "start_time": "1719912000",
              "external_id": "baf7a5cc9e0b8b7d9c1e3a0d8a2af001",
              "resource_id": "10.0.0.8",
              "resource_name": "10.0.0.8",
              "resource_type": "network_device",
              "labels": {
                "collect_type": "snmp_trap",
                "event_type": "snmp_trap",
                "trap_oid": "1.3.6.1.6.3.1.1.5.3",
                "node_ip": "10.0.0.8",
                "normalized_key": "link_down"
              }
            }
          ]
        }'
        """,
                "Python": """
        import json
        import requests

        url = "{url}/api/v1/alerts/api/source/snmp_trap/webhook/"
        payload = {
            "events": [
                {
                    "push_source_id": "snmp_trap_bridge",
                    "title": "交换机 GE1/0/3 端口 down",
                    "description": "SNMP Trap bridge 转发事件",
                    "item": "snmp_trap:link_down",
                    "level": "2",
                    "action": "created",
                    "start_time": "1719912000",
                    "external_id": "baf7a5cc9e0b8b7d9c1e3a0d8a2af001",
                    "resource_id": "10.0.0.8",
                    "resource_name": "10.0.0.8",
                    "resource_type": "network_device",
                    "labels": {
                        "collect_type": "snmp_trap",
                        "event_type": "snmp_trap",
                        "trap_oid": "1.3.6.1.6.3.1.1.5.3",
                        "node_ip": "10.0.0.8",
                        "normalized_key": "link_down"
                    }
                }
            ]
        }
        headers = {"SECRET": "{SECRET}", "Content-Type": "application/json"}
        response = requests.post(url, headers=headers, data=json.dumps(payload))
        print(response.text)
        """,
            },
            "description": "SNMP Trap bridge 专用 source webhook 接收入口",
            "accept_bridge_payload": True,
            "bridge_runtime": "snmp_trap_bridge",
        }
    )
    # 这里单独覆写 push_source_id 的说明，强调该字段来自 bridge，而不是直接来自设备本身。
    config["event_fields_desc_mapping"]["push_source_id"] = "监控源 | 类型: string | 必填: 否(默认snmp_trap_bridge) | 说明: 由 SNMP Trap bridge 写入，示例值为 snmp_trap_bridge"
    return config


# 内置丰富规则预设
BUILTIN_CMDB_OUTPUT_PROJECTION = [
    {"source": "ip_addr"},
    {"source": "operator"},
    {"source": "bak_operator"},
    {"source": "os_type"},
    {"source": "cloud"},
    {"source": "cloud_display"},
    {"source": "application.inst_name"},
    {"source": "application.app_id"},
    {"source": "system.operator"},
]
BUILTIN_CMDB_OWNER_FIELDS = ["operator", "bak_operator", "system.operator"]

BUILTIN_ENRICHMENT_RULES = [
    {
        "name": "内置-CMDB资源丰富",
        "preset_key": "builtin_cmdb_resource",
        "provider_type": "cmdb",
        "input_binding": {"model_id": "resource_type", "inst_uuid": "cmdb_id"},
        "provider_config": {
            "query_timeout_seconds": 3,
            "owner_fields": list(BUILTIN_CMDB_OWNER_FIELDS),
        },
        "output_projection": [dict(item) for item in BUILTIN_CMDB_OUTPUT_PROJECTION],
        "on_multiple": "first",
        "namespace": "cmdb",
        "match_rules": [],
        "is_active": True,
    }
]


def init_enrichment_rules():
    """幂等初始化内置丰富规则；仅首次创建，保留管理员后续配置。"""
    from apps.alerts.models.enrichment import EnrichmentRule

    for rule_data in BUILTIN_ENRICHMENT_RULES:
        preset_key = rule_data["preset_key"]
        defaults = {k: v for k, v in rule_data.items() if k != "preset_key"}
        EnrichmentRule.objects.get_or_create(preset_key=preset_key, defaults=defaults)


# 内置告警源配置
BUILTIN_ALERT_SOURCES = [
    {
        "name": "RESTful",
        "source_id": "restful",
        "source_type": AlertsSourceTypes.RESTFUL,
        "config": DEFAULT_SOURCE_CONFIG,
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置的 restful 集成源, 监控系统可以通过 RESTful API 的方式推送 EVENT",
        "logo": "data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBzdGFuZGFsb25lPSJubyI/PjwhRE9DVFlQRSBzdmcgUFVCTElDICItLy9XM0MvL0RURCBTVkcgMS4xLy9FTiIgImh0dHA6Ly93d3cudzMub3JnL0dyYXBoaWNzL1NWRy8xLjEvRFREL3N2ZzExLmR0ZCI+PHN2ZyB0PSIxNzQ5NTM0NTkzMTIyIiBjbGFzcz0iaWNvbiIgdmlld0JveD0iMCAwIDEwMjQgMTAyNCIgdmVyc2lvbj0iMS4xIiB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHAtaWQ9IjEwNzM5IiB4bWxuczp4bGluaz0iaHR0cDovL3d3dy53My5vcmcvMTk5OS94bGluayIgd2lkdGg9IjIwMCIgaGVpZ2h0PSIyMDAiPjxwYXRoIGQ9Ik0yNDEuMzc5NTU2IDQyMC40MDg4ODlsMzYyLjA0MDg4OCAzNjIuMDk3Nzc4LTEwMC41Nzk1NTUgMTAwLjU3OTU1NWEyNTYgMjU2IDAgMCAxLTM0MC43NjQ0NDUgMTkuMDAwODg5bC0xMjEuODU2IDEyMS43NDIyMjJMMCA5ODMuNjA4ODg5bDEyMS43OTkxMTEtMTIxLjc0MjIyMmEyNTYgMjU2IDAgMCAxIDE5LjAwMDg4OS0zNDAuODIxMzM0TDI0MS4zNzk1NTYgNDIwLjQwODg4OXogbS0wLjA1Njg4OSA4MC40NDA4ODlsLTYwLjMwMjIyMyA2MC40MTZhMTk5LjExMTExMSAxOTkuMTExMTExIDAgMCAwIDI3My4wNjY2NjcgMjg5LjU2NDQ0NGw4LjUzMzMzMy03Ljk2NDQ0NCA2MC4zMDIyMjMtNjAuNDE2LTI4MS42LTI4MS42ek05ODMuMzI0NDQ0IDBsNDAuMjIwNDQ1IDQwLjIyMDQ0NC0xMjEuNzQyMjIyIDEyMS43OTkxMTJhMjU2IDI1NiAwIDAgMS0xOS4wNTc3NzggMzQwLjc2NDQ0NGwtMTAwLjUyMjY2NyAxMDAuNjM2NDQ0LTM2Mi4wNDA4ODktMzYyLjA0MDg4OCAxMDAuNTc5NTU2LTEwMC41Nzk1NTZhMjU2IDI1NiAwIDAgMSAzNDAuODIxMzMzLTE5LjAwMDg4OUw5ODMuMzI0NDQ0IDB6TTU2OS40NTc3NzggMTcyLjk0MjIyMmwtOC41MzMzMzQgOC4wNzgyMjItNjAuMzAyMjIyIDYwLjMwMjIyMyAyODEuNiAyODEuNiA2MC4zMDIyMjItNjAuMzAyMjIzYTE5OS4xMTExMTEgMTk5LjExMTExMSAwIDAgMCA4LjA3ODIyMy0yNzMuMDY2NjY2bC04LjA3ODIyMy04LjUzMzMzNGExOTkuMTExMTExIDE5OS4xMTExMTEgMCAwIDAtMjczLjA2NjY2Ni04LjAyMTMzM3oiIGZpbGw9IiNmZmZmZmYiIHAtaWQ9IjEwNzQwIiBkYXRhLXNwbS1hbmNob3ItaWQ9ImEzMTN4Lm1hbmFnZV90eXBlX215cHJvamVjdHMuMC5pNS4yMjE5M2E4MU50bW9iSiIgY2xhc3M9InNlbGVjdGVkIj48L3BhdGg+PHBhdGggZD0iTTQwNS4yNzY0NDQgNDE3LjczNTExMWw0MC4yMjA0NDUgNDAuMjIwNDQ1LTEyMC42NjEzMzMgMTIwLjY2MTMzMy00MC4yNzczMzQtNDAuMjIwNDQ1ek01NjYuMTU4MjIyIDU3OC41Nmw0MC4yMjA0NDUgNDAuMjc3MzMzLTEyMC42NjEzMzQgMTIwLjY2MTMzNC00MC4yMjA0NDQtNDAuMjIwNDQ1eiIgZmlsbD0iI2ZmZmZmZiIgcC1pZD0iMTA3NDEiIGRhdGEtc3BtLWFuY2hvci1pZD0iYTMxM3gubWFuYWdlX3R5cGVfbXlwcm9qZWN0cy4wLmk2LjIyMTkzYTgxTnRtb2JKIiBjbGFzcz0ic2VsZWN0ZWQiPjwvcGF0aD48L3N2Zz4=",  # noqa: E501
    },
    {
        "name": "NATS",
        "source_id": "nats",
        "source_type": AlertsSourceTypes.NATS,
        "config": build_nats_source_config(),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置 NATS 集成源, 通过 NATS 网关接收数据",
        "logo": "data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBzdGFuZGFsb25lPSJubyI/PjwhRE9DVFlQRSBzdmcgUFVCTElDICItLy9XM0MvL0RURCBTVkcgMS4xLy9FTiIgImh0dHA6Ly93d3cudzMub3JnL0dyYXBoaWNzL1NWRy8xLjEvRFREL3N2ZzExLmR0ZCI+PHN2ZyB0PSIxNzQ5NTM4Mjk5NTYwIiBjbGFzcz0iaWNvbiIgdmlld0JveD0iMCAwIDEwMjQgMTAyNCIgdmVyc2lvbj0iMS4xIiB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHAtaWQ9IjE0ODQ2IiB4bWxuczp4bGluaz0iaHR0cDovL3d3dy53My5vcmcvMTk5OS94bGluayIgd2lkdGg9IjIwMCIgaGVpZ2h0PSIyMDAiPjxwYXRoIGQ9Ik0xMTMuOSA5Ny4xdjY0Ni40aDMzOS40TDY0NyA5MjcuMVY3NDMuNmgyNjJWOTcuMUgxMTMuOXpNNzcyIDU5NC4ySDYyNUwzMzEuMiAzMjQuOXYyNjkuM2gtOTUuNVYyNDguOWgxNTYuN2wyODYuNSAyNjMuMlYyNDguOWg5M2wwLjEgMzQ1LjN6IiBmaWxsPSIjZmZmZmZmIiBwLWlkPSIxNDg0NyIgZGF0YS1zcG0tYW5jaG9yLWlkPSJhMzEzeC5zZWFyY2hfaW5kZXguMC5pMC4xMTczM2E4MWpVNTlzSSIgY2xhc3M9InNlbGVjdGVkIj48L3BhdGg+PC9zdmc+",  # noqa: E501
    },
    {
        "name": "Prometheus",
        "source_id": "prometheus",
        "source_type": AlertsSourceTypes.PROMETHEUS,
        "config": build_prometheus_source_config("prometheus"),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置 Prometheus 集成源, 支持 Alertmanager 默认 webhook 并自动转换为标准事件",
        "logo": "data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBzdGFuZGFsb25lPSJubyI/PjwhRE9DVFlQRSBzdmcgUFVCTElDICItLy9XM0MvL0RURCBTVkcgMS4xLy9FTiIgImh0dHA6Ly93d3cudzMub3JnL0dyYXBoaWNzL1NWRy8xLjEvRFREL3N2ZzExLmR0ZCI+PHN2ZyB0PSIxNzc3MDE5MzE1Mzc1IiBjbGFzcz0iaWNvbiIgdmlld0JveD0iMCAwIDEwMjQgMTAyNCIgdmVyc2lvbj0iMS4xIiB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHAtaWQ9IjI2NDciIHhtbG5zOnhsaW5rPSJodHRwOi8vd3d3LnczLm9yZy8xOTk5L3hsaW5rIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+PHBhdGggZD0iTTUxMi4xNzYgOTYwLjM1MmMyNDcuNTIgMCA0NDguMTc2LTIwMC42NCA0NDguMTc2LTQ0OC4xNkM5NjAuMzUyIDI2NC42NCA3NTkuNzEyIDY0IDUxMi4xOTIgNjQgMjY0LjY0IDY0IDY0IDI2NC42NTYgNjQgNTEyLjE3NmMwIDI0Ny41MiAyMDAuNjU2IDQ0OC4xNzYgNDQ4LjE3NiA0NDguMTc2eiIgZmlsbD0iI0U2NTMyQyIgcC1pZD0iMjY0OCI+PC9wYXRoPjxwYXRoIGQ9Ik02MzcuNTM2IDU2My42OHM0NS44MDgtNDAuMTQ0IDQ1LjgwOC0xMDIuMjg4YzAtMTkuNTItMC43MDQtNTcuMTY4LTEyLjQzMi05MC41Ni0xNC4xOTItNDAuNDgtNDAuNDgtNzguMTI4LTUwLjQxNi0xMTYuMTI4LTcuODI0LTI5LjgyNC0yLjEyOC01Mi4yMDggMC43MDQtNjguNTQ0IDAgMC01Ni40NjQgMjEuMzEyLTU5LjY2NCAyMDIuNDMyIDAgMCAwLjM1Mi00Ny41ODQtOS4yMzItOTUuMTY4LTguMTYtNDAuODQ4LTM0LjgtOTEuNjMyLTQzLjMyOC0xMjYuNzg0LTcuNDU2LTMwLjU2IDEuNzc2LTQ3LjYgMy4yLTUyLjkyOCAwIDAtMzEuOTY4IDUuNjk2LTQ1LjEwNCA0NC4wNDgtMTcuMzkyIDUxLjg0LTcuMTA0IDc0LjIyNC0xNy4wNCAxMTguOTYtOC41MjggMzgtMjMuNzkyIDY0LjY0LTI5LjEyIDY5Ljk2OCAwIDAgMS40MDgtMTI4LjIwOC01My4yOC0xMjkuMjggMCAwIDE1LjYzMiAyNC4xNiAzLjIgNjUuMzYtMTIuMDggMzkuNzc2LTQzLjMyOCA5NC44MTYtNDcuNTg0IDE0OC4wOC00LjI3MiA1My42MzIgMjMuMDcyIDEwOS4zOTIgNDQuMzg0IDEzMi40OGwtMTM2LjM2OC0yOC4wNjRzMjQuODY0IDc1LjI4IDY3LjEyIDExMC44SDcxNy40NHM0Ny4yMzItMzcuNjQ4IDY5LjYtMTEwLjhsLTE0OS41MDQgMjguNDE2ek0yOTcuNjggNzY0LjY1Nmg0MjQuMzg0di03OS4ySDI5Ny42OHY3OS4yeiBtMjExLjI5NiAxMzkuOTJjNjkuMjQ4IDAgMTI1LjcyOC00Ny4yMzIgMTMwLjMzNi0xMDYuNTI4bC0yNjEuMDI0LTEuNzc2YzMuNTUyIDYwLjM2OCA2MC43MzYgMTA4LjMyIDEzMC42ODggMTA4LjMyeiIgZmlsbD0iI0ZGRkZGRiIgcC1pZD0iMjY0OSI+PC9wYXRoPjwvc3ZnPg==",  # noqa: E501
    },
    {
        "name": "Zabbix",
        "source_id": "zabbix",
        "source_type": AlertsSourceTypes.ZABBIX,
        "config": build_zabbix_source_config("zabbix"),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置 Zabbix 集成源, 支持 Webhook Media Type 并以 ProblemId 进行告警恢复闭环",
        "logo": "data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBzdGFuZGFsb25lPSJubyI/PjwhRE9DVFlQRSBzdmcgUFVCTElDICItLy9XM0MvL0RURCBTVkcgMS4xLy9FTiIgImh0dHA6Ly93d3cudzMub3JnL0dyYXBoaWNzL1NWRy8xLjEvRFREL3N2ZzExLmR0ZCI+PHN2ZyB0PSIxNzc3MDE5Mjc4NTQ3IiBjbGFzcz0iaWNvbiIgdmlld0JveD0iMCAwIDMwNzIgMTAyNCIgdmVyc2lvbj0iMS4xIiB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHAtaWQ9IjE2NDYiIHhtbG5zOnhsaW5rPSJodHRwOi8vd3d3LnczLm9yZy8xOTk5L3hsaW5rIiB3aWR0aD0iNjAwIiBoZWlnaHQ9IjIwMCI+PHBhdGggZD0iTTAgNzYuOGgzMDcydjg3MC40SDB6IiBmaWxsPSIjRTQwMDAwIiBwLWlkPSIxNjQ3Ij48L3BhdGg+PHBhdGggZD0iTTY4OC42NCA3OTEuMDR2LTUzLjc2SDM0My4wNGwzMjcuNjgtNDI3LjUydi01MS4yaC0zODR2NTMuNzZoMzA3LjJMMjYzLjY4IDc0Mi40djUxLjJoNDI0Ljk2eiBtODEuOTIgMGw1Ni4zMi0xNDguNDhoMjQwLjY0bDU2LjMyIDE0OC40OGg2Ni41NmwtMjA3LjM2LTUzMi40OGgtNjkuMTJsLTIwNy4zNiA1MzIuNDhoNjR6TTEwNDkuNiA1OTEuMzZoLTIwNC44bDEwMi40LTI2Ni4yNGgyLjU2TDEwNDkuNiA1OTEuMzZ6IG00MjcuNTIgMTk5LjY4YzUzLjc2IDAgOTcuMjgtMTAuMjQgMTI4LTMzLjI4IDM1Ljg0LTI1LjYgNTMuNzYtNjQgNTMuNzYtMTE1LjIgMC0zNS44NC0xMC4yNC02NC0zMC43Mi04Ny4wNC0xNy45Mi0yMy4wNC00Ni4wOC0zOC40LTc5LjM2LTQzLjUyIDI1LjYtNy42OCA0OC42NC0yMy4wNCA2NC00My41MiAxNS4zNi0yMC40OCAyMy4wNC00OC42NCAyMy4wNC03Ni44IDAtNDAuOTYtMTIuOC03NC4yNC00MC45Ni05Ny4yOC0yOC4xNi0yMy4wNC02Ni41Ni0zNS44NC0xMTcuNzYtMzUuODRoLTIzNS41MnY1MzIuNDhoMjM1LjUyeiBtLTEyLjgtMjk5LjUySDEzMDUuNnYtMTgxLjc2aDE2MS4yOGMzNS44NCAwIDY0IDcuNjggODQuNDggMjAuNDggMTcuOTIgMTUuMzYgMjguMTYgMzguNCAyOC4xNiA2Ni41NiAwIDMwLjcyLTEwLjI0IDUzLjc2LTMwLjcyIDY5LjEyLTIwLjQ4IDE3LjkyLTQ4LjY0IDI1LjYtODQuNDggMjUuNnogbTcuNjggMjQ4LjMyaC0xNjguOTZ2LTE5Ny4xMmgxNjguOTZjNDAuOTYgMCA3MS42OCA3LjY4IDkyLjE2IDIzLjA0IDIzLjA0IDE1LjM2IDMzLjI4IDQwLjk2IDMzLjI4IDc2LjggMCAzMy4yOC0xMi44IDYxLjQ0LTM4LjQgNzYuOC0yMC40OCAxMi44LTUxLjIgMjAuNDgtODcuMDQgMjAuNDh6IG01MDQuMzIgNTEuMmM1My43NiAwIDk3LjI4LTEwLjI0IDEyOC0zMy4yOCAzNS44NC0yNS42IDUzLjc2LTY0IDUzLjc2LTExNS4yIDAtMzUuODQtMTAuMjQtNjQtMzAuNzItODcuMDQtMTcuOTItMjMuMDQtNDYuMDgtMzguNC03OS4zNi00My41MiAyNS42LTcuNjggNDguNjQtMjMuMDQgNjQtNDMuNTIgMTUuMzYtMjAuNDggMjMuMDQtNDguNjQgMjMuMDQtNzYuOCAwLTQwLjk2LTEyLjgtNzQuMjQtNDAuOTYtOTcuMjgtMjguMTYtMjMuMDQtNjYuNTYtMzUuODQtMTE3Ljc2LTM1Ljg0SDE3NDAuOHY1MzIuNDhoMjM1LjUyeiBtLTEyLjgtMjk5LjUyaC0xNTguNzJ2LTE4MS43NmgxNjEuMjhjMzUuODQgMCA2NCA3LjY4IDg0LjQ4IDIwLjQ4IDE3LjkyIDE1LjM2IDI4LjE2IDM4LjQgMjguMTYgNjYuNTYgMCAzMC43Mi0xMC4yNCA1My43Ni0zMC43MiA2OS4xMi0yMC40OCAxNy45Mi00OC42NCAyNS42LTg0LjQ4IDI1LjZ6IG03LjY4IDI0OC4zMmgtMTY4Ljk2di0xOTcuMTJIMTk3MS4yYzQwLjk2IDAgNzEuNjggNy42OCA5Mi4xNiAyMy4wNCAyMy4wNCAxNS4zNiAzMy4yOCA0MC45NiAzMy4yOCA3Ni44IDAgMzMuMjgtMTIuOCA2MS40NC0zOC40IDc2LjgtMjAuNDggMTIuOC01MS4yIDIwLjQ4LTg3LjA0IDIwLjQ4eiBtMzM1LjM2IDUxLjJWMjU4LjU2aC01OC44OHY1MzIuNDhoNTguODh6IG0xMzUuNjggMGwxNTYuMTYtMjI3Ljg0IDE1Ni4xNiAyMjcuODRoNzQuMjRsLTE5NC41Ni0yNzYuNDggMTgxLjc2LTI1NmgtNzQuMjRsLTE0My4zNiAyMDcuMzYtMTQzLjM2LTIwNy4zNkgyMzgwLjhsMTc5LjIgMjU2LTE5NC41NiAyNzYuNDhoNzYuOHoiIGZpbGw9IiNGRkZGRkYiIHAtaWQ9IjE2NDgiPjwvcGF0aD48L3N2Zz4=",  # noqa: E501
    },
    {
        "name": "K8s",
        "source_id": "k8s",
        "source_type": AlertsSourceTypes.RESTFUL,
        "config": build_k8s_source_config(),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置 K8s 集成源, Kubernetes Event Exporter 可通过此通道推送事件",
        "logo": "/assets/icons/mm-k8s_K8S.svg",
    },
    {
        "name": "SNMP Trap",
        "source_id": "snmp_trap",
        "source_type": AlertsSourceTypes.RESTFUL,
        # 首期直接复用 RESTFUL 适配器与 source webhook，避免为了 SNMP Trap 再引入第二套接入模型。
        # 这里的 RESTFUL 只是告警中心内部接入契约复用，不代表 SNMP 设备本身直接通过 HTTP 推送告警。
        "config": build_snmp_trap_source_config(),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置 SNMP Trap 集成源, 独立 bridge 可通过 source webhook 推送规范化事件",
        "logo": "/assets/icons/mm-monitor_integrations_SNMP.svg",
    },
    {
        "name": "阿里云 EventBridge",
        "source_id": "aliyun_eventbridge",
        "source_type": AlertsSourceTypes.ALIYUN_EVENTBRIDGE,
        "config": build_cloud_source_config("aliyun_eventbridge", catalog_text("aliyun")),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置阿里云 EventBridge 集成源。默认只收影响连续性的 ECS 事件，目录见接入说明。",
        "logo": "/assets/icons/mm-aliyun_阿里云.svg",
    },
    {
        "name": "腾讯云事件总线",
        "source_id": "tencent_eventbus",
        "source_type": AlertsSourceTypes.TENCENT_EVENTBUS,
        "config": build_cloud_source_config("tencent_eventbus", catalog_text("tencent"), query_secret=True),
        "access_type": AlertAccessType.BUILT_IN,
        "is_active": True,
        "is_effective": True,
        "description": "内置腾讯云事件总线集成源。CloudEvent 按产品缩写识别资源。不能加请求头时，把组织密钥放在查询参数 secret。",
        "logo": "/assets/icons/cc-cloud-server_云服务器.svg",
    },
]
