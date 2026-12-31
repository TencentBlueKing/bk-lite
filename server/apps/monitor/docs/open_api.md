# 监控开放接口

监控能力经统一 OpenAPI 网关暴露。调用方使用 `Authorization: Bearer`。组织身份由令牌绑定，请求里的 `team` 会被拒绝。

已发布的 `GET monitor/policies` 和 `GET monitor/policy-groups` 保持原契约。策略管理走下面的 `monitor/policy-admin` 路径。

GET 数组参数可使用逗号分隔。若实例 ID 自带逗号，按元素传 `instance_ids[]`，例如 `instance_ids%5B%5D=east%2C3&instance_ids%5B%5D=west` 表示 `["east,3", "west"]`。只有一个元素时也可这样传。同一请求不要混用两种格式。

## 按窗口查询指标统计值与趋势

`POST /openapi/v1/monitor/metrics/query`，使用 JSON 请求体。需要监控中心 `view_list-View` 权限。按令牌组织查找可见对象和实例。业务标签仅用于筛选，无法代替应用授权。门户后端应先核准用户可访问的项目及密钥，不能把共享网关的令牌发给终端用户。

以下示例基于 BifrostGateway 的按密钥成功请求量，统计截至当前 7 天内两把虚拟密钥各自的成功请求增量。请替换实际实例、指标和标签值。删除 `group_by` 可合并两把密钥。切换 `window` 为 `24h` 或 `30d` 即可查询其他周期。

```json
{
  "object_name": "BifrostGateway",
  "instance_name": "http://gateway.example.com:7766/metrics",
  "metric_name": "bifrost_request_count_by_key",
  "window": "7d",
  "filters": {"virtual_key_name": ["key-a", "key-b"]},
  "group_by": ["virtual_key_name"],
  "aggregation": "sum"
}
```

- 必填 `instance_name`、`metric_name`。时间范围使用截至当前的 `window` 或一对 ISO 8601 整秒时间 `start`、`end`（建议带时区，最长 31 天）。可选 `object_name` 用于消歧。窗口支持 5m、15m、30m、1h、6h、24h、7d、30d。
- `filters` 最多 8 个已声明业务维度。每个维度接受一个精确字符串或 1～50 个字符串，每个最多 200 字符。同一维度的多个值取并集，维度之间取交集。组合查询受最终查询字节预算限制。
- `group_by` 最多 4 个已声明业务维度，始终保留实例标识。先对每条原始序列计算窗口值，再按本次请求指定的维度聚合。聚合方式支持 `sum`（默认）、`avg`、`min`、`max`。不会沿用原公式的分组。
- 默认 `query_type=instant`、`function=increase`，支持已登记的简单计数器，如 `requests_total_counter{__$labels__}`（名称以 `_counter` 或 `_total` 结尾）、单个 `increase(requests_total_counter{__$labels__}[1h])` 及其外层 `sum(...)` 或 `sum by (...) (...)`。本次窗口替代原回看周期。固定附加筛选、速率、比率和复合公式会被拒绝。调用方不能提交 SQL、PromQL 或自定义选择器。
- 即时查询以 end 或当前时间为计算时刻，返回结构与 `instant-by-name` 相同。读取 `data.series[].labels`、`point.timestamp`、`point.value` 和 `data.unit`。空序列表示没有可用数据，`truncated=true` 表示分组结果不完整。窗口可能超出已有历史，接口不保证覆盖完整周期。
- 成功次数不包含失败次数。统计总请求数或总 Token 时，分别为成功和失败、输入和输出登记简单计数器，分别查询同一窗口后按业务维度汇总。不要把多次滚动窗口结果沿时间相加。

### 速率、平均值、分位数与复合指标

例如，按模型查询最近 7 天的成功请求速率，每 5 分钟取一个点，每个点回看 15 分钟。

```json
{
  "object_name": "BifrostGateway",
  "instance_name": "gateway",
  "metric_name": "bifrost_request_count_by_model",
  "query_type": "range",
  "function": "rate",
  "window": "7d",
  "step": "5m",
  "lookback": "15m",
  "group_by": ["model"]
}
```

- `range` 返回 `data.series[].points[]`（timestamp、value）、`step` 和 `lookback`。步长为正整数秒或 s/m/h/d 时长，默认 5m，最多一天。回看周期可选值同 window，默认等于步长。每条序列的 point 保留最后一个返回点，无点时为 null。首点回看可能使用 start 之前的数据。只统计区间总量请用 instant。
- 趋势最多每条 10000 点，序列上限取 200 和 100000 除以每条预计点数向下取整的较小值。超限分组会标记 truncated。请缩小筛选范围后重查，不能用截断结果计算总量。
- `rate` 使用与 increase 相同的计数器模板，返回每秒速率，单位为原单位/s。`avg_over_time` 使用简单 Gauge 选择器，例如 `temperature_gauge{__$labels__}`，跨序列平均请同时设置 `aggregation=avg`。
- `histogram_quantile` 必须传 0～1 的 quantile，如 0.95。使用简单的 `*_bucket{__$labels__}` 或 histogram_quantile 包裹的 sum by (..., le) (rate/increase(...)) 模板。按 le 合并桶后计算分位，不能筛选或分组 le。登记单位须与桶边界一致。
- `template` 支持已登记的 1～12 个 sum 或 sum by 包裹的 rate/increase 项、算术运算、数字和 clamp_min，例如 `100 * sum(rate(errors_total{__$labels__}[5m])) / clamp_min(sum(rate(requests_total{__$labels__}[5m])), 1e-9)`。每项均按本次窗口、筛选、分组重算，沿用登记单位。固定选择器、or vector(0) 以及任意外部表达式不支持。复合公式与直方图只支持 sum。标签缺失可能导致序列无法匹配。

## 指标历史

`GET /openapi/v1/monitor/metrics/history` 需要 `monitor` 的 `view_list-View` 权限。必填监控对象 ID `monitor_obj_id`、指标名称 `metric`、起止时间 `start` 和 `end`、正整数秒或带单位的采样步长 `step`。可用 `instance_ids` 指定最多 100 个逗号分隔的实例 ID、名称或 IP。省略时只查询当前组织范围内有查看权限的实例。

```http
GET /openapi/v1/monitor/metrics/history?monitor_obj_id=1&metric=cpu_usage&start=2026-01-01T00:00:00Z&end=2026-01-01T02:00:00Z&step=2h&page=1&page_size=20
```

```json
{"result":true,"data":{"count":1,"page":1,"page_size":20,"items":[{"instance_id":"host-a","series":[{"labels":{},"points":[{"timestamp":1767225600,"value":"80"},{"timestamp":1767232800,"value":"82"}]}]}],"skipped_instance_ids":[]}}
```

- 在固定窗口内按实例 ID 升序翻页。`page` 从 1 开始，`page_size` 默认 20，上限 500。当 `page * page_size >= count` 时结束。没有数据的授权实例仍计入总数，`series` 为空。部分无法解析的输入项列入 `skipped_instance_ids`，全部无法解析时返回 400。
- 起止时间为 ISO 8601，包含两端，无时区时按北京时间。采样从起点按步长递增，返回 Unix 秒和字符串形式的指标值，单位见指标目录。未采集时不补零。可用标签仅含挂载点 `path`、设备 `device` 和文件系统类型 `fstype`。
- 默认单次最多 366 天、2,000 条序列、每条 10,000 个点、总计 500,000 个点，以部署配置为准。超过预算返回 400。可减少每页实例数，或把窗口拆成多段，下一段从上一段最后一个采样时刻加一个步长开始。末段只剩一个点时，可与上段重叠一个点，再按序列和时间去重。

## 趋势查询迁移

`GET /openapi/v1/monitor/metrics/trend` 已移除，旧地址返回 404。使用上面的历史接口取数，在调用方计算斜率、阈值和报告明细。网关不接收 `lookback_days`、`horizon_days`、`threshold` 或 `report`。

OpsPilot 普通问答和附件报告都按当前用户权限读取历史。默认回看 14 天，按默认预算每 2 小时取样一次，预测未来 7 天。普通问答按分区统计变化方向，报告保留风险明细和缺数清单。样本不足时标为未知。具体计算和限制见[趋势分析说明](../../../../docs/openapi-gateway/openapi-gateway.md#趋势调用方与退役)。

发布时通过 `batch_init` 中的 `init_opspilot_builtin_openapi_token` 同步内置令牌。新建令牌使用默认名单，重复初始化更新密钥哈希并保留已有指定名单、启用状态及过期时间。已有名单缺少历史查询时，须由管理员按需授权，并改用新请求和响应结构。

## 可选告警指标

`GET /openapi/v1/monitor/condition-metrics` 和 `GET /openapi/v1/monitor/policy-admin/condition-metrics` 需要 `strategy_list-View`，均按指标 ID 升序。传入 `monitor_object_id`，前者还可传授权范围内的 `organization_id`。响应包括授权总数 `count`、页码 `page`、实际每页上限 `page_size` 和指标列表 `items`。无权访问对象时返回 `BUSINESS_REJECTED`，不返回总数。

例如，`?monitor_object_id=3&page=2&page_size=500` 从第 501 条开始。页码从 1 开始，传页码时默认每页 20 条，上限 500 条。兼容旧调用，两个分页参数都省略时返回前 500 条。使用 `page * page_size >= count` 判断已取完。

## 指标历史曲线

`GET /openapi/v1/monitor/metrics/range` 和 `GET /openapi/v1/monitor/metrics/range-by-name` 需要 `view_list-View`。传 ISO 8601 起止时刻 `start` 和 `end`，间隔不超过 6 小时，建议显式附时区。采样间隔 `step` 默认 `5m`，点数超限时会自动增大。起止均包含在查询范围内，下一段从最后一个采样网格时刻加实际步长开始。返回的 `series` 按标签区分序列，`points` 的时间戳为 Unix 秒，缺失采样为 null。`truncated=true` 表示超过卡片序列预算，不能视为完整结果。

按 ID 查询时使用 `?metric_id=12&instance_ids=node-a,node-b&start=2026-01-01T00:00:00Z&end=2026-01-01T01:00:00Z`。批量参数原先已对外声明，但传入会触发 500。本次修正保留逐实例授权检查。每个实例最多 10 万个采样点，按单批 50 万个点限制为 5 个实例。批量查询的 `items` 按输入顺序逐项返回 `instance_id` 和 `result`。失败项带 `code` 和 `message`，无权访问和不存在同样处理。单实例改用 `instance_id`，结果直接位于 `data`。两种参数同时传入或超过批量上限返回 `SCHEMA_INVALID`。

按名称查询时改传 `instance_name`、`metric_name` 和可选的 `object_name`，例如 `?instance_name=web-01&metric_name=cpu_usage&start=2026-01-01T00:00:00Z&end=2026-01-01T01:00:00Z`。名称需精确匹配，结果不唯一时改用 ID 查询。

## 目录、实例和告警分页

实例列表的 `count` 为当前组织和筛选条件下的全部登记实例数。`by_monitor_object` 按监控对象 ID 去重统计各类型的实例数，不随分页变化。对象在目录中不可见时仅返回 ID 和数量，名称为 null。

读取实例配置时，可在 `GET /openapi/v1/monitor/instances` 的 `data.items[]` 中查看 `interval_seconds`。例如 `"interval_seconds": 30` 表示该实例配置为每 30 秒采集一次。实际到达时间和相邻点间距可能不同。查询步长由请求的 `step` 指定，告警检查周期由策略决定。

下列 GET 路径均相对 `/openapi/v1/monitor/`。传 `page=1&page_size=20` 获取首页，默认每页 20 条，超过 500 条按 500 返回。单策略和策略管理列表每页最多 50 条，超过上限会被拒绝。翻页期间保持筛选条件不变，以 `page * page_size >= count` 判断结束。

| 路径 | 权限 | 分页位置和排序 |
| --- | --- | --- |
| `objects`、`instances` | 分别为 `object-View`、`asset-View` | `data`。对象按配置顺序、ID 升序，实例按 ID 升序 |
| `metrics`、`plugins` | 分别为 `view_list-View`、`integration_list-View` | `data`。指定 `monitor_object_id`，指标按配置顺序、ID 升序，插件按 ID 升序 |
| `policies`、`policy-groups`、`standalone-policies` | `strategy_list-View` | `data`。按 ID 升序 |
| `policies/search` | `strategy_list-View` | `data`。按 `name` 精确匹配后按 ID 升序。兼容旧调用，不传分页参数时返回前 200 条 |
| `instances/metrics` | `view_list-View` | `data.data`。按分组顺序、指标顺序和 ID 升序。传 `only_with_data=true` 时先分页再检查采样，`count` 仍为候选总数，空页后可能还有数据 |
| `policy-alerts/active` | `view_list-View` | `data.data`。默认按最新时间排序，可传 `order=severity` 按严重度排序，ID 区分同分同时间项。不传分页参数时返回前 10 条。旧参数 `limit` 最多 100，与 `page_size` 同传时取较小值 |
| `policy-alerts/segments` | `view_list-View` | `data.data`。按开始时间、创建时间、ID 降序。指定 `start`、`end` 和 `monitor_obj_id`，或用 `scope=all_authorized` 替代对象 ID 以跨授权对象分页，返回各条的 `monitor_obj_id`。同时指定时按对象 ID 收窄，时间用 ISO 8601，无时区按北京时间解释，包含边界相交的告警。各条的 `active_at_window_end` 表示查询截止时是否仍活动，恰在截止时结束为 false，未来时点或已结束但缺结束事件时间为 null。`status` 为记录当前状态。对象在目录中可见时，空页和非空页都以 query_scope 返回 monitor_object_id 和 monitor_object_name |

例如，`GET /openapi/v1/monitor/policy-alerts/active?page=2&page_size=50` 从第 51 条活动告警开始，读取 `data.data.items`。同一层的 `count`、`max_level` 和指定实例的 `instance_summaries` 汇总全部授权匹配结果。

`hosts/snapshot` 和 `hosts/top` 使用 `view_list-View`，返回授权范围的统计。快照默认统计选定的 `instance_ids`，`scope=all_authorized` 统计全部授权主机。排名需指定 `metric_type`、`start` 和 `end`，`aggregation` 默认为峰值 `max`，也可选均值 `avg`。用 `limit` 限制前 N 名，默认 10，最多 100。

`hosts/snapshot` 的 `host_count` 包括选定授权范围内没有样本的主机。`cpu_host_count`、`memory_host_count`、`disk_host_count` 分别是对应均值实际采用的主机数。无样本时分母为 0、均值为 null。窗口查询先对每台主机的有效样本取均值，再对有样本主机等权平均。

## 策略管理

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/openapi/v1/monitor/policy-admin/groups` | `strategy_list-View` | 列出当前组织可见的策略组。不要求 `monitor_object_id`。每页最多 50 条 |
| GET | `/openapi/v1/monitor/policy-admin/group` | `strategy_list-View` | 查看一个策略组的规则、检测频率和通知。参数 `group_id` |
| GET | `/openapi/v1/monitor/policy-admin/standalone-policies` | `strategy_list-View` | 列出单策略。组内规则不在这里 |
| GET | `/openapi/v1/monitor/policy-admin/standalone-policy` | `strategy_list-View` | 查看一条单策略。组内规则拒绝，并带回 `group_id` |
| GET | `/openapi/v1/monitor/policy-admin/instance-policy` | `strategy_list-View` | 查看一台实例所在策略组和覆盖它的单策略。`instance_id` 原样传入 `monitor/instances` 返回的 `data.items[].id`，保留全部符号，勿传 `name` |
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
