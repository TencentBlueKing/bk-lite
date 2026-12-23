# 隔离 Linux 单机双开验收

本轮验证主干旧版升级到候选、旧版 `/itsm` 和内置 `/itsp` 共存、关停与重开、两份快照恢复及持续运行。只在可丢弃的隔离副本执行。**不在生产、共享测试机或旧版唯一数据副本上执行。**

`python3 accept.py` 只列计划。写操作逐步传 `--apply 轮次名`。会重启应用、短暂停止 Flowable、调整七条托管周期任务、创建 34 张合成单并尝试重复审批。WXC 会重建共享 Server，旧网关鉴权可能中断。先与业务方约好停写、故障演练和恢复窗口。先跑 `report` 可看到缺项，退出码 2 表示阻断。

## 进场前交付清单

| 提供方 | 需要提供或确认 |
| --- | --- |
| 环境 | 一台独占 Linux amd64 演练机 A，一台可重复还原的独立副本 B，或能从快照克隆出 B 的虚拟化环境。给出两台主机名、A 的连接别名、部署目录、域名、端口、维护窗口、快照与恢复负责人。两台机使用不同主机名。 |
| 隔离 | 快照必须脱敏。独立网段、隔离 DNS 和可信 HTTPS 证书，同一个站点域名在各网段只指向各自本机。禁止连回生产数据库、Broker、域控、告警、出站邮件、回调和作业目标。接入测试身份源、邮件和回调接收器。同步时钟。 |
| 资源 | 建议从 8 vCPU、32 GiB 内存起测，按原部署并发和数据量调整。预留主干和候选镜像解压、两套 tar、库与对象、日志增长、两份快照和恢复副本的空间。示例要求部署盘、证据盘及 Docker 数据盘各保持 60 GiB 空闲，按实测在开跑前调整。这些是本次演练预算。 |
| 软件 | 本机 root、标准本地 rootful Docker ≥20.10.23、Compose 插件 ≥2.27.0、Python ≥3.10、Bash、iproute2、tar、unzip、sha256sum。无需 Python 第三方包。无 Kubernetes、HA、远程 Docker、Compose 覆盖文件或反向代理跨机转发。 |
| 旧系统 | 已通过 WXC `--itsm` 建好的旧版独立 `bklite-itsm` 项目、主干平台、内置 PostgreSQL。保留原部署目录、证书、旧版附件与存储。提供一张不会再变化的旧单 ID、可读旧单的授权、真实旧告警与回写样本。首次开启前核查 `bklite_flowable` 同名库和角色归属。 |
| 发布物 | 主干及候选 Server、Web 的来源提交、镜像 ID 和受信任的离线包 SHA256，配套基础镜像、旧版三镜像、WXC Linux amd64 摘要。镜像如果改了仓前缀，先在隔离机按清单恢复企业引用。凭据仅由现场注入，不发送密码或令牌。 |

本轮从产品仓 `codex/itsm-master-release-pr` 的 PR 头提交构建，主干对照 `9b0ce017e3`，部署仓使用 `codex/itsp-compose-release@554257476a`。开跑前记录完整的产品与部署提交号、镜像 ID 和 WXC 摘要。如果候选应用代码或 WXC 变动，重新构建、核准清单并开新轮次。验收包附带演练版 `bin/wxc`，不包含 Docker 安装介质、业务镜像或数据。复建时在部署候选 `deploy/wxc` 运行下列命令。

```bash
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -mod=readonly -trimpath \
  -ldflags "-s -w -X wxc/cmd.version=0.6.11-itsp-554257476a" -o wxc .
```

### 镜像与备份

[备货示例](example-images.json)基于 WXC 默认企业仓、无额外组件的 amd64 渲染。旧版三个镜像以 `registry.example.invalid` 占位，不能直接拉取。旧版单开与候选关闭各 22 个唯一引用，双开共 23 个。**主干和候选 Server、Web 复用同名引用，必须分别保留两个版本。** 列表只供备货，现场用批准的镜像 ID 验收。

| 类别 | 默认镜像 |
| --- | --- |
| 旧版私仓 | `itsm:4.11.160`、`mysql:8.0`、`elasticsearch:7.17.21`。用存量 Compose 渲染结果核对实际仓库和标签，保留原 `itsm.env` 及批准清单，优先提供已验证的离线包。 |
| 新版 | `flowable/flowable-rest:7.1.0`，与平台共用 PostgreSQL 镜像建独立库。WXC 固定 amd64 配置 ID 为 `sha256:245e5f3726a40677b12348004036e40c83ccaf6e09bf523e95b4596fdd68cee6`。 |
| 企业平台 | Server、Web、Stargazer、fusion-collector、nats-executor、webhookd、telegraf、Traefik、NATS、PostgreSQL、pgvector、Redis、MinIO、FalkorDB、Vector、VictoriaLogs、VictoriaMetrics。渲染还需要 nats-box、alpine/openssl。各标签以 JSON 为准。 |

用受信任的清单执行 `sha256sum -c SHA256SUMS`，对照镜像生产记录，不要把现场临时生成的锁直接当审批。Docker 的 `.Id` 是平台配置 ID，多架构仓库清单摘要另存。旧引用会被 `docker load` 覆盖，先独立封存主干镜像包与恢复点 A0。不要清理镜像、卷或共享队列。

两份停写快照均需覆盖部署目录（包括 `common.env`、证书、密钥）、Docker 镜像与卷、平台 PostgreSQL、已有 Flowable 库及角色、MinIO 私有对象、旧 MySQL、ES、附件、Redis 和 NATS。使用平台支持的应用一致性快照或停机冷备，外置盘须在同一停写点纳入。另存同轮 `config.json`、锁文件和状态。备份加密且限权。在 B 恢复，不能覆盖 A。仅恢复数据卷时先恢复角色及原凭据，按原依赖顺序启动。

## 操作步骤

### 1. 校验交付物，在 A 建立主干基线

将收到的包与独立提供的归档 SHA256 比对。解压到 `/opt/itsp-test`，在该目录执行。现场只编辑 `config.json`，不要修改原部署的 `.env`。使用真正的部署绝对路径、`hostname` 返回的主机名和外部 HTTPS 根地址。验收目录与部署目录分开。示例中轮次名为 `lab-01`。

```bash
cd /opt/itsp-test
umask 077
sha256sum -c SHA256SUMS
chmod 700 bin/wxc
bin/wxc --version
python3 -B -W error -m unittest discover
python3 accept.py plan
cp -n config.example.json config.json
sha256sum bin/wxc
```

按核准值填入 `wxc_sha256`。以下变量在当前 Bash 会话设置，`RUN`、`LIVE`、`ROOT` 分别对应配置中的 `run_id`、`dir`、`work/run_id`。使用私有 CA 时，`SSL_CERT_FILE` 指向含所需 CA 的可信证书包。禁止关闭证书校验。

```bash
set +x
RUN=lab-01
LIVE=/opt/bk-lite/deploy/docker-compose
ROOT=/opt/itsp-test/run/$RUN
install -d -m 700 "$ROOT"
python3 images.py legacy --arch amd64 --platform-dir "$LIVE" --refs > "$ROOT/legacy-refs.json"
```

凭据使用现场的密钥管理工具注入当前进程。只传原始 64 位十六进制 UserAPISecret，脚本自动选择请求头，不添加前缀。不要写入配置、命令参数、历史或报告。先准备前 3 项，首次启用后再准备余项。

| 变量 | 权限与用途 |
| --- | --- |
| `ITSM_TICKET_ID` | 正整数，指向稳定的历史旧单。 |
| `ITSM_TOKEN` | 能通过旧版 `itsm` 网关查该单的身份。 |
| `PLATFORM_TOKEN` | 可查 `system-manager` 菜单并访问网关的普通平台身份。 |
| `ITSP_TOKEN` | 申请人，有试点菜单、`portal-View`、`ticket-View`、`ticket-Add`、`ticket-Operate`。 |
| `ITSP_HANDLER_TOKEN` | 与申请人同组织的唯一处理人，有 `ticket-View`、`ticket-Operate`，同时承接审批和处理。 |
| `ITSP_OUTSIDE_TOKEN` | 不同组织的普通用户，在自己组织拥有查看、办理权限，针对目标单必须被组织边界拒绝。 |
| `ITSP_WORKFLOW_KEY` | 固定为 `itsm_request`。 |

旧平台和旧版此时须在运行。部署目录的 `images/` 即使为空也请事先移到隔离备货目录，防止 WXC 离线重载。`OFFLINE_IMAGES_PATH` 仅允许缺省或默认 `./images`。各轮锁文件先用 `.proposed` 后缀生成，按发布记录复核每一行后改为 `legacy.json`、`off.json`、`on.json`，也可直接使用预先批准的文件。

```bash
python3 images.py legacy --arch amd64 --platform-dir "$LIVE" --running > "$ROOT/legacy.proposed"
# 完成主干镜像复核后再继续
mv -n "$ROOT/legacy.proposed" "$ROOT/legacy.json"
python3 accept.py baseline
python3 accept.py bench-legacy --apply "$RUN"
```

盘点试点迁移 `0031`、`0033` 会停用的服务，以及 `0034` 移除的业务对象和聊天记录。如已装过内置版且没有完成 `0034`，脚本阻断。先在另一个副本处理保留方案，禁止跳迁移。核对旧登录、旧单、旧告警和回写，停写并创建升级前恢复点 A0。

### 2. 在 B 验证整机回退，在 A 升级并双开

在 B 从 A0 独立恢复主干。**接通网络前**配置 B 的主机名、隔离 DNS、测试接收器和出站阻断，确认 A、B 不共享数据库、对象、消息和挂载。保留恢复点当时的轮次目录和配置，重新注入凭据。在 B 运行 `python3 accept.py restore-legacy --snapshot lab-a0`。把生成的 `restore-legacy.json` 经受控介质带回 A 同轮目录，核对两端文件哈希。示例 `lab-a0`、`lab-b1` 全部替换为真实且不同的快照编号。

在 A 校验并加载候选包。示例假设已备齐所有基础镜像和启动辅助镜像，路径按现场修改。渲染会生成含有机密的独立目录，禁止上传。默认模板不带额外组件，存量开关集不同须先在同构副本核对，不能直接拿默认清单覆盖。

```bash
docker load -i /media/approved/candidate.tar
python3 accept.py render --apply "$RUN"
for mode in off on
do
  python3 images.py "$mode" --arch amd64 --platform-dir "$ROOT/$mode" \
    --legacy-dir "$LIVE" > "$ROOT/$mode.proposed" || break
done
# 对照发布清单，确认主干和候选的 Server、Web 各有独立 ID，旧版未换镜像
mv -n "$ROOT/off.proposed" "$ROOT/off.json"
mv -n "$ROOT/on.proposed" "$ROOT/on.json"
python3 accept.py preflight
python3 accept.py upgrade --apply "$RUN" --snapshot lab-a0
python3 accept.py bench-off --apply "$RUN"
python3 accept.py enable --apply "$RUN"
```

每条命令成功后再执行下一条。预检会比对批准清单、Docker 实际架构和镜像 ID，核对原容器和回退镜像，并检查 WXC 三类参数的 dry-run。升级时不给新版开关，旧安装应仍关闭。开启时只追加 `--itsp`。**所有切换都不重装独立旧版。** 检查原 `bklite-itsm` 项目和两个网关。首次启用仅验证引擎、部署与注册，试点业务在下一步核验。

### 3. 验证试点、无参数重部署和引擎故障

由管理员在 A 发布 `itsm_request`，把流程、表单、服务绑定试点组织。只保留一个可申请的受限服务，显式授权申请人并设置单人处理组。流程走提交、审批、处理、办结，按默认请求单配置，允许上传 txt。选择无真实外发的合成数据，避开会改变回执的 SLA 到期窗口。三名试点用户各绑定一个组织，禁止平台和模块管理员、审计员。用小型演练组织，完成批量测试后每个身份可见单量不超过 500，超出时核验中止。

```bash
export ITSP_WORKFLOW_KEY=itsm_request
python3 accept.py create --apply "$RUN"
```

主单由申请人提交，脚本确认处理人可见、外组织不可读且办理返回 `403 TEAM_OUT_OF_SCOPE`，再上传、登记、下载并比对一个合成附件，外组织读取须返回 404。按标题 `ITSP Compose 验收 lab-01` 找到工单，保持唯一审批待办未认领。管理员在同一个流程保存一份更高版本的非空草稿，不要发布。等通知、待办和自动操作回执收敛。

```bash
python3 accept.py checkpoint
python3 accept.py bench-on --apply "$RUN"
python3 accept.py batch --apply "$RUN"
python3 accept.py inherit --apply "$RUN"
python3 accept.py outage --apply "$RUN"
```

- `checkpoint` 对照旧应用和角色、在途单、草稿、发布版、Flowable 部署与历史、待办 ID、附件实际字节和回执摘要。后续关停前、重开、恢复和观察窗口检查同一张单。仅在最终办结允许状态和回执推进。
- 三个 `bench-*` 各重启本轮 Server 和 Web 三次，记录就绪时间、中位数和查询 p95。`batch` 依次创建并办结 33 张合成单，前三张预热。它们与主单均保留审计记录。任何不明确的写入结果都不会自动重试。
- `inherit` 省略新版开关，要求仍为双开。部署期间对旧入口和旧单网关分别采样，任何一次失败均会在报告阻断。采样间隔约 5 秒加请求耗时，不能排除采样间隙的中断。
- `outage` 只停止已核准的 Flowable 容器，检查引擎不可达语义和旧单可查，在 `finally` 启动原容器并等待恢复。若宿主异常终止，先在原目录核实容器 ID，必要时用 `docker compose -f docker-compose.yaml start flowable` 恢复。核对健康返回 `reachable=true` 且 `status_code=200`。

### 4. 恢复双开快照、关停、重开与持续观察

在 A 暂停申请、外部写入、定时触发及作业下发。核对在途单、工作队列和下游回执均已稳定，运行 `python3 accept.py inspect --stage checkpoint`。创建双开停写恢复点 B1。B 从 B1 隔离恢复，保持网络和凭据隔离，在 B 运行 `python3 accept.py restore --snapshot lab-b1`，只把 `restore.json` 带回 A 同轮目录并校验文件哈希。升级和关停前，脚本会核对相应副本报告与本轮、快照编号、账本和旧单摘要是否一致。两个恢复命令仅读取当前副本，快照的一致性、介质完整性和实际还原由虚拟化或备份负责人签认。

确认 A 在停写且没有并行部署、Worker 重启或调度配置变更后逐条执行。

```bash
python3 accept.py disable --apply "$RUN" --snapshot lab-b1
python3 accept.py reopen --apply "$RUN"
python3 accept.py soak
python3 accept.py finish --apply "$RUN"
python3 accept.py report
```

| 阶段 | 自动判据 |
| --- | --- |
| `disable` | 默认 `shadow` 模式下移除静态配置可能留下启用中的数据库任务。脚本只在七项名称、路径和托管指纹全部匹配时，用 Django 事务暂停这些任务，会清空它们的 `last_run_at`。两次检查新版在执行、预取、定时任务及三类队列的 ready 数，再执行 `--no-itsp`。确认无新版投递、引擎容器和新版入口，旧单仍可查。 |
| `reopen` | 同一目录、原凭据和原卷执行 `--itsp`。正常启动恢复七项调度。核对原单、原待办、原实例、历史、附件、草稿和通知回执。关闭开关不撤销已执行的数据库迁移。需要整版本回退时按 A0 独立恢复流程办理。 |
| `soak` | 默认 ≥1,800 秒，约每分钟采样，首尾共至少 31 次。核对容器健康、ID、重启计数、平台单 Beat、七项计数均增长、Worker 注册与路由、三类队列、双网关与在途单。采样超时、任一队列连续采样非空达 300 秒、附件或回执变化均阻断。记录容器 CPU、内存总和的采样峰值。 |
| `finish` | 原审批通过后重复提交相同动作须明确拒绝，核对处理待办未变，办结并比对引擎终态。 |
| `report` | 核查两份副本证据、阶段完整性、旧链路可用性和预算。缺项或超限返回 2。`automatic=PASS` 只表示脚本所列自动项通过。 |

应用重启、查询和业务时延沿用本轮建议预算。候选关闭态重启中位数、旧单查询 p95 相对主干增幅均不超过 20%，引擎故障恢复不超过 120 秒，配置完成后的首单创建至待办可见不超过 180 秒。新列表 p95 不超过 2 秒，提交到处理人可见的 p95 不超过 5 秒。查询按 3 次预热、30 次实测，观察窗口按全量样本。应用重启计时不覆盖全机冷启动，另保留整栈首启时间和资源曲线。

### 失败时如何处理

- 先运行 `python3 accept.py report`。`state.json` 为已完成结果与待核实写入，`events.jsonl` 留存时序及批量进度。`inspect --stage upgrade` 检查关闭态，`inspect --stage checkpoint` 检查原在途单。只读检查不会补写成功结论。就绪等待不重复执行越权、旧单和前后账本比对。
- 中断的写操作会冻结本轮。先看现场容器与状态，用轮次标题查重，核对下游是否已经执行。若 `disable` 中断且仍完整双开，确认本轮七项可安全恢复后执行 `python3 accept.py resume --apply "$RUN"`。该命令只恢复托管调度，原轮次仍冻结。已部分切换或数据不明时保持停写，从已验证的副本重新开始。不要绕过冻结、直接切旧镜像连新库或手改迁移历史。
- 出现跨组织可读写、历史单变化、旧版中断、重复投递、持续积压、引擎故障时暂停灰度。保留旧版、原卷和恢复点，禁止 `--clean`、`--purge`、`down -v`、全局清理孤儿容器或清空队列。复测用新轮次，保留失败记录。

## 现场签认

1. 发布负责人核验离线包来源和镜像摘要、两次停写点、恢复记录、真实迁移前后偏好与历史数据、站点证书和正式 Supervisor。额外两种无旧版组合只在另一份空白副本验收，勿卸载本轮旧版。
2. 旧版负责人逐步验证真实登录、会话失效回跳、列表分页、公共页面、旧告警一次建单和状态回写。记录客户端或反代的完整中断时段。验证关闭新版后仍可转单。
3. 产品及运维负责人核对试点授权、未授权同组织用户、真实邮件与通知、作业授权和取消。只允许隔离目标执行一次，取消须为零下发。演练 Worker 中断和回执丢失，由下游核对无重复。零条数据库回执不能证明已演练外发。
4. 归档脱敏的自动报告、异常时间、现场证据索引、镜像清单与操作人确认。不要上传整个工作目录、渲染目录、备份、请求、凭据或容器原始日志。复核全仓回归、两仓 Issue、PR 与评审后另行决定是否开放试点。
