# Celery 弹性运行手册

发布前须在目标 Linux 镜像验证实际应用组合、峰值容量和升级重叠。以下默认值针对单副本全模块安装。

## 1. 配置与启动

原默认工作负载拆为四类独立 worker：`critical`（告警）、`notification`（通知/回调）、`state`（节点状态/控制）、`background`（重后台）。后台同时消费历史 `celery` 队列；新注册但未映射的任务落到该默认队列并产生限频提示。路由清单在 `server/apps/core/celery_runtime/manifest.py`，不按模块通配。直接函数调用不受任务路由影响。

每池保留上游原生 prefork，使用 `--autoscale=MAX,MIN` 伸缩。MIN≥1，MIN≤MAX；MIN=MAX 可固定容量。启用 `ENABLE_CELERY=true` 后，未设置的新参数使用以下单实例默认值，无需逐项填写；[配置模板](../../server/support-files/env/celery-runtime.env.template) 可直接作为覆盖参数参考。命令示例均在 `server/` 执行。

| Worker | MIN | MAX |
|---|---|---|
| critical | 1 | 2 |
| notification | 1 | 2 |
| state | 1 | 2 |
| background | 1 | 4 |
| job（安装 job_mgmt） | 1 | 2 |
| opspilot（安装 opspilot） | 1 | 2 |

全装默认 6 个 Worker 主进程，最低 6 个、最高 14 个执行子进程。`CELERY_TOTAL_CONCURRENCY_LIMIT` 默认 15。
`job` 仅由作业池消费。补丁维护 `patch_maintenance` 由 state 消费，启用通用池时 `dashboard_report_render` 始终由 background 消费。
保留任务名和队列名。验证补丁超时收敛、报表峰值内存和批处理等待时间后再切流量。

环境变量逐项覆盖默认值；显式空值、非正整数、MIN>MAX或总并发超预算仍报错，不自动放大总预算。旧 `CELERY_CONCURRENCY` 仅记录废弃提示并忽略，不再阻断启动，也不复制到四池。多实例/升级重叠仍须设置副本数、唯一Beat归属和足够的显式总预算；默认15不会随副本数增长。

```bash
python -m apps.core.celery_runtime.launcher --check
# 每行分别在独立终端运行，按已安装模块选择。
make celery POOL=critical
make celery POOL=notification
make celery POOL=state
make celery POOL=background
make celery POOL=job
make celery POOL=opspilot
```

release 在初始化后按 `RuntimeConfig` 生成所有 Worker 和 Beat 的配置，清理旧的独立配置文件，随后启动 Supervisor。
关闭 `ENABLE_CELERY` 仅关闭四个通用池和 Beat，保留独立的补丁、报表及按模块启用的作业、OpsPilot 消费者。

`JOB_CELERY_CONCURRENCY` 和 `OPSPILOT_CELERY_CONCURRENCY` 指定各自的最大并发。
`DASHBOARD_REPORT_RENDER_CONCURRENCY` 默认 2，可调为 1，大于 2 的值按 2 执行。各副本应配置一致。
共享同一业务库的消费者通过报表执行记录上的唯一名额限制并发。名额从领取保持到渲染和投递结束，覆盖同一次执行内的重试。
名额已满时记录保持 pending，5 秒后重新入队，不占用子进程等待。正常返回或抛错时立即释放。
若子进程被强杀，后续领取在任务硬时限加 60 秒后回收遗留名额。硬时限取执行超时与宽限之和，默认 420 + 30 秒。
检查积压时同时看 pending 等待时间、执行状态和 background 普通任务等待时间。不可仅按业务终态清空名额。

升级时先停止旧渲染消费者并等待在途任务结束，再迁移 `operation_analysis` 到 `0047` 并启动新消费者。
旧版本不写入名额，混跑无法保证上限。回滚前停止新消费者并排空在途任务，回退应用后可保留可空字段。
需要回退数据库时，先检查 `python manage.py migrate operation_analysis 0046 --plan`，确认没有其他依赖变更再执行。
所有执行池的 MAX 之和乘以 `CELERY_WORKER_REPLICAS` 必须不超过显式总预算，升级重叠也要计算在内。

多实例必须显式设置 `CELERY_RUN_BEAT`，只让一个实例为 true。它不是分布式锁，唯一性需要部署层保证，不能对所有副本复制相同的 true。每个容器/主机必须有不同 hostname，防止节点名冲突。

原生 autoscale 根据池内需求扩容，`AUTOSCALE_KEEPALIVE` 控制原生收缩等待，默认 60 秒；不保证连续空闲满 60 秒，也不按整机剩余内存决策。所有 MAX 同时执行的资源预算必须事先通过，无法借用其他池的空闲额度。此阶段不开放绕过持久配置预算的远程改范围入口。

## 2. prefork 准入与资源验收

最新上游已经使用prefork。保留 CELERY_MAX_TASKS_PER_CHILD（默认200）、CELERY_MAX_MEMORY_PER_CHILD（默认512000KiB）、任务软/硬超时及ACK/retry；不会取消既有强制超时或按任务/内存回收行为。阈值回收发生在任务结束后，不限制单个在途任务的瞬时内存。

仍须在目标Linux镜像验证启用应用的连接、模型库、线程和在途行为在各池伸缩下的兼容性。Celery原有Django连接处理保持不变。

各池先测到达速率 λ、执行均值 E[S]、长尾和突发量，用 `ceil(λ×E[S]/目标利用率)` 估计保底；需要在 T 秒内消化积压 Q 时，粗略要求 `MAX/E[S] > λ+Q/T`。公式仅用于选择压测起点，最终需验证关键排队 P95/P99、积压下降速率及资源峰值。

整机验收包含应用、NATS、数据库、图库、Redis、算法等全部组件，覆盖启动、MIN 稳态、所有 MAX 峰值、反复伸缩和升级重叠。记录容器内存、整机可用内存、CPU、连接数及安全余量；不能简单累加 RSS 当成实际物理占用。预取乘数为 1，仍可能基于最大并发预取，ETA 也不受相同驻留上限约束。

## 3. 只读诊断和路由调整

```bash
python manage.py celery_runtime_report
python manage.py celery_runtime_report --workers --timeout 3
python manage.py celery_runtime_report --workers --strict
```

报告包含本地注册任务、未映射项、启用的 Beat 有效路由、prefork/回收配置和可用资源信息。`--workers` 增加消费队列、实际 MIN/MAX、远端注册集合、active/reserved/scheduled 数量和 Redis ready 数量，并核对消费者是否注册该池的目标任务及是否使用上游原生prefork。任意节点缺少部分 inspect 回复也会令严格检查失败。Redis ready 聚合优先级子列表，不含 unacked/执行中/已预取/ETA；这些数值可能有交集，不能直接相加。其他 broker 或缺失的指标标为未知，不代表零。worker `maxrss` 不是整个执行池的实时内存，cgroup v2 和 `/proc/meminfo` 不可读时相应字段为 null。

`--strict` 只检查报告可确认的配置/路由/消费者条件，不能替代生产容量、真实任务兼容性或全部生产者的核验。最新上游已找到截图中的任务源码并纳入[182项清单](../reviews/celery-workload-isolation/celery-current-task-inventory.md)；仍需确认线上commit和启用模块，不能将静态定义数当作生产注册数。

Beat 的显式 queue/exchange/routing_key 可能覆盖公共路由。先审查明确 ID 名单：

```bash
# 示例 ID 必须替换成现场核对后的名单；默认只读，不创建快照。
python manage.py celery_routes --ids 101 102
# 应用前写入排他创建、权限 0600 的恢复快照，仅更新三个路由字段。
python manage.py celery_routes --ids 101 102 --apply --snapshot /secure/celery-routes-before.json
# 恢复同样先预览，再应用。
python manage.py celery_routes --restore /secure/celery-routes-before.json
python manage.py celery_routes --restore /secure/celery-routes-before.json --apply
```

工具不修改任务名、启停、周期、参数，不自动修复未注册名称。应用时持有行锁，快照落盘后才写路由；恢复前确认当前字段仍等于本次变更结果，有并发变更则整批拒绝。若数据库操作失败而快照已经创建，先核对当前字段，不能盲目重复恢复。快照不得覆盖已有文件。

这些管理命令注册任务时跳过原有静态周期表自动同步，避免只读检查顺便创建/启用业务调度。正常 worker/Beat 的既有同步行为保持不变。对于生产者代码内的显式投递选项，报告无法穷举，发布时仍需源码核对和投递探针。

## 4. 生命周期观测

发布头新增 `bklite_published_at`，每次重试发布覆盖为本次时间，不改 args/kwargs。开始执行时扣除 ETA 的计划等待，旧消息没有时间则标未知，负时延标时钟偏差。执行耗时使用单调时钟。

公共日志输出 `celery_runtime`：计数按进程有界聚合，每 100 个生命周期事件或下次事件距上次输出超过 60 秒时刷新；worker 正常退出尽力刷新。等待样本采样 1%，等待直方图区间为 0.05/0.1/0.5/1/5/15/60/+Inf 秒，非累计桶。可由现有日志平台聚合窗口增量计算速率、失败/重试比例及近似分位数。低流量空闲进程尚未刷出的窗口不等于零流量；崩溃或日志失败会形成观测缺口，不能作可靠审计账本。

只输出有限任务名、队列、阶段、状态和统计值，不输出任务参数、结果或凭据。指标故障不能影响业务执行。精确 P95/P99 和最老等待年龄需额外关联现场探针/采样，报告不会伪造未采集结果。

## 5. 迁移与回滚

1. 确认线上版本/注册、生产者路由、截图任务、既有专用消费者及资源预算；保留现网配置、调度路由快照及实际队列记录。
2. 选择受控维护窗口。对旧 worker 发送 TERM，等待 active 完成；新旧短暂重叠必须计入最大并发和内存预算，否则串行切换。不能直接 kill 在途远端操作。
3. 准备新消费者就绪后再切生产者和唯一 Beat。release 启动脚本本身不能替代跨版本滚动编排；若新镜像同时承载 API/Beat，先以消费者单独启动步骤或维护窗口完成顺序控制。
4. 后台继续排空旧 `celery`，不 purge、不批量重发、不自动清锁或超龄丢弃。新路由不会移动旧消息，历史告警仍可能等待。
5. 回滚前暂停新任务投递和 Beat，排空新队列并等待在途渲染结束。停止新共享池后，再启动旧版 `dashboard_report_render` 和 `patch_maintenance` 专用消费者，避免新旧版本同时渲染。
6. 若使用旧单 worker，核对注册集合并显式消费 `critical,notification,state,background,celery`。按安装模块确认作业、OpsPilot 各队列也有消费者，再恢复生产者、数据库路由和唯一 Beat。

supervisor 只向主进程发送 TERM，设置长等待且不向整组发终止信号，以等待子进程完成；容器平台的 termination grace period、运维超时仍可强杀，必须与最长在途任务匹配。异步下发的远端操作是否已安全结束仍由原有业务状态机确认，不能由空队列推断。

## 6. 验证入口与当前边界

在 `server/` 下用隔离的 PostgreSQL 验证 Django/Beat。通过 `CELERY_TEST_DB_HOST`、`CELERY_TEST_DB_PORT`、`CELERY_TEST_DB_USER`、`CELERY_TEST_DB_PASSWORD` 指定测试实例，账号需要建库权限。

```bash
DJANGO_SETTINGS_MODULE=apps.core.tests.celery_postgres_test_settings uv run --extra dev python -m pytest --noconftest -c /dev/null \
  apps/core/tests/test_celery_runtime_pure.py \
  apps/core/tests/test_celery_routing_service.py \
  apps/core/tests/test_celery_observation_pure.py \
  apps/core/tests/test_celery_route_migration_service.py \
  apps/core/tests/test_celery_diagnostics_service.py \
  apps/core/tests/test_celery_runtime_commands_service.py
```

真实 broker 探针需要可执行的 `redis-server`，只创建自己的本机临时服务，不连接生产 broker：

```bash
CELERY_RUNTIME_INTEGRATION=1 uv run --extra dev pytest --noconftest -c /dev/null -p no:django \
  apps/core/tests/test_celery_runtime_integration.py -q
```

macOS历史结果采用测试专用fork模式；2026-11-04已补充独立Linux AMD64运行层、真实Redis/PostgreSQL和迁移回滚探针验收。发布仍须完成`make test`、目标完整业务镜像兼容性、真实负载时延和整机容量，以及真实混合版本/唯一Beat切换演练。具体环境与边界见[实施记录](../validation/celery-runtime.md)。

### Linux运行层及迁移回滚验收

提供独立入口，不加载业务应用：Python3.12、可执行的redis-server和make、专用临时PostgreSQL（允许创建固定测试库`test_celery_runtime_validation`）及最小测试依赖。禁止指向生产数据库；Redis由测试在本机随机端口创建，不使用部署的broker配置。

```bash
python -m pip install -r support-files/tests/celery-runtime-requirements.txt
# PostgreSQL基础库名固定为celery_runtime_validation；按临时实例设置以下变量。
export CELERY_TEST_DB_HOST=127.0.0.1
export CELERY_TEST_DB_PORT=55432
export CELERY_TEST_DB_USER=postgres
# 如需密码，经环境注入CELERY_TEST_DB_PASSWORD。
bash scripts/check_celery_runtime.sh /tmp/celery-runtime-evidence
```

入口保存环境版本、源文件SHA256、JUnit及各worker日志；CI见`.github/workflows/server-celery-runtime-check.yml`。它验证的是运行拓扑和消息契约；legacy模式只模拟旧默认队列生产者/消费者，不等于真实旧业务镜像兼容性验收。全应用、生产容量及上线编排仍须单独核对。

生产和测试统一使用Celery5.4.0、Kombu5.6.2及redis-py5.0.1。未锁定的Kombu5.7会拒绝该Redis客户端版本，出现`VersionMismatch`；应按更新后的依赖重建镜像，不能仅通过提高worker并发处理。版本信息以验收输出的`environment.json`为准。

演练覆盖：

1. 旧默认worker执行受控阻塞任务、默认队列已有积压时，先启动新四池，再混合投递新旧路由任务。TERM后必须等待在途任务释放；后台池继续消费旧积压。
2. 复现仅回退镜像/默认worker时分类队列消息滞留，再核对注册集、恢复对应消费订阅；保留原消息和任务ID。
3. 新四池已持有在途任务、未来ETA和到期重试时，先启动注册齐全、消费`critical,notification,state,background,celery`的回退worker，再温和关闭新四池。旧生产者和暂未退出的新生产者继续投递，核对任务结果、ETA下界、重试次数、执行次数及最终队列排空。
4. PostgreSQL中验证Beat路由dry-run、快照应用、恢复预览/应用和并发冲突拒绝，调度周期、参数、名称及启停保持不变。此层不启动生产Beat，也不验证生产Beat唯一性。
