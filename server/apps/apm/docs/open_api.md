# APM 统一网关接口

前缀为 `/openapi/v1/apm/`。个人令牌按绑定组织取数，不自动展开子组织。用 `GET /openapi/v1/_docs` 查看各方法的请求字段、成功响应和示例。应用业务标识 `application_id` 与服务记录 UUID `service_id` 用途不同。

| 方法和相对路径 | 权限位 | 获取方式和上限 |
| --- | --- | --- |
| GET applications | applications-View | 按应用标识、记录 ID 排序，排除内置应用 |
| POST applications | applications-Operate | 创建应用，归属网关注入的组织。超时后先按应用标识核实 |
| GET services | services-View | 可按应用标识精确过滤，按规范化服务名和记录 ID 排序 |
| GET instances | integration_instances-View | 可按应用标识精确过滤，按规范化实例标识和记录 ID 排序 |
| GET services/metrics | services-View | 按服务和环境取调用量、错误率和耗时。窗口最长 7 天，耗时单位毫秒 |
| GET traces | traces-View | 单窗口至多 1 小时。首批省略 cursor，后续传原 next_cursor，空值表示结束。limit 默认 20，最大 100 |
| GET traces/detail | traces-View | 按 trace_id 查可见跨度。truncated 为真时明细不完整 |
| GET integration-regions | integration_add-View | 传入分页参数后按区域 ID 排序。两个参数均省略时保留旧版 items |
| POST integration-configs | integration_add-View | 为授权应用和指定云区域生成接入配置，不保存。不要把输出代码或环境变量写入日志 |

页码从 1 开始，默认 20 条，最高 500 条。示例为 `GET /openapi/v1/apm/services?application_id=store&page=1&page_size=20`。连续查询保持筛选条件和时间窗不变。时间使用带时区的 ISO 8601，无时区时按北京时间。无样本的统计值可为空。

HTTP 400 的 `SCHEMA_INVALID` 表示应按目录更正参数。`BUSINESS_REJECTED` 时检查对象可见性、窗口长度或存储状态，服务不可用时可稍后重试读取。HTTP 403 时核对令牌范围和用户权限。
