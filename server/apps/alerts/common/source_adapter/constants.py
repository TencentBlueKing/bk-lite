# -- coding: utf-8 --
# @File: constants.py
# @Time: 2025/5/14 13:49
# @Author: windyzhao

from copy import deepcopy

from apps.alerts.common.source_adapter.cloud_guide import cloud_request_examples, stored_webhook_url

DEFAULT_SOURCE_CONFIG = {
    "url": "/api/v1/alerts/api/receiver_data/",
    "headers": {"SECRET": "your_source_secret"},
    "params": {"source_id": "", "events": []},
    "examples": {
        "CURL": """
        curl --location --request POST '{url}/api/v1/alerts/api/receiver_data/' \
        --header 'SECRET: {SECRET}' \
        --header 'Content-Type: application/json' \
        --data-raw '{
          "source_id": "restful",
          "events": [
            {
              "push_source_id": "zabbix",
              "title": "Jenkins流水线 frontend-deploy 构建状态成功1",
              "description": "流水线: frontend-deploy 状态: 成功",
              "value": 0,
              "item": "jenkins_build_status",
              "level": "1",
              "start_time": "1751964596",
              "service": "server_01",
              "location": "shanghai",
              "labels": {
                "pipeline": "frontend-deploy",
                "build_number": "7",
                "external_id": "5755b65d-3cdc-47ed-90de-834db7a58e26",
                "status": 0,
                "resource_id": 1,
                "resource_type": "jenkins_pipeline",
                "resource_name": "frontend-deploy"
              }
            }
          ]
        }'
        """,
        "Python": """
        import requests
        import json

        url = "{url}/api/v1/alerts/api/receiver_data/"

        payload = json.dumps({
           "source_id": "restful",
           "events": [
              {
                "push_source_id": "zabbix",
                  "title": "Jenkins流水线 frontend-deploy 构建状态成功1",
                  "description": "流水线: frontend-deploy 状态: 成功",
                  "value": 0,
                 "item": "jenkins_build_status",
                 "level": "1",
                 "start_time": "1751964596",
                 "service": "server_01",
                 "location": "shanghai",
                 "labels": {
                    "pipeline": "frontend-deploy",
                    "build_number": "7",
                    "external_id": "5755b65d-3cdc-47ed-90de-834db7a58e26",
                    "status": 0,
                    "resource_id": 1,
                    "resource_type": "jenkins_pipeline",
                    "resource_name": "frontend-deploy"
                 }
              }
           ]
        })
        headers = {
           'SECRET': '{SECRET}',
           'Content-Type': 'application/json'
        }

        response = requests.request("POST", url, headers=headers, data=payload)

        print(response.text)

        """,
    },
    "content_type": "application/json",
    "method": "POST",
    "timeout": 30,
    "auth": {
        "type": "",
        "token": "your_token_here",
        "username": "user",
        "password": "pass",
        "secret_key": "your_secret",
    },
    "event_fields_mapping": {
        "title": "title",
        "description": "description",
        "level": "level",
        "item": "item",
        "start_time": "start_time",
        "end_time": "end_time",
        "labels": "labels",
        "rule_id": "rule_id",
        "external_id": "external_id",
        "push_source_id": "push_source_id",
        "resource_id": "resource_id",
        "resource_name": "resource_name",
        "resource_type": "resource_type",
        "value": "value",
        "action": "action",
        "service": "service",
        "tags": "tags",
        "location": "location",
        "assignee": "assignee",
    },
    "event_fields_desc_mapping": {
        "title": "事件标题 | 类型: string | 必填: 是",
        "description": "事件描述 | 类型: string | 必填: 否",
        "level": "事件级别 | 类型: string | 必填: 否(默认最低级别) | 可选值: 0-致命, 1-错误, 2-预警, 3-提醒",
        "item": "事件指标 | 类型: string | 必填: 否",
        "value": "事件值 | 类型: float | 必填: 否",
        "start_time": "事件开始时间 | 类型: string(时间戳) | 必填: 否(默认当前时间) | 格式: 秒级(10位)或毫秒级(13位)",
        "end_time": "事件结束时间 | 类型: string(时间戳) | 必填: 否 | 格式: 秒级(10位)或毫秒级(13位)",
        "action": "事件动作 | 类型: string | 必填: 否(默认created) | 可选值: created-创建, closed-关闭, recovery-恢复；recovered 作为 recovery 的接入别名",
        "external_id": "外部事件ID(指纹) | 类型: string | 必填: 否(不传则自动生成) | 说明: 用于事件恢复关联",
        "push_source_id": "监控源 | 类型: string | 必填: 否(默认default) | 说明: 写入事件的监控源。同一套上游系统使用同一个值，例如 zabbix-prod。不传则记为 default",
        "service": "所属服务 | 类型: string | 必填: 否",
        "location": "事件发生位置 | 类型: string | 必填: 否",
        "tags": "事件标签 | 类型: object | 必填: 否",
        "labels": "事件元数据 | 类型: object | 必填: 否 | 说明: 可包含资源关联等扩展信息",
        "rule_id": "触发规则ID | 类型: string | 必填: 否",
        "resource_id": "资源ID | 类型: string | 必填: 否",
        "resource_name": "资源名称 | 类型: string | 必填: 否",
        "resource_type": "资源类型 | 类型: string | 必填: 否",
        "assignee": "事件责任人 | 类型: array[string] | 必填: 否 | 说明: 用户名列表，最多20个；丰富到责任人时会被替换",
    },
}


def build_nats_source_config():
    """为 NATS 告警源追加内部监控身份快照字段。"""
    config = deepcopy(DEFAULT_SOURCE_CONFIG)
    config["event_fields_mapping"].update(
        {
            "monitor_id": "monitor_id",
            "cmdb_id": "cmdb_id",
            "node_id": "node_id",
        }
    )
    config["event_fields_desc_mapping"].update(
        {
            "monitor_id": "监控实例ID快照 | 类型: string | 必填: 否",
            "cmdb_id": "CMDB实例ID快照 | 类型: string | 必填: 否",
            "node_id": "节点ID快照 | 类型: string | 必填: 否",
        }
    )
    return config


def build_prometheus_source_config(source_id):
    config = deepcopy(DEFAULT_SOURCE_CONFIG)
    config.update(
        {
            "url": f"/api/v1/alerts/api/source/{source_id}/webhook/",
            "headers": {"SECRET": "your_source_secret"},
            "params": {
                "receiver": "bk-lite-prometheus",
                "push_source_id": "prometheus",
                "status": "firing",
                "commonLabels": {"alertname": "HighCPUUsage", "severity": "critical"},
                "commonAnnotations": {"summary": "CPU too high"},
                "alerts": [],
            },
            "examples": {
                "CURL": f"""
        curl --location --request POST '{{url}}/api/v1/alerts/api/source/{source_id}/webhook/' \n
        --header 'SECRET: {{SECRET}}' \n
        --header 'Content-Type: application/json' \n
        --data-raw '{{
          "receiver": "bk-lite-prometheus",
          "push_source_id": "prometheus",
          "status": "firing",
          "commonLabels": {{
            "alertname": "HighCPUUsage",
            "severity": "critical"
          }},
          "commonAnnotations": {{
            "summary": "CPU too high"
          }},
          "alerts": [
            {{
              "status": "firing",
              "labels": {{
                "instance": "node-1",
                "job": "node-exporter"
              }},
              "annotations": {{
                "description": "node-1 cpu usage > 90%"
              }},
              "startsAt": "2026-04-22T08:00:00Z",
              "endsAt": "2026-04-22T09:00:00Z"
            }}
          ]
        }}'
        """,
                "Python": f"""
        import json
        import requests

        url = "{{url}}/api/v1/alerts/api/source/{source_id}/webhook/"
        payload = {{
            "receiver": "bk-lite-prometheus",
            "push_source_id": "prometheus",
            "status": "firing",
            "commonLabels": {{"alertname": "HighCPUUsage", "severity": "critical"}},
            "commonAnnotations": {{"summary": "CPU too high"}},
            "alerts": [
                {{
                    "status": "firing",
                    "labels": {{"instance": "node-1", "job": "node-exporter"}},
                    "annotations": {{"description": "node-1 cpu usage > 90%"}},
                    "startsAt": "2026-04-22T08:00:00Z",
                    "endsAt": "2026-04-22T09:00:00Z"
                }}
            ]
        }}
        headers = {{"SECRET": "{{SECRET}}", "Content-Type": "application/json"}}
        response = requests.post(url, headers=headers, data=json.dumps(payload))
        print(response.text)
        """,
            },
            "accept_default_payload": True,
            "accept_custom_payload": True,
            "send_resolved_required": True,
        }
    )
    config["event_fields_desc_mapping"]["push_source_id"] = (
        "监控源 | 类型: string | 必填: 否 | 说明: 优先使用报文中的 push_source_id；不传则使用 Alertmanager 的 receiver"
    )
    return config


def build_zabbix_source_config(source_id):
    config = deepcopy(DEFAULT_SOURCE_CONFIG)
    config.update(
        {
            "url": f"/api/v1/alerts/api/source/{source_id}/webhook/",
            "headers": {"SECRET": "your_source_secret"},
            "params": {
                "Subject": "Zabbix CPU High",
                "Message": "cpu usage > 90%",
                "Severity": "3",
                "TriggerName": "system.cpu.util",
                "ProblemId": "10002",
                "EventId": "20002",
                "TriggerId": "30002",
                "HostId": "40002",
                "HostName": "host-2",
                "EventValue": "1",
                "push_source_id": "zabbix",
            },
            "examples": {
                "CURL": f"""
        curl --location --request POST '{{url}}/api/v1/alerts/api/source/{source_id}/webhook/' \n
        --header 'SECRET: {{SECRET}}' \n
        --header 'Content-Type: application/json' \n
        --data-raw '{{
          "Subject": "Zabbix CPU High",
          "Message": "cpu usage > 90%",
          "Severity": "3",
          "TriggerName": "system.cpu.util",
          "ProblemId": "10002",
          "EventId": "20002",
          "TriggerId": "30002",
          "HostId": "40002",
          "HostName": "host-2",
          "EventValue": "1",
          "push_source_id": "zabbix"
        }}'
        """,
                "Python": f"""
        import json
        import requests

        url = "{{url}}/api/v1/alerts/api/source/{source_id}/webhook/"
        payload = {{
            "Subject": "Zabbix CPU High",
            "Message": "cpu usage > 90%",
            "Severity": "3",
            "TriggerName": "system.cpu.util",
            "ProblemId": "10002",
            "EventId": "20002",
            "TriggerId": "30002",
            "HostId": "40002",
            "HostName": "host-2",
            "EventValue": "1",
            "push_source_id": "zabbix"
        }}
        headers = {{"SECRET": "{{SECRET}}", "Content-Type": "application/json"}}
        response = requests.post(url, headers=headers, data=json.dumps(payload))
        print(response.text)
        """,
            },
            "accept_problem": True,
            "accept_recovery": True,
            "accept_update": False,
            "external_id_mode": "problem_id",
            "recovery_policy": "problem_id_match",
        }
    )
    config["event_fields_desc_mapping"]["push_source_id"] = (
        "监控源 | 类型: string | 必填: 否(默认default) | 说明: 在 Webhook 参数 PUSH_SOURCE_ID 中填写，脚本写入 event.push_source_id。同一套 Zabbix 使用同一个值，例如 zabbix-prod"
    )
    return config


def build_cloud_source_config(source_id, report_catalog, query_secret=False):
    """云事件源沿用同名字段映射。示例是云厂商原始 JSON，不是通用 REST 包裹。"""
    config = deepcopy(DEFAULT_SOURCE_CONFIG)
    config["url"] = f"/api/v1/alerts/api/source/{source_id}/webhook/"
    placeholder = "{{TEAM_SECRET}}"
    webhook_url = stored_webhook_url(source_id)
    query_url = f"{webhook_url}?secret={placeholder}" if query_secret else None
    config["headers"] = {"SECRET": placeholder}
    config["method"] = "POST"
    config["content_type"] = "application/json"
    config["params"] = {}
    built = cloud_request_examples(source_id, webhook_url, placeholder, query_url)
    config["examples"] = {"CURL": built["CURL"], "Python": built["Python"]}
    config["description"] = "云资源变化事件。正文是云厂商原始 JSON，一个对象是一条事件。不要包成 source_id 和 events。"
    mapping = dict(config["event_fields_mapping"])
    mapping["cmdb_id"] = "cmdb_id"
    config["event_fields_mapping"] = mapping
    desc = dict(config["event_fields_desc_mapping"])
    desc["action"] = "事件动作 | created-发生, recovery-恢复, record-记录。record 是无状态，不建告警"
    desc["push_source_id"] = "监控源 | 类型: string | 说明: 云厂商报文不传这个字段，平台记为 default"
    desc["cmdb_id"] = "CMDB 实例 UUID | 组织内 resource_id 恰好一台时写入，否则留空"
    desc["report_catalog"] = report_catalog
    config["event_fields_desc_mapping"] = desc
    return config
