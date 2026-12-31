# Server 启动顺序与服务依赖边界

本文记录 Server 生产容器的启动顺序、初始化与运行期边界，以及修改相关代码时
必须遵守的依赖规则。图片用于辅助理解，本文文字和当前代码、配置是实现判断的
依据。

## 事实来源

修改启动脚本、初始化命令、服务依赖或部署配置前，必须核对：

- `server/support-files/release/startup.sh`
- `server/apps/core/management/commands/batch_init.py`
- `server/support-files/release/supervisor/`

## 阶段定义与启动不变量

- **启动期**：从 `startup.sh` 开始到执行 `supervisord -n` 之前，包括
  `batch_init` 及其调用的所有管理命令。
- **运行期**：`supervisord -n` 执行后，由 Supervisor 拉起并守护的 API、
  Worker、Beat、Listener 和 Bridge 等进程。
- `batch_init` 完成前，所有 Supervisor 管理的进程都必须视为**不存在且未就绪**；
  不得根据端口可访问、Broker 可连接或配置已生成推断其消费者已经启动。
- 基础设施可连接只表示传输通道存在，不表示对应的 API、消息消费者、RPC
  responder 或任务执行器已就绪。
- Supervisor 中相同 `priority` 只表示同一启动阶段，不保证进程间的启动顺序或
  就绪顺序。

## Server 生产容器启动顺序

1. `migrate`（关键初始化；失败时保留原始退出码并阻断后续启动）
2. `createcachetable`
3. `batch_init`（启动硬门禁，失败会使 `startup.sh` 退出）
4. `collectstatic`（每个副本都执行。多副本设置 `BK_SKIP_INIT=true` 时前三步由独立初始化容器执行）
5. 按安装模块、环境变量生成 Supervisor 配置，检查所有 Worker 的最大并发预算。
6. `supervisord -n` 拉起 API、Celery、NATS 和已启用的可选进程。

### 后台进程开关与升级

以下开关通过容器环境变量注入，修改后重启容器。升级前请核对既有长连接和 Trap 使用情况，未显式开启会停止接收。

| 环境变量 | 默认 | 作用 |
|---|---|---|
| `NATS_NUMPROCS` | `2` | 每个副本的 Listener 数量。原部署需要四个时可显式设置为 4 |
| `ENABLE_IM_LONG_CONNECTION` | `false` | 安装 OpsPilot 且设为 `true` 时，飞书和企微共用一个 `run_im_long_connection`，各自选主和重连。平台渠道仍需单独启用，URL 回调不依赖此进程 |
| `ENABLE_SNMP_TRAP_BRIDGE` | `false` | 安装告警中心且设为 `true` 时订阅 Trap，常规 SNMP 采集不受影响。现有订阅无队列组，同一消息源只启一个桥接实例 |

`INSTALL_APPS` 为空时视为全装。初始化阶段不能等待上述进程就绪。部署检查请运行 `python manage.py check`。
常驻管理命令和 Supervisor 启动的 Celery 进程跳过重复全站检查，保留模型和任务注册。
NATS 同步处理器默认共享每进程一条线程；缩容后比较 RPC P99、超时、队列拒绝及 JetStream 积压和重投。

安装 Workflow 后，Conductor 执行器始终独立运行。开启 Celery 时，唯一 Beat 每 15 秒向 `state` 投递一轮
Cron 触发、审批超时、投递重试、执行状态同步和完成回调，每小时向 `background` 投递过期产物清理（每批 100 条）。
两类消息分别在 15 秒和 1 小时后过期。已开始的轮次可以重叠，按记录使用现有行锁、幂等键、投递令牌和版本检查。
持续积压时检查调度成功间隔和过期消息数。Cron 按当前时间推进，不会补齐所有错过的周期。
单副本全装默认 `state` 自动伸缩范围为 1 至 2，若因排队持续延迟，可将 `CELERY_STATE_MAX` 提至 3，
此时默认六池最大并发之和为 15。其他配置需要按[运行手册](celery-runtime-runbook.md)重新核算预算。

该切换无需新增 Workflow 表。开启 Celery 后，非 Beat 副本也不启动本地调度器。关闭 Celery 时，仍由原有两个本地调度命令接管。
先停止旧调度、等待在途任务结束，再启用新调度。确认集群中恰好一个 Beat，不能把所有副本都设成 `CELERY_RUN_BEAT=false`。
回滚时先停新周期投递并排空对应任务，停用数据库中 `workflow_trigger_scheduler` 和 `workflow_artifact_cleanup` 两项周期记录，
再恢复旧调度器，避免新旧版本同时调度。

迁移失败时，启动脚本保留 `manage.py migrate` 的标准错误与退出码并停止容器，
不会执行缓存表、静态资源、批量初始化或 Supervisor。运维应先按迁移原始错误修复
数据库连通性、权限、锁冲突或坏迁移，再重新启动容器；若当前版本无法完成迁移，
回滚到上一镜像，并按迁移是否可逆决定是否执行 `manage.py migrate <app> <target>`。
数据库 Schema 是所有 Server ORM 读写和权限数据完整性的共同前提；旧或部分 Schema
会使核心 API、Worker 和 Listener 读取不存在的表或字段，并可能在混合 Schema 上产生
部分写入。因此迁移属于关键初始化，失败后继续拉起运行期进程不具备安全服务条件。

详见 [Celery 运行手册](celery-runtime-runbook.md)。作业队列由 job 独占，可用 `make -C server job-celery` 单独启动。
开启 Celery 后，报表渲染队列由 background 消费。同库最多同时领取两份。升级前排空旧渲染消费者，
完成 `operation_analysis.0047` 迁移后再启动新消费者。启动期不得投递任务并等待消费。

生产环境必须为 Render Worker 和后续 Delivery Worker 配置同一个受控共享目录
`DASHBOARD_REPORT_ARTIFACT_ROOT`。该目录只保存当前发送及必要重试窗口内的
短期 PDF，并按 Execution 子目录隔离；未配置时 Render 明确失败，不回退到容器
本地 `/tmp`。临时文件清理属于运行期能力，不得加入 `batch_init`。

CMDB 导入导出任务由公共 background Worker 执行，不新增 CMDB 专用 Supervisor 进程；维护补发进入 state，日清进入 background。
任务数据库领取约束多副本全局导入导出并发为 2，维护补发和日清也走默认队列。
15 分钟协作预算由数据库截止时间和执行令牌检查；上游原生 prefork 的任务 soft/hard time limit 保留，超时与远端操作是否完成不能混为一谈。
复用 `cmdb-config-file` 桶；不在启动期调用任务或声明额外桶。API 只接纳和投递，文件处理在 Celery 中执行。

## Stargazer 独立服务启动边界

Stargazer 已移除 ARQ Worker。其容器只启动 Sanic 进程；Sanic 在
`before_server_start` 中建立普通异步 Redis Client、初始化统一采集运行时，并在
`after_server_start` 启动事件循环延迟采样和 Host Remote callback sweeper。

- 不再要求“先启动 Stargazer Worker”，仓库也不再包含 Worker Supervisor 配置；
- Redis 可连接是新采集任务安全接纳的硬条件，因为运行租约和 fencing 采用 fail-closed；
- NATS responder 和 Host Remote 下游仍属于运行期依赖，不能在 Server `batch_init` 中调用并等待；
- callback sweep、重试和可重建状态对账只能在 Sanic 启动后执行，失败不得形成 Server 启动循环；
- 停服时先停止接纳，宽限等待/取消运行，再停止 callback/观测任务并关闭 NATS、Redis。

## 启动期允许与禁止事项

`batch_init` 只能执行确定性的本地初始化、必要的数据库初始化，以及明确属于
启动硬依赖的基础设施操作。所有操作都应可重复执行；非关键、可重建的外部资源
失败不得阻断服务启动。

禁止在启动期：

- 调用 Django API、Celery Worker、Celery Beat、`nats_listener`、SNMP Bridge
  或其他由当前容器 Supervisor 启动的进程。
- 发起需要上述进程消费或响应的 HTTP、RPC、NATS request/reply、消息投递确认
  或异步任务，并同步等待结果。
- 用 `sleep`、延长超时、无限重试或健康检查等待尚未进入启动阶段的运行期进程。
- 仅捕获异常后继续保留错误阶段的依赖；容错不能消除循环依赖。
- 因为 NATS Broker 可连接，就假定 Server 的 NATS responder 已经就绪。

需要运行期服务的对账、同步和外部资源声明，应移到 Supervisor 启动后的运行期
入口，例如幂等的后台任务、定时任务或带重试和补偿的对账流程。必要时启动期只
记录“待处理”状态，由运行期消费者接管，不得同步等待处理完成。

## CMDB 字段元数据缓存（运行期按需构建）

CMDB 的全文检索排除字段、organization/user 字段映射和单模型 attrs 都是可从
模型事实重建的查询投影，不属于启动硬依赖。`CmdbConfig.ready()`、`batch_init`
和 `runserver` 启动阶段均不得读取、清理或预热这些缓存。

- 全局字段元数据在运行期首次读取时查询模型事实，一次构建并发布完整快照；
- 单模型 attrs 在首次读取时按 `model_id` 加载，不随全局快照批量预热；
- 模型或字段结构写入成功后失效相关模型和全局快照，字段分组与唯一规则变化只
  失效对应模型 attrs；后续读取按需回源；
- 缓存读写异常不得阻断事实源读取或模型写入；事实源读取、解析失败必须沿调用
  链返回，不得发布空快照掩盖故障；
- 运维可在 Server 运行环境执行 `python manage.py refresh_cmdb_field_cache` 刷新
  全局快照，或添加 `--model-id <model_id>` 刷新单模型 attrs。刷新失败保留旧值并
  返回非零退出码。

缓存键使用 v3 命名空间。全文检索排除项按「模型 ID|属性 ID」保存，与 v2 的全局
属性 ID 列表隔离；旧键只在相关失效或全量清理时定向删除，不需要在部署启动链中
增加一次性清理步骤。
多进程生产部署须配置现有的 `REDIS_CACHE_URL`，使失效通知作用于所有进程；默认
LocMem 后端仅适合单进程开发与测试。

APM 的 Collector、Trace/Metric Store 和通知 responder 健康检查属于这类运行期
任务。通知 responder 必须通过 System Management 公开探针实际确认消费者已注册；
探针超时或 responder 缺失只更新 `notification_responder=degraded`，不得退出或重启
API、Worker、Listener，也不得被移动到 `batch_init`。

## 已知故障链

下面的依赖会形成自锁，禁止重新引入：

```text
startup.sh
→ batch_init
→ cmdb / reconcile_node_mgmt_sync
→ 发起 NATS RPC
→ nats_listener 尚未启动，RPC 失败或超时
→ batch_init 非零退出
→ startup.sh exit 1，supervisord 不执行
→ nats_listener 始终无法启动
```

增加重试、延长超时或捕获异常都不会消除这条循环依赖。正确处理方式是把对账
操作移到运行期，或由启动期仅记录待处理状态，再由运行期任务幂等接管。

## CMDB 启动种子与一次性修补

`batch_init` 里的 CMDB 初始化按内容哈希和完成标记决定要不要再跑。哈希和完成标记都写在 PostgreSQL 表 `cmdb_cmdbrepairstate`（`CmdbRepairState`）。一行一个阶段：`stage` 区分种类，`fingerprint` 存 SHA-256，`completed=True` 表示已经做完。不写文件、图库或 Redis。

- 种子：`seed:model_config` 是 `model_config.xlsx` 的字节哈希。`seed:oid` 是 `systemoid.json` 与 `systemoid.meta.json` 拼在一起的哈希。`seed:port_fingerprint`、`seed:process_fingerprint` 是内置目录的稳定 JSON 哈希。没有记录或内容和当前不一致就执行对应命令；记录匹配且阶段完成就跳过。
- 模型种子的哈希只在 `model_init` 和 `init_display_fields --models-only` 都成功之后写入。展示定义失败不让启动失败，也不写哈希，下次启动两步都再跑。手动 `model_init` 成功后自己写哈希；`batch_init` 传 `--skip-seed-record`，由编排器在展示定义成功后写。
- 一次性阶段：`field_groups_backfill`、`field_constraints`、`model_organization`、`collect_task_team`。没有记录或未完成才执行。字段分组启动只补缺失分组和缺失属性，不改已有 `order` 和 `attr_orders`。约束迁移出错不标完成、也不让启动失败。模型组织修补失败只记警告。采集任务补团队在命令成功返回后才标完成，命令抛错仍让启动失败。
- 目录命令 `init_oid`、`init_port_fingerprint`、`init_process_fingerprint` 在非 dry-run 成功后写自己的哈希。节点同步对账和停用历史 UUID 周期任务每次启动仍执行。实例 UUID 迁移和腾讯云标签改列表仍是手工命令。
- 命令在写完成标记之前抛错或退出，行保持缺失或旧哈希，下次启动再执行。已经写进图库的内容靠各命令自己的幂等再写一遍。多副本第一次同时启动可能各跑一次，不另加分布式锁。

## CMDB 显示字段回填（运行期收敛，非启动硬依赖）

实例 `_display` 是由 organization、user、enum、tag、table 原值算出的派生字段。新建和修改实例时，保存逻辑已经写入这份文本。存量回填只补历史实例，失败不影响实例读写。

- 启动期：只有 `seed:model_config` 缺失或变化时才执行 `init_display_fields --models-only`，给模型补 `_display` 字段定义。只补定义时不加载用户表和组织表。新写下的 `_display` 定义只打开 `display_backfill:<model_id>`，不把全局 `display_backfill` 改回未完成。
- 启动期入队：停用历史周期任务 `cmdb_display_field_backfill`。全局阶段未完成、游标还在，或任一模型阶段未完成时，`backfill_cmdb_display_fields.delay(force=False)`。全局已完成且没有未完成的模型阶段则不投递。Broker 不可达只记告警，不让 `startup.sh` 退出；下次启动看到未完成再投递。
- 完成状态和游标记在 `CmdbRepairState`。全局阶段是 `display_backfill`。单模型阶段是 `display_backfill:<model_id>`。不用会过期的缓存。
- 运行期：全局阶段未完成时按实例 id 扫全部带展示字段的模型。全局已完成时，一轮只处理一个未完成的模型，实例查询不包含其他模型。计算值和已有 `_display` 相同则不写。单次任务有实例数上限，未扫完则 1 秒后继续。一个模型做完后若还有其他模型未完成，继续预约；全部做完才停用周期任务。查询失败、软超时或锁被占用时，60 秒后自己再投一次。
- 手动补偿：`python manage.py init_display_fields` 仍可在运行期扫完全部实例。无模型参数的强制请求仍会把全局阶段改回未完成。

## CMDB 实例形态清洗（运行期一次性，非启动硬依赖）

实例组织、列表字段上的标量、以及种子里有变化的唯一规则，都不再在 `batch_init` 里读实例全文。

- 启动期去掉实例组织全表修复，也不再同步执行 `cmdb_migrate_scalar_to_list`。
- 阶段记在 `CmdbRepairState`：组织、标量改列表、每个有变化的唯一规则。顺序固定，前一个没完成时后一个不查实例。
- 启动时如果组织、标量或任一唯一规则阶段未完成，只 `repair_cmdb_instance_shape.delay()` 一次。不注册 crontab。Broker 不可达只记告警，下次启动再投递，从游标继续。
- 任务每页 500，单轮最多 2000 条；没做完就 1 秒后预约自己。唯一规则一轮只处理一个模型，看完该模型的规则字段再决定，不受 2000 条切开。
- 阶段完成后，启动不再投递，也不抽查。要重做时，人工清掉对应阶段的完成标记。`cmdb_migrate_scalar_to_list` 只清掉标量阶段并投递同一次任务，命令自己不扫表；`--dry-run` 不改完成标记。
- 唯一规则冲突时保留原规则，并记下种子指纹。指纹不变不再扫这个模型。界面导入模型仍同步校验，冲突直接报错。

禁止把实例全量重写放回 `batch_init`。端口要等 `batch_init` 结束才开，实例扫描留在启动期会把健康检查挡在监听之前。

## CMDB ci_context 全量重摊（运行期收敛，非启动硬依赖）

`cmdb_ci_context` 是图关系的 PostgreSQL 投影。图写入后的增量重算走 pending + `*/5` drain；表刚创建或环境尚未摊过时需要一次全量。

- 启动期：`batch_init` 只 `ensure_ci_context_rebuild_periodic_task()`。周期任务仍启用时才 `rebuild_ci_context_runtime.delay()`。任务已停用后，种子变化也不会再打开它。Broker 不可达只记告警，不让 `startup.sh` 退出。
- 禁止在 `batch_init` / `startup.sh` 同步执行 `rebuild_ci_context`。
- 运行期：Worker 按页重算应用，未完成则 1 秒后续跑，查询失败停在游标上，由 `*/5` 周期任务重试。完成后禁用周期任务，后续启动不再入队。
- 手动补偿：`python manage.py rebuild_ci_context`。

## CMDB 实例 UUID 清洗（运行期收敛，非启动硬依赖）

CMDB 实例 UUID 结构迁移为 Django `0045_instance_uuid_transition`（仅 schema）。
存量图节点 / 边端点 / PostgreSQL 活动引用的数据清洗（含订阅快照、采集
instances/结果快照、Operation snapshot/未成功 Outbox；不迁变更历史 JSON 与
系统操作日志）：

- 维护命令：`migrate_cmdb_instance_uuid_runtime --dry-run|--apply|--verify`（编排 CMDB + OA）
- 维护命令：`migrate_cmdb_instance_uuid_refs --dry-run|--apply|--verify`
- 维护命令：`migrate_oa_cmdb_instance_uuid_refs --dry-run|--apply|--verify`

部署链路约定：

- `batch_init` **只**调用 `disable_uuid_migration_periodic_task()`，删除历史
  `cmdb_instance_uuid_migration` Beat 条目；**不** `delay`、**不**同步 `--apply`；
- **禁止**在 `batch_init` / `startup.sh` 同步执行 `--apply` 并阻断 `supervisord`；
- 存量清洗改为维护窗口手工执行 `migrate_cmdb_instance_uuid_runtime`；
- 图实例和图关联边分开记完成。两边都完成后，清洗命令直接返回，不再分页读实例，也不再把全部关联边装进内存。只剩边未完成时，做一次边收尾，并按需加载端点 UUID；
- 运营分析各模型阶段都完成后，不再预加载全图 UUID；
- 采集结果快照在阶段完成后，只处理更新时间晚于该阶段记录的采集任务；
- 多进程用缓存锁互斥。Celery 任务名仅消化升级前已入队的消息，不再注册周期任务。

大流量切换仍可用维护窗口停写后手动 `--apply/--verify` 留证据；见
`docs/operations/cmdb-instance-uuid-cutover.md`。

禁止把清洗失败用 `migrate || true`、吞异常或 `sleep` 掩盖后继续恢复写流量
（指启动硬门禁路径；运行期任务的失败重试不属于启动门禁）。

## 节点管理内置采集器预置配置刷新

`node_init` 导入采集器目录时，只比较库中和文件里的 `default_config`。相同则不查节点配置。不同则在本地数据库里按 500 行一批改写该采集器 `is_pre=True` 的预置正文，正文相同不写，然后才写入新的 `default_config`。这是本地 ORM 操作，不依赖 Supervisor 进程，只在模板变化的那次启动付出时间。某个采集器刷新失败只记 ERROR 并保留旧 `default_config`，不阻断启动，下次启动重做。见 [历史记录 builtin-collector-preset-refresh](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/builtin-collector-preset-refresh/spec.md)。不得扩大成每次启动扫描节点。

## 作业凭据升级顺序

使用系统凭据仓库时，先应用 [Job 迁移 0022](../../server/apps/job_mgmt/migrations/0022_jobexecution_credential_actor.py)，再更新 HTTP、NATS、Job Worker 和 Beat。带口令的 SSH 私钥还需要升级对应区域的 Ansible 执行器和承担 SCP 分发的 NATS 执行器。旧 Worker 无法消费仓库绑定，回退前先处理已绑定目标并排空在途执行。恢复手填配置时由操作者重新提供凭据。

## 中心 Vector 的初始配置

发布前通过 [system_vector_token](../../server/apps/log/management/commands/system_vector_token.py) 确保[初始快照](../../server/apps/log/services/log_extractor/publication.py)存在。没有提取规则时也需要完整的空规则拓扑。部署探测应阻止无快照的中心 Vector 启动。快照重建失败不得阻断通用 Server 启动。

验收时核对中心 Vector 常驻消费 NATS 后写入 VictoriaLogs 的提取结果。回退前保留最后成功的快照。如需移除快照存储，先停止 HTTP provider 并恢复静态中心配置。

## Agent 修改检查清单

OpsPilot 的 `batch_init` 只调用 `init_skill_templates` 播种可移植模板，不再调用 `init_chatflow` 创建成品智能体与工作台。模板目录在数据库事务中同步，仅访问发布文件和本地 ORM，不等待 Supervisor 消费者。升级不删除或改写已有智能体和工作台；历史内置实例的标识、配置、关联和历史数据均原样保留，不以是否使用作为处理条件。旧手动命令 `init_llm`、`init_chatflow` 也统一同步模板，不再恢复旧成品。

新增或调整初始化操作前，必须逐项确认：

1. 标明调用方和被调用方分别属于启动期、运行期还是独立基础设施。
2. 查明被调用方由谁、在何时启动；若由当前容器 Supervisor 启动，则启动期
   禁止依赖。
3. 区分“Broker/端口可达”和“消费者/responder 已就绪”，不得混为一谈。
4. 明确失败是否应阻断启动；非关键操作必须移到运行期并具备幂等、重试和补偿。
5. 覆盖依赖缺失、响应超时、重复执行和容器重启场景的测试。
6. 启动顺序或依赖关系发生变化时，同步更新本文及下列图表。

## 图表

- [项目服务与依赖拓扑](assets/project-service-dependency.png)
- [Server 启动顺序、初始化边界与禁止依赖](assets/server-startup-dependency.png)
- [两页可编辑 Draw.io 源文件](assets/project-service-dependency.drawio)
### Stargazer 采集运行时的 Redis 例外

Stargazer 的 Redis 运行状态不是可延后声明的外部资源：任务重入、租约心跳、fencing 和跨 Pod 回调抢占都依赖它保证同一任务不会并发产生副作用。因此启动时的 `PING` 失败会主动阻止 Stargazer 就绪；这属于采集安全的关键依赖，而不是用同步等待掩盖 Supervisor 内部启动顺序。ARQ 队列及其 worker 依赖已移除。
