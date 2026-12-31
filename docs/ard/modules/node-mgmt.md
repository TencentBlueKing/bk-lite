# 节点管理、控制器与采集器配置

代码基线 `0d906e18`。NodeMgmt 维护受管节点、控制器安装进度和采集器配置。控制器 Sidecar 以节点 ID 上报运行状态，领取配置清单和待执行动作。安装批次结束后，逐机明细记录哪些主机通过了连通检查，后续心跳反映各采集器的运行状态。

## 远程安装如何确认节点连通

[安装页](../../../web/src/app/node-manager/%28pages%29/cloudregion/node/controllerInstall/installConfig/index.tsx#L847)选择远程安装时调用 [`installController`](../../../web/src/app/node-manager/api/useNodeApi.ts#L119)。[应用路由](../../../server/apps/node_mgmt/urls.py#L14)把控制台请求交给 `InstallerViewSet`，把安装会话和节点心跳交给 `OpenSidecarViewSet`。供外部调用的接口另在 [OpenAPI 网关](../../../server/apps/node_mgmt/openapi_api.py#L123)登记。

```mermaid
flowchart TD
    U["控制台远程安装"] --> T["ControllerTask 和逐机明细"]
    T --> D["state 队列分派安装"]
    D --> B["background 队列逐机引导"]
    D --> X["state 队列检查超时"]
    B --> I["安装器写入 Sidecar 配置"]
    B -->|引导成功| W["等待连通确认"]
    I --> H["Sidecar 心跳"]
    H --> N["创建或更新 Node"]
    N --> C["核对安装明细"]
    W --> C
    C -->|连通已确认| F["明细成功"]
    X -->|本次尝试仍未完成| E["明细超时失败"]
    H -->|完整响应| A["配置清单与动作"]
```

1. [安装视图](../../../server/apps/node_mgmt/views/installer.py#L280)校验编辑权限、目标组织和已有节点的操作范围。[安装服务](../../../server/apps/node_mgmt/services/installer.py#L277)检查批次操作系统、安装包和 IP，再创建批次 `ControllerTask` 和每台主机的明细 `ControllerTaskNode`。视图提交异步任务后返回 `task_id`。
2. [调度函数](../../../server/apps/node_mgmt/tasks/installer.py#L590)在事务中锁定批次和明细。每批最多同时引导 [3 台](../../../server/apps/node_mgmt/constants/installer.py#L18)，等待连通的主机不占引导名额。事务提交后，先为每台主机安排超时检查，再派发安装。两类任务分别进 [`state` 和 `background` 队列](../../../server/apps/core/celery_runtime/manifest.py#L119)。
3. [逐机任务](../../../server/apps/node_mgmt/tasks/installer.py#L851)按架构选包，把生成或复用的 `install_node_id` 写入明细的 `result`。Linux 通过指定的[工作节点](../../../server/apps/node_mgmt/tasks/installer.py#L920)引导，Windows 由[区域内的 Linux 容器节点](../../../server/apps/node_mgmt/services/windows_remote_bootstrap.py#L64)引导，要求该节点上报的 Ansible Executor 状态正常。[安装会话](../../../server/apps/node_mgmt/services/installer_session.py#L118)返回节点 ID、组织和区域信息，[安装器](../../../agents/sidecar-installer/setup-worker.go#L1354)将其写入 Sidecar 配置。
4. [引导成功后](../../../server/apps/node_mgmt/tasks/installer.py#L1081)，明细保持 `running`，阶段变为 `connectivity_waiting`。[心跳处理](../../../server/apps/node_mgmt/tasks/installer.py#L1162)优先匹配 `result.install_node_id`，仅当该字段缺失时按 [IP 匹配](../../../server/apps/node_mgmt/tasks/installer.py#L286)。引导尚未结束时，服务端只记录已收到心跳。[进入等待阶段](../../../server/apps/node_mgmt/tasks/installer.py#L469)时，若已收到心跳或对应 ID 的节点已存在，立即复查连通步骤。因此，仅凭重试成功无法证明节点刚刚上报了新心跳。
5. [超时检查](../../../server/apps/node_mgmt/tasks/installer.py#L1245)锁定仍在执行的明细，跳过尝试次数不符的记录，区分引导超时和连通超时。[重试](../../../server/apps/node_mgmt/tasks/installer.py#L1438)递增尝试次数、清空连通记录并[保留安装节点 ID](../../../server/apps/node_mgmt/tasks/installer.py#L1324)。明细都结束后[批次标为 `finished`](../../../server/apps/node_mgmt/tasks/installer.py#L625)，其中仍可能有失败主机。

## 节点身份、组织与在线状态

[节点模型](../../../server/apps/node_mgmt/models/sidecar.py#L32)以 `Node.id` 为主键。一个节点属于一个云区域，通过 `NodeOrganization` 关联多个组织。`Node.status` 保存上报数据，`cmdb_id`、`monitor_id` 和 `push_status` 记录跨模块关联。

- [心跳入口](../../../server/apps/node_mgmt/views/sidecar.py#L333)校验[节点身份](../../../server/apps/node_mgmt/utils/token_auth.py#L39)后，按[客户端字段清单](../../../server/apps/node_mgmt/services/sidecar.py#L461)接收数据。[新建节点](../../../server/apps/node_mgmt/services/sidecar.py#L650)时锁定云区域，复查同一 ID 和区域内的 IP 占用。不同区域允许相同 IP。区域内查重由应用执行，数据库没有这组唯一约束。
- [管理 IP 的选择](../../../server/apps/node_mgmt/services/node_identity.py#L102)取决于登记状态。首次登记优先取安装时填写的地址，缺失时取上报值。已登记的普通主机保留原地址，除非安装记录提供了可用的新地址。容器可跟随上报地址变化，同区域已有其他节点占用时保留原值。
- [首次建档](../../../server/apps/node_mgmt/services/sidecar.py#L803)从标签读取云区域和组织。[已有节点](../../../server/apps/node_mgmt/services/sidecar.py#L701)保留服务端维护的名称、云区域和组织，旧标签或空标签不会撤销控制台的分配。
- [节点搜索](../../../server/apps/node_mgmt/views/node.py#L390)取[当前组织数据范围与对象权限的交集](../../../server/apps/node_mgmt/utils/permission.py#L173)。只有[持久化身份为超级用户](../../../server/apps/core/utils/current_team_scope.py#L272)的操作者可显式切换到未归属列表，该列表只含零组织关联节点。
- [控制台活跃筛选](../../../server/apps/node_mgmt/views/node.py#L203)只匹配 `updated_at` 距今不足 [60 秒](../../../server/apps/node_mgmt/services/node_status_filter.py#L3)的节点。[保存联动状态](../../../server/apps/node_mgmt/services/module_push.py#L302)也会更新这一字段。核对具体采集器运行结果还要查看 `status.collectors`。

## 心跳如何交付配置和动作

[完整心跳](../../../server/apps/node_mgmt/services/sidecar.py#L825)在新建节点或已有节点的 `status` 为空时，按[系统和 CPU 架构](../../../server/apps/node_mgmt/services/sidecar.py#L517)选择默认运行的采集器。[预置配置生成](../../../server/apps/node_mgmt/services/sidecar.py#L1258)使用云区域和节点类型选择模板，跳过缺失的模板，保留用户自定义配置。

| 阶段 | 服务端行为 |
|---|---|
| 心跳响应 | [完整响应](../../../server/apps/node_mgmt/services/sidecar.py#L962)返回 202。`assignments` 只列采集器 ID 与配置 ID，`actions` 携带待执行动作。[心跳 ETag 命中](../../../server/apps/node_mgmt/services/sidecar.py#L743)时返回 304，仍更新节点时间和状态，检查是否需要核对任务。 |
| 配置权限 | [主配置](../../../server/apps/node_mgmt/models/sidecar.py#L139)通过 `NodeCollectorConfiguration` 绑定节点，`ChildConfig` 存子配置。控制台[修改已绑定的共享配置](../../../server/apps/node_mgmt/utils/permission.py#L214)要求每个关联节点都有组织，全部受影响组织都在操作者的可分配范围内。 |
| 配置拉取 | [渲染接口](../../../server/apps/node_mgmt/services/sidecar.py#L997)按节点和配置检查绑定，解绑后返回 404。缓存命中还要比对主机名、IP 和 ETag 才返回 304。需要重渲染时合并主模板和有序子配置。[绑定、配置和动作变更信号](../../../server/apps/node_mgmt/signals.py#L17)使对应缓存失效。 |
| 组件启停 | [批量操作](../../../server/apps/node_mgmt/services/node.py#L352)生成 `CollectorActionTask` 和逐节点明细。[停止组件](../../../server/apps/node_mgmt/services/collector_dispatch.py#L119)写入 `CollectorDispatchHold`，保留绑定但从清单排除该采集器。启动组件清除此记录。仅操作进程不会改变这项设置。 |

[组装动作响应](../../../server/apps/node_mgmt/services/sidecar.py#L870)时，服务端为关联任务记录 `consume_ack` 并删除本次取出的 `Action`。当次心跳报告的是动作前的进程状态，因此[跳过该轮动作核对](../../../server/apps/node_mgmt/services/sidecar.py#L977)。
后续心跳按节点分别合并[安装和动作核对任务](../../../server/apps/node_mgmt/services/sidecar.py#L281)，[缓存占用标记](../../../server/apps/node_mgmt/services/converge_slot.py#L7)过期后可再次入队。[动作处理器](../../../server/apps/node_mgmt/tasks/action_task.py#L270)重读最新状态，判断成功、失败或超时。若上报的采集器列表中已无目标采集器，停止动作可判成功。缺少整个列表时不能这样判断。[独立超时任务](../../../server/apps/node_mgmt/tasks/action_task.py#L311)处理仍在等待或执行的明细。

## CMDB、作业和补丁怎样使用节点

[安装时勾选联动](../../../server/apps/node_mgmt/views/installer.py#L309)后，已有节点立即尝试推送。对于新节点，服务端先把目标和操作者范围记入[缓存与任务明细](../../../server/apps/node_mgmt/services/module_push.py#L58)，首次建档或首次回连时再推送。[推送服务](../../../server/apps/node_mgmt/services/module_push.py#L260)通过[本地客户端](../../../server/apps/node_mgmt/services/module_push.py#L36)调用 CMDB 或 Monitor 的 `ingest_from_source`，分别记录结果。[冲突](../../../server/apps/node_mgmt/services/module_push.py#L448)不回填，异常默认最多尝试 3 次，耗尽后记为 `skipped`。

`Node.cmdb_id` 是字符串，现有写入路径使用两种标识。[CMDB 联动返回](../../../server/apps/cmdb/services/module_ingest.py#L576)的公开 ID 取 `inst_uuid`。若没有有效 UUID，推送状态仍可为 `ok`，节点[只在收到非空 ID 时回填](../../../server/apps/node_mgmt/services/module_push.py#L472)。两个模块 ID 都已存在时，服务端[尝试向两端补齐关联](../../../server/apps/node_mgmt/services/module_push.py#L306)。

[CMDB 另行分页拉取节点](../../../server/apps/cmdb/services/node_mgmt_sync_service.py#L941)时，[来源摘要不变](../../../server/apps/cmdb/services/node_mgmt_sync_service.py#L2567)会跳过主机比对。进入比对后，[新增](../../../server/apps/cmdb/services/node_mgmt_sync_service.py#L1768)、[单机属性无变化](../../../server/apps/cmdb/services/node_mgmt_sync_service.py#L1802)和[更新](../../../server/apps/cmdb/services/node_mgmt_sync_service.py#L1845)路径仍用图 `_id` 尝试回填。[关联服务](../../../server/apps/node_mgmt/services/module_link.py#L124)允许空字段写入，已有数字 ID 在别名匹配或未提供别名时可升级为 UUID。其他冲突保留原值。

[作业目标选择](../../../server/apps/job_mgmt/views/target.py#L248)通过 [`NodeMgmt.node_list`](../../../server/apps/rpc/node_mgmt.py#L43) 查询节点，传入授权组织，非超级用户还传 `permission_data`。[接收端](../../../server/apps/node_mgmt/nats/node.py#L976)转交 [`NodeService.get_node_list`](../../../server/apps/node_mgmt/services/node.py#L561)。有权限上下文时先按用户过滤，再应用非空组织条件。没有权限上下文时，只有非空组织列表或 `skip_permission=True` 才允许查询。

[作业脚本](../../../server/apps/job_mgmt/services/script_execution_runner.py#L311)按所选节点 ID 定位执行器。[作业连接测试](../../../server/apps/job_mgmt/views/target.py#L57)和[区域 Ansible 执行器查找](../../../server/apps/job_mgmt/services/execution_base_service.py#L476)另用 `skip_permission=True` 查询区域容器节点。

补丁管理把节点 ID 保存在 [`PatchTarget`](../../../server/apps/patch_mgmt/models/patch_target.py#L49)，[路由解析](../../../server/apps/patch_mgmt/services/target_execution_route.py#L88)对节点管理来源返回 `NODE_EXECUTOR`，由[补丁执行服务](../../../server/apps/patch_mgmt/services/patch_execution_service.py#L482)调用。

## 节点退出与恢复

[删除节点](../../../server/apps/node_mgmt/views/node.py#L490)或[远程卸载成功后](../../../server/apps/node_mgmt/tasks/installer.py#L1567)，服务端在删除记录前通知监控和日志，并尝试[解除 CMDB 主机的节点关联](../../../server/apps/node_mgmt/services/module_push.py#L237)，保留资产。[退出服务](../../../server/apps/node_mgmt/services/node_collection_exit.py#L28)只传递该节点独占的主配置及其子配置 ID，仍有其他节点承载的共享配置不列入停采范围。
[监控](../../../server/apps/monitor/services/collector_node_exit.py#L24)和[日志](../../../server/apps/log/services/collector_node_exit.py#L17)保留实例，记录采集节点已删除。相同节点 ID 再次发送[完整心跳](../../../server/apps/node_mgmt/services/sidecar.py#L854)时尝试恢复关联，[通知异常](../../../server/apps/node_mgmt/services/sidecar.py#L666)不阻断心跳。单纯离线不触发这条退出路径。

## 测试证据

- [区域内 IP 查重](../../../server/apps/node_mgmt/tests/test_node_cloud_ip_uniqueness.py)、[心跳字段归属](../../../server/apps/node_mgmt/tests/test_issue_4644_sidecar_field_ownership_service.py)和[组织范围](../../../server/apps/node_mgmt/tests/test_current_team_data_scope.py)覆盖首次登记、已有节点更新和共享配置写入限制。
- [远程安装](../../../server/apps/node_mgmt/tests/test_windows_remote_bootstrap.py#L1272)覆盖早到心跳、重复派发和超时。[动作确认](../../../server/apps/node_mgmt/tests/test_sidecar_action_ack_and_default_config.py#L295)、[任务合并](../../../server/apps/node_mgmt/tests/test_converge_queue_coalesce.py)和[缓存失效](../../../server/apps/node_mgmt/tests/test_sidecar_cache_invalidation.py)区分下发、后续状态和配置变化。
- [联动推送](../../../server/apps/node_mgmt/tests/test_module_push_service.py)、[标识升级](../../../server/apps/node_mgmt/tests/test_module_link.py#L82)、[退出停采](../../../server/apps/node_mgmt/tests/test_node_collection_exit.py#L124)和[回连恢复](../../../server/apps/node_mgmt/tests/test_node_returned_heartbeat.py)覆盖联动失败、共享配置与重连边界。

## 历史分析与演进边界

以下保留原分析日期、代码行号和图件。图中现状对应当时的代码，演进建议与待验收事项仍需单独核对。

<details>
<summary>2026-08-21 的模块分析、图件与演进建议</summary>

> 分析日期：2026-08-21
> 分析范围：`server/apps/node_mgmt/`，以及与节点安装、Sidecar、Executor、NATS、CMDB、Monitor 直接相关的边界。
> 分析方式：按节点生命周期、期望/实际状态、远程副作用、并发和补偿整体分析，不按零散技术债组织。

## 1. 结论摘要

NodeMgmt 是节点运行控制面，不只是“节点列表”。它承载五类核心能力：

1. 云区域、代理服务、安装包和版本目录；
2. 节点身份、组织归属、Sidecar 注册和心跳；
3. 控制器/采集器安装、卸载、重试和远程执行；
4. 采集器期望配置、节点分配、动作下发和状态收敛；
5. 向 CMDB、Monitor 投影节点和关联 ID。

模块已有较强的远程操作可靠性基础：安装批次限制并发槽；TaskNode 保存 attempt、execution phase、deadline；Windows 执行使用 execution ID fencing；派发、完成和超时时在行锁下校验 owner；安装命令成功后还要等待 Sidecar 实际回连；敏感凭据加密保存并在终态清空。

当前最大问题不是缺少重试，而是**可靠性规则没有形成显式、可复用的 Module**：安装状态机、Linux/Windows 执行、事件解析、凭据生命周期、超时和后处理集中在 1,676 行 `tasks/installer.py`；节点实际状态、投递状态和执行细节大量隐藏在 JSON；HTTP、27 个 NATS Handler、Celery 和 Sidecar API 仍可能各自承担业务规则。

另一个关键不一致是：配置下发采用 Sidecar 拉取 + ETag，具备持续收敛特征；CMDB/Monitor 推送却仍是请求内有限重试和 best-effort。进程退出或持续故障后没有持久化投递意图，`push_status` 只能记录最后一次同步调用结果，不能替代 Outbox。

建议继续保持模块化单体，先建立统一 NodeMgmt Application Interface、显式安装状态机和持久化 Delivery Outbox；随后拆分 Remote Execution Port 与 Agent Transport Port。暂不需要先拆服务或替换 NATS。

## 2. 图件

- Archify 交互式现状架构：[node-mgmt-current.architecture.html](../diagrams/node-mgmt-current.architecture.html)
- Archify 交互式安装与回连流程：[node-mgmt-install.workflow.html](../diagrams/node-mgmt-install.workflow.html)
- Archify 交互式目标架构：[node-mgmt-target.architecture.html](../diagrams/node-mgmt-target.architecture.html)
- Archify 可维护规格：[现状 JSON](../diagrams/node-mgmt-current.architecture.json) · [安装流程 JSON](../diagrams/node-mgmt-install.workflow.json) · [目标 JSON](../diagrams/node-mgmt-target.architecture.json)

![NodeMgmt 现状模块架构](../diagrams/node-mgmt-current.architecture.light.png)

![NodeMgmt 控制器安装与回连流程](../diagrams/node-mgmt-install.workflow.light.png)

![NodeMgmt 目标模块架构](../diagrams/node-mgmt-target.architecture.light.png)

## 3. 模块边界与事实所有权

### 3.1 NodeMgmt 拥有节点运行管理事实，CMDB 拥有资产事实

| 数据概念 | 事实源 | 说明 |
|---|---|---|
| 节点 ID、云区域、组织、安装方式 | NodeMgmt DB | NodeMgmt 的节点管理事实 |
| 采集器、配置模板、子配置、节点分配 | NodeMgmt DB | 服务端期望状态 |
| 安装/卸载/动作任务及节点结果 | NodeMgmt DB | 远程操作状态与审计 |
| Sidecar/Collector 实际运行状态 | 节点运行时 | `Node.status/metrics` 是请求时写入的观测投影 |
| 资产模型、实例和关系 | CMDB Graph | NodeMgmt 只保存 `cmdb_id` 关联指针 |
| 监控实例和接入状态 | Monitor | NodeMgmt 只保存 `monitor_id` 关联指针 |
| Executor/Ansible 任务 | 外部执行环境 | NodeMgmt 保存 operation/task 映射与终态，不复制执行器内部事实 |

`Node` 同时保存 `status`、`metrics`、`push_status` 以及 CMDB/Monitor link ID，见 [sidecar.py:32](../../../server/apps/node_mgmt/models/sidecar.py#L32)。后续必须区分：

- **Desired**：服务端配置、分配和动作命令；
- **Observed**：Sidecar 最后一次心跳、Collector 状态和版本；
- **Projected**：CMDB/Monitor 投递与关联结果。

三者不能继续仅靠几个 JSON 字段和 `updated_at` 推断。

### 3.2 建议明确五个能力域

| 能力域 | 职责 | 当前落点 | 应拥有的事实/规则 |
|---|---|---|---|
| Region & Package | 云区域、区域服务、环境、代理、包和版本 | `services/cloudregion.py`、`package.py`、`version_discovery.py` | 区域连接信息、部署/健康投影、包兼容矩阵 |
| Node Registry | 节点身份、组织、Sidecar 注册、心跳、可见范围 | `services/sidecar.py`、`node.py`、`models/sidecar.py` | node ID、管理属性、最后观测时间和实际状态投影 |
| Installation | 控制器/采集器安装、卸载、重试、凭据和回连 | `tasks/installer.py`、`services/installer.py`、`windows_remote_bootstrap.py` | operation、phase、attempt、owner、deadline 和终态 |
| Configuration Reconciler | 配置模板、子配置、节点分配、ETag、动作和回报 | `nats/node.py`、`sidecar_config.py`、`action_task.py` | 期望版本、应用版本、动作状态和偏差 |
| Projection & Delivery | CMDB/Monitor upsert、retire、link 回填和补偿 | `module_push.py`、`module_ingest.py`、`module_link.py` | 投递意图、尝试、结果、死信和对账状态 |

HTTP、NATS、Sidecar API 和 Celery 是 Adapter，不是新的能力域。

## 4. 现状代码结构

### 4.1 规模与热点

生产代码约 **16,888 行 Python**，不含测试和 migration；测试文件约 **51 个**。主要热点：

- `tasks/installer.py`：1,676 行；
- `nats/node.py`：1,041 行；
- `services/sidecar.py`：1,036 行；
- `services/cloudregion.py`：764 行；
- `windows_remote_bootstrap.py`：682 行；
- `services/node.py`：664 行；
- `views/sidecar.py`：661 行。

当前目录按 `views / services / tasks / nats / models / utils` 分层。开发者修改“安装后回连”需要同时理解 View、Service、Celery、Sidecar heartbeat、TaskNode JSON 和超时任务；修改“配置生效”则要横跨 NATS、M2M、信号、缓存、模板渲染和 Agent 拉取。这说明代码结构没有直接表达能力所有权。

### 4.2 多协议入口尚未完全收口

模块注册 9 组 ViewSet，见 [urls.py:15](../../../server/apps/node_mgmt/urls.py#L15)；应用启动时注册 NATS 和 signals，见 [apps.py:8](../../../server/apps/node_mgmt/apps.py#L8)；`nats/node.py` 注册约 27 个 Handler，混合：

- 节点查询和权限；
- 云区域秘密/代理查询；
- 采集器与配置导入；
- 父/子配置批量创建、更新和删除；
- 安装入口与任务查询。

`node_list` 仍接受消息体中的 `skip_permission` 和调用方自报的 `legacy_callsite`，见 [node.py:808](../../../server/apps/node_mgmt/nats/node.py#L808)。虽然代码会记录告警，这仍然让 Interface 的权限语义依赖不可信 payload。相邻的 `get_nodes_by_ips` 已改为从服务端 CMDB 采集任务解析组织范围，见 [node.py:844](../../../server/apps/node_mgmt/nats/node.py#L844)，应作为迁移方向：调用方身份和数据范围必须来自可信传输上下文或服务端记录。

## 5. 核心数据流

### 5.1 控制器安装与实际回连

当前正确的主链是：

```text
安装请求
  → 权限、OS、架构、包兼容和批次校验
  → 创建 ControllerTask / TaskNode
  → 加密凭据并保存组织快照
  → 按批次并发槽 claim TaskNode
  → 写 attempt / phase / deadline
  → Executor 执行 SSH 或 WinRM Bootstrap
  → 清理敏感凭据
  → connectivity_waiting
  → Sidecar 注册/心跳
  → 行锁下确认对应 attempt
  → success / error / timeout
```

`InstallerService.install_controller` 在事务中创建 Task 和加密 TaskNode 凭据，见 [installer.py:191](../../../server/apps/node_mgmt/services/installer.py#L191)。派发器在锁住主任务后计算可用并发槽、写 phase/deadline，再通过 `on_commit` 发送 installer 和 timeout，见 [installer.py:545](../../../server/apps/node_mgmt/tasks/installer.py#L545)。单节点任务会检查 attempt，Windows 还会领取 execution ID；finally 清空密码、私钥和 passphrase，见 [installer.py:1069](../../../server/apps/node_mgmt/tasks/installer.py#L1069)。

尤其值得保留的是：Bootstrap 成功后进入 `connectivity_waiting`，Sidecar 心跳再调用收敛任务，见 [installer.py:1123](../../../server/apps/node_mgmt/tasks/installer.py#L1123)。这避免了“命令返回 0，但 Agent 未启动/无法连接”被错误标记为成功。

结构限制在于状态迁移由多个辅助函数、字符串常量、`status` 和 `result.steps` 共同表达。应提升为显式字段：

```text
phase = queued | bootstrap_running | connectivity_waiting | terminal
attempt / owner_token / lease_expires_at / deadline_at
terminal_status / failure_code / last_observed_at
```

详细步骤和原始输出可以保留 JSON，但不能再作为调度查询和并发判断的主要结构。

### 5.2 配置期望与 Sidecar 实际状态

服务端保存 Collector、CollectorConfiguration、ChildConfig 和 Node 关联。Sidecar 使用 ETag 拉取配置；模型信号在配置、关联或环境变化提交后失效相关缓存，见 [signals.py:17](../../../server/apps/node_mgmt/signals.py#L17)。心跳输入会过滤服务端拥有字段，避免客户端覆盖组织和 link ID，见 [sidecar.py:422](../../../server/apps/node_mgmt/services/sidecar.py#L422)。

这条链路本质上是 Reconciler：

```text
DesiredConfig(version, content hash, assignment)
        │ Sidecar pull + ETag
        ▼
AppliedConfig(version, applied_at, result)
        │ heartbeat/status
        ▼
ObservedRuntime(last_seen, collector status, version)
```

当前 ETag 能减少传输和渲染，但 ETag 相等只代表“服务端认为内容未变化”，不代表节点已成功应用。建议 Sidecar 回报 `desired_version / applied_version / applied_at / error`，页面才能区分未拉取、应用中、已应用和应用失败。

### 5.3 采集器动作与超时

批量动作先创建 `CollectorActionTask` 和每节点 TaskNode，再下发 start/restart/stop，并由 Sidecar 状态回报或 timeout 收敛，见 [node.py:256](../../../server/apps/node_mgmt/services/node.py#L256) 和 [action_task.py:158](../../../server/apps/node_mgmt/tasks/action_task.py#L158)。

该模型方向正确，但安装任务和动作任务拥有两套类似的主/子任务、计数、超时和回报收敛逻辑。中期应共享一个 Operation Kernel：

- 主任务/目标任务；
- phase、attempt、deadline、claim；
- command payload 和 expected observation；
- callback/observation 收敛；
- timeout、cancel 和重试。

安装和动作保留各自领域规则，不要合并成巨型通用 Workflow Engine；只复用可靠性状态内核。

### 5.4 CMDB/Monitor 投影

`ModulePushService` 会按目标同步调用 CMDB/Monitor，最多有限重试，并把结果写入 `Node.push_status`，见 [module_push.py:66](../../../server/apps/node_mgmt/services/module_push.py#L66)。删除/退役使用 best-effort，失败不阻断主流程。该选择保证节点管理操作可完成，但持续故障时会永久漂移。

目标应是：

```text
Node 事务提交
  → ProjectionOutbox(node_id, target, event_version, payload_hash)
  → 独立 worker claim + retry + backoff
  → 对端幂等 ingest
  → 回填 link ID 与 delivery status
  → 定期 reconcile / dead-letter
```

`push_status` 可保留为页面投影，但事实应由 Outbox/DeliveryAttempt 表拥有。

## 6. 结构性不合理设计与影响

| 优先级 | 主题 | 现状 | 维护/扩展影响 | 并发/性能/可靠性影响 |
|---|---|---|---|---|
| P0 | 跨模块投影无持久化意图 | 同步有限重试、best-effort、结果写 Node JSON | 无统一重放、死信和对账入口 | 进程退出或持续故障后永久漂移 |
| P0 | 权限由 NATS payload 控制 | legacy `node_list` 接受 `skip_permission` | 调用方需要知道隐含白名单和危险开关 | 可信边界模糊，容易形成越权或全量查询 |
| P0 | 状态机隐藏在 JSON | phase/steps/failure 与字符串状态分散 | 新增取消、暂停、重试策略要修改大量分支 | JSON 查询依赖数据库方言，锁和索引难治理 |
| P0 | 安装任务文件职责过载 | 状态机、远程执行、错误解析、凭据和后处理同文件 | Linux/Windows 任一变化影响整条链 | worker 长占用、异常路径复杂、恢复难审计 |
| P1 | NATS 形成第二业务层 | 1,041 行 Handler/Service 混合查询、权限和配置写入 | HTTP/NATS 行为容易漂移 | 大批量事务占用 NATS handler，背压不清晰 |
| P1 | 期望与实际状态未显式建模 | ETag、Node.status 和更新时间推断生效情况 | UI/调用方无法解释“配置存在但未生效” | 重试风暴或静默失败都难识别 |
| P1 | 两套任务可靠性内核 | InstallerTask 与 CollectorActionTask 各自收敛 | attempt/timeout/cancel 规则重复 | 重复消费和超时竞态需要分别修复 |
| P1 | 缓存失效依赖 signals | 多模型 signal + on_commit 删除 ETag | bulk/脚本新路径容易遗漏失效语义 | 节点短期继续拉旧配置，难定位版本 |
| P2 | 技术目录压平能力 | Node/Config/Installer/Delivery 横跨所有目录 | 新需求修改范围和所有权不清 | 重复查询、重复批次策略难发现 |

## 7. 并发与容量模型

### 7.1 安装并发应从进程常量升级为可观察资源预算

当前派发会根据 `CONTROLLER_INSTALL_MAX_PARALLEL` 和正在 Bootstrap 的 TaskNode 计算空位。这能控制单批，但还需要：

- 云区域级并发上限，避免一个区域占满 Executor；
- 全局与租户/组织公平性；
- SSH 与 WinRM 分开预算；
- broker/worker 重启后的 stale claim 恢复；
- 排队时长、执行时长、回连时长和超时原因指标；
- API 批次行数和总凭据字节硬上限。

### 7.2 心跳路径必须保持有界

Sidecar 心跳是高频入口，不能承担无界同步工作。当前使用 ETag、状态签名和 debounce 减少重复收敛任务，见 [sidecar.py:244](../../../server/apps/node_mgmt/services/sidecar.py#L244)，这是正确基础。后续应保证：

- 请求内只写本节点实际状态与轻量 observation；
- 安装/动作/投影收敛写事件或有界任务，不扫描全任务表；
- `last_seen_at`、状态版本和 collector 摘要有索引/独立字段；
- 高频原始 metrics 不无限写 Node JSON；
- 缓存故障时仍有 DB 有界路径和限流。

### 7.3 配置批量操作要有版本、上限和幂等键

NATS 中已有批量父/子配置创建和冲突收敛，但新接口仍需声明：最大节点数、最大配置字节、事务批次、配置版本、幂等键和部分失败语义。不要在单个 NATS Handler 中执行不受控的全批模板渲染、M2M 写入和缓存失效。

### 7.4 队列隔离

建议至少划分：

| 队列 | 工作负载 | 预算重点 |
|---|---|---|
| `node.interactive` | 小批量 UI 操作 | 低延迟、有界批次 |
| `node.install` | SSH/WinRM 安装与卸载 | 区域/协议并发、硬超时、fencing |
| `node.reconcile` | 回连、动作和配置收敛 | 高频、幂等、短任务 |
| `node.delivery` | CMDB/Monitor Outbox 与对账 | 不可被安装任务饿死 |
| `node.discovery` | 版本和区域健康检查 | 周期抖动、外部超时 |

## 8. 目标代码结构

```text
server/apps/node_mgmt/
├── adapters/
│   ├── inbound/{http,nats,celery,sidecar_api}/
│   └── outbound/{executor,ssh,winrm,cmdb,monitor}/
├── application/
│   ├── node_commands.py
│   ├── install_commands.py
│   ├── config_commands.py
│   └── queries.py
├── capabilities/
│   ├── region_package/
│   ├── node_registry/
│   ├── installation/
│   ├── configuration/
│   └── delivery/
├── ports/
│   ├── remote_execution.py
│   ├── agent_transport.py
│   └── projection.py
└── operational/
    ├── operation_state.py
    ├── leases.py
    └── outbox.py
```

迁移顺序：先建立 Application Interface 并让旧入口委托；再把远程执行细节移入 Adapter；然后把 phase/attempt/deadline 提升为显式状态；最后移动目录和引入 Outbox。不要一次性搬动整个模块。

## 9. 分阶段优化计划

### 近期 P0

1. 建立 `NodeMgmt Application Interface`，HTTP/NATS/Celery 不再直接实现安装、配置和权限规则。
2. 移除消息体 `skip_permission`，由可信调用方身份或服务端任务解析数据范围。
3. 为 CMDB/Monitor 投影增加 Outbox、attempt、next_retry_at、lease 和 dead-letter。
4. 把安装 `phase / attempt / deadline / owner` 提升为显式字段；JSON 只保留步骤详情。
5. 配置 node.install/node.reconcile/node.delivery 独立队列和并发预算。
6. 为 Sidecar 回报增加 `desired_version / applied_version / applied_at / error`。

完成标准：持续下游故障可自动恢复；权限不依赖 payload 开关；重复安装投递不会启动过期 attempt；页面能区分期望配置和实际应用状态。

### 中期 P1

1. 拆出 `InstallationStateMachine`、`RemoteExecutionPort` 和 Linux/Windows Adapter。
2. 提取安装/动作共享的 operation、claim、timeout 和 observation 收敛内核。
3. 将 `nats/node.py` 缩为输入 DTO、可信调用上下文和应用用例委托。
4. 将 ETag 失效从隐式 signal 规则收敛为 Configuration Module 的版本变更事件。
5. 建立 Sidecar/Server 双向协议版本和兼容测试。

### 长期 P2

1. 按能力目录迁移，建立依赖规则测试。
2. 按云区域/节点量建立分片、配额和容量基线。
3. 只有当远程安装或 Agent Transport 具备独立扩缩容、故障和发布需求时再评估物理拆分。

## 10. 开发提醒

1. 远程命令成功不等于节点可用；安装必须等待 Sidecar 实际回连。
2. 新任务必须声明 phase、attempt、owner、deadline、timeout、cancel 和 stale recovery。
3. 敏感凭据必须加密、write-only、最短留存，并在所有终态和派发失败路径清空。
4. Sidecar 只能写客户端拥有字段；组织、link ID、期望配置等服务端字段必须 fail closed。
5. NATS payload 不能决定 `skip_permission` 或授权组织；权限来自可信传输上下文/服务端记录。
6. ETag 只说明期望内容未变，不证明节点已应用；必须保存 applied version 和 observation time。
7. 新批量接口必须限制节点数、配置字节、并发、事务批次和超时。
8. 新外部副作用必须持久化 operation/outbox；日志和 `push_status` 不能替代投递账本。
9. 不要在心跳请求内做跨模块同步调用或全表扫描。
10. 新 OS/架构只实现 Remote Adapter 和兼容矩阵，不复制安装状态机。

## 11. 验证

三份 Archify 规格均以 `showcase` 质量档通过 9 项结构校验，代码证据引用已验证。HTML 在 1440×900、1600×1000、1920×1080 和 2048×1320 视口下无横向/纵向溢出，并人工检查明暗主题。

后续建议增加：安装状态机 contract test、重复投递/fencing 测试、Sidecar 协议版本测试、Outbox 崩溃恢复测试、云区域并发容量测试，以及禁止 inbound adapter 被能力模块反向依赖的架构测试。

</details>
