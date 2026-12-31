# 告警中心的事件、告警与事故

代码基线 `0d906e18`。来源系统保留领域告警。告警中心把收到的副本保存为 `Event`，再按策略生成 `Alert`。一条事件能被多个告警引用，一条事故记录 `Incident` 也能关联多条告警。这两层都是[多对多关系](../../../server/apps/alerts/models/models.py#L147)，三种记录各有自己的 ID。

```mermaid
flowchart TD
    H["外部告警源与 SNMP Trap 桥接"] --> W["HTTP 接收器"]
    D["领域应用选用告警中心渠道"] --> N["NATS 接收器"]
    W --> E["字段映射、组织解析、批量富化"]
    N --> E
    E --> F["接入去重，写入 Event"]
    F --> S["检查事件屏蔽"]
    S -->|未屏蔽的产生事件| I["即时策略"]
    F --> P["定时读取窗口或检查心跳"]
    I --> A["中心告警 Alert"]
    P --> A
    F -->|恢复或关闭事件| R["匹配并检查关联告警"]
    R --> A
    A --> O["分派、通知和动作"]
    A -->|人工关联| C["事故 Incident"]
```

## 哪些事件进入中心

[HTTP 接收器](../../../server/apps/alerts/views/receiver.py#L24)按路径或请求体的 `source_id` 查找生效的告警源，适配器按来源解析载荷。组织密钥决定事件归属。[SNMP Trap 桥接](../../../server/apps/alerts/service/snmp_trap_bridge.py#L253)从 Vector 消息中挑出 Trap，再发 Webhook。这个源还可用源级密钥，事件归默认组织。普通 HTTP 批次部分接收返回 [207，全部跳过或出错返回 422](../../../server/apps/alerts/views/receiver.py#L134)。云厂商适配器另报 `catalog_skipped`。

[系统管理](../../../server/apps/system_mgmt/nats/channels.py#L232)把方法为 `receive_alert_events` 的 NATS 渠道识别为告警中心事件副本。应用选用该渠道才走这条通知路径。[NATS 接收器](../../../server/apps/alerts/nats/nats.py#L883)检查推送方与生效源。内部白名单推送方携带组织时验证签名，[兼容开关](../../../server/apps/core/utils/internal_event_auth.py#L129)默认允许旧消息缺少签名。可信事件优先用非空 `organizations`，缺省时回退到密钥解析的组织。逐条确认模式 `per_event_v1` 另验共享令牌，单批最多 200 条。

[适配器](../../../server/apps/alerts/common/source_adapter/base.py#L239)先映射字段，再按规则[批量富化](../../../server/apps/alerts/enrichment/engine.py#L165)。[CMDB 查询](../../../server/apps/alerts/enrichment/providers/cmdb.py#L189)须有组织范围。结果与规则执行状态分别写入 `enrichment` 和 `enrichment_meta`。富化异常仍可保存事件。接入响应中的 `accepted` 统计本批新增事件，后续[屏蔽、即时建警或恢复匹配](../../../server/apps/alerts/common/source_adapter/base.py#L688)失败不会撤销已写入的事件。

## 重复上报与重复建警

| 环节 | 如何识别同一条记录 |
|---|---|
| 接入 | [`ingest_key`](../../../server/apps/alerts/models/models.py#L119)通常由源、推送方、`external_id`、动作和开始时间生成。适配器先在批内和库中去重，数据库按源、推送方和幂等键约束并发写入。逐条确认可带生命周期动作和代次，`delivery_id` 只关联回执。 |
| 即时建警 | [即时分发器](../../../server/apps/alerts/aggregation/processor/instant_dispatcher.py#L255)重新检查库中的屏蔽状态，按策略 ID 和事件 ID 生成指纹。小批同步建警，大批交给 Celery，入队失败时回到同步处理。 |
| 周期聚合 | [窗口查询](../../../server/apps/alerts/aggregation/processor/aggregation_processor.py#L146)按 `received_at` 左闭右开取 `created`，排除屏蔽事件和本策略已结束告警的事件。DuckDB 按[非空维度](../../../server/apps/alerts/aggregation/templates/macros.jinja#L18)分组，全部为空时用 `external_id`。计算[最终指纹](../../../server/apps/alerts/aggregation/processor/aggregation_processor.py#L790)前会移除策略 ID 前缀，不同策略的同一组值可能命中同一条活动告警。 |

[告警构建器](../../../server/apps/alerts/aggregation/builder/alert_builder.py#L306)在短事务内锁定活动指纹。首次建警时归属取策略的 `dispatch_team`，初态为 `unassigned`。已有告警追加关联事件，提交后再汇总历史字段。已处理、已关闭、自动关闭和自动恢复都属于非活动状态。保存非活动状态会[释放指纹](../../../server/apps/alerts/tests/test_active_fingerprint.py#L19)。

[Beat 配置](../../../server/apps/alerts/config.py#L12)每分钟触发聚合。部分分组失败时，[已提交的组照常安排分派，策略执行时间不推进](../../../server/apps/alerts/tests/test_aggregation_bounded_window.py#L151)。[缺失检测](../../../server/apps/alerts/aggregation/processor/aggregation_processor.py#L238)另锁策略，按最后心跳和截止时间决定是否建警。新心跳到来且开启自动恢复时，才恢复对应的缺失告警。

## 分派、处置与关闭

[控制台告警列表](../../../server/apps/alerts/views/alert.py#L97)默认合并组织可见范围和本人处理的告警。普通用户仍需有效的当前组织会话。批量操作要求 `Alarms-Edit`，逐条核对可操作 ID。处理人身份不会扩大通用修改和删除权限。

- [自动分派](../../../server/apps/alerts/common/assignment.py#L92)按优先级选择首个成功分派的规则。观察中的会话告警延后分派，超时确认后再提交分派请求。分派后进入 `pending`，处理人认领后进入 `processing`，转派回到 `pending`。
- [周期调度](../../../server/apps/alerts/config.py#L44)已停用未分派告警的兜底重试。启用 Celery 时，[初始化](../../../server/apps/core/management/commands/batch_init.py#L427)会[停用已有的周期任务](../../../server/apps/alerts/tests/test_disable_unassigned_retry_beat.py#L59)。修改分派规则后，历史未分派告警不会由该任务自动重新匹配。
- 恢复或关闭事件按[源、推送方、外部 ID 和组织](../../../server/apps/alerts/aggregation/recovery/match_key.py#L6)关联。普通聚合告警下每条产生事件都有更晚的结束事件时，[恢复检查器](../../../server/apps/alerts/aggregation/recovery/recovery_checker.py#L33)锁行复核活动状态，再写 `auto_recovery`。[超时自动关闭](../../../server/apps/alerts/common/auto_close.py#L96)另按最后事件时间和策略分钟数判断，写 `auto_close`。仍有未恢复监控事件的近期自动关闭告警可重新打开。
- [控制台关闭](../../../server/apps/alerts/service/alter_operator.py#L469)要求当前处理人且处于处理中。[开放接口](../../../server/apps/alerts/open_api/services.py#L234)检查功能权限和告警范围后启用 `api_close`，待响应告警也可关闭，免处理人判断。
- 除非显式传入 `close_source=false`，关闭事务提交后还会派发来源关闭任务。它只从关联的 NATS 产生事件中取 [Monitor 和 Log 的外部 ID](../../../server/apps/alerts/service/source_targets.py#L25)，按来源[分批请求关闭](../../../server/apps/alerts/service/source_close_hook.py#L23)。源侧失败不撤销中心关闭，源侧策略继续检测。ITSM 结单使用独立关闭函数，不会触发这条回写。

## 通知结果、动作与事故

生命周期分发分别登记自动分派和动作。`AlertOutbox` 按幂等键保存投递请求，事务提交后调度，消息代理不可用时[记录保留为待投递](../../../server/apps/alerts/tests/test_action_dispatch_hooks_service.py#L20)。Beat 分别扫描待投递的父记录和渠道记录。

[通知父记录](../../../server/apps/alerts/service/outbox.py#L122)在默认路径下先生成逐渠道记录，再标记 `delivered`。实际结果看 [`AlertNotificationDelivery`](../../../server/apps/alerts/service/notification_delivery.py#L109)。每个渠道独立领取、记录次数和结果。[部分成功时只重试失败渠道](../../../server/apps/alerts/tests/test_notification_delivery_service.py#L62)，旧工作进程无法用过期的 `claim_token` 覆盖新结果。

[动作引擎](../../../server/apps/alerts/action/engine.py#L14)按规则、告警和触发事件去重。作业动作[提交脚本](../../../server/apps/alerts/action/handlers/job.py#L78)后保存任务 ID，等 [NATS 回调](../../../server/apps/alerts/nats/job_result.py#L18)更新执行结果。[ITSM 建单](../../../server/apps/alerts/itsm/service.py#L109)单独评估，按规则主键顺序取首条匹配规则，一条告警最多绑定一张主工单。

事故独立记录状态。确认使事故进入处理中，关闭后可以[重新打开](../../../server/apps/alerts/tests/test_incident_operator.py#L55)。查看事故后，[关联告警列表](../../../server/apps/alerts/views/incident.py#L418)还会按告警权限过滤。[影响拓扑](../../../server/apps/alerts/service/incident_impact_topology.py#L104)用可见告警中的 `cmdb_id` 查询 CMDB，传入当前用户身份。事故协作不扩大告警或资产权限。

## 历史分析与演进边界

以下保留原分析日期、代码行号和图件。图中现状对应当时的代码，演进建议与待验收事项仍需单独核对。

<details>
<summary>2026-08-21 的模块分析、图件与演进建议</summary>

> 分析日期：2026-08-21
> 分析范围：`server/apps/alerts/`，以及它直接依赖的 CMDB、SystemMgmt、JobMgmt、NodeMgmt、NATS、Celery、Redis 和 DuckDB 边界。
> 分析方式：以事件到告警、告警到运营副作用的完整闭环为主，分析事实所有权、模块边界、数据流、一致性、状态迁移和容量模型，不按零散技术债组织。

## 1. 结论摘要

Alerts 是事件治理和告警运营控制面，不只是告警 CRUD。它承载六类核心能力：

1. 多来源事件认证、标准化、幂等和入库；
2. CMDB 丰富、屏蔽和恢复事件分流；
3. 即时告警、周期降噪聚合和缺失检测；
4. Alert 状态、分派、提醒、升级和自动关闭；
5. Incident 协同和 Action 自动处置；
6. 通知、作业等副作用的 Outbox 投递。

模块已有值得保留的可靠性基础：Event 使用接入幂等键和数据库唯一约束；即时、周期和缺失检测使用活跃 fingerprint 唯一租约；提醒、升级和 Outbox 使用行锁、租约、重试时间和批次；自动分派还有 UNASSIGNED 兜底扫描。

当前最需要处理的不是“再增加重试”，而是三个结构性矛盾：

- **检测容量由一个全局轮次决定**：所有周期策略被一个缓存锁串行；每个策略重复查询窗口事件，再构造 Pandas DataFrame 和内存 DuckDB 表。成本近似 `策略数 × 窗口事件数`，慢轮次会让下一分钟调度直接跳过。
- **Alert 生命周期没有唯一入口**：状态迁移、停止提醒/升级、释放活跃指纹、恢复通知和 Action 生命周期事件分布在 AlertOperator、Recovery、AutoClose、TimeoutChecker、AggregationProcessor 与模型 `save()` 中；新增状态或副作用容易只覆盖部分路径。
- **模块契约与实现边界不一致**：11 个生产文件直接导入 SystemMgmt 的 User、Group、Channel 或权限工具；NATS 的 17 个 Handler 同时承担接入、统计、权限和查询。名义上的模块协作实际退化为共享数据库结构和第二套业务入口。

另外存在一个必须优先修复的可靠性缺口：notification Outbox 调用 `sync_notify` 后无条件返回；`sync_notify` 会吞掉通道异常并返回 `result=false`，Outbox 随后仍将记录标记为 `DELIVERED`。这会形成“通知失败但投递账本显示成功”的假确认。

建议继续保持模块化单体，先修复通知投递确认语义并建立统一 Alert Transition；再分离策略配置与运行 checkpoint、引入策略级 lease 和游标预算；随后建立 Alerts Application Interface 与外部 Ports。暂不需要先拆微服务或替换 Celery/NATS。

## 2. 图件

- Archify 交互式现状架构：[alerts-current.architecture.html](../diagrams/alerts-current.architecture.html)
- Archify 交互式核心数据流：[alerts-core.dataflow.html](../diagrams/alerts-core.dataflow.html)
- Archify 交互式目标架构：[alerts-target.architecture.html](../diagrams/alerts-target.architecture.html)
- Archify 可维护规格：[现状 JSON](../diagrams/alerts-current.architecture.json) · [核心数据流 JSON](../diagrams/alerts-core.dataflow.json) · [目标 JSON](../diagrams/alerts-target.architecture.json)

HTML 支持明暗主题、缩放、搜索、关系追踪、聚焦视图、演示和 PNG/SVG 等导出；不依赖 draw.io。

![Alerts 现状模块架构](../diagrams/alerts-current.architecture.light.png)

![Alerts 事件到处置核心数据流](../diagrams/alerts-core.dataflow.light.png)

![Alerts 目标模块架构](../diagrams/alerts-target.architecture.light.png)

## 3. 模块边界与事实所有权

### 3.1 Event、Alert、Incident 是三个不同层级的事实

| 数据概念 | 事实源 | Alerts 的职责 | 边界约束 |
|---|---|---|---|
| 原始观测、标准事件、恢复事件 | `Event` | 保存来源、原文、标准字段、团队、action 和 ingest identity | Event 是不可替代的接入审计事实，不应由 Alert 反推 |
| 可运营异常 | `Alert` | 保存 fingerprint、状态、责任人、维度和关联 Event | 所有活跃状态必须受统一状态机和唯一 fingerprint 约束 |
| 事故协同 | `Incident` | 关联多个 Alert，保存负责人、协作者和时间线 | Incident 不重新拥有 Event/Alert 的状态事实 |
| 策略定义 | `AlarmStrategy` 等配置表 | 保存匹配、窗口、分派、屏蔽、提醒和升级定义 | 用户配置不能继续混存检测运行 checkpoint |
| 副作用意图与执行结果 | `AlertOutbox`、`ActionExecution`、`NotifyResult` | 保存幂等键、尝试、状态和外部结果 | 业务结果失败不能被 transport 成功掩盖 |
| 用户、组织、通知通道 | SystemMgmt | Alerts 只解析 roster、范围和通道 | 应通过 Directory/Notification Port，不直连对方模型 |
| 资产与拓扑 | CMDB | 仅在接入时按授权组织丰富 Event | 同步失败应降级并可观察，不改变 Event 身份 |
| 作业脚本与执行 | JobMgmt | Action 解析目标并创建执行记录 | Job 是外部执行事实源，Alerts 保存映射、回调和终态 |

核心模型见 [models.py:29](../../../server/apps/alerts/models/models.py#L29)、[models.py:130](../../../server/apps/alerts/models/models.py#L130) 和 [models.py:227](../../../server/apps/alerts/models/models.py#L227)。

### 3.2 建议明确六个能力域

| 能力域 | 核心职责 | 当前主要落点 | 应拥有的规则/事实 |
|---|---|---|---|
| Event Intake | 来源契约、认证、标准化、幂等、丰富和屏蔽 | `common/source_adapter/`、`enrichment/`、`common/shield.py` | IngestEnvelope、来源版本、接收结果和 Event identity |
| Detection | 即时、窗口聚合、缺失检测、恢复匹配 | `aggregation/` | 策略快照、checkpoint、lease、fingerprint 和检测预算 |
| Alert Lifecycle | Alert 状态迁移与不变量 | `service/alter_operator.py`、`service/alert_lifecycle.py`、`aggregation/recovery/` | Transition、终态、生命周期事件和副作用意图 |
| Duty & Escalation | 自动分派、提醒、升级和 roster | `common/assignment.py`、`reminder_service.py`、`escalation_service.py` | 责任人快照、due time、层级和通知意图 |
| Incident Collaboration | 事故、关联告警、协作者和更新 | `views/incident.py`、`incident_operator.py` | Incident 聚合边界、时间线和权限范围 |
| Action Automation | Action 规则、目标解析、Execution 和 callback | `action/`、`views/action.py` | 执行幂等键、团队交集、远程任务映射和终态 |

HTTP、Open API、NATS、Celery 和管理命令只是 Interface Adapter，不应形成新的业务规则所有者。

## 4. 现状代码结构

### 4.1 规模与热点

不含测试和 migration，`server/apps/alerts/` 约有 **20,183 行 Python**、**170 个生产 Python 文件**；测试文件约 **112 个**。主要热点：

- `nats/nats.py`：1,318 行；
- `aggregation_processor.py`：838 行；
- `common/source_adapter/base.py`：718 行；
- `service/alter_operator.py`：638 行；
- `service/reminder_service.py`：605 行；
- `tasks/tasks.py`：481 行；
- `common/assignment.py`：478 行；
- `views/incident.py`：465 行。

代码已经出现 `aggregation / action / enrichment / extensions` 等能力目录，但主流程仍横跨 `views / nats / common / service / tasks / models`。修改“告警恢复后应触发什么”需要同时理解 RecoveryHandler、RecoveryChecker、AggregationProcessor、ReminderService、Alert.save 和通知；修改“新增来源”需要进入 718 行 Adapter 基类并理解丰富、幂等、屏蔽、即时检测与恢复分流。这说明当前目录只部分表达业务所有权。

### 4.2 接入主流程收在一个过深的 Adapter 基类

`AlertSourceAdapter.create_events` 同时完成来源转换、字段补全、丰富和结果统计，见 [base.py:206](../../../server/apps/alerts/common/source_adapter/base.py#L206)；`bulk_save_events` 负责批内去重、数据库预查询、分批写入和冲突回读，见 [base.py:480](../../../server/apps/alerts/common/source_adapter/base.py#L480)；`main` 又编排屏蔽、即时检测和恢复处理，见 [base.py:617](../../../server/apps/alerts/common/source_adapter/base.py#L617)。

这不是简单的“文件太大”，而是抽象层次混合：

```text
来源协议映射
  + Event identity / 幂等策略
  + CMDB 丰富降级
  + 屏蔽规则执行
  + 即时检测调度
  + 恢复事件路由
```

建议把来源 Adapter 限定为 `raw payload → IngestEnvelope`；接入用例统一拥有幂等、丰富、屏蔽和后续检测触发。这样新增来源不会继承全部数据库和生命周期细节。

### 4.3 NATS 已成为查询和统计的第二业务层

`nats/nats.py` 注册 17 个 Handler，前半部分包含趋势、来源、通知和数据质量统计，`receive_alert_events` 又承担可信内部接入，后半部分继续提供多种告警统计。入口的权限、时间范围、时区格式化和 ORM 聚合都在同一 1,318 行文件中，见 [nats.py:333](../../../server/apps/alerts/nats/nats.py#L333) 和 [nats.py:718](../../../server/apps/alerts/nats/nats.py#L718)。

目标不是删除 NATS，而是让 Handler 只做：

```text
可信调用上下文 → DTO 校验 → Alerts Application Query/Command → 响应映射
```

趋势和分布等统计应归入 Query Service；内部事件接入应调用和 HTTP 相同的 Event Intake 用例。

### 4.4 SystemMgmt 边界被共享模型穿透

11 个生产文件直接导入 SystemMgmt 模型或工具，覆盖 User、Group、Channel、GroupUtils 和权限 helper。例如：

- Alert Serializer 直接查询 User，见 [alert.py:13](../../../server/apps/alerts/serializers/alert.py#L13)；
- 分派/屏蔽 Serializer 直接依赖 Group、User 和 GroupUtils，见 [assignment_shield.py:8](../../../server/apps/alerts/serializers/assignment_shield.py#L8)；
- 通知格式化直接依赖 SystemMgmt User，见 [base.py:7](../../../server/apps/alerts/common/notify/base.py#L7)；
- Incident View 直接依赖 User，见 [incident.py:23](../../../server/apps/alerts/views/incident.py#L23)。

这会让 SystemMgmt schema、用户展示规则和权限工具的变化扩散到 Alerts。应建立窄接口：

```text
DirectoryPort.resolve_users(usernames, allowed_org_ids)
DirectoryPort.resolve_roster(targets, allowed_org_ids)
NotificationPort.list_channels(scope)
NotificationPort.send(command) -> DeliveryResult
```

## 5. 核心数据流与状态模型

### 5.1 事件到告警

当前主链为：

```text
HTTP / NATS / 监控源事件
  → 来源认证和团队上下文
  → 字段映射、时间/级别标准化
  → 构造 external_id、event_id、ingest_key
  → 按组织调用 CMDB 丰富（失败降级）
  → Event 批内去重 + DB 唯一约束
  → 屏蔽判定
  ├─ 即时策略：接入后同步或有界异步建警
  ├─ 周期策略：Beat 扫描窗口并聚合建警
  └─ 恢复事件：复合恢复键匹配活跃 Alert
  → ActiveAlertFingerprint 唯一租约
  → Alert
  → Lifecycle / Outbox
```

Event 唯一约束由 `source + push_source_id + ingest_key` 组成，见 [models.py:82](../../../server/apps/alerts/models/models.py#L82)；活跃 fingerprint 使用独立唯一表，见 [active_fingerprint.py:6](../../../server/apps/alerts/models/active_fingerprint.py#L6)。这是正确的两级幂等：前者处理重复接入，后者处理不同检测路径并发建警。

### 5.2 即时与周期检测的容量语义不同

即时路径缓存活跃策略并按阈值选择同步或 Celery 批量建警。周期路径由 `event_aggregation_alert` 每分钟启动；`cache.add` 获取整个 Alerts 模块唯一锁，未获取时直接跳过，见 [tasks.py:72](../../../server/apps/alerts/tasks/tasks.py#L72)。

`AggregationProcessor` 逐个串行处理所有非即时策略，单策略失败只隔离到当前策略，但轮次结束仍整体失败，见 [aggregation_processor.py:69](../../../server/apps/alerts/aggregation/processor/aggregation_processor.py#L69)。每个策略都会：

1. 按窗口查询 Event；
2. 应用匹配规则；
3. 把 QuerySet 全部转为 Python list；
4. 构造 Pandas DataFrame；
5. 注册到内存 DuckDB 并建表；
6. 执行聚合 SQL。

整窗搬运见 [connection.py:29](../../../server/apps/alerts/aggregation/engine/connection.py#L29)。这使轮次成本近似：

```text
DB 扫描与 Python 内存 ≈ Σ 每个策略的窗口候选事件
轮次延迟 ≈ Σ 每个策略的查询 + DataFrame + DuckDB + 建警时间
```

锁可以防止并发重复轮次，但不能提供扩展性、积压语义或公平性。目标应是策略级 lease + checkpoint + scan budget；慢策略不阻塞其他策略，跳过/延迟有可查询原因，worker 可按租户/策略分片。

### 5.3 策略配置与运行状态混存在一个 JSON

缺失检测把 `heartbeat_status`、`last_heartbeat_time` 和 `last_heartbeat_context` 写回 `AlarmStrategy.params`，见 [aggregation_processor.py:257](../../../server/apps/alerts/aggregation/processor/aggregation_processor.py#L257) 和 [aggregation_processor.py:517](../../../server/apps/alerts/aggregation/processor/aggregation_processor.py#L517)。这会导致：

- 每轮检测改写用户配置记录和 `updated_at`；
- 配置编辑与运行 checkpoint 竞争同一行；
- 审计无法区分用户改配置还是检测器推进状态；
- 将来按策略并行时需要更粗的行锁；
- JSON 字段不利于索引、超时扫描和容量报表。

应新增 `DetectionRuntime`：`strategy_id / generation / lease_owner / lease_until / cursor / last_heartbeat_at / status / next_due_at / last_error`。`AlarmStrategy.params` 只保存版本化配置快照。

### 5.4 Alert 生命周期是隐式状态机

人工分派、认领、转派、关闭和处理集中在 `AlertOperator`，但自动恢复、自动关闭、会话超时和缺失恢复从其他实现直接修改状态。模型 `Alert.save()` 又在检测到非活跃状态后删除 fingerprint lease，见 [models.py:201](../../../server/apps/alerts/models/models.py#L201)。

这种模型 hook 不能覆盖 QuerySet `update()`、bulk 路径或未来的新 Repository；状态迁移副作用也并不只包括释放租约，还包括停止提醒/升级、恢复通知、Action、操作日志和 Outbox。应建立唯一接口：

```text
transition(alert_id, command, actor, expected_version)
  → 锁定 Alert
  → 校验 current_state × command
  → 写 next_state + transition event
  → 释放/占用 fingerprint
  → 创建 reminder/escalation/action/notification outbox
  → commit
```

所有 HTTP、Open API、NATS、Recovery、AutoClose 和 TimeoutChecker 都调用它；禁止直接赋值 `alert.status`。

### 5.5 Outbox 框架正确，但 notification 的业务确认错误

Outbox 已具备 delivering 租约、attempt、指数退避、最大次数、stale recovery 和条件终态更新，见 [outbox.py:66](../../../server/apps/alerts/service/outbox.py#L66)。

问题在 notification adapter：`_deliver_payload` 调用 `sync_notify` 后直接返回，见 [outbox.py:36](../../../server/apps/alerts/service/outbox.py#L36)；`sync_notify` 捕获通道异常并构造 `{"result": false}`，见 [tasks.py:419](../../../server/apps/alerts/tasks/tasks.py#L419)。调用方不检查结果，`deliver_outbox_record` 会把 Outbox 标记为 `DELIVERED`。

应定义明确结果契约：

```text
DeliveryResult = delivered | retryable_failure | permanent_failure
```

- 任一可重试通道失败：抛出 typed exception，使 Outbox 回到 pending；
- 永久失败：记录失败原因并进入 dead-letter/failed；
- 批量多通道：拆为每通道/每目标独立 Outbox，避免一个成功掩盖另一个失败；
- NotifyResult 是展示与审计投影，不能代替 Outbox 终态裁决。

## 6. 结构性不合理设计与影响

| 优先级 | 架构主题 | 现状 | 维护/扩展影响 | 并发/性能/可靠性影响 |
|---|---|---|---|---|
| P0 | 通知 Outbox 假确认 | `sync_notify` 吞异常并返回失败，Outbox 仍置 delivered | 运维看到投递成功但用户未收到，补发入口失真 | 持续通道故障永久丢通知，不再重试 |
| P0 | Alert 状态迁移多入口 | 人工、恢复、关闭、超时和缺失检测直接改状态 | 新状态/副作用需要修改多条路径，容易行为漂移 | fingerprint、提醒、升级、通知和 Action 可能不一致 |
| P0 | 全局聚合轮次 | 一个缓存锁串行全部周期策略，重叠调度直接跳过 | 新策略线性放大整轮维护与排障成本 | 慢策略造成全局延迟，缺少 backlog、lease 和公平性 |
| P0 | 每策略整窗内存聚合 | QuerySet → list → Pandas → DuckDB，策略间重复扫描 | 策略规则与执行引擎紧耦合，难替换查询计划 | 内存和 DB I/O 近似 `S × E`，worker 有 OOM/长占用风险 |
| P1 | 配置与运行态混存 | heartbeat runtime 写回 `AlarmStrategy.params` | 配置审计、版本和迁移语义不清 | 配置编辑与 detector 竞争同一行，难分片并行 |
| P1 | SystemMgmt 模型直连 | 11 个生产文件直接导入用户、组织、通道和工具 | 对方 schema/权限重构扩散到 Alerts | 跨模块查询预算、缓存和故障降级无法统一 |
| P1 | NATS 形成第二业务层 | 1,318 行、17 Handler 混合接入、权限、统计和 ORM | HTTP/NATS 契约和授权语义容易漂移 | 重统计查询与接入共享 Handler 资源，缺少隔离 |
| P1 | 周期任务吞异常 | reminder/escalation 捕获顶层异常并返回 error dict | Celery 任务状态显示成功，监控需解析业务返回 | 调度失败不进入任务重试，故障容易静默 |
| P1 | 接入基类职责过深 | 718 行基类同时拥有映射、幂等、丰富、屏蔽、检测和恢复 | 新来源需要理解全部内核，测试替身宽 | 同步接入延迟包含 CMDB 与多条业务规则 |
| P2 | 技术目录仍压平能力 | 生命周期、Duty、Incident、Action 跨 views/service/common/tasks | 能力所有权和依赖方向不清 | 批次、锁、重试和错误分类难复用 |

## 7. 并发与容量模型

### 7.1 检测执行应有策略级资源预算

每个策略至少需要：

```text
generation / owner / lease_until / cursor / window_end
max_events / max_groups / max_runtime_ms / memory budget
next_due_at / lag_seconds / last_success_at / last_error
```

执行计划应冻结 `window_end`，按稳定游标分批读取；达到事件、分组、时间或内存预算后保存 checkpoint 并续跑。不能用“加长全局锁超时”解决容量问题。

### 7.2 Detection 队列与运营队列必须隔离

建议至少划分：

| 队列 | 工作负载 | 预算重点 |
|---|---|---|
| `alerts.ingest` | 大批事件接入后的有界异步工作 | 单批事件数、payload 字节、租户限流 |
| `alerts.detect.instant` | 即时策略异步建警 | 低延迟、短任务、fingerprint 冲突率 |
| `alerts.detect.window` | 聚合与缺失检测 | 策略 lease、内存、运行时、分片公平性 |
| `alerts.lifecycle` | 分派、提醒、升级和自动关闭 | due-time 延迟、行锁、批次、stale recovery |
| `alerts.delivery` | notification/action Outbox | 不可被聚合任务饿死，独立并发和重试 |

### 7.3 接入同步路径必须保持有界

当前 Event 分批 100 写入、丰富 key 最多 500，是正确基础。后续每个来源还必须声明：最大事件数、最大单事件/批次字节、最大标签/丰富深度、CMDB 调用超时、接入总时限和部分失败 ACK。同步请求内不能等待无界检测、通知或作业执行。

### 7.4 查询和统计要独立预算

趋势、分布、TopN 和数据质量统计集中在 NATS 文件。应统一：最大时间跨度、最大分组数、是否允许 count、稳定时区、缓存 TTL、慢查询日志和租户并发。高成本统计不能与内部事件接入共享同一 worker/连接预算。

## 8. 目标代码结构

```text
server/apps/alerts/
├── adapters/
│   ├── inbound/{http,open_api,nats,celery}/
│   └── outbound/{cmdb,system_directory,notification,job}/
├── application/
│   ├── ingest_commands.py
│   ├── alert_commands.py
│   ├── incident_commands.py
│   └── queries.py
├── capabilities/
│   ├── event_intake/
│   ├── detection/
│   ├── alert_lifecycle/
│   ├── duty_escalation/
│   ├── incident_collaboration/
│   └── action_automation/
├── ports/
│   ├── directory.py
│   ├── enrichment.py
│   ├── notification.py
│   └── job_execution.py
└── operational/
    ├── leases.py
    ├── checkpoints.py
    ├── outbox.py
    └── delivery_result.py
```

迁移顺序：先增加 Application Interface 并让旧入口委托；再集中 Alert Transition 和通知确认语义；随后分离 DetectionRuntime 与策略配置；最后移动目录、收窄 Ports 和替换全局聚合轮次。不要一次性重写整个 Alerts 模块。

## 9. 分阶段优化计划

### 近期 P0

1. 修复 notification Outbox 结果契约：失败必须重试或进入 failed/dead-letter，按通道拆分投递粒度。
2. 建立 `AlertTransitionService`，统一人工操作、恢复、自动关闭、会话超时和缺失恢复。
3. 禁止新增直接 `alert.status =` 和 QuerySet 状态更新；增加状态机 contract test。
4. 为全局聚合轮次补齐 lag、锁跳过、策略耗时、窗口事件数、DataFrame 行数和峰值内存指标。
5. 为接入、窗口检测、生命周期和 delivery 配置独立 Celery 队列与资源上限。
6. reminder/escalation 顶层异常必须反映为 Celery failure 或显式可重试结果。

完成标准：通知失败不会被标为 delivered；同一状态命令从任意入口产生相同终态和副作用；能量化哪个策略造成聚合延迟；delivery 不被聚合任务饿死。

### 中期 P1

1. 建立 `Alerts Application Interface`，HTTP、Open API、NATS 和 Celery 只做协议适配。
2. 把 `AlarmStrategy.params` 中运行字段迁移到 `DetectionRuntime`，引入 generation、lease 和 checkpoint。
3. 用策略级调度替代全局单例轮次，增加事件数、分组数、内存和运行时预算。
4. 拆分 Event Intake：Source Adapter 只输出 Envelope，接入用例拥有幂等、丰富、屏蔽和路由。
5. 抽取 Directory、Enrichment、Notification 和 Job Port，移除 SystemMgmt 模型直连。
6. 把 NATS 统计迁移到 Query Service，并增加时间范围、缓存和查询预算。

### 长期 P2

1. 按能力目录迁移并增加依赖规则测试，禁止 capability 反向依赖 inbound adapter。
2. 评估使用数据库原生聚合、增量物化或独立流处理替换“每策略 Pandas + DuckDB”，但先用真实容量数据决策。
3. 只有当 Detection 或 Delivery 形成独立扩缩容、故障和发布边界时，再评估物理服务拆分。

## 10. 开发提醒

1. Event、Alert、Incident 是不同事实层，不能为了页面方便互相复制状态所有权。
2. 新来源只负责映射到版本化 IngestEnvelope；不要复制幂等、屏蔽、恢复或建警流程。
3. `external_id` 是业务关联键，`event_id` 是记录 ID，`ingest_key` 是接入幂等键，三者不可混用。
4. 所有 Alert 状态变化必须调用统一 Transition；直接赋值状态会绕过 fingerprint、提醒、升级和副作用约束。
5. `transaction.on_commit` 只保证“提交后尝试调度”，不能替代持久化 Outbox。
6. Outbox 只有在业务副作用明确成功后才能 delivered；异常被吞或返回 `result=false` 都不是成功。
7. 新周期任务必须声明 lease、deadline、批次、游标、重试、stale recovery 和 lag 指标。
8. 不要在单个全局锁内串行新增策略类型；新检测器必须有策略级预算和 checkpoint。
9. 用户、组织、通知通道和资产查询必须通过 Port，并携带服务端计算的授权组织范围。
10. NATS payload 不能决定权限范围；调用方身份来自可信传输上下文。
11. 新 JSON 配置必须有 schema version 和上限；运行状态、due time、lease 和查询条件使用显式字段。
12. 日志不能记录完整事件正文、通知正文、secret 或大 payload；记录稳定 ID、计数、耗时和错误类别。

## 11. 验证

三份 Archify 规格均以 `showcase` 质量档通过 9 项结构校验，代码证据引用已验证。HTML 在 1440×900、1600×1000、1920×1080 和 2048×1320 视口下无横向/纵向溢出，并人工检查明暗主题。

后续应补充：Alert 状态机 contract test、notification Outbox 失败/部分成功测试、策略 lease 与 stale recovery 测试、窗口容量测试、接入批次与 payload 上限测试，以及禁止能力模块直接导入 SystemMgmt 模型的架构测试。


## 告警业务链路补充

以下合并原模块内架构文档的数据关系、状态机和业务流程，原文未记录独立版本。短代码路径均相对于 `server/apps/alerts/`。与上文旧报告冲突时，以当前代码及测试为准。

### 4. 核心数据模型及关系

```mermaid
erDiagram
    AlertSource ||--o{ Event : produces
    AlarmStrategy ||--o{ Alert : generates
    Event }o--o{ Alert : aggregated_into
    Alert }o--o{ Incident : grouped_into
    Alert ||--o{ ReminderTask : schedules
    Alert ||--o{ EscalationRecord : escalates
    Alert ||--o{ ActionExecution : triggers
    ActionRule ||--o{ ActionExecution : defines
    Alert ||--o| ActiveAlertFingerprint : owns
    AlertOutbox }o--|| Alert : references_by_payload
    AlertOutbox ||--o{ AlertNotificationDelivery : materializes

    Event {
        bigint id PK
        string event_id
        string external_id
        string source_id
        string push_source_id
        json team
        string action
        string status
        datetime start_time
    }

    Alert {
        bigint id PK
        string alert_id
        string fingerprint
        json team
        string status
        string level
        json operator
        datetime created_at
    }

    Incident {
        bigint id PK
        string incident_id
        json team
        string status
        string level
    }

    AlertOutbox {
        bigint id PK
        string kind
        string idempotency_key UK
        string status
        int attempts
        datetime next_retry_at
        json payload
    }

    AlertNotificationDelivery {
        bigint id PK
        bigint outbox_id FK
        int position
        string delivery_key UK
        string channel_type
        string channel_id
        string status
        int attempts
        datetime next_retry_at
    }
```

#### 4.1 Alert 状态机

```mermaid
stateDiagram-v2
    [*] --> unassigned: 告警生成
    unassigned --> pending: 自动或手动分派
    pending --> processing: 认领 / 开始处理
    processing --> resolved: 处理完成
    pending --> resolved: 直接处理
    unassigned --> closed: 手动关闭
    pending --> closed: 手动关闭
    processing --> closed: 手动关闭
    unassigned --> auto_close: 自动关闭
    pending --> auto_close: 自动关闭
    processing --> auto_close: 自动关闭
    unassigned --> auto_recovery: 恢复事件
    pending --> auto_recovery: 恢复事件
    processing --> auto_recovery: 恢复事件
    resolved --> [*]
    closed --> [*]
    auto_close --> [*]
    auto_recovery --> [*]
```

进入 `resolved`、`closed`、`auto_close` 或 `auto_recovery` 等非活跃状态后，告警释放活跃指纹租约，后续同一指纹可以重新形成新告警。

### 5. 告警接入与生成主流程

```mermaid
flowchart TD
    START(["HTTP / NATS 接收事件"]) --> SOURCE{"告警源存在且认证通过?"}
    SOURCE -- 否 --> REJECT["拒绝请求并返回错误"]
    SOURCE -- 是 --> NORMALIZE["Adapter 字段映射、时间和级别标准化"]
    NORMALIZE --> VALIDATE{"必填字段与格式有效?"}
    VALIDATE -- 否 --> SKIP["计入 skipped / errored"]
    VALIDATE -- 是 --> EXTERNAL["生成或解析 external_id、event_id"]
    EXTERNAL --> ENRICH["按事件 team 调用 CMDB 丰富"]
    ENRICH --> SAVE["幂等写入 Event"]
    SAVE --> SHIELD{"命中屏蔽规则?"}
    SHIELD -- 是 --> SHIELDED["Event 标记 SHIELD，不进入建警"]
    SHIELD -- 否 --> RECOVERY{"是否恢复事件?"}
    RECOVERY -- 是 --> RECOVERY_FLOW["进入恢复匹配流程"]
    RECOVERY -- 否 --> INSTANT{"命中即时策略?"}
    INSTANT -- 是 --> BUILD_INSTANT["即时创建 Alert"]
    INSTANT -- 否 --> WAIT_AGG["等待 Celery Beat 周期聚合"]
    WAIT_AGG --> MATCH_STRATEGY["匹配降噪 / 缺失检测策略"]
    MATCH_STRATEGY --> BUILD_AGG["聚合或合成 Alert"]
    BUILD_INSTANT & BUILD_AGG --> CLAIM{"成功占用活跃 fingerprint?"}
    CLAIM -- 否 --> DEDUP["复用或跳过已有活跃告警"]
    CLAIM -- 是 --> ALERT["写入 Alert 并关联 Event"]
    ALERT --> LIFECYCLE["分发 created 生命周期事件"]
    LIFECYCLE --> OUTBOX["记录自动分派与 Action outbox"]
    OUTBOX --> RESULT["返回 received / accepted / skipped / errored"]
    SKIP --> RESULT
    SHIELDED --> RESULT
```

#### 5.1 接入结果契约

- 全部接受：HTTP `200`，NATS `result=true`。
- 部分接受：HTTP `207`，响应携带接受、跳过和错误数量。
- 全部拒绝：HTTP `422`，NATS `result=false`。
- 接入层返回实际处理结果，不以输入数组长度冒充成功写入数量。

### 6. 即时告警、周期聚合与缺失检测

```mermaid
flowchart LR
    EVENT[("未屏蔽 Event")] --> ROUTE{"策略类型"}

    ROUTE -->|instant| CACHE["加载即时策略缓存"]
    CACHE --> MATCH1["规则匹配"]
    MATCH1 --> BATCH["同步或有界异步批量建警"]

    ROUTE -->|smart_denoise| BEAT["Celery Beat 聚合任务"]
    BEAT --> LOCK["聚合任务互斥锁"]
    LOCK --> WINDOW["按时间窗口查询候选事件"]
    WINDOW --> MATCH2["策略匹配与 group_by 聚合"]
    MATCH2 --> BUILD["AlertBuilder 创建或更新告警"]

    ROUTE -->|missing_detection| HEARTBEAT["检查心跳 / cron / 宽限期"]
    HEARTBEAT --> MISSING{"超过 deadline 且仍缺失?"}
    MISSING -- 是 --> SYNTHETIC["SyntheticAlertBuilder 创建合成告警"]
    MISSING -- 否 --> KEEP["更新运行时状态"]

    BATCH & BUILD & SYNTHETIC --> LEASE["ActiveAlertFingerprint 数据库唯一租约"]
    LEASE --> CREATED["Alert created"]
    CREATED --> SIDE_EFFECT["统一生命周期副作用"]
```

三条建警入口共享相同约束：

- 使用数据库唯一活跃指纹租约避免周期任务、即时任务或重试并发重复建警。
- 创建成功后统一触发 `created` Action 和自动分派，不允许入口各自遗漏生命周期钩子。
- Celery 核心任务异常继续向上抛出，使任务保持失败状态并可被监控或重试。

### 7. 恢复与自动关闭流程

```mermaid
flowchart TD
    RECOVERY_EVENT[("恢复 Event")] --> KEY["构造复合恢复键\nsource_id + push_source_id + external_id + team"]
    KEY --> FIND["查找同租户同来源的活跃 Event / Alert"]
    FIND --> UNIQUE{"匹配是否唯一且有效?"}
    UNIQUE -- 否 --> IGNORE["记录无法匹配或歧义，不跨来源恢复"]
    UNIQUE -- 是 --> LINK["关联恢复 Event"]
    LINK --> UPDATE["Alert 状态改为 auto_recovery"]
    UPDATE --> RELEASE["释放活跃 fingerprint 租约"]
    RELEASE --> STOP["停止提醒与升级"]
    STOP --> DONE["恢复流程结束"]

    TIMER(["Celery Beat"]) --> AUTOCLOSE["按主键游标分批扫描活跃告警"]
    AUTOCLOSE --> EXPIRED{"达到自动关闭条件?"}
    EXPIRED -- 是 --> CLOSE["状态改为 auto_close"]
    EXPIRED -- 否 --> NEXT["进入下一批"]
    CLOSE --> RELEASE

    TIMER --> SESSION["分批扫描 observing 会话告警"]
    SESSION --> TIMEOUT{"session_end_time 已到?"}
    TIMEOUT -- 是 --> CONFIRM["确认告警并触发分派"]
    TIMEOUT -- 否 --> NEXT
```

恢复匹配禁止仅按 `external_id` 跨全局查询，以免同一外部标识在不同来源或团队之间串写状态。

### 8. 告警分派、通知、提醒与升级

```mermaid
flowchart TD
    CREATED[("新建 Alert")] --> ASSIGN_INTENT["记录 auto_assignment outbox"]
    ASSIGN_INTENT --> WORKER["Outbox Worker"]
    WORKER --> RULE["匹配自动分派规则"]
    RULE --> FOUND{"找到有效责任人?"}
    FOUND -- 是 --> ASSIGN["写 operator，状态变为 pending"]
    FOUND -- 否 --> UNASSIGNED["保持 unassigned"]
    ASSIGN --> ASSIGNED_ACTION["触发 assigned 生命周期 Action"]
    ASSIGN --> NOTICE["构造分派通知"]
    NOTICE --> NOTIFY_OUTBOX["记录 notification outbox"]

    ASSIGN --> REMINDER["创建或更新 ReminderTask"]
    REMINDER --> DUE{"到达 next_reminder_time?"}
    DUE -- 是 --> REMINDER_OUTBOX["事务内记录 reminder notification outbox\n并推进提醒次数与下次时间"]
    DUE -- 否 --> WAIT["等待下一轮 Beat"]

    ASSIGN --> ESCALATION["创建升级状态"]
    ESCALATION --> ESC_DUE{"达到当前升级层级时限?"}
    ESC_DUE -- 是 --> ESC_OUTBOX["事务内记录 escalation notification outbox\n并推进层级"]
    ESC_DUE -- 否 --> WAIT

    NOTIFY_OUTBOX & REMINDER_OUTBOX & ESC_OUTBOX --> DELIVER["System Management 消息通道"]
    DELIVER --> CHANNEL["邮件 / 短信 / 企微 / 飞书等"]
```

#### 8.1 Outbox 可靠投递

```mermaid
stateDiagram-v2
    [*] --> pending: 业务事务内创建
    pending --> delivering: Worker 条件抢占
    delivering --> delivered: 外部副作用成功
    delivering --> pending: 失败且可重试
    delivering --> failed: 达到最大尝试次数
    pending --> delivering: Beat 重扫 next_retry_at
    delivering --> pending: delivering 租约超时恢复
    delivered --> [*]
    failed --> [*]
```

Outbox 保证数据库业务状态和待执行副作用同时提交。Broker 首次入队失败时记录仍保持 `pending`，周期扫描会继续投递。`idempotency_key` 防止提醒、升级、动作和自动分派因重复请求产生重复副作用。

通知类型的父 Outbox 只负责把不可变的多渠道 payload 原子物化为 `AlertNotificationDelivery`，随后标记交接完成。每个渠道独立领取、退避和终态确认；成功渠道不会因其他渠道失败而重复发送。渠道任务使用 `claim_token` 防止过期 Worker 覆盖新租约结果，周期任务会重投到期 `pending` 和过期 `delivering`。代码回滚时父 Outbox 保持已交接，未完成渠道意图留在数据库等待恢复新 Worker，不会被旧 Worker 整批重发。

### 9. Action 自动处置完整链路

```mermaid
sequenceDiagram
    participant Lifecycle as Alert Lifecycle
    participant Outbox as AlertOutbox
    participant Engine as ActionEngine
    participant Rule as ActionRule
    participant Resolver as TargetResolver
    participant Job as Job Management
    participant Callback as Action Callback API
    participant Execution as ActionExecution

    Lifecycle->>Outbox: 记录 action(alert_id, event_name)
    Outbox->>Engine: 投递生命周期动作
    Engine->>Rule: 按事件类型、告警字段和 team 匹配规则
    Rule-->>Engine: 返回匹配规则
    Engine->>Execution: 以幂等键创建 running 记录
    Engine->>Resolver: 计算 alert.team 与 rule.team 的有效交集
    Resolver->>Job: 按有效团队读取脚本并解析目标
    Job-->>Engine: 返回 job_task_id 或业务失败
    Engine->>Execution: 更新 running / config_error / failed
    Job->>Callback: 签名 callback(job_task_id, status, result)
    Callback->>Execution: 幂等更新 success / failed
    Callback-->>Job: 返回稳定 callback 响应
```

关键约束：

- 当前已接入 Action 的生命周期事件包括 `created`、`assigned`、`acknowledged`、`reassigned`、`closed` 和 `resolved`。人工关闭与超时自动关闭派发 `closed`；人工标记已处理与自动恢复派发 `resolved`。
- 自动触发使用稳定幂等键，同一规则、告警和已接入 Action 的生命周期事件只产生一次执行。
- 手工触发要求调用方提供幂等键，网络重试不会重复执行远程作业。
- 脚本查询、目标解析和作业下发统一使用 `alert.team ∩ rule.team`，禁止通过多团队规则扩大执行范围。
- Job 回调需要签名校验，重复 callback 不产生重复状态副作用。
- 业务失败必须反映到 `ActionExecution` 和 API 返回值，Celery 不把异常任务标记为成功。

### 10. Incident 事故协同流程

```mermaid
flowchart TD
    ALERTS[("当前团队可见 Alert")] --> CREATE["创建 Incident"]
    CREATE --> VALIDATE["校验全部 Alert 均在当前授权范围"]
    VALIDATE --> INCIDENT[("Incident")]
    INCIDENT --> ADD["追加关联告警"]
    INCIDENT --> REMOVE["移除关联告警"]
    INCIDENT --> UPDATE["更新事故状态、级别和负责人"]
    ADD & REMOVE & UPDATE --> REVALIDATE["重新执行同一租户权限校验"]
    REVALIDATE --> AUDIT["记录操作日志"]
```

list、detail、create、update、add-alert 和 remove-alert 使用一致的团队范围。未授权告警 ID 不会被用于查询或回显标题，避免通过错误响应枚举跨团队敏感信息。

### 11. 权限、事务和资源边界

#### 11.1 租户与权限

- HTTP 请求从当前团队 Cookie 和用户组织树计算查询范围。
- NATS/RPC 从显式 `user_info`、团队和权限规则计算范围；缺少组织或授权上下文时 fail closed。
- JSON `team` 成员查询通过统一跨数据库 helper 实现，兼容支持 JSON contains 的数据库和 SQLite fallback。
- Alert、Event、Incident、ActionRule、ActionExecution、EnrichmentRule 及统计接口使用相同范围语义。

#### 11.2 事务与幂等

- 告警状态更新与 outbox 创建处于同一数据库事务。
- AlertOutbox、AlertNotificationDelivery、ActionExecution 和 ActiveAlertFingerprint 使用数据库唯一约束裁决并发。
- 提醒次数、升级层级和对应通知意图在同一事务内推进，避免状态已更新但通知永久丢失。
- 恢复、关闭和自动恢复终态统一释放活跃指纹租约。

#### 11.3 资源边界

- 自动关闭和会话超时使用主键游标分批扫描，不一次性加载全部告警。
- 即时告警和自动分派按配置阈值或固定批次处理。
- Outbox 与渠道级通知投递设置最大尝试次数、指数退避、重试时间和 delivering 超时恢复。
- 接入结果和日志记录统计及标识，不记录完整敏感事件正文、凭据或大 payload。

### 12. 可观测性与排障入口

| 排障目标 | 主要标识或数据 |
| --- | --- |
| 接入是否丢事件 | `received`、`accepted`、`skipped`、`errored`、`source_id` |
| Event 是否形成 Alert | `event_id`、`external_id`、策略 ID、fingerprint |
| 是否发生重复建警 | `ActiveAlertFingerprint.fingerprint`、关联 Alert |
| 自动分派停在哪一步 | Alert 状态、operator、auto_assignment outbox 状态 |
| 通知是否投递 | AlertOutbox 交接状态；AlertNotificationDelivery 的 channel、status、attempts、next_retry_at、last_error |
| 自动处置是否执行 | ActionExecution idempotency_key、status、job_task_id |
| 恢复为何未生效 | source_id、push_source_id、external_id、team 复合键 |
| 定时任务是否失败 | Celery 任务状态、异常日志、扫描批次和游标 |

### 13. 关键代码导航

- 接入入口：`views/receiver.py`、`nats/nats.py`
- 来源适配：`common/source_adapter/base.py`
- 即时告警：`aggregation/processor/instant_dispatcher.py`
- 周期聚合：`aggregation/processor/aggregation_processor.py`
- 告警构建：`aggregation/builder/alert_builder.py`
- 缺失检测：`aggregation/builder/synthetic_alert_builder.py`
- 恢复处理：`aggregation/recovery/recovery_handler.py`
- 生命周期：`service/alert_lifecycle.py`
- 活跃指纹：`service/active_fingerprint.py`
- 自动分派：`common/assignment.py`
- 通知：`common/notify/dispatcher.py`
- 提醒和升级：`service/reminder_service.py`、`service/escalation_service.py`
- 可靠投递：`service/outbox.py`
- 自动处置：`action/engine.py`、`action/handlers/job.py`
- 权限范围：`utils/permission_scope.py`
- 定时任务：`tasks/tasks.py`

</details>
