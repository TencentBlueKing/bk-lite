# 日志开放接口

所有路径以 `/openapi/v1/log/` 为前缀。调用使用网关令牌，组织由身份注入，不能在参数中指定。请求与响应的完整字段和示例可在网关 `_docs` 查看。

| 方法与路径 | 权限 | 用途与限制 |
| --- | --- | --- |
| GET groups | grouping-View | 按名称、ID 排序，返回当前组织可见的分组 |
| GET search | search-View | 只查询一个授权分组，按时间倒序翻页 |
| GET collect-types | integration_list-View | 按 ID 升序返回采集类型和插件字段 |
| POST collect-instances | integration_configure-Add | 创建并下发配置，每个实例须绑定一个本组织节点 |
| PUT collect-instances/config | integration_configure-Add | 更新已有实例，子配置和基础配置至少提供一项 |
| DELETE collect-instances | integration_configure-Add | 按 ID 删除实例及配置，任一实例无权访问时拒绝整批 |
| POST k8s-collectors | integration_configure-Add | 创建 Kubernetes 日志采集实例 |
| PUT k8s-collectors/setting | integration_configure-Add | 保存采集范围，命名空间和 Pod 模式每行一条 |
| POST k8s-collectors/install-command | integration_configure-Add | 生成含临时凭据的安装命令，请勿记录或转发 |
| GET k8s-collectors/status | integration_list-View | 查询是否已检测到日志上报 |

## 分页与检索

可选参数 `distinct_by` 指定结构化字段，对整个授权窗口计算去重值数。此时省略游标，明细为空，`limit` 表示扫描上限。`aggregation` 提供字段名、扫描行数、非空标量唯一值数、缺失行数和覆盖状态。不同类型分别计数，正文及未提供该字段的行计入缺失。达扫描上限仍有后续记录时 `complete=false`，此时仅代表已读部分。

分组和采集类型支持 `keyword` 模糊过滤。按 `page` 从 1 开始翻页，`page_size` 默认 20，上限 500。响应 `data` 包含总量 `count`、当前页 `page`、生效的 `page_size` 和本页 `items`。操作配置前先核对目标，写入或下发请求超时后先检查实际状态，避免重复执行。

```http
GET /openapi/v1/log/search?log_group_id=app&start=2026-01-01T00:00:00Z&end=2026-01-01T00:30:00Z&query=ERROR&limit=20
```

```json
{"result":true,"data":{"items":[{"message":"ERROR","fields":{},"time":"2026-01-01T00:10:00Z","truncated":false}],"limit":20,"has_more":false,"next_cursor":null}}
```

- `query` 使用 LogsQL。普通裸词在正文中检索，单独的 `ERROR` 等级别词同时匹配 `level` 字段和正文。结构化字段按返回记录的 `fields` 选取，例如 `service:="api"` 精确匹配服务名。
- 使用固定的起止时间，最长 1 小时。不带时区的时间按北京时间解释。每页默认 20 条，最多 100 条，实际条数上限见响应 `limit`。单条正文最多 2048 字符，附加字段最多 32 个。`truncated` 表示单条日志有省略，翻页看 `has_more`。
- `has_more` 为真时，下一次请求保持原参数，另传 `cursor`，值为上一页的 `next_cursor`。每次都重新检查授权。游标有效期 15 分钟。更换用户、组织、规则或参数后须从首页重试。
- 同一时刻按日志流、正文排序。检索读取实时数据，迟到日志可能改变页边界，检测到后返回 400。建议选取已结束的固定时间窗重新检索。若查询超过 10,000 条返回 400，请缩短窗口或增加筛选条件。
