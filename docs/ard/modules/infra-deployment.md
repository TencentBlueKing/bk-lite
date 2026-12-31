# 部署单元、Server 启动与运行就绪

代码基线 `0d906e18`。[Web 镜像](../../../web/Dockerfile#L43)独立运行 Next.js。[Server 镜像](../../../server/support-files/release/Dockerfile#L26)打包 Django 应用和 Supervisor 进程配置。Server 启动先完成本地检查和数据库初始化，再拉起 HTTP、消息监听和任务执行进程。各进程分别连接依赖，HTTP 就绪探针只检查数据库和适用的共享缓存。

## Server 容器如何启动

镜像入口用 Bash 执行 [`startup.sh`](../../../server/support-files/release/startup.sh#L1)。下图表示成功路径。多副本部署由独立初始化容器或 Job 先完成数据库初始化，应用副本设置 `BK_SKIP_INIT=true`。

```mermaid
flowchart TD
    A["读取 INSTALL_APPS，验证 NumPy 可导入"] --> B{"BK_SKIP_INIT 为 true"}
    B -->|否| C["migrate"]
    C --> D["createcachetable django_cache"]
    D --> E["batch_init 按模块初始化"]
    E --> F["每个副本执行 collectstatic"]
    B -->|是| F
    F --> G["按应用和开关选择进程，生成 Celery 配置"]
    G --> H["核对全部副本的并发预算"]
    H --> I["supervisord 前台运行"]
    I --> J["Uvicorn 提供 HTTP 服务"]
    I --> K["NATS Listener 注册订阅"]
    I --> L["启动已配置的 Worker 和 Beat"]
    I --> M["按需运行编排、IM 长连接和 Trap 桥接进程"]
```

1. NumPy 检查和迁移失败时，脚本保留原退出码并停止。跳过初始化的副本仍检查 NumPy。脚本本身不核验独立初始化容器的结果。见[启动顺序测试](../../../server/apps/core/tests/test_release_startup_service.py#L121)。
2. [`batch_init`](../../../server/apps/core/management/commands/batch_init.py#L32)先读 `UserPermissionVersion` 表，再预热语言缓存，按模块调用管理命令。发布脚本未传 `--continue-on-error`，未处理异常会使脚本退出。部分可重建数据允许失败，例如[内置工作流初始化](../../../server/apps/core/management/commands/batch_init.py#L503)跳过 Conductor 注册，失败时记录警告。
3. 每个副本分别收集静态文件。默认 Bash 入口没有启用 `set -e`，脚本也没有显式检查 `createcachetable` 和 `collectstatic` 的退出码。这两条命令单独失败时，脚本仍可能继续。
4. [Celery 启动器](../../../server/apps/core/celery_runtime/launcher.py#L13)读取环境配置，以临时文件原子替换 `celery.conf`。[启动脚本](../../../server/support-files/release/startup.sh#L97)清理旧进程配置并执行 `--check`。生成或校验失败时直接退出，成功后才执行 `supervisord -n`。

按[启动依赖约束](../../operations/server-startup-dependencies.md)，初始化期间本容器的 Supervisor 子进程都尚未就绪。此时不能等待本容器的 HTTP 请求、RPC 回复或异步任务。进入运行期后，相同的 `priority` 也不保证进程按依赖顺序就绪。

## 应用列表如何影响进程

`INSTALL_APPS` 由启动脚本去除空格，按逗号分隔。应用装配、初始化和进程选择分别读取这份列表。

| 使用方 | 留空 | 显式列出应用 |
|---|---|---|
| [Django 应用装配](../../../server/config/components/app.py#L144) | 扫描业务应用目录，基础应用由固定配置加入。 | 在所选应用之外，保留 `system_mgmt`、`console_mgmt` 和 `module_link`。模块配置加载也补入这三项。 |
| 批量初始化 | 运行命令内列出的默认初始化序列。 | 按传入顺序分派，不自动补入 Django 常驻应用的初始化命令。未知模块仅产生警告。 |
| [Supervisor 配置](../../../server/support-files/release/supervisor/) | 视为全装，可选进程还受各自开关控制。 | 按模块选择 Workflow、作业和 OpsPilot 相关进程。未安装 Workflow 时脚本移除 `workflow_worker.conf`。 |

[企业版检查](../../../server/apps/core/utils/enterprise_footprint.py#L98)独立于应用列表。发现企业版内容但缺少 `license_mgmt` 时拒绝启动。[根路由](../../../server/urls.py#L13)按已装应用挂载 `/api/v1/<app>/`，单独挂载 `/openapi/v1/` 与两个探针。

[接收进程开关](../../../server/support-files/release/startup.sh#L70)默认关闭。安装 OpsPilot 且 `ENABLE_IM_LONG_CONNECTION=true` 时启动 IM 长连接。安装 Alerts 且 `ENABLE_SNMP_TRAP_BRIDGE=true` 时启动 Trap 桥接。[桥接订阅](../../../server/apps/alerts/management/commands/snmp_trap_bridge.py#L115)未指定队列组，多个实例订阅同一消息源会各收一份，因此同一消息源只启用一个桥接实例。

## 进程可用与业务就绪分别看什么

| 检查对象 | 可以确认的范围 |
|---|---|
| [HTTP 进程](../../../server/support-files/release/supervisor/app.conf#L2) | Uvicorn 在 8000 端口提供 ASGI 服务，`APP_WORKERS` 默认 8。`/healthz` 免登录，返回 200 表示进程能处理请求，不访问数据库。 |
| [`/readyz`](../../../server/apps/base/health.py#L62) | 检查默认数据库连接。默认缓存是 Redis、Memcached 或数据库后端时，再执行写入回读。任一检查异常返回 503。[默认缓存选择](../../../server/config/components/cache.py#L22)在未配置 `REDIS_CACHE_URL` 时使用进程内缓存，探针跳过该项。见[探针测试](../../../server/apps/base/tests/unit/test_health_endpoints.py#L65)。 |
| NATS Listener | `NATS_NUMPROCS` 默认每副本 2 个进程。[监听器](../../../server/nats_client/management/commands/nats_listener.py#L411)按注册项订阅，普通订阅以完整主题为队列组。至少一项有效时才记录 `nats_listener_ready`，具体 RPC 仍需对应处理器订阅。 |
| Celery | 启用 Celery 后，[只读运行报告](../../../server/apps/core/management/commands/celery_runtime_report.py#L17)核对任务注册、启用的周期任务和路由。`--workers` 增加消费者检查，配合 [`--strict`](../../../server/apps/core/management/commands/celery_runtime_report.py#L94) 才会因报告中的异常退出非零。HTTP 探针不检查队列积压、任务注册或 Worker 在线状态。 |

## 队列归属和多副本预算

[`ENABLE_CELERY`](../../../server/config/components/celery.py#L33)未设置时默认关闭，[发布模板](../../../server/support-files/env/celery-runtime.env.template#L7)显式开启。启用后，生产者按[任务清单](../../../server/apps/core/celery_runtime/manifest.py#L3)和[路由实现](../../../server/apps/core/celery_runtime/routing.py#L14)选择队列。显式队列可覆盖默认路由，未映射的任务默认进入 `celery`。见[内存消息代理测试](../../../server/apps/core/tests/test_celery_routing_service.py#L22)。

- [执行池配置](../../../server/apps/core/celery_runtime/config.py#L46)启用四个通用池。`critical` 和 `notification` 各消费同名队列。`state` 还消费 `patch_maintenance`，`background` 还消费 `celery` 和 `dashboard_report_render`。作业和 OpsPilot 各有独立执行池，随应用安装启用。
- [关闭通用池](../../../server/apps/core/tests/test_celery_runtime_pure.py#L101)时不启动 Beat，补丁维护和报表渲染改用各自的消费者。作业和 OpsPilot 仍按安装情况启动。[Workflow Worker](../../../server/support-files/release/supervisor/workflow_worker.conf#L1)独立轮询 Conductor。已安装 Workflow 且未生成 `celery_state` 进程时，Supervisor 还启动本地触发调度和附件清理进程。
- [并发校验](../../../server/apps/core/celery_runtime/config.py#L77)把各池最大并发之和乘以 `CELERY_WORKER_REPLICAS`。全装且开启通用池时，单副本默认最大并发为 14，默认预算为 15。启用通用池的多副本部署必须显式指定 `CELERY_RUN_BEAT`，由部署方确保仅一个副本运行 Beat。副本数包含滚动升级时重叠运行的实例。详见 [Celery 运行时](celery-runtime.md)和[弹性运行手册](../../operations/celery-runtime-runbook.md)。

## 按需部署的外部服务

下表说明仓库中的部署样例和依赖方向。启用 Django 应用不会自动创建这些外部服务，Server 的 `/readyz` 也不检查它们。

| 部署单元 | 运行边界 |
|---|---|
| [APM](../../../deploy/apm/README.md) | [Compose 验证环境](../../../deploy/apm/compose.yaml#L89)通过区域 Collector 将链路送入 JetStream。系统 Collector 写 VictoriaTraces，聚合 Collector 写独立指标库。 |
| [RUM](../../../deploy/rum/README.md) | [Compose](../../../deploy/rum/compose.yaml#L191)将网关、控制器和维护进程放入 `dataplane` 配置组。网关依赖 Redis、VictoriaLogs、VictoriaTraces 和 MinIO，控制器通过 NATS 接收控制消息。 |
| [工作流](../../../deploy/workflow/README.md) | [本地 Compose](../../../deploy/workflow/compose.yaml#L2)单独启动 Conductor，默认映射到宿主机回环地址的 8091 端口。Server 与 Worker 通过 `CONDUCTOR_BASE_URL` 访问引擎。 |
| [中心系统 Vector](../../../deploy/system-vector/README.md) | [启动配置](../../../deploy/system-vector/bootstrap.yaml#L1)每 30 秒向 Server 拉取 YAML 快照。[配置接口](../../../server/apps/log/views/system_vector.py#L9)在部署凭据无效时返回 401，无已发布快照时返回 503。该配置只用于默认部署的中心系统 Vector。 |
| Stargazer | [Sanic 服务](../../../agents/stargazer/server.py#L21)单独注册 NATS、Redis 和采集运行时。Host Remote 的回调巡检在 Sanic 启动后运行。 |
