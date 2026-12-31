# Celery 任务与工作进程

代码基线 `0d906e18`。业务代码和 Beat 都能投递任务。生产者按任务注册名和显式路由选队列，工作进程按启动参数 `-Q` 消费。消费者还需要在本地注册该任务才能执行。

```mermaid
flowchart TD
    C[应用周期配置] --> P[(PeriodicTask)]
    P --> B[Beat 判断到期]
    B --> R[生产者选择队列]
    A[业务调用 delay 或 apply_async] --> R
    R --> Q[消息代理中的队列]
    Q --> W[订阅该队列的 worker]
    W --> T[调用本地注册的任务]
```

## 周期任务如何触发

[Celery 应用](../../../server/apps/core/celery.py)读取 Django 的 `CELERY_*` 配置，用 `autodiscover_tasks()` 发现任务。
[配置组件](../../../server/config/components/celery.py)在 `ENABLE_CELERY=true` 时启用公共路由和数据库调度，按已安装应用合并各自的 `CELERY_BEAT_SCHEDULE`。消息代理由 `CELERY_BROKER_URL` 指定。

1. Celery 应用触发 `on_after_finalize` 时，[`setup_periodic_tasks`](../../../server/apps/core/celery.py)按配置项名称创建或更新 `PeriodicTask`，写入任务名、周期和参数，启用该行并在描述中记录配置指纹。配置显式指定队列时才更新该行的 `queue`。
2. 对已退出配置的受管任务，`CELERY_BEAT_SCHEDULE_RECONCILE_MODE` 默认取 `shadow`，只报告候选。快照完整时，`enforce` 可停用指纹仍匹配的任务。`restore` 只恢复带对应停用标记且指纹匹配的任务。见[周期表事务与所有权测试](../../../server/apps/core/tests/test_celery_setup_periodic_orm_service.py)。
3. [`FutureLastRunDatabaseScheduler`](../../../server/apps/core/celery_runtime/beat_scheduler.py)读取周期表。若已启用任务的 `last_run_at` 指向未来且偏差超过 60 秒，调度器先在内存中从当前时间续算，下次调度时再更新数据库。见[时钟回拨测试](../../../server/apps/core/tests/test_beat_future_last_run.py)。

## 队列与消费者

显式投递选项、任务声明或 Beat 行中的队列可覆盖公共路由。未指定队列时，[`route_task`](../../../server/apps/core/celery_runtime/routing.py)按完整注册名查 [`TASK_ROUTES`](../../../server/apps/core/celery_runtime/manifest.py)。
没有显式队列且未映射的任务进入 `celery`。路由器对非 `celery.*` 的未映射名称每进程每 60 秒最多告警一次。[路由测试](../../../server/apps/core/tests/test_celery_routing_service.py)用内存消息代理核对实际投递队列和参数。

启用 Celery 并安装全部应用时，[`RuntimeConfig.from_env`](../../../server/apps/core/celery_runtime/config.py)按下表生成每个副本的工作进程。每行是一个 worker 主进程，并发范围指该进程管理的子进程数。

| 工作进程 | 消费队列 | 默认最小并发 | 默认最大并发 |
|---|---|---:|---:|
| `critical` | `critical` | 1 | 2 |
| `notification` | `notification` | 1 | 2 |
| `state` | `state`、`patch_maintenance` | 1 | 2 |
| `background` | `background`、`celery`、`dashboard_report_render` | 1 | 4 |
| `job` | `job` | 1 | 2 |
| `opspilot` | `opspilot_channel`、`opspilot_wiki`、`opspilot_maintenance`、`opspilot_chat_parse` | 1 | 2 |

`INSTALL_APPS` 为空表示全装。`job` 和 `opspilot` 分别随 `job_mgmt` 和 `opspilot` 启用。两者的最大并发分别由 `JOB_CELERY_CONCURRENCY` 和 `OPSPILOT_CELERY_CONCURRENCY` 指定。

`ENABLE_CELERY` 未设置时默认为 `false`，[发布配置模板](../../../server/support-files/env/celery-runtime.env.template)显式设为 `true`。关闭时不启动前四个通用池和 Beat，作业与 OpsPilot 仍按安装情况启动。补丁维护和报表渲染各自启动独立消费者，此时生成的配置中没有消费者订阅 `celery`。见[开关与部分安装测试](../../../server/apps/core/tests/test_celery_runtime_pure.py)。

## 报表订阅如何从扫描转到渲染

1. [报表周期配置](../../../server/apps/operation_analysis/config.py)让 Beat 每分钟投递 `operation_analysis.scan_due_dashboard_report_subscriptions`。默认由 `state` 消费，[`DueSubscriptionScanner.scan`](../../../server/apps/operation_analysis/services/due_subscription_scanner.py)每轮最多选取 50 条到期订阅。
2. [`create_scheduled`](../../../server/apps/operation_analysis/services/execution_service.py)为符合条件的订阅创建执行记录和输入快照。事务提交后，`_dispatch_render` 只传执行 ID，投递到任务显式声明的 `dashboard_report_render` 队列。投递抛错时，只将仍为 `PENDING` 的记录改为 `FAILED`。
3. `background` 执行 [`render_dashboard_report_task`](../../../server/apps/operation_analysis/tasks/tasks.py)。`claim_render` 通过数据库的 [`render_slot` 唯一约束](../../../server/apps/operation_analysis/models/subscription_models.py)在共享同一库的消费者间分配名额。`DASHBOARD_REPORT_RENDER_CONCURRENCY` 默认 2，上限 2。名额满时，系统尝试重新投递，指定延迟 5 秒执行，当前任务返回。
4. 领取成功后，[`ExecutionOrchestrator.execute`](../../../server/apps/operation_analysis/services/execution_orchestrator.py)负责渲染、投递、业务重试和结果写回。任务自身设置 `max_retries=0`，在 `finally` 释放名额。若子进程被强杀，后续领取会回收已超过任务硬时限加 60 秒的名额。见[并发领取、投递失败与名额回收测试](../../../server/apps/operation_analysis/tests/test_render_capacity_service.py)。

## 启动与并发预算

[发布脚本](../../../server/support-files/release/startup.sh)默认先执行迁移和 `batch_init`。任一失败就停止启动。`BK_SKIP_INIT=true` 时由独立初始化容器完成这些步骤。[启动器](../../../server/apps/core/celery_runtime/launcher.py)在本地校验配置，原子替换 `celery.conf`。发布脚本清理旧进程配置后启动 Supervisor。因此，`batch_init` 不能依赖同容器 worker 的响应。见[启动依赖](../../operations/server-startup-dependencies.md)与[启动顺序测试](../../../server/apps/core/tests/test_release_startup_service.py)。

- 每个 worker 使用 `prefork`、`--autoscale=MAX,MIN` 和预取乘数 1。子进程默认执行 200 个任务或内存超过 512000 KiB 后回收。回收发生在任务结束后，在途任务的瞬时内存仍可能超过阈值。
- 启用 Celery 且安装全部应用时，单副本默认有 6 个 worker，执行子进程合计 6 至 14 个。`CELERY_WORKER_REPLICAS` 乘以已启用各池的最大并发之和不得超过 `CELERY_TOTAL_CONCURRENCY_LIMIT`，后者默认 15。超预算时启动器报错退出。升级时同时运行的同构副本也计入预算。
- 启用 Celery 时，单副本默认运行 Beat。多副本必须显式指定 `CELERY_RUN_BEAT`，部署方负责保证只有一个副本开启。启动器只检查本副本配置，不提供跨副本选主。
- 安装 Workflow 后，[编排执行器](../../../server/support-files/release/supervisor/workflow_worker.conf)独立运行。启用通用池时，Beat 按[编排周期配置](../../../server/apps/workflow/config.py)投递触发调度和产物清理，[任务](../../../server/apps/workflow/tasks.py)每次只调用一轮命令。关闭通用池后，两个本地常驻命令接管调度。见[编排调度切换测试](../../../server/apps/workflow/tests/test_periodic_tasks_service.py)。

## 运行证据与边界

[生命周期观测](../../../server/apps/core/celery_runtime/observation.py#L150)在各进程内汇总发布、开始和结束事件。`published` 记录于 `before_task_publish`，只能证明生产者尝试投递，无法确认消息代理已接收。计算排队时长时会扣除预定执行时间前的等待，缺少发布头时记为未知。观测失败不影响任务执行。见[排队时长与异常隔离测试](../../../server/apps/core/tests/test_celery_observation_pure.py)。

[`celery_runtime_report --workers --strict`](../../../server/apps/core/management/commands/celery_runtime_report.py)核对本地注册、Beat 有效路由、远端注册、消费队列和进程池配置。节点回复不全或路由冲突会使检查失败。[队列统计](../../../server/apps/core/celery_runtime/diagnostics.py)只对 Redis 读取待消费数量，其他消息代理或读取失败时显示 `null`。

[`celery_routes`](../../../server/apps/core/management/commands/celery_routes.py)默认只预览指定周期任务的路由变更。[应用与恢复逻辑](../../../server/apps/core/celery_runtime/periodic_routes.py)只改 `queue`、`exchange`、`routing_key`，应用前保存快照，恢复时拒绝覆盖后续修改。变更周期表不会搬迁已入队的消息。

[Redis 集成测试](../../../server/apps/core/tests/test_celery_runtime_integration.py)使用临时消息代理和探针任务核对队列归属、伸缩、超时与子进程回收。生产负载下的内存峰值与排队时延仍需在目标部署验证，详见[Celery 运行手册](../../operations/celery-runtime-runbook.md)。

发布前还需验证目标环境的混合版本回滚、真实任务时延和容量。见[发布前待核对事项](../../validation/celery-runtime.md#发布前待核对事项)。

## 历史分析与演进边界

以下为 2026-10-30 的设计和验收背景。旧队列归属、任务数量和并发预算只适用于原基线。当前配置见上文[队列与消费者](#队列与消费者)。

<details>
<summary>工作负载隔离与有界弹性设计 · 7fc417be88</summary>

## 基线与范围

基于 TencentBlueKing/bk-lite master `7fc417be88`（2026-10-30 刷新）。用户确认仅做架构改造，使用通用配置、不分机器档位。整机16–32GB包含所有组件，不推断并发1够用。

旧 `dd39ab8c23` 调研包含88项定义，已被[当前182项清单](../../reviews/celery-workload-isolation/celery-current-task-inventory.md)替代。新基线已有 prefork、按任务数/内存回收、OpsPilot/报表/补丁维护专用消费者；这些是现状，不能为套用旧计划移除。

## 执行拓扑

默认队列工作负载分为四个独立 worker：

| Worker | 队列 | 职责 |
|---|---|---|
| critical | critical | 监控/日志/APM/RUM 检测与告警生命周期 |
| notification | notification | 通知、outbox 交付与补偿，隔离慢外部 I/O |
| state | state | 节点/作业/采集/导入导出状态收敛与补偿 |
| background | background、celery | CMDB 关联、导入导出、采集、批处理；承接未知及历史消息 |

既有 OpsPilot 四队列、dashboard_report_render、patch_maintenance 保留原专用 worker、原并发变量和原任务显式 queue，不合并进四池。完整安装有7个 Celery worker 主进程（原来4个），非“每个模块/每个队列新建 worker”。队列名本身不是内存成本主因，进程及依赖副本才是。

准确名称清单182项：critical12、notification22、state20、background94、既有专用34。清单支持装饰器显式 name 和模块级常量，不能从源码函数路径直接猜注册名；每个显式 queue 都有测试验证保留。静态定义不代表实际已安装注册，严格运行检查仍须核对生产者、Beat 和远端 worker 注册。

## 弹性、回收与内存预算

保留 Celery5.4 原生 prefork。四池使用 `--autoscale=MAX,MIN`、`--prefetch-multiplier=1` 和唯一节点名前缀；不混用旧 CELERY_CONCURRENCY。收缩等待 AUTOSCALE_KEEPALIVE 默认60秒。MIN≥1、MIN≤MAX；critical/notification/state默认MIN=1、MAX=2，background默认MIN=MAX=1，总并发上限默认12。环境变量逐项覆盖，显式空值或非法值仍报错。旧CELERY_CONCURRENCY仅提示废弃并忽略，不影响新池范围。

保留上游 CELERY_MAX_TASKS_PER_CHILD（默认200）与 CELERY_MAX_MEMORY_PER_CHILD（默认512000 KiB）以及任务自身软/硬超时、ACK、重试声明。没有自定义执行池或 threads 兼容层。回收发生在子进程完成任务之后，内存阈值不是单任务实时硬内存上限。

Linux验证发现：Celery5.4的传递依赖可解析到Kombu5.7，而其Redis传输要求redis-py≥6.1，与项目redis==5.0.1冲突。生产依赖和独立验收依赖统一锁定Kombu5.6.2，通过真实Redis验证连接及消息行为，避免仅凭导入检查判断worker可用。

所有同时运行同构副本的容量预算：

`CELERY_TOTAL_CONCURRENCY_LIMIT ≥ replicas × (四池 MAX 总和 + DASHBOARD_REPORT_RENDER_CONCURRENCY + 1个补丁维护槽 + 已启用 OpsPilot 的 OPSPILOT_CELERY_CONCURRENCY)`

报表和补丁 worker 在当前 release 固定安装，必须计入；INSTALL_APPS为空或包含opspilot时再计入其并发。部署升级新旧实例重叠也必须占预算。多副本显式声明唯一 Beat 归属。该校验是进程并发预算，不是内存控制器：API/NATS/数据库/图库/算法服务、子进程RSS、COW破坏及任务内部并发均需现场测量。默认值用于单实例有界启动，不宣称满足生产时延或整机容量；总上限不随池范围或副本数自动扩大。

## 启动与配置

Django 和启动器共用 .env 加载器，以当前工作目录向上查找，已导出环境变量优先。release 保留 migrate失败立即停止、batch_init及专用进程条件清理流程；batch_init完成后用纯本地配置解析生成默认四池及Beat配置，替代旧默认worker和独立beat.conf。生成器不注册业务任务，不访问DB/broker，不等待运行期进程。错误容量配置属于资源边界错误，禁止启动不受控消费者，给出具体变量修复提示；外部可选资源的失败策略保持上游。

新默认worker仍加载共享Django应用，不通过伪造精简注册来节省内存；后续若考虑裁剪，必须另行验证信号、模型与任务依赖。

## 路由、观测及迁移

公共路由按准确任务名分配；显式投递/装饰器/Beat路由优先，保留既有业务契约。未知任务进入celery，由background消费并限频记录诊断。仅声明新队列不能迁移已有积压，11,072条现场队列数据不能当作全部流量构成。

只读 `celery_runtime_report --workers --strict` 核对版本、本地注册、Beat最终路由、各节点完整回复、队列消费者数、实际并发、原生池实现与目标任务注册。保留专用消费者并纳入检查；未知指标输出null，不能当作0。注册诊断通过ContextVar和CLI入口保护避免触发周期表自动同步。

`celery_routes` 默认dry-run，仅修改明确ID列表的queue/exchange/routing_key，事务行锁、独占快照、恢复冲突校验。显式改路由会使上游周期表所有权指纹不再匹配，视为人工接管；不伪造或刷新所有权，不更改业务参数/周期/启停。回滚仍检查任务名及三个字段，避免覆盖后续修改。

公共日志使用项目celery_logger，稳定模板和惰性参数；只记录有界任务/队列标签、时间桶及状态，不记录参数、正文和异常详情。进程内计数每100事件或下次活动距上次超过60秒汇总，退出时尽力flush；这不是可靠审计总账，不能称为精确全局计数。排队时长扣除正常ETA等待，缺发布头/时钟偏差显式未知。

迁移先保留旧消费者、准备新消费者并验证路由，温和排空旧worker后切生产者和唯一Beat，所有重叠容量计入预算。回滚需继续消费新旧队列直至排空；禁止purge、批量重投和强杀繁忙任务。任务槽隔离不消除共享DB、CPU、内存和磁盘争用，不解决同池内部业务耗时问题。

## 验证与发布门槛

测试覆盖准确注册名、既有专用队列、CMDB导出/批量关联路由、四池与专用池总预算、ORMdry-run及恢复冲突、只读诊断、上游Beat所有权同步、启动空环境/重复/迁移失败，以及真实Redis隔离/伸缩/ETA/重试/软硬超时/回收。

`make test`、目标Linux镜像、全组件同时MAX峰值、升级重叠、真实任务时延和混合版本回滚必须单独记录结果；本机探针不能替代生产容量验收。未完成项保留在[发布前待核对事项](../../validation/celery-runtime.md#发布前待核对事项)，草稿PR不等于上线批准。详见[验收记录](../../validation/celery-runtime.md)。

</details>
