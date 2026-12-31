# BK-Lite 总体架构

平台基础、身份权限、RPC、Celery、CMDB、节点、作业和补丁管理按 `0d906e18` 核对。其他模块保留各自的分析基线。源码入口和直接静态依赖见[代码索引](code-index.md)。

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

## 事实所有权

CMDB 管理资产模型、实例和关系。NodeMgmt 维护节点与采集配置。JobMgmt 和 PatchMgmt 分别保存作业和补丁治理的执行结果。Monitor、Log、APM 分别管理观测配置与策略，Alerts 处理统一事件、告警与事故。SystemMgmt 管理身份和组织，OpsPilot 管理智能体及知识上下文，MLOps 管理模型训练与服务，OperationAnalysis 管理数据源、画布和报表。对应模型、入口和历史数据流见 [模块索引](README.md#模块)。

`base` 提供 Django 用户模型，`core` 装配请求身份，`system_mgmt` 管理账号、组织与授权，`console_mgmt` 保存偏好。RPC 客户端、NATS 监听器和 Celery 工作进程负责调用或执行，业务数据归属仍由各模块的实现决定。

## 证据的适用范围

[历史总体图](diagrams/server-overall.architecture.html) 保留原 revision 的结构分析。[旧分析记录](analysis-roadmap.md) 保存其方法与规模数据。当前代码索引可用于定位入口，历史报告可用于理解取舍，运行时保证仍需对应测试或实际复现证明。
