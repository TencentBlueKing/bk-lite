# 模块 ARD：Alerts（统一告警）

> Migrated from `spec/ARD/modules/alerts.md` as legacy capability evidence.

> 路径 `server/apps/alerts` ｜ API 前缀 `api/v1/alerts/`

## 1. 职责【已实现/已存在】
多源事件接入、标准化、富化、指纹聚合/降噪、事件→告警→事件单（Incident）生命周期管理与通知分派。

## 2. 数据模型与存储【已实现/已存在 / PostgreSQL】
| 模型 | 文件 | 说明 |
|------|------|------|
| Event / Alert / Incident / IncidentUpdate / Level | `models/models.py` | 原始事件、聚合告警（指纹去重）、事件单、协作、级别 |
| AlertSource | `models/alert_source.py` | 告警源（secret/team_secrets/config） |
| AlertAssignment / AlertShield / AlertReminderTask / AlertEscalationTask / AlarmStrategy / NotifyResult | `models/alert_operator.py` | 分派/抑制/提醒/升级/降噪策略/通知审计 |
| EnrichmentRule | `models/enrichment.py` | 告警丰富规则（provider_type、input_binding、output_projection、preset_key） |
| ActionRule / ActionExecution | `models/action.py` | 告警处理动作规则与执行记录（动作类型、触发事件、幂等键、作业回调结果） |
| OperatorLog | `models/operator_log.py`（operator_log.py:10） | 操作审计 |
| SystemSetting | `models/sys_setting.py`（sys_setting.py:11） | 配置开关（如 `alert_enrich`，键常量 INIT_ALERT_ENRICH） |
| EnrichmentRule | `models/enrichment.py:8` | 声明式 Lookup 富化规则模型，供富化引擎批量执行并写回 Alert/Event enrichment 结果 |
| ActionRule / ActionExecution | `models/action.py:8,29` | 告警动作规则与执行记录，承载动作匹配、执行状态与回调链路 |

### 告警监控源

`Alert.push_source_ids` 是接口只读的 JSON 字符串列表，保存关联 Event.push_source_id 的非空原值去重集合，并稳定排序；普通聚合创建/追加、即时告警和恢复事件关联均维护。数字字符串保持原始身份，无事件告警默认为 `[]`。两套告警详情展示「监控源」，支持展开和复制。

五个入口共用当前模型字段目录：相关性、屏蔽、丰富匹配 Event；分派、处理匹配 Alert。分派/处理的监控源字段为 `push_source_ids`（list[str]，any_of/all_of/none_of）；相关性/屏蔽/丰富为 `push_source_id`（str，any_of/none_of）。标题与内容为 eq/ne/contains/not_contains（Event 内容用 description，Alert 用 content）；级别为 any_of/none_of 多选；Event 告警源为 `source_name`（any_of/none_of）；Alert 告警源为派生集合 `source_names`（any_of/all_of/none_of，排除 recovery），`Alert.source_name` 只保留通知和参数绑定快照。未知字段、历史别名/操作符及错误值类型拒绝保存，执行时整条规则不命中。缺失/空值/空列表不命中，包括否定条件。完整字段与操作符以 `utils/rule_fields.json` 和 `specs/changes/alert-rule-types/spec.md` 为准。

实现入口为 `utils/rule_catalog.py`、`utils/typed_rules.py`、`utils/monitor_source_rules.py`。沿用条件组 AND/OR 和已有分派时机；来源持久化由 `service/monitor_sources.py` 维护，历史数据由独立命令 `backfill_alert_monitor_sources` 回填，详见 `specs/changes/alert-monitor-sources/spec.md`。

## 3. 接口【已实现/已存在】
所有 ViewSet 路由组均以 `router.register(r"api/<name>", ...)` 注册（urls.py:35-55），故完整路径统一带 `api/` 段，例如 `api/v1/alerts/api/alert_source/`。路由组：`api/alert_source`/`api/alerts`/`api/events`/`api/level`/`api/settings`/`api/assignment`/`api/shield`/`api/enrichment`/`api/incident`(+`/(?P<incident_pk>\d+)/updates`)/`api/alarm_strategy`/`api/log`/`api/action_rule`/`api/action_execution`；开放端点 `open_api/k8s` 与 `api/open/alerts*`（列表/详情/事件/动作/批量动作，urls.py:45-54）。告警 OpenAPI 已经 `@openapi_expose` 注册到统一网关 `/openapi/v1/alerts/*`（list/detail/events/assign/acknowledge/reassign/close/batch-action/shield-create/shield-operate，以及 PUT/DELETE shield）。查询与告警生命周期锚点为业务 `alert_id`；屏蔽策略按名称定位，仅能操作本人创建的记录。企业扩展经 `alert_extension_routes` 挂载，不是独立 app。
path 端点（urls.py:57-63）：`api/test/`（request_test，receiver.py:107）、`api/receiver_data/`（receiver_data）、`api/source/<str:source_id>/webhook/`（receiver_source_data）、`api/action_callback/`（作业回调入口）、`api/action_job/scripts/` 与 `api/action_job/scripts/<int:script_id>/`（代理 job_mgmt 脚本列表与详情）。完整路径分别为 `api/v1/alerts/api/test/`、`api/v1/alerts/api/action_callback/` 等。

## 4. 接入与富化【已实现/已存在】
- 适配器 `common/source_adapter/`：Prometheus / Zabbix / NATS / webhook / monitor / restful；基类 `base.py` 负责字段映射、恢复检测、屏蔽校验、富化开关（`enable_rich_event`）。
- NATS 组织归属：保留内部签名认证边界，可信内部事件的非空 `organizations` 优先；字段缺失、`null` 或 `[]` 时回退到经过校验的告警源组织密钥。NATS RPC 通过顶层 `secret` 传递组织密钥，批量与逐事件 ACK 使用相同规则；该凭据不进入事件原始数据。外部调用（含 NATS 告警源的 Webhook）仍按组织密钥归属，不能用事件组织覆盖；其他告警源的规则不变。内部签名密钥和 ACK token 均不能代替组织密钥。
- `main()` 执行顺序【已实现/已存在】（`base.py:552-568`）：① `event_operator(bulk_events)`（屏蔽写入） → ② `InstantAlertDispatcher.dispatch(bulk_events)`（即时旁路） → ③ `handle_recovery_events()`（聚合/恢复）。屏蔽必须先于即时旁路执行，确保即时旁路按库内最新屏蔽状态过滤；本次调整将 `event_operator` 从即时旁路之后前移至之前（`base.py:557`）。
- 聚合主路径显式排除已屏蔽事件【已实现/已存在】：`AggregationProcessor.get_events_for_strategy()` 查询时追加 `.exclude(status=EventStatus.SHIELD)`（`aggregation/processor/aggregation_processor.py:136`），被屏蔽事件不参与指纹聚合也不产出告警。
- 即时旁路新增前置屏蔽过滤【已实现/已存在】：`InstantAlertDispatcher.dispatch()` 在收集命中规则之前调用 `_exclude_shielded(events)` 静态方法（`instant_dispatcher.py:273,310`），该方法按 `event_id` 查库过滤 `status=SHIELD` 的事件；内存中 `Event` 对象的状态可能滞后，故以库内当前值为准。
- 富化规则配置层【已实现/已存在】：`EnrichmentRuleModelViewSet` 提供规则 CRUD 与 `metrics` 指标接口；规则模型以 `provider_type`、`input_binding`、`output_projection`、`preset_key` 描述外部提供方、入参绑定和结果投影（`views/enrichment.py:18-109`、`serializers/enrichment.py:7-25`、`models/enrichment.py`）。
- 富化运行时【已实现/已存在】：告警富化仍经 `common/source_adapter/base.py` 的 `enable_rich_event` 开关与 `enrich_event()` 入口控制，并通过 `apps.rpc.cmdb.CMDB` 获取资源元数据；配置层与运行时入口已打通在同一模块内。
- 声明式富化已落地为 `EnrichmentRule` + 批量引擎：`enrichment/engine.py` 执行规则，`common/source_adapter/base.py` 接入事件处理链路，聚合构建器写回 Alert/Event enrichment。`provider_config.owner_fields` 把 CMDB 用户 ID 转成用户名后写入 `Event.assignee`，丰富到则替换上报值，否则保留上报值。CMDB 规则把应用 `inst_name` 写入 `Event.service`，应用名为空时用该条应用的系统 `inst_name`；未命中、查询失败或名称超过 200 字符时保留上报值。多个应用取 `root_uuid` 最小的一条。契约见 `specs/changes/alert-enrichment-service/spec.md`。内置 CMDB 规则同时投影主机 `cloud`（区域 ID）和 `cloud_display`（查询期区域名）。通知要显示名称时引用 `enrichment.cmdb.cloud_display`。契约见 `specs/changes/alert-cmdb-cloud-display/spec.md`。
- 告警责任人与处理人分离：`Alert.owners` 是创建事件 `assignee` 的并集。分派目标 `notification_target.prefer_alert_owner` 为真时，优先把告警分给有效责任人，否则使用页面选择的兜底用户或组织。详见 `specs/changes/alert-owner-dispatch/spec.md`。
- 聚合 `aggregation/` 子目录：`processor` / `strategy`（指纹分组）/ `builder` / `recovery`（超时恢复）/ `window` / `core` / `engine` / `query` / `templates`【已实现/已存在，目录均存在】。
- 聚合查询模板沙箱【已实现】：聚合 SQL 构建器仅从应用内受信任的模板目录加载模板，并使用受限模板环境保留默认值过滤器，避免模板运行时获得不必要的执行能力（`aggregation/query/builder.py:1-27`）。
> 证据来源：server/apps/alerts/aggregation/query/builder.py:1-27　|　同步基线：d2769559　|　【已实现】

## 5. 任务与 NATS【已实现/已存在】
- Celery（`tasks/tasks.py`，均 `@shared_task`）：`event_aggregation_alert`、`beat_close_alert`、`check_and_send_reminders`、`cleanup_reminder_tasks`、`check_and_send_escalations`（升级）、`async_auto_assignment_for_alerts`（自动分派）、`build_instant_alerts`（即时告警构建）、`sync_notify`、`sync_shield`、`sync_no_dispatch_alert_notice_task`。周期催办由 Beat 每分钟调用 `check_and_send_reminders`。`PeriodicTask.last_run_at` 落到未来时，crontab 会把下次触发算到该未来时刻之后，扫描不会执行；调度器在读路径把超前超过 60 秒的值当成刚刚跑过。见 `specs/changes/celery-beat-future-last-run/spec.md`。
  - `async_auto_assignment_for_alerts` 自带分片自调度：常量 `AUTO_ASSIGNMENT_CHUNK_SIZE=200`（tasks.py:17），当待处理 alert_ids 超过该阈值时按片切分并 `.delay` 再投（tasks.py:132,154-157）【已实现/已存在】。
  - `build_instant_alerts` 配置重试策略 `autoretry_for=(Exception,)`、`retry_backoff=True`、`max_retries=3`（tasks.py:198-202）【已实现/已存在】。
- 缺失检测告警自动分派【已实现/已存在】：`_trigger_missing_alert()` 创建告警后，通过 `transaction.on_commit(lambda: self._schedule_auto_assignment([alert_id]))` 延迟到事务提交后再触发自动分派（`aggregation_processor.py:419`）。延迟调度原因：该方法在 `select_for_update` 事务内执行，提交前调度可能因回滚造成空跑；`on_commit` 保证仅在事务成功持久化后才将 alert_id 送入分派链路，使缺失检测合成告警与常规聚合/即时告警一致进入自动分派。
- 告警处理动作任务【已实现/已存在】：`tasks/action_tasks.py` 的 `process_alert_actions(alert_id, event_name)` 异步装配 `ActionEngine` 评估动作规则；执行记录落库为 `ActionExecution`。新触发的作业终态经 NATS `{NATS_NAMESPACE}.alert_job_result` 写回状态；已发出的 HTTP 回调仍由 `ActionCallbackView` 校验 HMAC-SHA256 后走同一写回函数。
- NATS（`nats/nats.py`）：`receive_alert_events` 接收事件（nats.py:718）；测试桩 `alert_test`（nats.py:874）。统计类 handler：`get_alert_trend_data`（:322）、`get_alert_source_event_top`（:397）、`get_alert_source_distribution`（:442）、`get_alert_source_statistics`（:468）、`get_notification_statistics`（:524）、`get_notification_channel_stats`（:579）、`get_alert_data_quality`（:633）、`get_alert_statistics`（:883）、`get_alert_today_status_summary`（:1029）、`get_alert_status_distribution`（:1062）、`get_alert_level_trend`（:1091）、`get_alert_level_distribution`（:1133）、`get_active_alert_top`（:1176）供运营分析。
- 事故影响拓扑【已实现】：`POST /alerts/api/incident/{id}/impact_topology/` 沿用事故查看权限。告警服务不引用 CMDB 服务，只经 `CMDB.incident_impact_topology` 取关系。基础图仍是种子之间的 `run` / `connect` 桥接。同一响应再带种子模型全部关系的一层对象，以及 `ci_context` 上的应用和系统。节点只带回告警条数。侧栏 `POST /alerts/api/incident/{id}/impact_topology_alerts/` 按对象分页，每页 20 条，对象必须在这一次图上。NATS 无订阅者时说明未购买 CMDB，超时或调用失败时说明关系暂时查不到，两种都是 HTTP 成功。应用归属或告警计数失败时关系图仍在。不把关联告警写入事故成员。契约见 `specs/changes/incident-impact-topology/spec.md` 与 `specs/changes/incident-impact-topology-related-alerts/design.md`。
- 活跃告警状态分布【已实现/已存在】：`get_alert_status_distribution` 在授权告警集合上按未分派 / 待响应 / 处理中聚合计数，供运营分析饼图；聚合前清除模型默认排序，避免部分数据库将排序列并入 GROUP BY 导致同状态拆行、计数被覆盖为 1（`nats/nats.py:1062-1087`，回归 `tests/test_nats_handlers.py:557-591`）。
- 统计查询契约【已实现】：趋势按开始含、结束不含的时间窗口生成完整周期；告警趋势同时输出告警数、告警关联的原始事件数与已恢复告警数。告警源事件 TOP 必填同一时间窗口，并按原始事件接收时间统计（`nats/nats.py:322-393,397-438`）。
- 告警源统计口径【已实现】：告警源总数、启用数和启用率来自全部告警源配置；活跃数则仅从当前调用者有权查看的告警关联事件中反推，可按可选时间窗口过滤（`nats/nats.py:468-520`）。
- 通知与数据质量统计【已实现】：通知统计和渠道统计按调用者可查看的通知结果聚合；当通知样本为空时，成功率和失败率返回空值而非零。数据质量结果分为告警与原始事件两组：前者按告警创建时间、后者按事件接收时间分别筛选和计算缺失数量/比例；无样本时比例返回空值（`nats/nats.py:524-575,579-629,633-714`）。
> 证据来源：server/apps/alerts/nats/nats.py:322-438，server/apps/alerts/nats/nats.py:468-714，server/apps/alerts/tests/test_nats_handlers.py:797-1027，server/apps/alerts/tests/test_nats_handlers.py:1037-1223　|　同步基线：d2769559　|　【已实现】
- 通知经 `utils/system_mgmt_util.py:SystemMgmtUtils.send_msg_with_channel()`（委托 system_mgmt 渠道）。
- 告警动作链路【已实现/已存在】：`tasks/action_tasks.py:10` 注册动作处理任务，`action/engine.py:13` 执行动作规则匹配与派发；动作回调与 job_mgmt 脚本执行入口由 `views/action.py` 与 `urls.py:54-61` 暴露。

## 2026-07-01 Code-ARD 校准
- `[alerts#20260701-002]` webhook 路由证据路径已更新为当前 `server/apps/alerts/urls.py` 与本 ARD 的接口段，避免沿用漂移行号。
- `[alerts#20260701-008]` 移除“声明式 Lookup 富化源码缺失”的旧结论，改为记录 EnrichmentRule、Engine、接口和 Alert/Event enrichment 写回链路已存在。
- `[alerts#20260701-009]` 补录动作规则、执行记录、Celery 任务、ActionEngine 与 job_mgmt 回调入口。

## 6. 风险 / 待确认
- 与 monitor/log 各自产生的 Alert 如何统一收敛到本模块：人工关闭已可经 NATS 回写 WeOpsX 监控 / 日志领域告警（页面可选不回写），外部源不回写；完整双向生命周期仍待确认。
- 动作处理目前仅落地 `job` 类型，其它动作类型（如 ITSM/Webhook）在前端配置中仍为禁用态【已实现/已存在，范围受限】。
- 富化提供方当前仍以现有提供方与投影配置为主，跨外部系统的丰富度与失败补偿策略【待确认】。

## 7. 证据来源
`server/apps/alerts/{urls.py:35-63, models/operator_log.py:10, models/sys_setting.py:11, models/models.py, models/alert_source.py, models/alert_operator.py, models/action.py, models/enrichment.py, common/source_adapter/*（base.py:44,48-57,432,434,442,462,552-568,557）, aggregation/processor/aggregation_processor.py:136,419, aggregation/processor/instant_dispatcher.py:273,310,315, aggregation/{strategy,builder,recovery,window,core,engine,query,templates}/, tasks/tasks.py:17,132,154-157,198-202, tasks/action_tasks.py:10-22, nats/nats.py:68-137,322-718,874,883,1029-1176, views/action.py:31-246, views/enrichment.py:18-109, views/receiver.py:107, serializers/action.py:6-18, serializers/enrichment.py:7-25, constants/init_data.py:108,124-130, utils/system_mgmt_util.py}`。
