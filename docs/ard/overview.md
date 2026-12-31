# BK-Lite 总体架构

下列五条路径和[模块索引](README.md#模块)中的 21 个模块按 `0d906e18` 核对。专题文档与历史图件保留各自基线。源码入口和直接静态依赖见[代码索引](code-index.md)。

[平台调用](#平台调用路径) · [资源与执行](#资源与执行路径) · [观测与告警](#观测数据与告警) · [智能应用与编排](#智能应用与业务编排) · [客户端与部署](#客户端采集端与部署)

## 运行边界

[应用装配](../../server/config/components/app.py) 从 app 目录发现 Django 应用。[根路由](../../server/urls.py) 为已安装应用加载 `urls.py`，挂载到 `/api/v1/<app>/`，OpenAPI 网关单独挂载到 `/openapi/v1/`。应用是否启用取决于部署配置，不应从目录存在推断。

## 平台调用路径

| 要确认的行为 | 从哪里追踪 |
|---|---|
| 请求能否到达业务视图 | [平台入口](modules/platform-core.md)区分普通应用路由、网关和探针。登录信息读取控制台布局时，还会访问 ConsoleMgmt 的账号偏好。 |
| 登录成功后能查看哪些资源 | [认证与权限](modules/system-mgmt.md)区分身份校验、菜单权限和组织数据范围。普通接口和网关构造调用身份的方式不同。 |
| 跨模块调用是否需要消息代理 | [RPC 与 NATS](modules/rpc.md)按客户端实现区分。`SystemMgmt` 客户端直接调本地函数，CMDB 模型查询默认等待 NATS 回复，也能切换为本地调用。 |
| 周期任务为何已投递却未执行 | [Celery](modules/celery-runtime.md)分别核对调度、队列、订阅和任务注册。报表扫描和渲染由不同队列承接。 |

```mermaid
flowchart TB
    Web[Web 控制台] --> HTTP[Django HTTP 路由]
    External[外部调用] --> Gateway[OpenAPI 网关]
    HTTP --> Apps[业务应用]
    Gateway --> Apps
    Celery[Celery 任务和周期调度] --> Apps
    NATS[NATS 监听器] --> Apps
    Apps --> Models[模块数据模型与存储适配]
    Apps --> RPC[业务客户端]
    RPC --> Local[AppClient 本地函数]
    RPC --> Remote[RpcClient 远程请求]
    Remote --> Broker[NATS 消息代理]
    Broker --> NATS
```

本图只表达代码分层，不承诺进程启动顺序、事务原子性或网络连接已就绪。启动顺序以 [Server 启动依赖](../operations/server-startup-dependencies.md) 为准。

## 资源与执行路径

同一台主机可以同时是资产、受管节点、作业目标和补丁目标。排查时先确认手里的 ID 属于哪个模块。下图以已安装 Sidecar 的节点为例，手工目标也可以单独登记。

```mermaid
flowchart TD
    H["Sidecar 心跳"] --> N["节点管理 Node"]
    N -->|联动推送或 CMDB 拉取| C["CMDB 主机实例"]
    N -->|选择节点| J["作业执行 JobExecution"]
    N -->|纳入补丁管理| P["补丁主机 PatchTarget"]
    M["作业库手动目标"] --> J
    T["手工补丁主机"] --> P
    P --> B["基线评估与补丁治理"]
    J --> E["节点或区域执行器"]
    B --> E
```

| 要确认的行为 | 先查什么 |
|---|---|
| CMDB 中的主机能否直接用于执行 | [主机实例](modules/cmdb.md#节点同步和作业目标)对外使用 `inst_uuid`。节点主动推送和 CMDB 拉取可能向 `Node.cmdb_id` 写入不同格式的值。执行时按目标来源取节点 ID 或所在模块的目标 ID。 |
| 安装完成后采集器是否已运行 | [安装明细](modules/node-mgmt.md#远程安装如何确认节点连通)记录引导和连通结果。配置与动作通过心跳下发，执行结果要看[后续上报](modules/node-mgmt.md#心跳如何交付配置和动作)。 |
| 脚本提交成功后在哪里看结果 | [作业执行记录](modules/job-mgmt.md#选择执行目标)保存目标快照。未结束时可查看实时输出，结束后按执行 ID 查询逐目标结果。 |
| 补丁安装是否创建一条作业 | [补丁管理](modules/patch-mgmt.md#主机命令发往哪里)自行派发任务并调用执行器。按治理任务和主机明细追踪安装、重启及验证结果。 |

## 观测数据与告警

排查“看得到异常，为什么没有通知”时，分别查原始数据、来源告警、中心事件和逐渠道投递。四个来源各自保存告警和生命周期，系统管理按[渠道能力](../../server/apps/system_mgmt/nats/channels.py#L232)区分普通通知和事件副本。设计依据见 [ADR 0004](../adr/0004-apps-own-alert-lifecycles.md)。

```mermaid
flowchart TD
    M["Monitor 指标"] --> P["各来源独立评估策略并保存告警"]
    L["Log 日志"] --> P
    A["APM 服务遥测"] --> P
    R["RUM 浏览器事件"] --> P
    P --> S["系统管理按配置投递"]
    S -->|普通渠道| U["人员或外部系统"]
    S -->|事件副本渠道| E["告警中心 Event"]
    X["外部告警源"] -->|HTTP| E
    E -->|通过屏蔽检查并命中策略| C["中心告警 Alert"]
    C --> N["分派、动作和通知"]
    C -->|人工关联| I["事故 Incident"]
    C -.->|按需回写关闭| W["Monitor 或 Log 的来源告警"]
```

| 遇到的现象 | 从哪里查 |
|---|---|
| 主机已接入，看板却没有曲线 | [Monitor](modules/monitor.md#看板查询如何限定实例范围)区分已登记的实例、当前可查范围和实际指标样本。 |
| 能搜到日志，策略却没有生成告警 | [Log](modules/log.md#策略如何计算指标和生成告警)对照采集配置、查询条件、策略扫描窗口和本地告警记录。 |
| 服务可见，某段时间的性能指标却为空 | [APM](modules/apm.md#组织权限与查询来源)核对服务归属、查询的数据源和聚合窗口，再用 Trace 明细核实请求。 |
| 会话里有请求，却不能跳转到 Trace | [RUM](modules/rum.md#会话和-trace-的关联)先核实浏览器采样和追踪头传播，再核对 APM 访问范围。回放有独立的采样和授权。 |
| 中心已接收事件，用户仍未收到消息 | [Alerts](modules/alerts.md#通知结果动作与事故)先查是否建警及分派，再查逐渠道结果。通知父记录完成时，渠道可能仍在重试。 |

通过控制台或开放接口关闭中心告警时，[关闭操作](../../server/apps/alerts/service/alter_operator.py#L515)默认在事务提交后派发回写任务，显式传入 `close_source=false` 可以跳过。[回写任务](../../server/apps/alerts/service/source_close_hook.py#L23)只从关联的 [Monitor 和 Log 的 NATS 产生事件](../../server/apps/alerts/service/source_targets.py#L25)提取来源与 `external_id`，据此找到原告警。中心状态、来源状态和回写结果需要分别核对。

## 智能应用与业务编排

编排中心按已发布的流程版本执行。OpsPilot 可以单独受理会话，也能作为流程中的一个执行单元。下图展示可选调用，实际可用工具取决于智能体配置、调用身份和业务授权。

```mermaid
flowchart TD
    F["工作流触发"] --> W["Workflow 执行记录与版本快照"]
    W --> C["Conductor 调度"]
    C --> A["Worker 执行智能体原子"]
    A --> P["OpsPilot 智能体节点"]
    U["平台会话"] --> Q["OpsPilot 后台轮次"]
    Q --> T["模型与获准工具"]
    P --> T
    T -->|时序预测| M["MLOps 模型服务"]
    T -->|画布工具| O["运营分析画布与数据源"]
    R["报表订阅到期"] --> E["报表执行与快照"]
    E -->|受限取数| O
    E --> D["PDF 渲染与投递"]
```

[智能体原子](../../server/apps/workflow/services/opspilot_atoms.py#L133)按组织解析智能体，调用 OpsPilot 的 `AgentNode`。流程执行 ID 和平台会话轮次 ID 分别由各自入口创建。工具调用也有自己的边界，[时序预测](../../server/apps/opspilot/metis/llm/tools/mlops/predict.py#L194)向已有模型服务请求结果，[画布工具](../../server/apps/opspilot/metis/llm/tools/ops_analysis_dashboard/__init__.py#L178)附带内部签名，按配置选择本地或远程调用。

| 要确认的行为 | 从哪里查 |
|---|---|
| 关闭聊天窗口后是否继续运行 | [OpsPilot](modules/opspilot.md#后台轮次何时结束)按执行 ID 查运行状态、事件游标和消息保存回执。 |
| 启动流程没收到引擎响应，能否重发 | [工作流](modules/workflow.md#启动回执丢失后如何找到原执行)先用关联 ID 核实引擎实例，再判断本地记录应如何推进。 |
| 训练成功是否意味着可以预测 | [MLOps](modules/mlops.md#模型服务与预测)分开检查实验、模型版本、服务绑定和运行环境。 |
| 分享能看画布，报表却没有送达 | [运营分析](modules/operation-analysis.md#订阅如何生成一份报告)按执行记录核对创建者权限、快照、PDF 和投递结果。分享访问使用另一套会话。 |

## 客户端、采集端与部署

从客户端到 Server 的路径取决于部署方式。请求进入业务模块后，采集、远程执行和模型服务各有独立的处理路径。每个部署环境启用的应用、执行器和外部服务可能不同。

```mermaid
flowchart TD
    W["Web 控制台与平台对话"] --> P["Next.js 代理"]
    P --> A["Server 应用接口"]
    M["移动端 H5 或 Tauri"] --> V["移动端访问的代理入口"]
    V --> A
    N["Sidecar 心跳"] --> B["节点管理"]
    B -->|配置与动作| N
    A --> B
    A --> C["CMDB 采集任务"]
    C --> S["Stargazer 与采集插件"]
    S -->|指定回调| R["NATS 回调接收方"]
    S -->|指标| J["JetStream 指标流"]
    A --> E["作业与补丁任务"]
    E --> X["按目标选择主机或区域执行器"]
    A --> L["MLOps"]
    L --> D["Webhookd"]
    D --> K["训练容器或模型服务"]
```

| 要确认的行为 | 需要哪些证据 |
|---|---|
| 页面关了，对话还在执行吗 | [客户端](modules/frontend.md#右侧对话如何持续更新)区分按游标读后台轮次和直接读取 SSE。平台后台任务需核对服务端终态。 |
| 采集或脚本请求已受理，能否拿到结果 | [采集与执行端](modules/agents.md)分别检查轮次租约、消息确认、逐目标结果和回调状态。采集配置来源见[节点心跳](modules/node-mgmt.md#心跳如何交付配置和动作)。 |
| 训练结束后为什么查不到新模型 | [算法服务](modules/algorithms.md#如何确认模型已上线)区分运行产物、注册版本、启动实例和就绪检查。 |
| HTTP 探针通过后异步任务仍无结果 | [部署与启动](modules/infra-deployment.md#进程可用与业务就绪分别看什么)分别检查数据库和缓存、NATS 订阅、任务注册以及队列消费者。 |

## 事实所有权

CMDB 管理资产模型、实例和关系。NodeMgmt 维护节点与采集配置。JobMgmt 和 PatchMgmt 分别保存作业和补丁治理的执行结果。Monitor、Log、APM、RUM 各自管理观测配置、策略和来源告警，Alerts 处理统一事件、告警与事故。SystemMgmt 管理身份和组织，OpsPilot 管理智能体及知识上下文，Workflow 管理工作流定义与执行记录，MLOps 管理模型训练与服务，OperationAnalysis 管理数据源、画布和报表。对应模型、入口和历史数据流见 [模块索引](README.md#模块)。

`base` 提供 Django 用户模型，`core` 装配请求身份，`system_mgmt` 管理账号、组织与授权，`console_mgmt` 保存偏好。RPC 客户端、NATS 监听器和 Celery 工作进程负责调用或执行，业务数据归属仍由各模块的实现决定。

## 证据的适用范围

[历史总体图](diagrams/server-overall.architecture.html) 保留原 revision 的结构分析。[旧分析记录](analysis-roadmap.md) 保存其方法与规模数据。当前代码索引可用于定位入口，历史报告可用于理解取舍，运行时保证仍需对应测试或实际复现证明。
