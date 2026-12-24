# 内置服务台单机联调记录 · 2026-12-23

**结论为暂缓合入和生产灰度。** 本机新服务台完成了从登录、申请到办结的验证，关停重开和独立恢复都能接续原待办。旧版私有镜像清单请求返回 401，未能启动旧应用。全仓回归仍有失败。现场通过条件见文末，范围沿用[上线方案](../../specs/changes/itsm-master-release/spec.md)。

| 输入 | 本轮使用的版本 |
| --- | --- |
| 产品仓 | `codex/itsm-master-release@b80858dc91`，基于 `master@284ce70725` 集成 `itsm@97e5292d44`。最后一笔仅调整换行，Python 语法树与 `950a112aa3` 一致。 |
| 部署仓 | `codex/itsp-compose-release@77e08f343a`。沿用 P2 的 WXC、单机模板、旧应用注册和独立开关。 |
| 现场缺口 | 本机 Docker 4 核、约 3.8 GiB。旧版 `itsm:4.11.160` 及 ARM64 标签缺读取权限。未使用生产数据，未部署到外部主机。 |

## P1 遗留与本轮修复

| 问题 | 复现及处置 | 回归证据 |
| --- | --- | --- |
| 通知模板兼容 | `8952ede583`。原目录只接受单一类型。保留 Draft 7 对象、数组及 null 的约束，键值和数组元素须为非空字符串。内置流程节点编辑 JSON，原独立编辑器的限制见[接入说明](../../server/apps/core/openapi/README.md)。 | 用生产序列化器检查目录，拒绝不符合限制的结构。以工单身份解析嵌套变量，阿里云按名称、腾讯云按顺序传参，渠道不匹配时拒绝。供应商出口使用替身。 |
| CMDB 回归 | `7ee176d59d`。初始化后的图谱会自动入库并提前绑定不同 UUID。将待回填和已有绑定冲突分开验证，保留生产端的冲突保护。重复生成 XLSX 时元数据可能跨秒变化，幂等重放改用第一次的原始字节。 | 已初始化 FalkorDB 和无图谱的两组各 137 项通过。未绑定可回填，已绑定他人不可改写。同文件返回 202 和原任务，异文件返回 409。临时补齐采集器 Sanic 依赖后火山引擎链路通过。 |
| 私有附件 | `8dfbf1348f`。浏览器无法访问容器内的 `minio:9000`，空环境还缺私有桶。浏览器改走同源鉴权上传和下载，按配置首次写入时建桶，保留原 JSON 签名接口。 | 浏览器实际上传、预览链路测试、下载并核对原件。通过 Next 代理传输 20 MiB 字节一致，多 1 字节返回 400。 |
| 服务处理组 | `e79d5d6d24`、`950a112aa3`。真实 Worker 定时建单丢失已选服务。定时任务、试运行、手工及自动子单均按实际申请人检查服务范围，依赖处理组的流程须有唯一明确的服务。 | 实测处理人、服务、实例对应。试运行无权 403，手工子单无权及未发布流程 404。对同一子表行重复处理只建一张子单。 |

## 联调环境和实测范围

从部署候选的 `deploy/docker-compose/bootstrap.sh` 和 WXC 嵌入资源生成社区版 x86_64 配置。开启新版时渲染 20 项服务，显式关闭后渲染 18 项。受本机资源和镜像限制，实际分层运行，未执行采集器打包。

- 隔离 Compose 运行平台 PostgreSQL、引擎独立库及建库步骤、Flowable REST 7.1.0、Redis 7、NATS 2.12.12（TLS、JetStream）和 FalkorDB。使用本地 PostgreSQL 15.19 代替模板 15.18，Flowable 堆上限 384 MiB。端口只绑定本机。
- 本机运行候选 Django、Next 生产构建、MinIO、NATS 监听器和三个 Celery solo Worker。只有一个隔离 Beat，限制为新版 7 项任务，运行 67 秒。另在 Linux 验证 prefork。并未运行完整 Supervisor、部署域名、Traefik、旧应用和全部平台定时任务。
- 用合成账号、两个组织和真正的权限数据。通过 WXC 注册脚本写入旧应用和角色，核查旧入口记录保留。旧系统 SSO 和旧网关的真实业务请求仍待现场完成。所有计时为本机观测，不作为目标环境承诺。

### 从空库到办结

1. 空库依次执行 `check`、`migrate --noinput`、创建缓存表和 `batch_init`，分别用时 12.69、228.29、2.38、121.70 秒。初始化得到 3 个流程、3 项停用服务、63 个菜单操作和 7 个角色。发现 CMDB 重复模型标识及 `job_mgmt` 未知模块提示，命令成功，目标部署仍须核对模块清单。P1 已测主干升级、合成试点和裁剪安装。
2. 发布预置流程，先限试点名单，再绑定处理组并启用。无处理组启用返回 400。未授权账号提交被拒。同组织名单外账号门户无该服务，工单直链不可读。令牌网关对真实流程完成创建、提交、审批、处理。自动化另覆盖跨组织单据、表单、流程及任务归属。
3. Chromium 分别以申请人、处理人操作 `REQ20261223064519649524`。暂存、上传「验收.txt」、提交、退回、补录、重提、审批和办结成功。双方看到已完成，下载内容一致。无会话访问 `/itsp/tickets/2?tab=history&from=notifications`，登录后原路径与参数保留，切换英文后仍在该单。未模拟真实外部 SSO 令牌过期。
4. `state`、`notification`、`background` 均有消费。定时扫描两次只创建一张单。用 ORM 推进 SLA 到预警点，两次扫描只产生一条处理人提醒。另一次 Beat 运行中四次扫描只产生一张单。触发站内通知与邮件轮询，未向真实供应商投递。
5. 独立对象存储演练使用 PostgreSQL 16、真实 MinIO、Redis 和后台 Worker。工单与知识附件按用户和组织隔离，未登录 401，私有桶匿名读取 403，无权或同名跨域读取 404，缺导出权限 403。签名上传和重复登记兼容。两张单只导出有权限的一张。附件在 `itsm-private`，XLSX 在业务库 `TicketExportTask.content_base64`。重启及冷备恢复后，授权下载的文件哈希均一致。

### 关停、重开和独立恢复

停写时保留工单 `REQ20261223065143685975`，流程实例 `50aab07c-fe9d-11f1-a63c-0242ac190005`，审批待办 `50ef0ca5-fe9d-11f1-a63c-0242ac190005`。同时保留管理员草稿、当前版本、部署标识、服务、单号、提醒与附件摘要。

| 步骤 | 实测结果 |
| --- | --- |
| 停写与备份 | 停止写入和引擎，导出业务库、引擎库及两个私有对象。引擎不可用时全量初始化仍成功，`batch_init` 用时 31.82 秒，未变更核对记录。 |
| 显式 `--no-itsp` | 新版 Beat 注册从 7 降至 0，旧应用和角色仍在。平台请求返回 200，新网关 404。Next 直链虽返回 HTTP 200，内容为未找到页。探测须检查页面内容。 |
| 重开及省略参数 | `--itsp` 重开后再次生成时省略参数仍保持启用。沿用原卷、凭据与证书。新版网关和页面恢复，`batch_init` 用时 31.61 秒。37 张单、3 个流程、1 项启用服务、草稿版本、原待办及文件摘要核对一致。 |
| 独立恢复 | 另一隔离项目的空库分别恢复业务库和引擎库，另起对象存储恢复附件。核对记录与原环境相同。原环境通过 HTTP，副本通过鉴权 Django 客户端，分别审批 200、重复审批 400、处理 200。两边引擎历史均为原实例已办结，均只有一个处理任务和一条 SLA 提醒。 |

### 计时

每项预热 3 次、采样 30 次。p95 取升序第 29 个值。下表统计 API 链路，不含浏览器渲染，未进行并发压测。

| 操作 | 主干 p95 | 候选 p95 | 口径 |
| --- | ---: | ---: | --- |
| 系统管理菜单 | 76.65 ms | 64.27 ms | 同机、同一快照副本及同账号，交替请求 `get_user_menus/?name=system-manager`，7 个一级菜单逐次相同。 |
| 新版列表 | 无 | 439.8 ms | 经 Next 查询第一页 20 条。 |
| 提交至待办可见 | 无 | 1,285.3 ms | 从网关提交开始，处理人经 Next 读取 `tickets?tab=mine` 并核对 ORM 指派。 |

样本请求均成功。首次引擎鉴权就绪约 10.72 秒，重开约 11.54 秒。冷库迁移耗时单列，未计量预配置快照启动至首单可办的完整时间。旧单查询、三轮轮换、内存峰值和长周期积压留待现场。

## 自动化复验入口

各组有交集，通过数不可相加。只在隔离环境中执行，数据库、NATS、MinIO、Flowable 和转换服务的连接及凭据由环境注入。单测不能与演练中的消费者共用队列。

| 检查 | 结果 |
| --- | --- |
| Server 联合回归 | PostgreSQL 16、Flowable 7.1.0、真实转换服务及临时 HTTP 服务。首轮 1,612 项通过。最终代码扩大到下列范围，应用进程 1,742 项通过，独立 Redis 进程 9 项通过，均无跳过。 |
| Linux Celery | 按 `server/scripts/check_celery_runtime.sh` 在 Linux ARM64、Python 3.12.13、PostgreSQL 15.19、Redis 8.0.2 运行。已比对 33 个源码文件，143 项运行层和 9 项 Redis 集成通过，零跳过，运行层覆盖率 86.10%。 |
| 静态检查与 Web | 第三阶段 19 个 Python 文件通过仓库固定版本 Black、isort、flake8。SQLite 流程冒烟 4 项通过。Web 改动文件 ESLint 通过。Node 24.22.1、pnpm 11.20.0 下两套类型检查和生产构建通过。两进程跑时一项触发器编辑测试超过 5 秒。保持超时不变，加 `--minWorkers=1 --maxWorkers=1` 后，97 个文件 590 项全过。 |
| 部署仓 | 配对源码执行 `scripts/test-itsp-compose.py` 6 项、`scripts/test-aggregate-compose.py` 12 项，以及 `deploy/wxc/tests/test_itsm*.py` 7 项通过。四种开关组合、离线预检及 WXC Go 测试见[P2 记录](../../specs/changes/itsm-master-release/spec.md#给单机-compose-增加独立开关并演练回退p2)。 |

在产品仓 `server/` 运行以下命令复验。需要已初始化的独立 PostgreSQL 测试环境、可启动的 `redis-server`、采集器依赖和受控服务端点。前端检查见[上线方案的自动化检查](../../specs/changes/itsm-master-release/spec.md#自动化检查)。

Redis 真实 Worker 用例按仓库发布脚本分进程运行。初次混跑 1,748 项通过、3 项迁移测试失败。Django 测试环境中的 `CELERY_BROKER_URL=memory://` 覆盖了生产者指定的临时 Redis 地址，导致迁移测试无法与 Worker 通信。已复核实际传输类型，拆开后本机 9 项全部通过，Linux 独立验证结果相同。未放宽超时和断言。

```sh
ITSP_ENABLED=true ENABLE_CELERY=true ITSM_FLOWABLE_TEST=1 \
ITSM_INTEGRATION_RUNTIME_TEST=1 uv run pytest \
  apps/itsm/tests apps/core/openapi/tests apps/core/tests/test_celery*.py \
  --deselect=apps/core/tests/test_celery_migration_integration.py \
  --deselect=apps/core/tests/test_celery_runtime_integration.py \
  apps/core/tests/test_itsm_installation_service.py \
  apps/system_mgmt/tests/test_openapi_notification_channels.py \
  apps/system_mgmt/tests/test_itsp_identity.py apps/system_mgmt/tests/test_itsm_menu_contract.py \
  apps/system_mgmt/tests/test_itsp_visibility_service.py apps/system_mgmt/tests/test_itsp_migration_graph_pure.py \
  apps/alerts/tests/test_itsm*.py apps/alerts/tests/test_init_itsm_integration.py \
  apps/console_mgmt/tests apps/job_mgmt/tests/test_execution_service.py \
  apps/cmdb/tests/test_push_to_monitor.py apps/cmdb/tests/test_transfer_end_to_end.py \
  apps/cmdb/tests/test_volcengine_collection_chain.py --no-cov -rs

(
  unset CELERY_BROKER_URL CELERY_RESULT_BACKEND DJANGO_SETTINGS_MODULE
  CELERY_RUNTIME_INTEGRATION=1 uv run python -m pytest \
    --noconftest -c /dev/null -p no:django -p no:cacheprovider \
    apps/core/tests/test_celery_runtime_integration.py \
    apps/core/tests/test_celery_migration_integration.py -q
)
```

### 全仓回归

**全仓门禁未通过。** `make test` 在 P3 修复前启动，使用独立 PostgreSQL 测试库，关闭覆盖率采集。首进程在 87% 的消息裁剪用例等待网络读取，已中断并保存报告，命令退出码 2。按 tiktoken 内置 SHA256 校验官方词表后，从该用例起在独立进程接跑。按收集清单比对，剩余 6,801 项顺序一致。首个阻塞用例在接跑中通过。本轮有分段和代码变更，不能作为最终提交一次性全仓通过的证据。

| 执行范围 | 通过 | 失败 | 错误 | 跳过 | 补充 |
| --- | ---: | ---: | ---: | ---: | --- |
| Django 原进程 | 47,392 | 768 | 24 | 296 | 首轮收集 55,276 项，另有 5 项收集跳过。 |
| Django 后续部分 | 6,663 | 133 | 0 | 2 | 另有 2 项预期失败，1 项预期失败却通过。 |
| 独立 PPT 工具 | 742 | 0 | 0 | 3 | 独立进程运行。 |

两份 Django JUnit 逐项核对了 901 个失败和 24 个错误，包含参数组合。监控 401 项、OpsPilot 384 项。旧 CMDB 推送用例已拆成两种绑定状态，单列验证。其余 924 项在候选与 `284ce70725` 的独立库定向对照，结果如下。

| 候选 / 主干 | 数量 | 判断 |
| --- | ---: | --- |
| 通过 / 失败 | 1 | 通知网关生产序列化器目录检查，候选已修复。 |
| 通过 / 通过 | 88 | 定向复验未复现，需结合原执行顺序判断。 |
| 失败 / 失败 | 814 | 两版在对照条件下仍失败。 |
| 错误 / 错误 | 21 | 两版在对照条件下均有测试错误。 |

未发现定向重跑时仅候选失败的用例。该对照只比较结果，不能证明所有失败都同源。对照期间限制了外连，以下补充验证单独记录，原计数保持不变。

- 除已拆分的推送用例，CMDB 还有 29 项异常。定向对照两版各通过 26 项。移除测试进程的代理配置后，OceanStor 本机 HTTP 模拟用例也在两版通过。初始化 FalkorDB 后仍有两项共同失败。`test_model_config_quick_filter_matches_seed` 的种子预期与工作簿不符，`test_list_instances_ok_formatted` 仍断言旧的 `order` 参数，实际已传入 `order_clause`。没有修改这些业务规则。
- Beat 未来时间测试创建的 Celery 应用改变主线程当前应用。后接告警重试和 3 项并发报表时，主干与候选各 4 败 1 过。仅在诊断进程把测试应用设为 `set_as_current=False` 后两边各 5 项通过。
- OpsPilot Wiki 的 `test_migration_close_non_decision_checks.py` 在迁移 0065 结束。后续用例访问由 0067 引入的 `active_structure_revision_id` 时出现缺列。复验须使用完整迁移的独立库。
- 本机无 `fusion-collector:latest` 镜像。Vector 采集器的 SNMP 契约测试在两个分支均因 Docker 命令达到 120 秒超时失败，保留现场镜像核验。
- 部分作业测试的权限前置、对象存储和本机代理设置会影响结果。仅将相同版本对照或单变量控制实测到的结果计为证据。未改动无关模块或放宽全仓门禁。
- 另跑共享鉴权、旧登录、初始化、菜单与消息的 16 个测试文件，240 项通过、1 项 MySQL 5.7 专用用例跳过、1 项失败。失败用例 `test_verify_token_uses_legacy_nats_api_collect_ancestor_patch` 替换了旧的 `Group` 查询，实际已调用 `GroupUtils.active_queryset`，在禁止访问数据库的单测中触发错误。两版原用例均失败，临时副本更新替身和 `is_builtin` 字段后两版均通过。

## 现场验收清单

按顺序执行。保留版本摘要、时间戳、截图、无敏感信息的日志和操作人确认。任一阻断项未核清时不开放试点。

| 负责方 | 待验收动作与通过条件 |
| --- | --- |
| 发布与部署 | 核实私有仓读取权限，固定 Server、Web、WXC、旧 ITSM、Flowable 及目标架构镜像摘要。验证离线包、缺镜像和缺凭据的预检。以正式 Linux 镜像、证书、反代、完整 Supervisor、单一 Beat 和所有消费者验收。 |
| 数据与产品 | 脱敏试点快照先盘点 `0031`、`0033`、`0034` 涉及的历史服务与待保留数据、角色、集成和旧网关。核对迁移前后偏好、通知、草稿、版本、在途单和部署回执。出现待保留数据先停止升级。 |
| 旧版与双开 | 先记录主干旧版登录、查询和告警回调。验证双关、旧版单开、新版单开、双开和省略参数升级。用真实域名核对 `/itsm` 与 `/itsp`、两个网关、登录失效回跳和公共页面。每条旧告警只建一单且状态回写正确。 |
| 权限与副作用 | 重跑试点及跨组织拒绝，核对平台菜单和旧版分页。验证外部通知、邮件、真实作业授权与取消，取消零下发，仅隔离目标执行一次。模拟回执丢失及 Worker 重启，核清外部动作和通知无重复。 |
| 运维与回退 | 在真实双开下保留在途单，模拟引擎不可用并检查探针内容。暂停新建和外部触发，排空新版任务，保留旧版、原卷及恢复点，显式关闭再重开，旧链路全程可用。独立恢复双库和对象后对账，禁止覆盖现有业务数据或清空共享队列。 |
| 容量与观察 | 缓存镜像后同机轮换主干、候选关闭、候选双开各三轮。按原建议核对关闭启动中位数及旧查询 p95 增幅均不超过 20%，引擎 120 秒内就绪，预配置首单 180 秒内可办，新列表及待办 p95 分别不超过 2 秒和 5 秒。记录资源峰值，至少观察 30 分钟，覆盖多轮 300 秒任务。 |
| 维护与评审 | 复核全仓差异及修复后证据，关联 Issue、两仓 PR、镜像摘要与评审结论。产品和部署负责人复核 UI、CLI、演示及回退记录。单独批准生产操作后才可放行一个处理组的一项服务。 |

跨组织读写、历史单不一致、旧链路中断、重复副作用、引擎异常或持续积压均须暂停灰度，优先保留原单办理能力。Kubernetes、HA、旧单迁移及旧服务替换均在本轮范围外。
