# 真实用户监控、会话追踪与回放

代码基线 `0d906e18`。定位一次访问需要应用名、会话 ID 和时间窗。[会话时间线](../../../server/apps/rum/services/victoria_analytics.py#L196)来自浏览器事件。回放另[按会话抽样](../../design/product-decisions/rum-session-support.md)，开启后 [CDN 片段默认抽取 10%](../../../packages/bklite-rum-sdk/src/cdn.ts#L68)。因此会话时间线可以包含点击、错误和网络请求，却没有回放。

```mermaid
flowchart TD
    C["控制台保存应用"] --> D["业务库与待发布记录"]
    D -->|NATS| R["控制器更新 Redis"]
    R --> G["RUM 网关校验写入"]
    B["浏览器 SDK"] --> G
    G -->|事件| L["VictoriaLogs"]
    G -->|浏览器 Span| T["VictoriaTraces"]
    G -->|回放分段| O["Redis 索引与 MinIO 对象"]
    G -->|启用入口聚合| M["独立 VictoriaMetrics"]
    L --> S["会话列表和时间线"]
    O --> P["回放清单与分段授权"]
    M --> A["RUM 策略评估"]
    L --> A
    A --> N["本地告警与通知投递"]
```

## 应用配置何时生效

[控制台接口](../../../server/apps/rum/urls.py)和[浏览器写入网关](../../adr/0014-rum-public-gateway.md)分别处理用户操作与遥测上报。SDK 使用 [`RUM_PUBLIC_ORIGIN`](../../../server/apps/rum/services/settings.py#L143) 下的采集和回放地址。平台提供 CDN 脚本和可安装的包，见 [SDK 接入决策](../../design/product-decisions/rum-sdk-onboarding.md)。

1. 创建、更新和停用应用需要 [`applications-Operate`](../../../server/apps/rum/views/applications.py#L36)。[应用服务](../../../server/apps/rum/services/applications.py#L206)用运行时租户填写新应用的 `tenant_id` 和 `org_id`。同一事务写入应用、允许的来源、浏览器密钥和 `RumProjectionOutbox`。密钥加密保存，发给控制器的配置只含密钥摘要。
2. 退出事务后，[发布服务](../../../server/apps/rum/services/projection.py#L111)通过 NATS 请求 `rum.v1.control.projection.apply`。[控制器](../../../deploy/rum/collector/internal/rum/controller/store.go#L527)把配置写入 Redis。发布失败时业务记录保留，响应带 `projectionPending`。[Beat](../../../server/apps/rum/config.py) 每分钟安排补发，每十分钟安排对账。
3. SDK 请求携带应用标识和 Browser Key。`/rum/v1/collect` 收集事件与追踪数据，`/rum/v1/replay` 接收回放分段。[网关准入脚本](../../../deploy/rum/collector/internal/rum/ingress/admission.go#L24)核对应用状态、密钥、Origin、擦除限制及每分钟配额。Redis 不可用时网关无法放行。
4. [接入状态](../../../server/apps/rum/services/status.py#L19)分别检查 `lastAcceptedAt` 和 `lastStoredAt`。已启用应用的两项时间都在最近 15 分钟内才显示 `connected`。

## 会话和 Trace 的关联

[网关管道](../../../deploy/rum/collector/otel/rum.gateway.yaml#L247)将事件写入 VictoriaLogs，将浏览器 Span 写入 VictoriaTraces。[会话处理器](../../../deploy/rum/collector/internal/rum/components/rumsessionprocessor/processor.go#L101)给事件和回放分配可关联的会话键。启用聚合时，事件另生成计数和直方图，写入独立 VictoriaMetrics。

- [会话接口](../../../server/apps/rum/views/sessions.py#L21)检查 `sessions-View`。[应用筛选](../../../server/apps/rum/services/health.py#L87)优先采用控制器返回的启用列表。控制器不可用时改查业务库已启用的应用，并标注 `controlUnavailable`。这条读取路径不能恢复网关写入。
- [维护进程](../../../deploy/rum/collector/internal/rum/maintainer/session_end.go#L198)扫描到期会话，向 VictoriaLogs 写入 `session_end`。[列表查询](../../../server/apps/rum/services/session_records.py#L41)合并与窗口重叠的结束记录和近 30 分钟仍活跃、尚无结束记录的会话，排序后分页。窗口早于结束记录覆盖范围时从原始事件统计。
- 开启追踪时，[SDK](../../../packages/bklite-rum-sdk/src/tracing.ts#L39)只对采样命中且允许传播的请求注入 `traceparent`。[网络事件](../../../server/apps/rum/services/victoria_analytics.py#L278)只有携带传播标记才返回 `traceId`。[控制台链接](../../../web/src/app/rum/sessions/lib/timeline-error.ts#L71)跳到 APM 查看该 Trace，详情仍受 APM 的组织权限限制。

## 回放分段如何授权

[回放导出器](../../../deploy/rum/collector/internal/rum/components/rumreplayexporter/exporter.go#L93)先将索引标为 `pending`，确认分段对象已存入 MinIO 后才发布 `ready`。[索引读取](../../../server/apps/rum/services/replay_store.py#L140)按应用和会话检索。没有索引时返回 `not-recorded`，有索引但找不到就绪或待写分段时返回 `missing`。

[清单与授权服务](../../../server/apps/rum/services/sessions.py#L211)在生成清单和签发分段地址时各检查一次应用是否启用。清单把对象键换成签名引用，申请授权时检查引用中的应用和会话是否匹配、对象键是否存在，签发有效期 5 分钟的分段地址。[分段接口](../../../server/apps/rum/views/sessions.py#L79)仍要求 `sessions-View`，验证签名和有效期后代理读取对象。取不到内容时返回 503。

## 告警与通知

[策略视图](../../../server/apps/rum/views/monitors.py#L24)按当前组织的数据范围列出策略和告警，写策略时校验可分配组织。[每分钟调度](../../../server/apps/rum/tasks.py#L38)将启用策略拆成独立任务。[评估器](../../../server/apps/rum/services/alert_runtime.py#L90)锁定策略，用分钟游标排除重复评估。

[指标读取](../../../server/apps/rum/services/victoria_analytics.py#L426)对聚合窗口覆盖的 Web Vitals 使用直方图估算 p75。未覆盖的窗口、会话数和错误会话率查 VictoriaLogs。聚合查询失败时本轮评估失败，不扫描明细，也不推进告警。查询成功但缺少样本时按 `noDataAfter` 计数，真实零值参与阈值比较。

[告警、事件与投递记录](../../../server/apps/rum/models/__init__.py#L110)保留在 RUM。投递任务以 [`lite-rum` 身份](../../../server/apps/rum/services/delivery.py#L12)调用系统管理。配置 [`alert_event_copy` 渠道](../../../server/apps/system_mgmt/nats/channels.py#L573)时才向告警中心发送事件副本。重复提醒跳过该渠道。

## 可核验用例

- [接入地址](../../../server/apps/rum/tests/test_public_origin.py)、[应用状态](../../../server/apps/rum/tests/test_applications_service.py)、[事务与补发](../../../server/apps/rum/tests/test_projection_outbox.py)和[控制连接](../../../server/apps/rum/tests/test_control_client_service.py)覆盖地址生成、发布失败和控制连接恢复。
- [会话合并](../../../server/apps/rum/tests/test_session_record_reads.py)、[授权和降级](../../../server/apps/rum/tests/test_sessions_service.py)与[回放索引](../../../server/apps/rum/tests/test_replay_store.py)区分重复记录、未录制和存储不可用。
- [告警读源](../../../server/apps/rum/tests/test_aggregate_alert_reads.py)与[告警生命周期](../../../server/apps/rum/tests/test_alert_alignment.py)覆盖聚合故障、无数据、恢复和副本投递。
