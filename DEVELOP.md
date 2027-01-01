# BK-Lite 开发与运行

> 从 [AGENTS.md](AGENTS.md) 提取的明细。AGENTS.md 给快速开始，本文给完整命令、开发到发布流程与故障 Runbook。

## 1. 完整命令清单

### Agent 工作流

默认使用 [pstack 日常工作流](docs/agents/workflow.md)。开发和提交时按[影响范围](docs/engineering/engineering-quality.md)选择命令。下列完整套件供相应风险、CI 和发布验证使用。

架构边界发生变化时，在仓库根目录运行 `python3 .github/scripts/generate_ard.py`，再用 `python3 .github/scripts/generate_ard.py --check` 校验。对比当前分支与上游基线时运行 `python3 .github/scripts/check_repository.py --base <上游提交号>` 检查文档落点和引用。

### Server（`server/`，Django）
```bash
make install          # uv sync 安装依赖，并使用 Node.js 24 和 npm 安装 OpsPilot 的 Pi CLI
make migrate          # makemigrations + migrate + 建缓存表
make dev              # Uvicorn 启动于 :8011（--reload）
make test             # 完整回归，应用与内嵌PPT工具独立测试，汇总两套退出码
make test-unit        # 仅 unit marker
make test-bdd         # 仅 bdd marker
make test-fast        # 跳过 slow
make test-app APP=cmdb  # 仅在影响整个应用时运行
make celery POOL=critical  # 默认工作负载四池之一；另启 notification/state/background
make job-celery       # 作业 Celery worker，只消费 job 队列
make celery-beat      # Beat 调度
make start-nats       # NATS 监听
make shell            # IPython shell_plus
make setup-dev-user   # 建 admin/password 超管
make server-init      # batch_init 初始化
make collect-static   # 收集静态文件
make init-buckets     # 初始化 MinIO bucket
```

CMDB 异步导入导出使用 `make celery POOL=background` 的 background 队列，另由
`make celery-beat` 驱动每分钟补发和每日清理；不需要单独的 CMDB Worker。
API、Worker 和 Beat 必须使用相同的数据库、Broker 和对象存储环境配置。
修改任务代码后重启现有 Worker；修改 Beat 配置后也重启 Beat。

持续排队时可运行 `uv run celery -A apps.core.celery inspect active_queues --timeout=3`，
确认 background Worker 同时消费 background 和历史 celery 队列；再检查 `inspect registered` 中是否包含
`apps.cmdb.tasks.transfer.execute_transfer`。旧版本投递到 `cmdb_transfer` 的未超时排队记录，
由每分钟维护补发到默认队列，复用原任务 ID，无需重新提交。不要清空 Broker 队列。
若消费和任务注册正常，再检查全局执行占用（最多 2 个）和同模型导入互斥。每人允许
5 个排队/执行任务，异常直接失败；已捕获异常回栈后自动释放占用。仅 Worker 失联且
无法确认旧执行停止时保留后台占用，仍允许用户提交；管理员确认旧 Worker 已停止后可执行
`python manage.py reconcile_transfer <任务ID> --verified-stopped --note "已确认旧执行停止"`，
解除占用但不重跑、不回滚已写入数据。详情见[CMDB 模块架构](docs/ard/modules/cmdb.md)。
默认 threads 池不提供单任务强制终止；15 分钟预算由数据库截止时间、心跳和执行令牌协作检查。

运营分析目录父链发布前检查：

```bash
cd server
python manage.py audit_directory_cycles
```

该命令只读列出循环节点，不自动修改存量数据。若发现循环，先备份数据库，再人工把
循环中的一个目录 `parent` 置空并复跑检查。代码回滚使用 `git revert`；该修复不含
数据库迁移，回滚代码不会恢复已经拒绝的非法写入。

Server 测试使用[隔离的 PostgreSQL 测试库](server/docs/testing-guide.md#测试数据库)。从受影响的用例或文件开始。
```bash
cd server
uv run pytest apps/cmdb/tests/test_models.py
uv run pytest apps/core/tests/test_server_test_runner_service.py::test_both_suites_use_their_own_config_modules
uv run pytest apps/cmdb/tests -m unit  # 在指定应用内按 marker 筛选
```

编排中心 MVP 后端验证使用独立覆盖率门禁，只统计该 app 生产代码，不把迁移和测试文件算入分母：

```bash
cd server
scripts/test_workflow.sh
```

该命令覆盖编排中心的 TDD 与 BDD 测试，并强制生产代码行覆盖率不低于 75%。

本地页面验收需要保留数据时，先确认页面查看用户已属于目标团队，再显式写入带 `[TDD/BDD]` 标记的幂等演示记录：

```bash
cd server
uv run python manage.py seed_workflow_demo \
  --team-id 1 --username admin --domain domain.com --confirm
```

该命令不是 pytest fixture，不会被测试数据库回滚；它会先将当前原子和流程定义注册到 Conductor，成功后才替换同一组演示数据。重复执行只更新同一组流程（含 Word/Excel 巡检）、11 条执行记录和对应操作日志。

本地真实闭环（不伪造成功）需先启动 Conductor 与 Worker，再执行：

```bash
CONDUCTOR_BASE_URL=http://127.0.0.1:8091/api \
uv run python manage.py run_workflow_worker

CONDUCTOR_BASE_URL=http://127.0.0.1:8091/api \
uv run python manage.py run_workflow_live_acceptance \
  --team-id 1 --username admin --domain domain.com \
  --report-path ../outputs/workflow-live-acceptance.json
```

报告写在仓库根目录 `outputs/`。该目录已加入 `.gitignore`，验收 JSON 只留本机，不要提交。

依赖缺失（例如作业平台无 responders、通知渠道未配置）时场景会标记 `FAILED` 并保留原始错误，命令以非零退出码结束。

Wiki Markdown/OKF 导入 ZIP 上限 200MB、解压合计 400MB。反向代理（Nginx `client_max_body_size`、Next `/api/proxy` 等）须放行 ≥200MB 请求体，否则浏览器到 Django 的上传会在应用校验前被截断。

### Web（`web/`）
```bash
pnpm install   # 强制 pnpm（only-allow）
pnpm dev       # :3000（--turbo）
pnpm build     # 生产构建
pnpm exec eslint -- src/app/alarm/utils/alertActionAccess.ts
pnpm run test:alarm-close-action-prompt  # 按功能选用
pnpm lint      # 项目级 ESLint
pnpm type-check  # 公共类型、共享代码或基础配置变更
pnpm check:component-ownership
```

### APM 数据面（`deploy/apm/`，契约夹具）
```bash
cd deploy/apm
make up        # 启动契约验证用 Collector/NATS/VictoriaTraces（非生产编排）
make ps        # 查看状态
make logs      # 跟随日志
make down      # 停止夹具
make test      # Collector 单元测试
make validate  # Compose 与 Collector 配置校验
make contract  # 真实 SDK 全链路容器契约
```
生产 Stream/VT/系统 Collector 与流水线由运维落地；验收约束见 `deploy/apm/ACCEPTANCE.md`。

### Mobile（`mobile/`）
```bash
pnpm dev            # :3001
pnpm dev:tauri      # Tauri 桌面
pnpm test           # Node 核心流程 + Rust 单测
pnpm test:node      # 登录、会话与 Tauri 流契约
pnpm test:rust      # Tauri Rust 单测
pnpm build          # Web 产物
pnpm build:android  # Android release
pnpm build:aab      # AAB
```

### WebChat（`webchat/`）/ Stargazer / Algorithms
```bash
cd webchat && npm ci && npm run dev  # 验证构建用 npm run build:check，需同步 Web 产物时才用 npm run build
cd agents/stargazer && make install && make run   # Sanic :8083；make lint / make build
cd algorithms/<svc> && make install && make serving  # BentoML :3000；uv run pytest
```

## 2. 工作流（dev → test → build → release）

### Server
- dev `make dev` → `uvicorn ... --port 8011` 启动成功
- 日常验证 `uv run pytest <相关路径>`。完整回归 `make test` 要求应用和内嵌工具两套均通过
- build `docker build -t bklite/server -f support-files/release/Dockerfile .`（在 `server/`）
- release 容器执行 `support-files/release/startup.sh`(migrate/createcachetable/collectstatic/supervisord)
- 常见失败:`.env` 缺 DB/NATS/Redis;迁移冲突;依赖安装失败
- 回滚:`git revert` / `manage.py migrate <app> <target>` / 回退镜像 tag
- 本地验证 APM 告警中心事件副本时，`INSTALL_APPS` 必须同时包含 `apm`、`system_mgmt`、`alerts`，并分别启动 API、Celery Worker、Celery Beat 和 NATS Listener。一个本地环境只运行一组 Worker/Beat/Listener；重复进程会造成任务重复领取或 responder 归属不明确，先用 `pgrep -af 'celery|nats_listener'` 对账后再排查业务逻辑。

### Web
- dev `pnpm dev`(:3000)/ test [前端影响范围检查](docs/engineering/frontend-engineering.md) / build `pnpm build`（单次准备构建资源后执行 `next build --turbopack`，静默期间每 10 秒输出心跳）/ release 镜像 `pnpm run start`
- 常见失败:非 pnpm 被拦;`NEXTAPI_URL` 配错;Node 版本不一致
- 回滚:`git revert` / `pnpm clean && pnpm install && pnpm build` / 回退镜像

### Mobile
- dev `pnpm dev` / `pnpm dev:tauri`;build `pnpm build:android` / `pnpm build:aab`;release 由 `scripts/android-build.mjs` + `src-tauri/tauri.conf.json` 生成
- 常见失败:缺 `keystore.properties`/keystore;Android SDK/NDK/Java 异常;3001 端口冲突

### WebChat
- release:手工触发`.github/workflows/webchat-tests.yml`并显式启用publish输入;需 `NPM_TOKEN`/`NODE_AUTH_TOKEN`
- 常见失败:token 缺失/权限不足;Node matrix 18/20 不满足

### Stargazer
- dev `make run`(`sanic ... --port=8083`);test `make test TEST=tests/test_collection_runtime.py`;build `make build`
- 启动与排障见 [Stargazer 运行说明](agents/stargazer/README.md)。

### APM 数据面（`deploy/apm/`，契约夹具）
- dev `make up` → 本地契约夹具就绪（非生产编排）
- test `make test && make validate`；全链路契约 `make contract`（需 Docker）
- release 运维按 [deploy/apm/ACCEPTANCE.md](deploy/apm/ACCEPTANCE.md) 验收；容量下界见 `CAPACITY.md`；Server 运行期变量模板见 `server/support-files/env/.env.apm.example`
- 常见失败:镜像 tag 不存在;NATS ACL/Stream 漂移;4318 对非受信网络开放;把本地 Compose 参数直接当生产容量
- 回滚:只回退本次上线的区域/系统 Collector、聚合 Collector、Stream/Consumer 与 VT；聚合写入可单独回退（停掉聚合 Collector，系统 Collector 仍用 `system.yaml` 写 VictoriaTraces）；不恢复 Edge；编排回退由运维流水线执行

### K8s 采集器（`deploy/dist/bk-lite-kubernetes-collector/`）
- release:`kubectl apply -f bk-lite-metric-collector.yaml` / `bk-lite-log-collector.yaml`
- 验证:`kubectl get pods/ds/deploy -n bk-lite-collector` 健康
- 常见失败:`secret.env`/`ca.crt` 未注入或 NATS 参数错

## 3. Algorithms 设计约定（补充,真相源 [algorithms/DESIGN_GUIDE.md](algorithms/DESIGN_GUIDE.md)）

- 每个算法服务遵循 classifier 模式 + `ModelRegistry` 装饰器注册。
- 训练配置由 `TrainingConfig` 驱动;MLflow 做实验追踪。
- 传统 ML(anomaly/timeseries/log/text):最终训练前 **合并 train+val**。
- 深度学习(image/object_detection):**train/val 分离**(YOLO 要求)。

## 4. 关键环境变量

| 变量 | 说明 |
|------|------|
| `DB_ENGINE` | postgresql(默认)/ mysql / sqlite / dameng / gaussdb / goldendb / oceanbase |
| `DB_NAME/USER/PASSWORD/HOST/PORT` | 数据库连接 |
| `INSTALL_APPS` | 逗号分隔的加载 app(空=全加载) |
| `NEXTAPI_URL` | 前端访问后端的 API 地址 |

模板:`server/envs/.env.example`、`server/support-files/env/*.example`（APM 使用 `.env.apm.example`）、`web/.env.example`、`agents/stargazer/.env.example`、K8s `secret.*.template`。
> 新增 env 走 `os.getenv` 默认值,不改 `.env.example`(易冲突,见团队约定)。

Celery Beat 静态任务对账使用 `CELERY_BEAT_SCHEDULE_RECONCILE_MODE`，代码默认 `shadow`（只报告）；
确认 shadow 明细后可切为 `enforce`，仅禁用带有效所有权指纹且退出完整配置快照的任务。回退代码前先切
`restore` 并重复运行至恢复明细清空。首次上线不会接管无指纹历史任务；确认历史静态名称基线后，先将精确名称
以逗号分隔写入 `CELERY_BEAT_SCHEDULE_LEGACY_MANAGED_NAMES` 并保持 `shadow`，再把日志输出的
`名称@行指纹` 原样写回该配置并切 `enforce`，仅在行身份未漂移时原子导入并禁用。回滚该次存量导入时保留
同一份 `名称@行指纹` 清单并切 `restore`，任务恢复后会释放导入的机器所有权标记。

## 5. Runbook（常见故障）

1. `git pull --ff-only` 失败 → 先解决分叉/未提交变更。
2. `make dev` 启动失败 → 核对 `.env` 的 DB/NATS/Redis。
3. 测试迁移失败时，先核对数据库类型、连接目标、迁移依赖和首个错误。在隔离测试库复现。不要直接运行会生成迁移和修改数据库的 `make migrate`。
4. `web pnpm install` 被拒 → 必须用 pnpm(`only-allow`)。
5. `web build` 内存不足 → 参考 `web/Dockerfile` 的 `NODE_OPTIONS`,降并发。
6. `mobile dev:tauri` 连不上后端 → 确认 `tauri.conf.json` `devUrl=3001` 且后端可达。
7. `mobile build:android` 签名报错 → 补 `src-tauri/gen/android/keystore.properties` 与 keystore。
8. `webchat publish` 失败 → 检查 `NPM_TOKEN`、npm 权限与版本冲突。
9. `stargazer` 不接纳采集 → 检查 Redis/NATS 与 `/api/health/ready`；Stargazer 已无独立 ARQ Worker。
10. K8s 采集器无数据 → 检查 `secret.env` 的 `CLUSTER_NAME/NATS_*` 与 `ca.crt`。
11. CMDB 推监控「成功但无实例 / ignored」→ 若 `.env` 的 `NATS_SERVERS` 指向远端共享集群，本地 `nats_listener` 与远端消费者抢同一 queue，请求常被远端旧代码接走并 `ignored`。本地 monorepo 开发在 `.env` 设 `IS_LOCAL_RPC=1`（模块间走本进程 `AppClient`），改完后重启 `make dev`（环境变量不随 `--reload` 热更新）。

> 质量门禁与代码红线见 [工程质量门禁](docs/engineering/engineering-quality.md)；回滚与韧性见 [平台可靠性红线](docs/engineering/platform-reliability.md)。

### Celery 工作负载隔离

默认任务按 critical、notification、state、background 四池独立运行，critical/notification/state 默认 MIN=1、MAX=2，background 默认 MIN=1、MAX=4；保留 OpsPilot、报表渲染和补丁维护专用消费者及上游 prefork 超时/回收行为。旧 CELERY_CONCURRENCY 仅提示废弃并忽略；各池范围可通过环境变量覆盖。CELERY_TOTAL_CONCURRENCY_LIMIT 默认15，四池MAX和既有专用并发（含所有副本/升级重叠）仍须满足该预算。作业执行、定时任务、回调和完成副作用仍进入 `job` 队列，由 `make job-celery` 或容器内 `job_celery` 消费，不进入上述四池。配置、只读巡检与回滚见[运行手册](docs/operations/celery-runtime-runbook.md)，当前准确任务名见[182项清单](docs/reviews/celery-workload-isolation/celery-current-task-inventory.md)。
