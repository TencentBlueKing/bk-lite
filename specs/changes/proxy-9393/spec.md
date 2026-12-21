# 区域 Proxy Leafnode 专用认证与出包契约（9393）

状态：PR A 已实现，自动化与本机验收通过；待隔离环境端到端验收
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
| A | Server 出包契约、webhookd `proxy.sh` 渲染、`bootstrap.sh` 最小修复 | 本 spec |
| B | `backfill_proxy_installer` 管理命令（CLI 与运维手册一致） | 待做 |
| C | 安装器暂存/预检/原子切换/回滚 | 待做，依赖 A |

不做：`BaseAppException` / `AppExceptionMiddleware` 全局日志改动（与 9393 无关，另行评估）；
`nats/node.py` 与 `cloudregion.py` 中 `get_deploy_script` 以外的日志改动。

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

本机（验收人执行）：用 `nats:2.12.12` 镜像对 v1 / v2 渲染出的 `nats.conf` 执行 `nats-server -t`，配置语法通过。

端到端（需隔离环境，PR A 合入前由测试环境完成）：新中心 v2 下出包、安装、Mirror 同步、
经 Proxy 完成一次 Agent 下载与回连；旧中心 v1 下出包行为不变。
