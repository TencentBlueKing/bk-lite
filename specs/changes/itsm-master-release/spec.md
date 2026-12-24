# 将内置 IT 服务台合入 master，保留旧版并在单机 Compose 灰度

2026-12-24 · 两仓提交正式评审。隔离 Linux 双开尚未执行，**暂缓合入和生产灰度**。目标是让现有用户继续用旧 ITSM 和告警转单，让一个获授权的处理组试用新版。
以 `TencentBlueKing/bk-lite:itsm@97e5292d44` 为功能来源，在最新 `master` 上建候选分支。原 fork 分支和旧 MVP 工作树保持原状。
P1 交付默认关闭的产品代码，P2 在 `WeOps-Lab/bklite-website` 交付单机开关。两仓并行准备，配对验收后依次合入。下文的 P1、P2 为计划代号。
本周不迁旧单、不替换旧网关、不改 Kubernetes 或 HA。合入、发布镜像和生产开关分别决策。

## 第五阶段评审与复验

产品 [PR #7625](https://github.com/TencentBlueKing/bk-lite/pull/7625) 从 fork 分支 `codex/itsm-master-release-pr` 提交，关联 [Issue #7624](https://github.com/TencentBlueKing/bk-lite/issues/7624)。部署 [PR #186](https://github.com/WeOps-Lab/bklite-website/pull/186) 对应 `codex/itsp-compose-release@554257476a`，关联部署仓 #185。两仓均以 `master` 为目标。

- [x] 产品草稿基于 `9b0ce017e3`，图标冲突解决后共 414 个唯一符号，保留 LDAP 和服务台图标。正式评审前同步至 `fd28795069`，复核任务路由、初始化、双租户登记和网关参数。部署主干为 `fdc0471803`。早期阶段的本地提交号只用于追溯当时证据。
- [x] 新版浏览器接口仍为 `/api/v1/itsm/`，模块和菜单均解析为 `itsp`。新旧应用管理员都不能凭角色名变成平台超管。工单按新版菜单授权，工作流绑定作业另验作业权限。[路由及数据库回读回归](../../../server/apps/itsm/tests/test_client_scope.py) 10 项通过。
- [x] Web 97 个文件 590 项通过，两套类型检查和生产构建通过。单机 WXC Go 顶层 946 项通过，6 项依赖 Kubernetes 的用例跳过。按本轮部署提交重建 Linux amd64 WXC，SHA256 为 `3aac8647d5e256abf0f077d2561b90c27bb4f8b61220ccd2b4d2ddc7bcaedee1`。验收脚本在本机和断网 Linux 容器各通过 53 项。
- [ ] 扩展权限回归 418 项与第一次同步的 `92c4c1e3ab` 逐项对照，结果一致。数据规则权限版本 2 项、文件分发 2 项、模块入口源码断言 1 项在两边均失败。P3 全仓失败、脱敏试点数据迁移、旧版登录与回调、双开升级、两份快照恢复和持续观察仍需收口。合入前核对两仓头提交、CI 和人工评审。

## 第四阶段单机验收准备

[执行手册](../../../deploy/itsp-acceptance/README.md)和[镜像备货清单](../../../deploy/itsp-acceptance/example-images.json)随验收脚本维护。沿用 P3 的应用与部署候选。演练版 Linux amd64 WXC 由部署仓 `77e08f343a` 构建，SHA256 为 `0c9eaf61dfedb83f25fe332f164cc642b056d43e6201b747677a787b6c3c2802`，不内嵌 Docker 安装介质。

- [x] 在本机及断网 Linux 容器各执行 `cd deploy/itsp-acceptance && python3 -B -W error -m unittest discover`，同一套 53 项通过。验收包解压校验、WXC 版本、缺项报告和非目标平台阻断已复验。HTTP 测试使用本地套接字，编排状态机使用替身，30 分钟窗口用模拟时钟。另用候选 Django 和内存 SQLite 实测 7 项托管任务暂停、重复暂停、恢复、重复恢复，计数依次为 7、0、0、7、7。
- [x] 部署仓 `scripts/test-itsp-compose.py` 6 项、Linux amd64 WXC `TestITSP*` 和 `TestComposeITSP*` 5 组通过。用 WXC 内嵌配置与旧版叠加文件渲染，默认企业仓单开 22 个唯一镜像、双开 23 个。无真实镜像或运行容器的测试只证明配置和控制逻辑。
- [ ] 在真实 amd64 演练机和独立恢复副本执行两次停写点核验、升级、双开、故障、关停重开、持续观察和最终办结。保留旧版登录、回调、作业、通知与回执丢失演练证据。WXC 重建共享 Server 可能中断旧版鉴权，任何采样中断均阻断通过。默认 Beat 对账为 `shadow`，脚本的定向暂停只适用于隔离演练，生产回退仍须评审。
- [ ] P3 全仓回归与两仓发布评审未结，不以验收包自测替代放行。

## 第三阶段联调结论

产品代码 `codex/itsm-master-release@b80858dc91` 配对部署仓 `codex/itsp-compose-release@77e08f343a`。后续仅变更文档时沿用该代码证据。完整范围、复验入口和现场放行条件见[单机联调记录](../../../docs/validation/itsp-single-host-2026-12-23.md)。

- [x] 通知网关保留对象、字符串数组和空值三种输入，真实生产序列化器通过目录检查。CMDB 分开验证已绑定冲突与新建回填，上传重放使用同一份字节。最终应用联合回归 1,742 项、独立 Redis 集成 9 项和 Web 590 项通过，均无跳过。
- [x] 新版经浏览器和网关办理。修复单机附件读写、定时建单、流程试运行与子单处理组绑定。验证试点边界、三类队列、关停重开、同一停写点双库与私有附件恢复。
- [ ] 全仓回归仍有失败。旧版私有镜像清单返回 401，本机覆盖了旧应用注册及配置保留。真实双开、历史升级、外部副作用和目标机性能按现场清单验收。下方 P1、P2 的首轮数据保留当时口径，现场项不凭本机结果勾选。

## 12 月 23 日产品仓首轮集成

**当前判断为可以继续联调，暂缓合入。** 本地分支 `codex/itsm-master-release` 从上游 `master@284ce70725` 创建，按计划压合 `itsm@97e5292d44`。两端 SHA 已复核。7 个冲突文件全部解决，未推送、未部署。服务端提交 `ba59b3f25b`，前端提交 `a78caa7a54`，预置流程联调测试 `abd9aafe0d`。

| 范围 | 处理及证据 |
| --- | --- |
| 服务端与本地引擎样例 | 268 个文件。保留主干 Celery 并发和作业池，9 个新任务按原队列分类。保留定向通知域、手工 IM 映射、作业准备与回执逻辑。剔除独立调度、全局 Broker 和额外 RPC 改动。 |
| Web 与设计说明 | 254 个文件。保留主干图标并补入服务台图标，快速作业测试只允许单目标。沿用共享表格、网关文档内嵌视图和作业选择器。移除全站样式、认证跳转和无关依赖升级。 |
| 开关与权限 | Web 运行时读取 `ITSP_ENABLED=true`。Server、Worker 和 Beat 的显式 `INSTALL_APPS` 必须包含 `itsm`，自动发现时才由同名环境变量开启。关闭时隐藏菜单和收藏入口，不删授权。旧服务名 `itsm` 和旧反代保留。 |
| 建单 | 内置网关使用 `itsp`，4 条路径、5 个操作均登记双租户验证。上游新增 NATS 建单方法缺少可信调用身份，且仓内无调用方，已移除并验证不注册。试点若有仓外调用方，需先确认其改用鉴权网关。 |
| 数据与启动 | 兼容两份控制台 0006。保留系统管理 0062 历史节点，由可选服务台 0036 迁移已确认的内置身份。初始化仅写本地数据，显式发布才访问引擎。结果未知时按[部署回执核对](../../capabilities/itsm-initialization.md#发布失败与回执核对)处理。 |

以下用例组存在重叠，分别记录，不能相加。环境为本机 macOS、Python 3.12、Django 4.2.27、PostgreSQL 16、Node 24.22.1 和 pnpm 11.20.0。

- [x] 空库和已执行上游主干迁移的数据库均通过 `check`、`migrate`、`makemigrations --check --dry-run`。引擎不可达时连续初始化两次，两个库都只有 3 份草稿、3 项停用服务、6 条 SLA 和 63 项菜单操作，未生成部署回执。裁剪安装只选 `system_mgmt`，没有服务台表和新版菜单。
- [x] 合成试点库按上游 `97e5292d44` 的系统管理、控制台及服务台迁移建库，写入合成记录后升级并初始化。核查了在途实例和待办、已发布版本、管理员草稿、启用服务、角色授权和独立旧应用，均保留。尚未使用真实客户或脱敏试点数据。
- [x] PostgreSQL 上服务台、控制台、网关登记、安装矩阵及路由测试共 1,076 项通过，0 跳过。使用独立 Flowable REST 7.1.0、转换服务及临时 HTTP 服务，包含或签、退回重开、超时和回执恢复。
- [x] 增补[预置服务网关联调](../../../server/apps/itsm/tests/test_ticket_orsign_flow.py)后，独立容器重跑 24 项全过。通过 Django 测试客户端和 API 令牌建单，在 Flowable 完成提单、分派和处理，跨组织建单和各步操作返回 403。该用例用 ORM 设置试点组织与处理组，隔离外部通知，不覆盖反向代理和浏览器登录。
- [x] 旧告警及共享功能补测 408 项通过，1 项 MySQL 5.7 专用测试跳过。整理导入和格式后定向重验 177 项通过。Redis 与真实 Celery Worker 的 9 项调度和迁移演练通过，使用独立 Broker。Linux 专用发布脚本仍须在目标环境复验。
- [x] 258 个 Python 文件通过 Black、isort、flake8 和冲突标记检查。迁移字段规范提示的 7 处命名均来自试点既有迁移，保留名称以兼容历史数据和接口。复核后检查通过。
- [x] Web 冻结安装、类型检查、ITSM 测试类型、生产构建及 96 个文件的 580 项用例均通过。ESLint 0 错误、106 条警告。同一构建启停实测，关闭时直链触发 Next.js 的未找到页面，流式响应仍为 HTTP 200，启用后正常返回页面。不可仅凭 HTTP 状态探测开关。
- [x] 本地独立引擎样例通过 Compose 配置检查，移除默认口令和重复建库脚本。正式部署仓的验证见 P2。
- [x] 首轮共享回归 811 项通过，10 项跳过，1 项单独复验，1 项失败。失败为 `test_production_request_serializers_publish_itsm_loadable_schemas`，在原始 `284ce70725` 同样失败。P3 已修复通知接口 `template_params` 在目录和内置设计器中的兼容性。单独复验的旧告警 DNS 用例已将模拟范围限于外发连接，纳入上述 408 项。
- [ ] 在 `server/` 下执行 `make test`。Django 共收集 55,275 项，按 `--maxfail=3` 提前结束，5,924 项通过、68 项跳过、3 项失败。PPT 独立测试 742 项通过、3 项跳过。整轮命令退出码为 2，全量回归尚未通过。
  - CMDB 推送监控返回 `link_conflict`，文件传输响应缺少 `task_id`，火山引擎采集子进程缺少 Sanic。首轮补齐依赖后，两版各通过 36 项。P3 已复现图谱自动入库和跨秒生成工作簿引起的差异，修复后两种图谱环境各通过 137 项。
  - 在两版的 `server/` 目录，用独立测试库、NATS 和同一套采集器依赖运行 `uv run pytest apps/cmdb/tests/test_push_to_monitor.py apps/cmdb/tests/test_transfer_end_to_end.py apps/cmdb/tests/test_volcengine_collection_chain.py --no-cov` 可复验这组测试。
- [ ] 用脱敏内置试点快照核实历史数据、旧网关引用与用户角色。完成目标单机真实双开及旧版 SSO、告警回调、真机作业、性能和回退演练。

## 本周安排与开关

附录 A 记录首次离线核查。以下勾选项仅表示对应验证完成，正式灰度另行放行。

| 日期 | 负责人 | 当天完成条件 |
| --- | --- | --- |
| 12 月 23 日周三 | 产品仓负责人、部署负责人 | 冻结三个产品 SHA 和部署基线，处理 7 个冲突文件，复现迁移与网关问题，确认旧版基线和备份可用。 |
| 12 月 24 日周四 | 后端、Web、部署与测试 | 完成 P1 清扫和 P2 单机编排，出配套候选镜像及 wxc，过自动化、空库、老环境升级与双开测试。 |
| 12 月 25 日周五 | 验收人、发布负责人 | 上午做在途工单、引擎故障、关停与恢复演练。下午按证据决定是否合入。通过后另行批准一个处理组灰度，未过项顺延。 |

单机 WXC 已支持 `--itsp` 和 `--no-itsp`。未指定时，新装关闭，升级沿用上次选择。显式开、关互斥。

**灰度要分开配置谁能申请、谁能办理。** 服务的 `visibility` 默认为 `all`。先选择「指定用户和组」并保存试点名单，再绑定处理组和启用服务。普通用户同时受平台角色与服务范围限制。

需要网关建单时，另行核对[流程和表单的组织授权](../../capabilities/itsm-initialization.md#通过网关开通试点)。预置数据的 `team` 默认为空，实测未授权的建单返回 403。正式灰度需从管理员操作路径复验赋权与撤权。

| 旧版实际状态 | 新版实际状态 | 应有结果 |
| --- | --- | --- |
| 关 | 关 | 原平台正常，未授权入口不可见，不启动 Flowable，不投递新版任务。 |
| 开 | 关 | 原 `--itsm`、`/itsm/?third_login_code=bklite`、旧告警转单和回调不变。 |
| 关 | 开 | 内置应用为 `itsp`，门户为 `/itsp/portal`，新网关使用 `/openapi/v1/itsp/*`。不安装旧版。 |
| 开 | 开 | 旧版继续持有 `/itsm` 和 `/openapi/v1/itsm/*`。新版只接收获授权的试点流量。两边的工单、权限和调度相互独立。 |

两仓负责人各交一份可合入的 PR，由维护人决定合入。

## 发布准备

- [ ] 部署仓已建候选分支，联合验收前仍需锁定 P1 镜像摘要。
- [ ] 用合成数据建两个组织、提单人、处理人、无权用户与管理员。记录旧版登录、查询、告警转单和回调基线。禁止向真实客户发通知或向生产主机下发测试作业。
- [ ] P1 的界面及 P2 的 CLI 都交给使用方复核，保留脱敏证据。

### 提交与评审

- [ ] 先核对远端、现有 Issue 和仓库规则。产品仓从 fork 向上游 `master` 发 PR。若缺 Issue，提 PR 时按单个 `type:feature` 分类补建并关联。部署仓按该仓规则关联。两份 PR 相互链接，列出配套版本。
- [ ] 提交前检查 `git diff --check`、文件范围和敏感配置，按影响跑 lint、类型检查与构建。评审前按 `no-comments` 清理无效注释。用 GitHub 或 `gh` 发起正式评审，逐条处理机器人和人工意见。
- [ ] 合入前同步最新主干。若改了冲突处理、功能或部署模板，重新构建并重验受影响场景。保留新旧 SHA、镜像摘要和用例记录。

### 放行条件

- [ ] 由两位复核人分别核查数据与权限、部署与回退。逐项关联自动化报告、十个现场场景和性能记录。缺证、关键跳过或任一阻断项未消除，暂停合入。
- [ ] 记录 PR 头提交和 CI 结论。新提交按 shipping 的 patch-id 规则判定证据能否复用。产品仓涉及迁移、身份权限、主机动作与发布，按 `review:human` 处理，未进入评审不得手动合并。
- [ ] 先合 P1 并确认正式镜像与已验版本一致，再合 P2。若 P2 延迟，P1 保持关闭。禁止直推 `master`。生产发布另走授权。

### 验收环境

- [ ] 按验收记录中的 SHA 取代码，在隔离 Linux 单机用独立 Compose 项目和卷运行。先验证上游镜像，再换候选。复用试点快照前脱敏，禁止挂载生产库和生产凭据。
- [ ] 使用 PostgreSQL、平台现有 Broker、Redis、NATS、私有对象存储和 Web 生产构建。启用新版时接入 Flowable REST 7.1.0、唯一 Beat 和实际 Worker。用终端查探针、队列与只读诊断，用浏览器走用户路径。
- [ ] 每个场景记录版本、开关、测试身份、单号、实例 ID、开始与结束状态。共用浏览器与有状态部署时串行执行。截图保存到 `/tmp/itsm-release/P1` 或 `/tmp/itsm-release/P2` 下的场景编号目录，随验收单归档脱敏副本。

## 清理并接入内置服务台（P1）

无前置代码 PR。正式放行依赖 P2 候选环境的共存与回退证据。

### 涉及文件

- [x] 相对 `284ce70725` 共变动 546 个文件。`server/apps/itsm/` 228 个，`web/src/app/itsm/` 232 个，其他产品代码、配置、测试及设计说明 62 个，`specs/` 24 个。按首轮集成表核对共享改动，用 `git diff --stat 284ce70725 HEAD` 查看逐文件差异。
- [x] 核查 `server/apps/{console_mgmt,system_mgmt}/migrations/`、`server/config/components/`、`server/apps/core/`、菜单文件及 `web/next.config.mjs`，补迁移与双租户测试。同步 `specs/capabilities/itsm-initialization.md` 的开通路径和发布时机。

### 实施

- [x] 从最新 `master` 在新分支做 `git merge --squash` 试集成上游 `itsm`，按主题分提交。用 `git diff --name-only --diff-filter=U` 确认冲突归零。排除无关 CMDB 文档搬移、Webhookd 和独立 SSH 调度改动。若确有依赖，单列证据再纳入。
- [x] 处理两份 CMDB 文档冲突时保留主干归档。Celery 配置和两份测试保留主干预算及作业池，将新版 9 个任务映射到既有池，不顺带改全站 Broker 默认值。合并 `web/public/iconfont.js` 时核对新旧图标。快速作业页保留主干行为并验证来自 `job-catalog.tsx` 的 `mode=test` 单目标限制。
- [ ] 逐项查共享表格、全局样式、鉴权中间件、日志、调试输出与演示数据入口。无调用依据的改动移出。保留授权检查与行为测试。修正服务管理导航和中文、英文深链，暂缓大范围重构。
- [x] 为 `console_mgmt` 的 `0006_user_preference` 和 `0006_sla_notices` 增加汇合迁移。消除常驻 `system_mgmt.0062_itsp_identity` 对可选 `itsm.0034` 的硬依赖，保持已迁试点历史可加载。已有 `system_mgmt.0064` 仅汇合本应用的分支。核查旧外部应用不会被内置身份迁移改写。
- [x] 接通独立启用信号。[安装矩阵](../../../server/apps/core/tests/test_itsm_installation_service.py)覆盖自动发现默认关、显式开启、仅装系统管理和仅装服务台。核对 API、网关、私有桶和 Beat，未装 `job_mgmt` 时仍可加载新版。菜单与直链已定向验证。运行中关停及积压任务处置留到 P2 演练。
- [ ] 旧外部应用保留 `itsm` 服务名。将新版四个 OpenAPI 路径归到 `itsp`，先盘点试点集成、字段快照和调用方。核对 `0031`、`0033` 会停用的服务。保留 Django 模块 `itsm` 和浏览器 `/api/proxy/itsm/api/*`。收窄 Next 全量跳转，防止截走旧版登录和回调。验证网关无 `skipped.itsm`。
- [ ] 在 `server/apps/core/openapi/tests/tenant_coverage.py` 登记四条路径，覆盖五个操作。用两组织非超管身份验证查询、创建、办理与跨单任务 ID。在启用新版的 CI 环境运行完整治理门禁，关闭时核查无错误注册。保留既有未登记和陈旧登记检查。
- [x] 用预置服务走鉴权网关建单。核对组织、服务可见范围和处理组，拒绝停用服务、跨域同名、越权及不可唯一选定服务的请求。移除新增的无身份 NATS 建单入口，保留旧版告警链路。
- [x] 将 `batch_init` 限定为幂等本地初始化。把 `init_itsm_itil` 的引擎发布移到运行期，先查已保存的部署回执。启动不等待 API、Worker 或 NATS。保留管理员草稿和已发布版本，结果未知的请求先对账。给恢复路径补重跑测试。

### 预期行为

- [ ] 新版关闭时旧服务和告警转单可用。启用后管理员在「流程与服务 → 服务管理」限制申请范围，再绑定处理组并启用一项服务。授权员工可以提单，处理人可以办结，旁观者看不到详情和附件。保存三方页面和引擎历史。

### 自动化检查

- [ ] 在 `server/` 使用已开启新版的测试配置，先跑 `DB_ENGINE=sqlite DB_NAME=:memory: ENABLE_CELERY=true uv run pytest apps/itsm/tests/test_flowable_client.py apps/itsm/tests/test_bpmn_builder.py --no-cov -rs`。再用隔离 PostgreSQL 分别验空库、现有 master、内置试点快照、未启用新版的裁剪安装。逐环境执行下列命令。比较迁移前后用户偏好、通知域、角色、在途单、服务状态与草稿，保存迁移图和差异。

```sh
uv run python manage.py check
uv run python manage.py migrate --plan
uv run python manage.py migrate --noinput
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py showmigrations console_mgmt system_mgmt
```

- [ ] 启用新版的隔离环境再查 `showmigrations itsm`。空库先执行 `uv run python manage.py createcachetable django_cache`，再连续执行两次 `uv run python manage.py batch_init --apps system_mgmt,itsm`，核对无重复服务和引擎部署。
- [ ] 在全模块启用新版的测试配置中执行下面的回归。自动化使用专属 Flowable 实例及数据库，避免和现场 Worker 争抢 `itsm.auto`、`itsm.notify`。逐条检查 `-rs`，真实引擎、Runner 与行锁用例的跳过均不能当通过。最后一项在 Linux、Python 3.12 和可创建测试库的专用 PostgreSQL 实例运行。

```sh
ITSM_FLOWABLE_TEST=1 ITSM_INTEGRATION_RUNTIME_TEST=1 uv run pytest \
  apps/itsm/tests apps/core/openapi/tests apps/core/tests/test_celery*.py \
  apps/system_mgmt/tests/test_itsp_identity.py apps/system_mgmt/tests/test_itsm_menu_contract.py \
  apps/alerts/tests/test_itsm*.py apps/alerts/tests/test_init_itsm_integration.py \
  apps/console_mgmt/tests apps/job_mgmt/tests/test_execution_service.py --no-cov -rs
make test
bash scripts/check_celery_runtime.sh /tmp/itsm-release/celery
```

- [x] 在 `web/` 用锁文件安装。执行下面的回归，另跑受影响的共享组件用例。将历史主干失败与本次新增失败分开记录。

```sh
pnpm install --frozen-lockfile
pnpm lint
pnpm type-check
pnpm type-check:itsm-tests
pnpm exec vitest run src/app/itsm src/components/custom-table \
  src/utils/__tests__/menuHelpers.test.ts src/utils/__tests__/route.test.ts \
  src/utils/__tests__/appDisplayName.test.ts 'src/app/(core)/auth/signin/__tests__/page.test.tsx' \
  'src/app/job/(pages)/execution/quick-exec/page.test.tsx'
pnpm build
```

### 现场验证

- [ ] 场景 1　两版分别登录旧 ITSM 并从告警建单、查状态和验证回调。留存 `legacy.png`。通过条件为旧入口正常，每次只建一单，状态回写一致。
- [ ] 场景 2　未开启新版时访问管理员菜单和新版直链，再查周期任务。留存 `disabled.png`。通过条件为无入口、无越权读取、无新版投递。
- [ ] 场景 3　发布一项预置流程，先限制试点名单再绑定有效处理组并启用。用同组织有提单权限的非试点账号访问。留存 `catalog.png`。通过条件为名单内用户能申请，名单外看不到服务且直链申请被拒。
- [ ] 场景 4　申请人暂存、提交并完成提单节点，处理人从我的待办分派和办结。留存 `finish.png`。通过条件为双方显示已完成，实例已结束且无活动任务。
- [ ] 场景 5　同一工单执行退回、补录、再提交和重复点击。留存 `retry.png`。通过条件为字段权限正确，任务只前进一次，日志与引擎一致。
- [ ] 场景 6　用两组织账号和网关令牌交叉访问列表、表单、流程、创建、办理与下载。对真实预置服务做一次网关建单，确认无未鉴权的 NATS 建单入口。留存 `tenant.png`。通过条件为授权建单绑定正确服务，无跨组织读写，失败后原单未变。
- [ ] 场景 7　模拟自动动作成功但回执丢失，重启 Worker 并恢复。留存 `ack.png`。通过条件为业务副作用一次，原记录复用，工单继续流转。
- [ ] 场景 8　触发定时建单、SLA 提醒、通知、附件上传和后台导出。留存 `async.png`。通过条件为三类队列有消费记录，提醒不重复，私有文件仅授权者可读。
- [ ] 场景 9　中英文切换、通知深链、登录过期回跳和旧页面表格分页。留存 `navigation.png`。通过条件为目标单和查询参数保留，旧版登录与公共样式正常。
- [ ] 场景 10　从集成目录进入测试作业，验证拒绝多目标、取消、二次确认和无权限入口。留存 `job.png`。通过条件为取消时零下发，仅获授权的隔离目标执行一次且可清理。

### 性能记录

- [ ] Metric. 记录旧版工单查询和平台菜单响应 p95。另测新版工单首屏查询耗时及点击提交到处理人待办可见的耗时。
- [ ] Probe. 固定同一单机资源、数据快照和账号。预热后主干与候选交替各采 30 次，分别计时，保留原始记录和错误率。
- [ ] Baseline. 先记录 master 的旧版和菜单基线。主干没有新版，单独记录候选的查询和待办时延。
- [ ] Rule. 建议本轮暂定旧路径 p95 增幅不超过 20%，新版查询 p95 不超过 2 秒，待办可见 p95 不超过 5 秒。出现错误或超预算先定位再放行。附录 C 说明取值。

产品负责人复核用户交互。

- [ ] 汇总场景 1、4、6、9 的 screenshot，附 30 至 60 秒提单办结 video，记录 operator 对新旧入口与权限的确认。

### 合入

- [ ] 维护人核查 P1 最终 SHA、人工评审和 P2 联调记录，再合入产品仓。发布说明写明默认关闭、旧接口保留和试点访问路径。

## 给单机 Compose 增加独立开关并演练回退（P2）

部署实现和测试均在 `WeOps-Lab/bklite-website`，分支 `codex/itsp-compose-release` 从上游 `master@fdc0471803` 创建，部署仓候选提交为 `77e08f343a`。产品仓使用 P1 的 `31c1cf8a19`。本次使用合成数据和独立卷，不接入现网。

### 12 月 23 日单机验证记录

**结论为已验证新版能从旧安装升级、停用、恢复和继续办单。旧版私有应用的运行验收仍是放行条件。** 配置和注册验证覆盖两版，实际工单验证覆盖新版。

| 实测范围 | 结果和边界 |
| --- | --- |
| 安装与预检 | 原生脚本和 WXC 嵌入同源模板，检查了 `static/install.run` 解包内容。Compose 2.38.1 渲染两版均关、仅旧、仅新、双开，旧项目 8 项服务定义不变。编译出的 WXC 只读预检显示旧版单开时新版为 false，双开和省略参数升级为 true，显式关闭为 false。互斥参数、缺镜像、摘要不符、缺凭据、外部数据库被拦截，渲染中断可重试。渲染测试隔离证书、通知密钥和采集器打包。 |
| 实际引擎与数据库 | 在独立 Docker 项目对空卷和已有业务库的卷分别演练。实际使用 ARM64 Flowable REST 7.1.0、PostgreSQL 15.19，本机 PostgreSQL 镜像替代了部署仓的 15.18 标签。初次实测发现受限角色无法在专用库建表。仅向该角色授权该库的 public 模式后，在原卷上重试成功。实测健康接口返回可达和 200，模拟引擎失联时报告不可达。 |
| 共存与重复升级 | 先注册外部 `itsm`，再开启内置 `itsp`、执行迁移和初始化。旧应用及角色的主键分别保持 16 和 75，新应用主键为 17。管理员草稿、授权、流程版本和在途待办重复初始化后不变。独立 NATS JetStream 和 SQLite 上四次执行旧网关注册，得到一次创建、三次沿用，只有一条旧凭据和一条旧注册。Traefik 路由仍指向 `itsm-web:8000`。 |
| 关闭和重开 | 合成工单 `REQ20261223055800816764` 提交后，停写并仅移除 flowable、flowable-db。PostgreSQL 保持运行，旧入口和角色保留，新版入口、API、网关、Beat 配置及私有桶注册均关闭。用原凭据重开，继续办理原待办。 |
| 备份恢复 | 将同一停写点的业务库和引擎库逻辑备份恢复到第二个独立项目。原卷和副本均找到实例 `cfa8bb9a-fe95-11f1-9c15-0242ac190003` 和相同待办。两边各自通过 Django 测试客户端鉴权审批、处理并办结。跨组织操作 403，各有 1 张单、5 条操作记录、3 条已结束的引擎任务、0 个待办。未重发真实外部通知或待办推送。 |
| 自动化 | WXC 全量 Go 测试 946 项顶层用例通过、6 项依赖真实 Kubernetes 集群的用例跳过。最终模板另跑 Compose、镜像清单、命令行、旧版注册与网关测试。6 组部署脚本共 70 项通过，旧版 Django 应用注册另测 5 项通过。主干 RUM 测试原缺少 NATS 叶节点凭据，补齐测试初始化后 16 项通过，已包含在 70 项中。中英文站点构建成功，产物中的安装包与生成包字节一致。 |

旧版私有镜像 `itsm:4.11.160` 及其 ARM64 标签在本机未能读取清单。默认单机镜像仓也未确认存在 Flowable。正式联调须先核实镜像仓访问及双架构镜像，固定配套 Server、Web 和 WXC 版本。当前未启动整套平台和旧版私有应用，未验证旧版真实登录、告警转单及回调、附件和对象存储恢复、全栈故障下的业务连续性、外部通知不重放、负载及目标 Linux 主机。不要据此放行生产灰度。

### 涉及文件

- [x] 修改 `deploy/docker-compose/bootstrap.sh`、`compose/server.yaml` 和 `compose/web.yaml`，新增 `compose/flowable.yaml`。保留旧版单独的 `bklite-itsm` 项目。
- [x] 修改 `deploy/wxc/cmd/compose.go` 的参数、升级继承和离线镜像预检。核对 `deploy/wxc/internal/manifests/images.go` 及打包来源。通过 `deploy/wxc/internal/compose/sync.sh` 刷新内嵌资源。补单机操作说明和测试，HA 和 Kubernetes 未增加该开关。

### 实施

- [x] 只在单机命令接入 `--itsp` 和 `--no-itsp`。将有效状态 `ITSP_ENABLED` 持久化，向 Web、Server、Beat 和 Worker 注入一致值。升级省略参数时继承。启用才将 `itsm` 加入 `INSTALL_APPS`，不改旧 `--itsm`、旧镜像、路由或凭据。冲突参数应在写入前失败。
- [x] 在内网部署固定版本的 Flowable REST 7.1.0。复用平台 PostgreSQL 实例，使用独立数据库和最小权限账号。空库与有卷升级都走可重跑的建库授权步骤，后者不能依赖首次启动脚本。锁定镜像摘要，覆盖离线包与缺镜像预检。不映射引擎公网端口。
- [x] 为 Server 和同配置的 Worker 注入 `FLOWABLE_URL`、`FLOWABLE_USER`、`FLOWABLE_PASSWORD`。单机内网基址建议 `http://flowable:8080`，客户端会追加 REST 路径。数据库和引擎凭据在部署环境生成并保留。拒绝默认口令，禁止输出完整环境和渲染后的敏感值。
- [ ] 按主干顺序执行迁移、缓存表、`batch_init`、静态资源、Supervisor。迁移失败即停。引擎故障只阻止新版开放。确认 `itsm-private` 为私有桶、只有一个 Beat，`state`、`notification`、`background` 都能消费新版任务。
- [ ] 开放前从后端网络探测 `GET /api/v1/itsm/api/health/`，要求 `data.reachable=true` 且 `data.status_code=200`。再发布流程，检查实际定义 ID。保存受限可见范围、角色和处理组后，只开一项服务，先让试点账号完成一单。

### 预期行为

- [ ] 双开时从同一平台可分别进入两个服务台。旧单从旧入口打开，新单从新入口打开。关掉新版后旧告警仍能转单，重开后能查询原来的新单。留存前后单号和网关路由摘要。

### 自动化检查

- [x] 从干净部署仓核对同步脚本的目标目录，再执行下面的命令。检查同步差异只有预期文件。新增参数互斥、升级继承、模板渲染、缺镜像、旧版开关不变与脱敏测试。

```sh
bash -n deploy/docker-compose/bootstrap.sh
bash deploy/wxc/internal/compose/sync.sh
bash scripts/generate-install.sh run
python3 scripts/test-itsp-compose.py
cd deploy/wxc
go test ./internal/compose ./cmd ./internal/itsmopenapi
go test ./...
```

- [ ] 用四种组合分别生成单机配置，在隔离部署目录运行 `docker compose config --quiet` 与 `docker compose config --services`。按开关表核对结果。旧版组合用实际部署路径，现有 `--render-only --itsm` 不受支持。检查原生脚本和已编译 wxc 结果一致。

### 现场验证

- [ ] 场景 1　在旧版已开的同一快照上分别按主干和候选参数升级，省略新版开关。留存 `upgrade-old.png`。通过条件为旧 SSO、告警、凭据和历史工单正常，无新增引擎。
- [ ] 场景 2　两版均关闭时全新安装。留存 `base.png`。通过条件为平台可登录、迁移成功，旧版和 Flowable 均未启动。
- [ ] 场景 3　空库只开新版，初始化两遍。留存 `fresh.png`。通过条件为库、角色、三项预置服务无重复，服务初始停用，未绑定处理组不能开放。
- [ ] 场景 4　从旧版已有 PostgreSQL 卷加装新版。留存 `both.png`。通过条件为旧应用外部注册仍在，引擎独立库可用，两个网关均能办理各自请求。
- [ ] 场景 5　在双开环境修改管理员草稿，再次部署且省略新版参数。留存 `redeploy.png`。通过条件为新版保持启用，草稿、当前版本、引擎部署数及账号一致。
- [ ] 场景 6　让引擎失联并重启平台，随后恢复。留存 `engine.png`。通过条件为原平台与旧版可用，新版探针如实报错，恢复后按原回执补齐且无重复实例。
- [ ] 场景 7　在一次性环境验证离线缺镜像和引擎连接参数缺失。留存 `preflight.png`。通过条件为预检阻止无效开启，旧环境不被改写，输出不含凭据。
- [ ] 场景 8　用试点账号上传附件、导出并切到无权账号尝试读取。留存 `objects.png`。通过条件为附件在私有桶、导出文件在业务库，无权访问被拒，重启后授权访问正常。
- [ ] 场景 9　保留一张在途新单，暂停新建并核清正在执行的动作，关停新版，验证旧版后重开。留存 `rollback.png`。通过条件为旧版不中断，新单接续原实例，通知和外部动作不重放。
- [ ] 场景 10　用同一停写点的备份恢复至隔离副本。留存 `restore.png`。通过条件为两套服务的单号、状态、附件与实例历史可对账，原环境未被覆盖。

### 性能记录

- [ ] Metric. 记录启动到平台可登录、引擎创建到探针可用，以及新版启用到首单可办的时间。区分拉镜像、迁移、引擎启动和人工操作。
- [ ] Probe. 先缓存镜像，固定资源和已配置服务的快照。主干、候选关闭、候选双开轮换三轮。用同一脚本探测，保存时间戳、最慢值与资源峰值。
- [ ] Baseline. 先测主干仅旧版的启动时间。仅比较相同场景。记录双开后的额外内存与队列积压，区分首次建库和重启。
- [ ] Rule. 建议候选关闭时平台启动中位数增幅不超过 20%。双开每轮引擎 120 秒内就绪，预配置服务 180 秒内能产生首个待办。超过预算暂停灰度，禁止用增加等待时间掩盖启动问题。

部署负责人复核命令交互和回退结果。

- [ ] 用场景 4、9 的 screenshot 和 30 至 60 秒 CLI video 展示开关及回退，记录 operator 的验收意见。画面不得出现凭据和真实用户数据。

### 合入

- [ ] 确认 P1 已合入，固定产品、Flowable 和 wxc 版本，完成单机手册与回退演练，维护人复核 P2 最终 SHA 后合入。保留旧版镜像和配置，不自动打开新版。

## 灰度与回退

- [ ] 汇总两仓 PR、最终 SHA、镜像摘要、迁移报告、跳过项、共存证据、性能记录、审批人和回退耗时。每个空框都有结果后才能标记可发布。
- [ ] 生产操作须单独授权。先备份并记录恢复点，再放行一个处理组和一项服务。复核一笔新单和一笔旧告警转单，观察至少一个最长周期任务窗口。首轮建议观察 30 分钟，覆盖多轮 300 秒清理与邮件轮询。
- [ ] 任一跨租户访问、旧入口失效、重复外部动作、迁移不一致、引擎失联或持续积压，立即暂停扩面。先关闭新申请、定时建单和外部触发，核对在途动作与回执。仅停新版投递，排空已投递的新版任务，禁止清空共享队列。
- [ ] 若有在途单，优先保留办理能力直到办结。必须隔离时先停写并记录待恢复单号，再显式关闭新版，保留旧版参数、数据库和卷。验证旧登录、转单和回调。仅在兼容时回退镜像。若必须恢复数据，先在独立副本核对业务库、引擎库和私有桶的一致性，保护停写点后其他模块的新数据。覆盖生产数据须另行批准。
- [ ] 交付灰度结论与未决项。Kubernetes、HA、旧版替换与历史单迁移另排，不随本次发布执行。

## 附录 A　方案阶段的验证依据

2026-12-23 在临时裸仓核对 Git 对象，没有切换或修改业务工作树。GitHub 和 `git ls-remote` 均确认分支存在。下表列出当时的固定输入。

| 来源 | 提交 | 结论 |
| --- | --- | --- |
| [fork 的 feature_itsm](https://github.com/zhouzhuangjie/bk-lite-1/tree/feature_itsm) | `e0da620c01` | 12 月 10 日提交，经上游 #7341 汇入。 |
| [上游 itsm](https://github.com/TencentBlueKing/bk-lite/tree/itsm) | `97e5292d44` | 12 月 18 日。包含 fork 头提交，#7341 后沿第一父链又合入 #7344、#7352、#7364、#7480、#7505、#7529。 |
| [上游 master](https://github.com/TencentBlueKing/bk-lite/tree/master) | `284ce70725` | 与上游 itsm 的共同基线为 `40d0d2b83b`。三点差异 568 个文件，新增 66,818 行、删除 448 行，含文档和测试。 |
| [单机部署仓](https://github.com/WeOps-Lab/bklite-website/tree/master/deploy/wxc) | `fdc0471803` | 检查了 WXC 单机入口、模板同步和旧网关。执行时重新固定部署 SHA。 |

在含上述对象的仓库中可重跑以下只读比较。`merge-tree` 仅写 Git 对象，不改索引和工作树。有冲突时退出码为 1，分开运行。按输出首行树 ID 之后至第一个空行之间的唯一路径计数。

```sh
git merge-base --is-ancestor e0da620c01 97e5292d44
git log --first-parent --oneline 1286f80d89..97e5292d44
git diff --shortstat 284ce70725...97e5292d44
git diff --check 284ce70725...97e5292d44
git merge-tree --write-tree --name-only 284ce70725 e0da620c01
git merge-tree --write-tree --name-only 284ce70725 97e5292d44
```

| 已执行检查 | 观察结果 | 对计划的影响 |
| --- | --- | --- |
| 试合并 | fork 版 11 个冲突文件，上游版 7 个。上游版涉及 CMDB 两份文档、Celery 配置和两份测试、图标文件、作业快速执行页。源差异 `git diff --check` 通过。 | 使用上游版本，P1 逐项审查自动合并文件。 |
| Django 4.2.27 迁移图 | 仅取三个应用间的静态依赖元组。主干无分叉，试合并树出现两个 `console_mgmt.0006` 叶节点。排除 `itsm` 后报 `0062_itsp_identity` 找不到父节点 `0034_remove_chat_and_business_objects`。 | P1 必须在真实 PostgreSQL 重验完整安装和裁剪安装。 |
| OpenAPI 静态比对 | 5 个操作涉及 `itsm/forms`、`itsm/workflows`、`itsm/tickets`、`itsm/tickets/operate`。4 个路径都未出现在双租户覆盖表。 | 按最终服务名补测试和登记。 |
| 隔离调用 `render_traefik_config` | 以现有测试条目模拟旧路由，隔离日志与 KV。没有新版时旧路由可渲染。内部名为 `itsm` 时旧条目报 `conflicts with internal service`。改用 `itsp` 时旧路由恢复。 | 旧网关名保留。该实验未经过实际 Traefik、认证和告警服务。 |

本附录仅记录方案阶段的实验，后续执行结果见文首。

## 附录 B　备选方案

| 备选 | 代价 | 取舍 |
| --- | --- | --- |
| 直接用 fork 原分支 | 缺少上游后续六次合入，试合并多四个冲突文件。 | 从新主干取上游功能净改动。 |
| 新旧复用 `--itsm` 与网关名 | 旧版告警链路依赖原网关名，渲染实验已复现同名冲突。 | 新增独立开关，旧链路不切流。 |
| 直接使用产品仓本地 Compose | 仅供本地验收，不能覆盖 WXC 升级、有卷建库、离线包及重复部署。 | 正式部署改动在部署仓完成。 |

## 附录 C　风险

- **P1 数据风险。** 旧独立 ITSM 与内置试点是两套数据。仅对已装过内置版且尚未经过 `0034` 的库，先盘点 `BizObject`、`BizRecord`、`ChatMessage`、`ChatSession`。存在需保留数据时暂停升级，先定保留与恢复方案，禁止直接删表或假迁移。
- **P1 版本风险。** 已移除旧前缀到新门户的全局重定向。旧版仍依赖反向代理正确分流。必须走部署域名和真实登录回跳验证。旧 MVP 工作树保持原状。
- **P2 运行风险。** `batch_init` 只创建草稿。HTTP 200 也可能包着 `reachable=false`。发布判断同时要求探针、真实流程实例与工单终态一致。
- **验收预算。** 上述数值为本轮建议，非实测或既有 SLA。20% 用于筛查共享路径显著回退，2 秒和 5 秒分别约束交互等待和待办刷新，120 秒和 180 秒给单机重启与业务探测分段留时。测试前用同机主干波动和实际维护窗口确认预算。禁止事后为通过测试放宽标准。

## 附录 D　参考资料

- P1 以 [ITSM 能力](https://github.com/TencentBlueKing/bk-lite/blob/97e5292d446efb0ebbc1daeb4935c6d1215167e4/specs/capabilities/itsm.md)、[初始化与重跑](https://github.com/TencentBlueKing/bk-lite/blob/97e5292d446efb0ebbc1daeb4935c6d1215167e4/specs/capabilities/itsm-initialization.md)、[启动依赖](../../../docs/operations/server-startup-dependencies.md)和[双租户要求](../../capabilities/openapi-gateway.md)核对行为。旧文档的通过数仅作历史参考。
- P2 核对 [旧版应用注册](https://github.com/WeOps-Lab/bklite-website/blob/master/deploy/wxc/README.md#L61-L87)、[旧网关约定](https://github.com/WeOps-Lab/bklite-website/blob/master/deploy/wxc/ITSM-GATEWAY.md#L64-L65)、[单机安装列表](https://github.com/WeOps-Lab/bklite-website/blob/master/deploy/docker-compose/bootstrap.sh#L3565-L3578)和[资源同步脚本](https://github.com/WeOps-Lab/bklite-website/blob/master/deploy/wxc/internal/compose/sync.sh)。
- 两仓用 `how` 核对调用链。若网关或数据兼容方案有分歧，再用 `interrogate` 复核。执行时按 `show-me-your-work` 将决策、脱敏证据及最终结论附在本变更目录。
