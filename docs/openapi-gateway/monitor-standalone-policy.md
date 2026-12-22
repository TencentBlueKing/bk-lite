# 监控中心单策略 OpenAPI（Admin 告警配置）

给 Admin 门户「告警规则」配置页用。契约对齐监控中心已有 NATS：`list_standalone_monitor_policies`、`get_standalone_monitor_policy`、`search_monitor_policies`、`list_monitor_condition_metrics`、`preview_monitor_policy_change`、`apply_monitor_policy_change`。

入口：`https://<平台地址>/openapi/v1/`  
鉴权：`Authorization: Bearer <个人或系统令牌>`  
组织：由令牌绑定，请求里不要传 `team`。多组织令牌可传可选 `organization_id`。

原接口保持不变：

- `GET monitor/policies`：瘦列表
- `POST monitor/standalone-policies`：按主机快捷创建一条策略

策略组写接口不在本文范围。不接受原始 PromQL / 查询语句。

---

## 1. 配置页怎么串

1. `GET monitor/objects`、`GET monitor/instances` 选监控对象和实例  
2. `GET monitor/condition-metrics` 选已有指标  
3. `GET monitor/standalone-policies` 画规则列表；编辑前 `GET monitor/standalone-policies/detail`  
4. 保存：先 preview，再拿 `confirm_token` apply  
5. 启停：`preview-update` / `apply-update`，payload 带 `policy_id` 和 `enable`  
6. 接收人、渠道：`GET system-mgmt/users`、`GET system-mgmt/notification-channels`，写入策略的 `notice_users`、`notice_type_ids`

门户里的「按应用 / 按模型 / 按租户」要先映射成监控 `instance_id`。NATS 只认实例或当前组织。

NATS 对不上、本文不承诺的门户能力：多指标 OR、仅手动恢复、按应用/模型/租户作为一等作用域。

---

## 2. 目录

### 2.1 已有目录

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `monitor/objects` | `object-View` | 可见监控对象 |
| GET | `monitor/instances` | `asset-View` | 本组织实例，可按 `monitor_object_id` 过滤 |
| GET | `monitor/metrics` | `view_list-View` | 对象下指标目录，不含查询语句 |
| GET | `system-mgmt/users` | 系统管理用户查看 | 通知接收人 |
| GET | `system-mgmt/notification-channels` | `channel_list-View` | 通知渠道 |

### 2.2 编写条件用的指标

`GET /openapi/v1/monitor/condition-metrics`

权限：`strategy_list-View`

| 参数 | 必填 | 说明 |
|---|---|---|
| `monitor_object_id` | 是 | 监控对象 ID |
| `organization_id` | 否 | 多组织令牌时指定当前组织 |

响应 `data.items[]`：`id`、`name`、`display_name`、`unit`、`data_type`、`plugin_id`、`plugin_name`、`dimensions`。不含 `query`。最多 500 条。

```bash
curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/json" \
  "$BASE/monitor/condition-metrics?monitor_object_id=292"
```

---

## 3. 读策略

### 3.1 单策略列表

`GET /openapi/v1/monitor/standalone-policies`

权限：`strategy_list-View`  
组内规则不出现在这里。

| 参数 | 必填 | 说明 |
|---|---|---|
| `page` | 否 | 默认 1 |
| `page_size` | 否 | 默认 20，最大 50 |
| `name` | 否 | 名称模糊过滤，与 NATS 一致 |
| `monitor_object_id` | 否 | 按对象过滤 |
| `instance_id` | 否 | 只返回覆盖该实例的单策略 |
| `organization_id` | 否 | 多组织令牌 |

`data.items[]` 摘要：`kind`、`id`、`name`、`monitor_object_id`、`enable`、`alert_name`、`organizations`、`read_only`。

列表不含阈值和指标。行上要展示条件时再调详情。

```bash
curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/json" \
  "$BASE/monitor/standalone-policies?page=1&page_size=20"
```

### 3.2 单策略详情

`GET /openapi/v1/monitor/standalone-policies/detail?policy_id=<id>`

权限：`strategy_list-View`

组内规则会拒绝，并提示去看所属策略组。

详情在摘要之外包含：`source`、`schedule`、`notice`、`notice_type`、`notice_type_ids`、`notice_users`、`handlers`，以及条件字段：`query_condition`、`threshold`、`trigger_count`、`recovery_condition`、`recovery_threshold`、`period`、`algorithm`、`group_by`、`no_data_*`、`enable_alerts` 等。

```bash
curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/json" \
  "$BASE/monitor/standalone-policies/detail?policy_id=856"
```

### 3.3 按精确名称搜索

`GET /openapi/v1/monitor/policies/search?name=<精确名称>`

权限：`strategy_list-View`

名称精确匹配。同名可返回多条，上限 200。后续写操作必须用返回的策略 `id`。响应是完整策略序列化，含 `created_by`、`last_run_time`。

```bash
curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/json" \
  "$BASE/monitor/policies/search?name=AI%20GPU%20%E5%88%A9%E7%94%A8%E7%8E%87too%20high"
```

---

## 4. 写策略（先预览，再落库）

NATS 写路径是 preview → apply。OpenAPI 按动作拆开，便于权限位对齐：

| 动作 | 预览 | 落库 | 权限 |
|---|---|---|---|
| 新建 | `POST monitor/standalone-policies/preview-create` | `POST monitor/standalone-policies/apply-create` | `strategy_list-Add` |
| 修改 / 启停 | `POST monitor/standalone-policies/preview-update` | `POST monitor/standalone-policies/apply-update` | `strategy_list-Edit` |
| 删除 | `POST monitor/standalone-policies/preview-delete` | `POST monitor/standalone-policies/apply-delete` | `strategy_list-Delete` |

预览请求体：

```json
{
  "payload": { },
  "organization_id": 1
}
```

预览成功时 `data` 含 `summary`、`confirm_token`、`action`，以及是否会关闭未恢复告警。预览不落库。

落库请求体：同一份 `payload`，加上预览返回的 `confirm_token`。payload 必须与预览一致，令牌一次性。

### 4.1 新建 payload

与 NATS `create_standalone` 相同。必填：`name`、`monitor_object_id`、`query_condition`、`threshold`、`algorithm`、`schedule`、`source`。

```json
{
  "name": "GPU util high",
  "monitor_object_id": 286,
  "query_condition": {
    "type": "metric",
    "metric_id": 11970,
    "filter": []
  },
  "threshold": [
    {"level": "critical", "method": ">", "value": 90},
    {"level": "warning", "method": ">", "value": 80},
    {"level": "info", "method": ">", "value": 70}
  ],
  "algorithm": "avg_over_time",
  "schedule": {"type": "min", "value": 5},
  "period": {"type": "min", "value": 5},
  "source": {"type": "instance", "values": ["('wx-dcgm',)"]},
  "trigger_count": 2,
  "recovery_condition": 2,
  "recovery_threshold": {"method": "<", "value": 70},
  "enable_alerts": ["threshold"],
  "notice": true,
  "notice_type_ids": [1],
  "notice_users": ["admin"],
  "enable": true
}
```

约定：

- `query_condition.type=metric` 时必须带已有 `metric_id`；`type=pmq` 或带 `query` 会被拒绝
- 多指标用 `type=multi`，`combinator` 只能是 `all`（全部满足）
- `threshold[].method`：`>` `>=` `<` `<=` `=` `!=`
- `threshold[].level`：`info` `warning` `error` `critical`
- `source.type`：`instance`（最多 100 个本组织实例）或 `organization`（只能是当前组织）
- `notice=true` 时必须提供 `notice_type_ids`
- 未传的检测项由 NATS 填默认：`group_algorithm=avg`，`group_by=["instance_id"]`，`enable_alerts=["threshold"]`

```bash
# 1. 预览
curl -sS -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$BASE/monitor/standalone-policies/preview-create" \
  -d '{"payload": {"name": "GPU util high", "monitor_object_id": 286, "query_condition": {"type": "metric", "metric_id": 11970, "filter": []}, "threshold": [{"level": "critical", "method": ">", "value": 90}], "algorithm": "avg_over_time", "schedule": {"type": "min", "value": 5}, "source": {"type": "instance", "values": ["('\''wx-dcgm'\'',)"]}}}'

# 2. 落库（confirm_token 换成预览返回值）
curl -sS -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$BASE/monitor/standalone-policies/apply-create" \
  -d '{"confirm_token": "<token>", "payload": { ...同上... }}'
```

### 4.2 修改 payload

必须带 `policy_id`。只传要改的字段。启停示例：

```json
{"policy_id": 856, "enable": false}
```

组内规则不能走单策略修改，NATS 会拒绝。

### 4.3 删除 payload

```json
{"policy_id": 856}
```

---

## 5. 错误

网关统一信封：`{"result": false, "code": "...", "message": "..."}`。

| HTTP | code | 典型原因 |
|---|---|---|
| 400 | `SCHEMA_INVALID` | 缺字段、未知字段、伪造 `team` |
| 400 | `BUSINESS_REJECTED` | NATS 业务拒绝，如指标不属于对象、确认令牌不一致 |
| 403 | `PERM_MISSING` | 令牌用户没有对应策略权限 |
| 403 | `SCOPE_DENIED` | 令牌 Scope 不含该路径 |
| 404 | `NOT_FOUND` | 路径未注册 |

跨组织读详情或改别人的策略，NATS 按「策略不存在」拒绝，不暴露对方数据。

---

## 6. 和原型字段的对应

| 原型告警规则 | OpenAPI / NATS |
|---|---|
| 规则名称 | `payload.name` |
| 作用目标 | `payload.source.values`（实例 ID） |
| 指标 | `query_condition.metric_id`，选项来自 `condition-metrics` |
| 严重 / 警告 / 提示阈值 | `threshold[]` |
| 连续 N 个周期 | `trigger_count` + `schedule` / `period` |
| 自动恢复周期 | `recovery_condition` |
| 恢复阈值 | `recovery_threshold` |
| 无数据告警 | `no_data_*`、`enable_alerts` 含 `no_data` |
| 通知接收人 / 渠道 | `notice_users` / `notice_type_ids` |
| 启用开关 | `enable` |
| 列表 / 编辑 / 删除 | list、detail、preview/apply |

---

## 7. 调用示例（列表）

```bash
export BASE="https://weopsx-en.canway.net/openapi/v1"
export TOKEN="<个人 API 令牌>"

curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/json" \
  "$BASE/monitor/standalone-policies?page_size=5"
```
