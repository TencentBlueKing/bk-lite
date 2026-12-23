# 监控开放接口

监控能力经统一 OpenAPI 网关暴露。调用方使用 `Authorization: Bearer`。组织身份由令牌绑定，请求里的 `team` 会被拒绝。

已发布的 `GET monitor/policies` 和 `GET monitor/policy-groups` 保持原契约。策略管理走下面的 `monitor/policy-admin` 路径。

## 策略管理

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/openapi/v1/monitor/policy-admin/groups` | `strategy_list-View` | 列出当前组织可见的策略组。不要求 `monitor_object_id`。每页最多 50 条 |
| GET | `/openapi/v1/monitor/policy-admin/group` | `strategy_list-View` | 查看一个策略组的规则、检测频率和通知。参数 `group_id` |
| GET | `/openapi/v1/monitor/policy-admin/standalone-policies` | `strategy_list-View` | 列出单策略。组内规则不在这里 |
| GET | `/openapi/v1/monitor/policy-admin/standalone-policy` | `strategy_list-View` | 查看一条单策略。组内规则拒绝，并带回 `group_id` |
| GET | `/openapi/v1/monitor/policy-admin/instance-policy` | `strategy_list-View` | 查看一台实例所在策略组和覆盖它的单策略 |
| GET | `/openapi/v1/monitor/policy-admin/condition-metrics` | `strategy_list-View` | 列出可用来编写告警条件的指标。不返回查询语句 |
| POST | `/openapi/v1/monitor/policy-admin/preview` | `strategy_list-Add,strategy_list-Edit,strategy_list-Delete` | 预览一次修改，不保存。返回 `summary`、`action` 和 `confirm_token` |
| POST | `/openapi/v1/monitor/policy-admin/apply` | `strategy_list-Add,strategy_list-Edit,strategy_list-Delete` | 用预览时的同一份 `action`、`payload` 和 `confirm_token` 保存 |

`permission_app` 是 `monitor`。写路径的逗号权限是或关系。具体动作仍由策略管理检查对应菜单。

预览和保存的正文是 `PolicyChange`：

```json
{ "action": "update_group_rule", "payload": { "group_id": 3, "rule_id": 8 } }
```

`action` 只能是 `create_standalone`、`update_standalone`、`delete_standalone`、`create_group`、`create_group_rule`、`update_group_rule`、`update_group_detection`、`update_group_notice`、`update_group_enable`、`join_group`、`leave_group`、`delete_group`。

保存必须带预览返回的 `confirm_token`。令牌 600 秒内有效，用过即失效。缺少令牌时请求按参数非法拒绝。

OpsPilot 对话里的保存会先出示确认卡。其它令牌直接调用网关时不经过这张卡，但仍须自己带上 `confirm_token`。
