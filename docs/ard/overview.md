# BK-Lite 总体架构

平台基础、身份权限、RPC 和 Celery 按 `0d906e18` 核对。其他模块保留各自的分析基线。源码入口和直接静态依赖见[代码索引](code-index.md)。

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

## 事实所有权

模块报告按拥有的数据与核心用例组织。CMDB 拥有资产模型、实例和关系；NodeMgmt 管理节点运行与配置下发；JobMgmt 管理作业执行；PatchMgmt 管理补丁治理。Monitor、Log、APM 分别管理观测配置与策略，Alerts 处理统一事件、告警与事故。SystemMgmt 管理身份和组织，OpsPilot 管理智能体及知识上下文，MLOps 管理模型训练与服务，OperationAnalysis 管理数据源、画布和报表。对应模型、入口和历史数据流见 [模块索引](README.md#模块)。

`base` 提供 Django 用户模型，`core` 装配请求身份，`system_mgmt` 管理账号、组织与授权，`console_mgmt` 保存偏好。RPC 客户端、NATS 监听器和 Celery 工作进程负责调用或执行，业务数据归属仍由各模块的实现决定。

## 证据的适用范围

[历史总体图](diagrams/server-overall.architecture.html) 保留原 revision 的结构分析。[旧分析记录](analysis-roadmap.md) 保存其方法与规模数据。当前代码索引可用于定位入口，历史报告可用于理解取舍，运行时保证仍需对应测试或实际复现证明。
