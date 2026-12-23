# 区域 Proxy Leafnode 专用认证与出包契约（9393）

状态：PR A、PR B 已合入；PR C 已本机真实 Docker 验收，提交评审；待隔离环境端到端验收
来源：工单 9393；废弃 PR [#7125](https://github.com/TencentBlueKing/bk-lite/pull/7125)；已合入部署侧 [bklite-website#174](https://github.com/WeOps-Lab/bklite-website/pull/174)。

## 背景

部署侧已合入：新中心在 NATS `7422` 启用 `proxy-leaf` 账号认证，并向 Server 注入
`PROXY_NATS_LEAF_URL`、`PROXY_NATS_LEAF_USERNAME`、`PROXY_NATS_LEAF_PASSWORD`、`PROXY_NATS_SOURCE_DOMAIN`。
BK-Lite 出包仍连客户端口、不带 Leafnode 凭据、不渲染安装账号、写死源域 `bklite`，
新中心的区域 Proxy 无法接入。运维手册 `deploy/wxc/PROXY-INSTALL-UPGRADE.md`（bklite-website）
已引用上述变量名、v2 字段名，以及管理命令 `backfill_proxy_installer`，均不得改名。

## 拆分

| PR | 范围 | 状态 |
|---|---|---|
| A | Server 出包契约、webhookd `proxy.sh` 渲染、`bootstrap.sh` 最小修复 | 已合入 [#7554](https://github.com/TencentBlueKing/bk-lite/pull/7554)，关联 [#7553](https://github.com/TencentBlueKing/bk-lite/issues/7553) |
| B | `backfill_proxy_installer` 管理命令（CLI 与运维手册一致） | 已合入 [#7556](https://github.com/TencentBlueKing/bk-lite/pull/7556) |
| C | 安装器暂存/预检/原子切换/回滚 | 已本机真实 Docker 验收，提交评审 |

不做：`BaseAppException` / `AppExceptionMiddleware` 全局日志改动（与 9393 无关，另行评估）；
`nats/node.py` 与 `cloudregion.py` 中 `get_deploy_script` 以外的日志改动。

## PR B：存量区域安装账号补齐命令

`server/apps/node_mgmt/management/commands/backfill_proxy_installer.py`。命令名与参数已写入
bklite-website 运维手册，不得改动：

```
python manage.py backfill_proxy_installer --region-id <id> [--apply] [--rollback-file <path>]
python manage.py backfill_proxy_installer --region-id <id> --restore --rollback-file <path> [--apply]
```

形状：目标是区域的两行 `SidecarEnv`（`NATS_INSTALLER_USERNAME`、`NATS_INSTALLER_PASSWORD`），
来源是默认云区域（id=1）的同名两行。新建区域本来就会从默认区域复制全部变量，补齐只是对
存量区域补做同一件事。每行状态 = 不存在 | 空值 | 有值。

补齐（不带 `--restore`）：

1. 一个事务内，`select_for_update` 锁住目标区域与其两行。
2. 目标必须是非默认区域，且已配置 `proxy_address` 或 `pending_proxy_address`，否则报错。
3. 两行都有值：输出"无需修改"，退出码 0。只有一行有值：报错，不拼凑两组账号。
4. 默认区域两行必须都有值，密码行 `type == secret` 且 `AESCryptor().try_decode` 成功，否则报错。
5. 冲突预检（手册要求，原 PR 缺失）：默认区域的安装用户名不得等于目标区域解析出的
   `NATS_ADMIN_USERNAME`（区域值，缺省回退进程环境，与出包逻辑一致）、`NATS_USERNAME`、
   `apm_region_<id>`；冲突则报错并提示先在该区域配置不冲突的安装账号。
6. 不带 `--apply`：输出"可以补齐，尚未写入"，不写库。
7. 带 `--apply`：必须给 `--rollback-file`，且文件不得已存在。逐行复制 `value`（保留密文）、
   `type`、`description`；已有空值行就地更新，不存在的行新建。必须使用实例 `save()` / `create()`
   / `delete()`，以触发 `SidecarEnv` 信号让缓存失效，禁止 `QuerySet.update()`。
8. 回退记录：`django.core.signing.dumps({"region", "before", "after"}, salt="node-mgmt.proxy-installer-backfill.v1")`；
   `before` 记录每行原状态（不存在 / 空值行的 pk、value、type、description）；`after` 记录补齐后
   每行的 pk 与内容指纹（sha256，不含明文或密文本身）。以 `O_CREAT|O_EXCL`、`0o600` 写入并
   `fsync` 文件与父目录；写入失败则整个事务回滚，数据库不变。
9. 成功后提示：需重新生成并升级该区域 Proxy，否则该区域安装会话会因旧 Proxy 缺少安装账号认证失败。

恢复（`--restore`）：

1. 必须给 `--rollback-file`；签名或格式校验失败、记录中的区域与 `--region-id` 不一致，均报错。
2. 当前两行状态等于 `before`：输出"已处于补齐前状态"，退出码 0（幂等）。
3. 当前两行状态不等于 `after`（补齐后被人改过）：报错，拒绝覆盖。
4. 等于 `after` 且不带 `--apply`：输出"可以恢复，尚未写入"。带 `--apply`：新建的行删除，
   原空值行还原为原值，同一事务内完成。

输出与日志：

- 只用 `self.stdout` / `CommandError`（管理命令属面向人的 CLI），不输出任何用户名、密码、
  密文或指纹；不新增 logger 调用。
- 所有失败走 `CommandError`，退出码非 0。

## PR C：Proxy 安装器事务化

目标机行为已写入 bklite-website 运维手册「Proxy 升级和验收」，本节逐条兑现，不扩展：
需要 Docker Compose v2、jq、flock；临时 NATS 预检源域与 TLS 并比对运行中的 mirror；
保留 override 与 `.env` 站点变量（包内同名变量以新包为准）；保留旧模板 `4223` 端口；
两次空间检查；轮换一份上一版本目录；关键服务就绪且 HTTPS 连续可用；失败恢复原目录并重建旧服务。

### 结构

- `agents/webhookd/infra/install-proxy-payload.tpl`（新增）：宿主机事务。`proxy.sh` 生成的
  安装脚本 = 头部（`INSTALL_PATH`、`ARCHIVE` 两个变量）+ 本文件内容。不用 `.sh` 后缀：
  webhookd 镜像把脚本目录下的 `*.sh` 设为可执行并暴露为接口，该片段不得可被单独调用。
- `agents/webhookd/infra/proxy/bootstrap.sh`：两个入口。`bootstrap.sh preflight <live>`
  在暂存目录执行，只读检查，不启动也不修改运行中的服务；`bootstrap.sh` 无参数时在正式目录
  执行启动与就绪验收。
- 本节取代 PR A「不新增目标机依赖、保留 docker-compose v1」一条：读取配置与服务状态依赖
  `docker compose config/ps --format json`，缺 Compose v2、jq、flock 时在动任何文件前失败。

### 目录与状态

`live=$INSTALL_PATH`，`parent`、`name` 为其父目录与目录名，均在同一文件系统：

| 路径 | 用途 |
|---|---|
| `$parent/.$name.install.lock` | `flock -n`，并发安装直接失败 |
| `$parent/.$name.installing/` | 本次事务：`stage/`（候选）、`previous/`（切换时移入的旧目录）、标记文件 |
| `$parent/.$name.rollback/` | 上一版本：`previous/` + 标记文件；仅在成功后整体替换 |

阶段：`init`（创建事务目录）→ `stage`（复制旧目录、解包、合并 `.env`、收敛权限）→
`preflight` → `switch`（`mv live previous`；`mv stage live`）→ `apply`（`bootstrap.sh`）→
`commit`（轮换 `.rollback`、删除事务目录）。

回滚判定以文件系统事实为准，不依赖阶段变量（`mv` 完成与信号到达之间存在竞态）：

| 失败或中断时 | 结果 |
|---|---|
| 事务目录已存在（上次中断或回滚失败的残留） | 拒绝安装，提示人工核查该目录，不做任何修改 |
| `init`、`stage`、`preflight` | 删除事务目录；`live`、`.rollback` 与运行中服务不受影响；同一安装包可直接重试 |
| `switch` 之后（升级） | 候选目录移回 `stage`，`previous` 移回 `live`；若 `apply` 已开始，在 `live` 先 `docker compose down --remove-orphans`（被中断的 recreate 会留下改名的临时容器，直接 `up` 会因重名失败，实测），再 `up -d --force-recreate` 重建旧服务 |
| `switch` 之后（全新安装） | 若 `apply` 已开始先 `docker compose down`（不加 `-v`），再移走候选目录；不残留半装服务 |
| 回滚自身失败 | 保留事务目录，输出其路径，以原退出码退出 |

退出码：`SIGINT` 130，`SIGTERM` 143，其他失败保持原码。任何路径都不删除 Docker 数据卷。
bash 在前台子进程结束后才执行信号处理：信号发给整个进程组（Ctrl-C、systemd）时立即回滚；
只发给安装器进程时，等当前步骤结束后回滚（实测 `apply` 中约 54s），结果相同。

PR A 的 `umask 077` 使包内文件为 600、目录为 700，而 master 现有安装脚本只 chmod 三个文件，
非 root 运行的 `apm-regional-collector` 读不到 `regional.yaml` 而反复重启，新装 Proxy 失败（实测）。
本节的权限收敛修复该回归。

### 暂存与合并

- 拒绝：`live` 存在但不是普通目录或为符号链接；`live` 内含符号链接；`.rollback` 存在但为
  符号链接或缺少 `previous/`、标记文件。
- 空间：`parent` 可用空间 ≥ `live` 占用 + 解压后包大小 + 64 MiB，否则失败。
- `stage` = `cp -a live/.` 后解包覆盖。override、`bin/` 等站点文件随之保留；`docker-compose.yaml`
  以包内版本为准，原文件随 `previous/` 保留。不比对旧 compose 与包内模板：
  安装器无法区分老版本模板与本地改动，比对会拦截所有正常的老版本 Proxy（#7125 的缺陷）。
- `4223`：旧 `docker-compose.yaml` 的 nats 端口为 `"4223:4222"` 时，候选文件同步改为
  `"4223:4222"`，其余端口不动。
- `.env` 合并：包内 `.env` 在前；旧 `.env` 中 key 不在包内的行追加在后。只接受空行、`#` 注释、
  单行 `[export ]KEY=value`（KEY 为 `[A-Za-z_][A-Za-z0-9_]*`，引号须在同一行闭合）。
  出现其他行时 `preflight` 前失败，只报行号，不输出内容，提示迁入 override 后重试。
- 权限：`stage` 700；`.env`、`conf/nats/nats.conf`、两个 `proxy.key` 600；`conf/certs` 711；
  `conf/certs/ca.crt`、`conf/apm/regional.yaml` 644。

### 预检（`bootstrap.sh preflight <live>`）

1. `docker compose config` 校验候选目录。
2. 用包内 NATS 镜像对候选 `nats.conf` 执行 `nats-server -t`。
3. 用候选配置（替换为唯一的 JetStream domain）起临时 NATS 容器（不发布宿主机端口，结束即删），
   请求 `$JS.<source_domain>.API.STREAM.INFO.<stream>`：可达（存在或 `err_code 10059` 不存在）即通过；
   有限次重试后仍不可达则失败，提示核对 Leafnode 地址、TLS、凭据与源域。
4. 升级时：源 stream 不存在则失败（先恢复源流）；运行中 Proxy 已有本地 mirror 且
   `mirror.name` 或 `mirror.external.api` 与候选不同则失败，提示安排迁移。
   全新安装允许源 stream 不存在（空仓库先部署）。

### 启动与验收（`bootstrap.sh`）

1. 复制采集器二进制前，按待复制大小 + 64 MiB 再次检查 `bin/` 所在文件系统空间。
2. `docker compose up -d --force-recreate`。
3. 源 stream 不存在：提示上传首包后重跑安装，正常结束。存在：本地 mirror 不存在则用
   `conf/nats/jetstream.json` 创建，存在则复核来源；等待 `mirror.lag == 0` 且无错误。
4. 就绪：除 `apm-regional-queue-init` 外的服务均 `running`（redis 为 `healthy`），
   `apm-regional-queue-init` 以 0 退出；在 `bklite-proxy` 网络内用包内 CA 访问
   `https://traefik:<TRAEFIK_WEB_PORT>/`，连续两次返回 2xx/3xx。超时失败。

### 安全

- 读取配置只用 `docker compose config --format json`，不 `source .env`。
- NATS 账号密码以 `-e NATS_USER -e NATS_PASSWORD` 传给容器，不出现在任何命令行参数中。
- 脚本输出不含 `.env` 内容、密码、私钥。

### 验收

自动化（`agents/webhookd/infra/tests/test_proxy_upgrade.py`）：用 PATH 中的假 `docker` /
`flock` / `mv` 记录调用与注入故障，生产脚本不得包含任何测试开关。

- 全新安装成功；升级成功：override 与站点变量保留、包内变量更新、`4223` 保留、权限正确、
  `.rollback/previous` 为升级前目录且第二次升级时被替换。
- 在 `init`、`stage`、`preflight`、`mv live previous` 之后、`mv stage live` 之后、`apply` 中
  分别注入失败与 `SIGTERM`：`live` 与升级前逐字节一致；`apply` 已开始时在 `live` 调用了
  `up -d --force-recreate`；全新安装失败不留目录与服务；退出码符合约定；
  `init`、`stage`、`preflight` 中断后同一安装包重跑成功。
- 拒绝且不修改任何文件：并发锁、事务目录残留、符号链接、`.rollback` 不合法、空间不足、
  `.env` 含多行值（输出不含该值）、缺 Compose v2 / jq / flock。
- 预检：源域不可达、存量 mirror 来源不同、升级时源 stream 缺失均失败且不切换。
- 假 `docker` 记录的全部参数中不出现哨兵密码。
- 现有 `test_proxy_package_contract.py`、`test_proxy_certificate_san.py` 保持通过。

本机（验收人执行）：在 Linux 容器内挂载宿主 Docker，用真实镜像依次完成全新安装、升级、
`apply` 中 `SIGTERM` 自动恢复。

## 契约选择（Server，`RegionService.get_deploy_script`）

```
leaf = {k: (os.getenv(k) or "").strip() for k in
        ("PROXY_NATS_LEAF_URL", "PROXY_NATS_LEAF_USERNAME",
         "PROXY_NATS_LEAF_PASSWORD", "PROXY_NATS_SOURCE_DOMAIN")}
use_v2 = any(leaf.values())          # 配了任意一项即 v2，fail-closed
```

| | v1（四项均未配置） | v2 |
|---|---|---|
| 必填 | 现有字段 + `NATS_SERVERS` | 现有字段 + 四项 leaf + 区域 `NATS_INSTALLER_USERNAME/PASSWORD` |
| 请求载荷 | 与现状完全一致（含 `nats_url`，不含任何新字段） | 去掉 `nats_url`；新增 `proxy_package_version: 2`、`nats_leaf_url`、`nats_leaf_username`、`nats_leaf_password`、`nats_source_domain`、`nats_bucket`（= `config.components.nats.NATS_NAMESPACE`）、`nats_installer_username`、`nats_installer_password` |
| 期望回执 | 不含 `proxy_package_version` | `proxy_package_version == 2` |

校验（均在调用 webhookd 前，失败抛 `BaseAppException`，不调用 webhookd）：

- 缺失字段：报错文案列出缺失的**字段名**（不含值）。
- v2：`PROXY_NATS_LEAF_USERNAME` 不得等于中心管理员账号（`hub_env_vars["NATS_ADMIN_USERNAME"]` 或 `DEFAULT_ZONE_VAR_NATS_ADMIN_USERNAME`）。
- v2：`NATS_INSTALLER_USERNAME` 不得等于区域管理员账号、`NATS_USERNAME`、`apm_region_<id>`。

回执处理顺序：

0. 解析响应体：先按整体 JSON 解析；失败时取首个非空行按 JSON 解析。webhookd（buffered 模式）
   脚本非零退出时返回 HTTP 500，正文为 `{"status":"error","message":"..."}` 一行后跟
   `error: exit status 1`，整体不是合法 JSON（本机半链路实测）。
1. 响应体可解析为 dict 且 `status == "error"`（不论 HTTP 码）：若 `message` 为字符串且匹配
   `^[A-Za-z0-9_ .:-]{1,120}$`，抛 `Webhook error: <message>`；否则抛通用失败文案。
   webhookd 的配置错误（如 `invalid nats_leaf_url`）因此能直达页面，不被误报为版本不兼容。
2. HTTP 非 200：通用失败。
3. `proxy_package_version` 与期望不符：抛"webhookd 出包协议版本不兼容，请核对中心配置与 webhookd 版本"。
4. `status != "success"` 或 `install_script` 不是非空字符串：通用失败。

日志（仅 `get_deploy_script` 内，遵守 `backend-engineering.md` §8）：稳定模板 + 惰性参数；
失败日志含 `region`、`failed_stage`、`error_type`；不记录响应正文、凭据、安装脚本；
`body_len`、HTTP 状态码这类有界整数可以保留。

## webhookd 渲染（`agents/webhookd/infra/proxy.sh` 与模板）

- `umask 077`；校验 `install_path` 为绝对路径且只含 `[A-Za-z0-9_.-]` 段。
- `proxy_package_version`：缺省为 1；等于 2 为 v2；其他值失败（`unsupported proxy_package_version`）。
- v2：
  - 七个 v2 字段必填；
  - `nats_leaf_url` 必须为 `tls://<host>:<port>`（域名 / IPv4 / 方括号 IPv6，端口 1..65535）；
  - `nats_source_domain`、`nats_bucket` 匹配 `^[A-Za-z0-9_-]+$`；
  - 安装账号不得与 `nats_username` / `nats_monitor_username` / `apm_nats_username` 同名；
  - `REMOTE_NATS_URL = tls://<uri(leaf_user)>:<uri(leaf_pass)>@<host>:<port>`。
- v1：沿用 `nats_url` 解析（默认端口 4222），`REMOTE_NATS_URL = tls://<host>:<port>`，
  源域与 bucket 固定 `bklite`，不渲染安装账号。
- `nats.conf.template`：remote url 改为 `"${REMOTE_NATS_URL}"`；所有用户名/密码用
  `jq -sRr @json` 转义后注入（模板中不再自带引号）；v2 时追加安装账号块
  （新增 `conf/nats/installer-user.conf.template`），权限：
  publish `installer.progress.>`，以及对 `OBJ_<bucket>` 的 `$JS.API.STREAM.INFO`、
  `$JS.API.STREAM.MSG.GET`、`$JS.API.DIRECT.GET`（含 `.>`）、`$JS.API.CONSUMER.CREATE`（含 `.>`）、
  `$JS.API.CONSUMER.INFO.>`、`$JS.API.CONSUMER.MSG.NEXT.>`、`$JS.API.CONSUMER.DELETE.>`、
  `$JS.FC.OBJ_<bucket>.>`；subscribe `_INBOX.>`。
- `envsubst` 显式列出变量名，避免误替换模板中的 `$JS`。
- `conf/nats/jetstream.json` 用 jq 改写：`.name`、`.mirror.name` = `OBJ_<bucket>`，
  `.mirror.external.api` = `$JS.<source_domain>.API`。
- `.env` 增加 `NATS_OBJECT_STREAM=OBJ_<bucket>` 供 `bootstrap.sh` 使用。
- 打包前删除所有 `*.template` 与临时文件。
- 成功回执经 **stdin** 交给 `jq -Rs` 组装（安装脚本含私钥与凭据，禁止走 `--arg`）；
  v2 回执追加 `proxy_package_version: 2`，v1 回执与现状一致。
- 安装脚本外壳保持现状（解压覆盖 + `bootstrap.sh`），事务化留给 PR C。

## Proxy 启动（`agents/webhookd/infra/proxy/bootstrap.sh`，最小修复）

- stream 名改读 `.env` 中的 `NATS_OBJECT_STREAM`，缺省 `OBJ_bklite`（兼容已安装的旧包）；
  不再写死 `OBJ_bklite`。
- 启动改为 `up -d --force-recreate`：重跑安装包后 `nats.conf`（bind mount）变化必须生效，
  否则切换 v2 后 NATS 仍使用旧 Leafnode 配置。
- 镜像同步超时的报错提示核对 Leafnode 地址、凭据与源域。
- 不新增目标机依赖（不要求 jq / flock）；保留 `docker-compose` v1 兼容。

## 验收

自动化（必须全部通过）：

- Server（`server/apps/node_mgmt/tests/test_b75_cloudregion_service.py`）：
  v1 载荷与现状逐键一致且无新字段；v2 完整载荷且无 `nats_url`；v2 任一字段缺失
  （参数化覆盖六项）报出字段名且未调用 webhookd；Leafnode 账号与中心管理员同名被拒；
  安装账号与管理员/采集/APM 同名被拒；v2 回执缺版本、v1 回执带版本均报不兼容；
  `status=error` 的安全文案透出、含换行或超长等不安全文案不透出；
  非 200 / 超时 / 意外异常时，哨兵凭据（leaf 密码、安装密码、响应正文）不出现在
  `caplog` 完整输出中。
- webhookd（`agents/webhookd/infra/tests/`）：
  v1 渲染出 `tls://host:4222`、`OBJ_bklite`、`$JS.bklite.API`、无安装账号、回执无版本；
  v2 渲染出 URI 编码凭据的 remote url、安装账号块、`OBJ_<bucket>` 与 `$JS.<domain>.API`、回执版本 2；
  含 `"`、`$`、`@`、`:`、`/`、`\` 的密码在 `nats.conf` 中为合法 JSON 字符串且原值可还原；
  非法版本 / leaf url / 源域 / bucket / install_path / 安装账号冲突均非零退出；
  打包产物中不残留 `*.template`；`bootstrap.sh` 不含 `OBJ_bklite` 硬编码且使用 `--force-recreate`。
- 现有 `test_proxy_certificate_san.py` 全部保持通过（按新模板更新断言时不得放宽语义）。

PR B 自动化（`server/apps/node_mgmt/tests/test_backfill_proxy_installer.py`）：

- 预检不写库；`--apply` 补齐后两行与默认区域密文一致，重跑输出无需修改；
  不影响其他区域；输出（stdout + stderr）不含用户名、密码明文、密文哨兵。
- 拒绝：默认区域、无 Proxy 地址的区域、只有一行有值、默认区域缺项或密文不可解、
  安装账号与区域管理员 / 采集账号 / `apm_region_<id>` 同名（各自参数化），且均不写库。
- 回退记录：权限 `0o600`；已存在的文件不覆盖且不写库；记录写入失败时数据库回滚。
- 已有空值行的补齐与恢复（还原为空值而非删除）；不存在行的补齐与恢复（删除）。
- `--restore`：预检不写库；恢复成功；重复恢复幂等；记录被篡改报错；跨区域报错；
  补齐后被修改过则拒绝且不写库。
- 补齐与恢复后，`RegionService.get_cloud_region_envconfig` 立即读到新值（缓存已失效）。

本机（验收人执行）：用 `nats:2.12.12` 镜像对 v1 / v2 渲染出的 `nats.conf` 执行 `nats-server -t`，配置语法通过。

端到端（需隔离环境，PR A 合入前由测试环境完成）：新中心 v2 下出包、安装、Mirror 同步、
经 Proxy 完成一次 Agent 下载与回连；旧中心 v1 下出包行为不变。
