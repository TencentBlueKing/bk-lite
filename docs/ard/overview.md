# BK-Lite 总体架构

本页基于本地代码基线 `517f0dbc2c40616253f1152fa07d2be418746aaa`。完整入口和直接静态依赖由 [代码索引](code-index.md) 给出。

## 运行边界

[应用装配](../../server/config/components/app.py) 从 app 目录发现 Django 应用。[根路由](../../server/urls.py) 为已安装应用加载 `urls.py`，挂载到 `/api/v1/<app>/`，OpenAPI 网关单独挂载到 `/openapi/v1/`。应用是否启用取决于部署配置，不应从目录存在推断。

[Core Celery](../../server/apps/core/celery.py) 和 [Celery 配置](../../server/config/components/celery.py) 装配异步任务与周期调度。[RPC 客户端](../../server/apps/rpc/base.py) 与 [NATS 客户端](../../server/nats_client/) 提供模块间调用适配。HTTP、Celery、NATS 是执行入口，不是独立业务事实源。

```mermaid
flowchart TB
    Web[Web 控制台] --> HTTP[Django HTTP 路由]
    External[外部调用] --> Gateway[OpenAPI 网关]
    HTTP --> Apps[业务应用]
    Gateway --> Apps
    Celery[Celery 任务和周期调度] --> Apps
    NATS[NATS 处理入口] --> Apps
    Apps --> Models[模块数据模型与存储适配]
    Apps --> RPC[RPC 客户端与外部执行适配]
```

本图只表达代码分层，不承诺进程启动顺序、事务原子性或网络连接已就绪。启动顺序以 [Server 启动依赖](../operations/server-startup-dependencies.md) 为准。

## 事实所有权

模块报告按拥有的数据与核心用例组织。CMDB 拥有资产模型、实例和关系；NodeMgmt 管理节点运行与配置下发；JobMgmt 管理作业执行；PatchMgmt 管理补丁治理。Monitor、Log、APM 分别管理观测配置与策略，Alerts 处理统一事件、告警与事故。SystemMgmt 管理身份和组织，OpsPilot 管理智能体及知识上下文，MLOps 管理模型训练与服务，OperationAnalysis 管理数据源、画布和报表。对应模型、入口和历史数据流见 [模块索引](README.md#模块)。

`base`、`core`、`rpc`、`console_mgmt` 与 `nats_client` 在 [平台基础能力](modules/platform-core.md) 中联合说明。该组合是文档导航方式，不改变应用、进程或发布边界。

## 证据的适用范围

[历史总体图](diagrams/server-overall.architecture.html) 保留原 revision 的结构分析。[旧分析记录](analysis-roadmap.md) 保存其方法与规模数据。当前代码索引可用于定位入口，历史报告可用于理解取舍，运行时保证仍需对应测试或实际复现证明。
