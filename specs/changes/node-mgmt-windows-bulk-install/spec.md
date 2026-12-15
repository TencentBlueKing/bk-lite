# Windows 控制器批量安装

Status: implemented

## Problem Statement

Linux 已经能生成一条批量命令，复制到多台机器后，每台用 `--node_ip` 上报本机 IPv4，再下载引导程序安装。Windows 只有远程安装和手动安装。远程安装由 WinRM 把 `bklite-controller-bootstrap.exe` 拷到目标机。现场还需要一条自行分发的路：Windows 不能只靠一条命令，还要先拿到引导程序。

## Solution

安装向导里，Windows 在 CPU 架构为 x86_64 时与 Linux 并列出现「批量命令」。生成后页面给出两样东西：

1. 当前发布的 Windows x86_64 `bklite-controller-bootstrap.exe`。引导程序按最新对象保存，不按控制器版本再存一份。所选控制器版本写进批次令牌。
2. 一条在该程序所在目录执行的短命令。短命令带批次令牌和 `--node_ip`。

管理员自行把程序和短命令发到目标机。程序先确认本机 IPv4 和主机名，再向现有批量受理接口登记。受理成功后，程序用返回的安装令牌打开现有 HTTPS 安装会话，并沿用该会话里的控制器包下载完成安装。短命令不调用 PowerShell，PowerShell 不作为控制器包的下载通道。

受理、台数、有效期、重复、撤销、过期、停用和安装方式，与 Linux 批量命令相同。装上的节点操作系统是 Windows。

## User Stories

1. As a 节点管理员, I want 在 Windows x86_64 安装向导里拿到引导程序和一条短命令, so that 我可以自行分发，而不必逐台提供 WinRM 凭据。
2. As a 节点管理员, I want 每台只改 `--node_ip`, so that 组织、云区域和控制器版本保持生成时的值。
3. As a 节点管理员, I want 本机没有该 IPv4、读不到主机名、架构不是 x86_64 或没有对应包时这一台失败, so that 不会建出身份不对的节点。
4. As a 节点管理员, I want 正在安装或已经存在的 IP 被拒绝, so that 重复执行不会装出第二台。
5. As a 节点管理员, I want 撤销后新的 IP 不能再接入，已装节点还在, so that 停用命令不会拆掉已经装好的机器。
6. As a 节点管理员, I want 生成、复制和撤销留下操作日志，且日志里没有命令正文、令牌和程序内容, so that 事后能看到谁发出过安装能力。

## Implementation Decisions

### 页面

- 安装方式仍是远程安装、手动安装、批量命令。Windows 在所选 CPU 架构为 x86_64 时显示批量命令。Windows 切到 arm64，或当前没有 x86_64 平台时，不显示批量命令；若当时停在批量命令，回到远程安装。
- Linux 批量命令保持现在的入口。远程安装和手动安装的主机表、WinRM 和命令都不改。
- 选中批量命令后，仍用现有台数和有效期。台数从 10、50、100、500、1000 里选，默认 100。有效期按整天计算，最少 1 天，最多 1095 天，默认 1 天。页面继续用天、月、年填写。
- 生成成功后，Windows 同时给出下载和短命令。下载文件名是 `bklite-controller-bootstrap.exe`。Linux 仍只给原来的 curl 命令。
- 短命令假定在引导程序所在目录执行。提示写明：把程序和命令一起分发，把 `<主机IP>` 换成该机 IPv4，并在管理员权限的命令提示符里执行。提示不提供 PowerShell 下载或提权脚本。
- 安装中的进度和撤销继续用现有批量进度。开始时没有行，机器受理后才出现。

### 命令和下载

- 批次仍固定当前云区域、当前组织、所选控制器版本、成功台数和有效期。组织只取当前组织。
- Windows 批次的控制器包必须能解析到该版本的 Windows x86_64 包；空架构包仍可按现有规则作为 x86_64 兜底。解析不到时，生成失败，文案是「没有匹配的控制器版本」。
- 生成 Windows 批次前确认对象 `installer/windows/x86_64/bklite-controller-bootstrap.exe` 存在。不存在时生成失败，文案是「没有匹配的引导程序」。存在性检查不把文件字节放进响应或日志。
- 短命令形状固定为：

```text
bklite-controller-bootstrap.exe --server "<节点服务地址>" --bulk-token <批次令牌> --node_ip "<主机IP>" --require-https --skip-tls
```

- `<节点服务地址>` 使用该云区域现有节点服务地址，并去掉末尾斜杠。`<主机IP>` 用双引号包住，避免命令提示符把 `<` 当成重定向。
- 命令含批次令牌、`--node_ip`、程序名、`--require-https` 和 `--skip-tls`。命令不含 NATS 密码、安装会话令牌和引导程序内容。
- `--skip-tls` 与 Linux 批量命令的 `curl -k` 对齐，用于现场私有证书。`--require-https` 仍拒绝 HTTP 和降级重定向。不新增证书校验开关。
- 下载接口与生成批次使用同一个节点编辑权限 `cloud_region_node-Edit`。下载地址不带批次令牌。不要改现有 `windows/download`，那个接口返回的是 `bklite-controller-installer.exe`。
- 复制走单独接口。接口返回当前命令和下载信息，并写操作日志。批次已撤销、过期或停用时不再返回命令正文。复制请求失败时，页面不把命令写入剪贴板。

### 程序

- 在 `agents/sidecar-installer` 的现有引导程序上增加批量模式。`--url`、`--url-file` 与 `--bulk-token` 不能同时使用。远程安装原有参数和行为保持不变。
- 批量模式在访问平台之前，于本机完成这些检查，失败则退出且不受理：
  - `--node_ip` 不是 IPv4：`IP 地址不合法`
  - 本机网卡上没有这个 IPv4：`本机网卡上没有这个地址`
  - 主机名为空：`读不到主机名`
  - `runtime.GOARCH` 不是 `amd64`：`没有匹配的控制器版本`
- 本机检查通过后，向现有 `POST /api/v1/node_mgmt/open_api/installer/bulk_enroll` 提交 `token`、`node_ip`、`hostname`、`cpu_architecture=x86_64`、`os=windows`。
- 受理成功后，用返回的安装令牌打开现有 `GET /api/v1/node_mgmt/open_api/installer/session?token=<安装令牌>`，再进入现有安装过程。控制器包仍由引导程序按会话配置下载。安装令牌的 `install_mode` 使用 `manual`，不走 Windows 远程安装的执行围栏。
- 受理成功之后只上报一次结果，上报到现有 `bulk_result`。重试与 Linux 引导脚本相同：最多 4 次，间隔 2 秒，连接超时 5 秒，总超时 15 秒。上报失败不改变安装退出码。
- 阶段映射：`fetch_session` 和 `download_package` 失败记为 `download`；其余失败记为 `install`；受理后的中断记为 `interrupted`。成功上报不带阶段。失败时可以同时带上允许名单里的步骤和错误类型，结果说明用 Server 自己的对应文案。程序输出的其他文字不进入结果说明。受理、占位、失败计数和批次停用不因这两项改变。
- 标准错误可以显示上述固定检查文案和服务端返回的固定拒绝文案。不打印批次令牌、安装令牌、会话地址、NATS 密码或包地址。

### 受理

- 受理增加可选 `os`。未传 `os` 的旧 Linux 引导脚本仍可受理 Linux 批次。Windows 批次收到的 `os` 不是 `windows`，或未传 `os` 时，拒绝并使用固定文案「没有匹配的控制器版本」，不建节点。
- Linux 引导脚本开始提交 `os=linux`。Linux 批次收到 `os=windows` 时同样拒绝。已发出的旧脚本不因这次改动失效。
- 节点操作系统、安装目录和安装令牌里的操作系统跟随批次上的控制器包。Windows 安装目录使用现有 `C:\fusion-collectors`。安装方式仍记为手动。
- 架构解析继续使用现有按架构找包的规则。Windows 批次只有 x86_64 能解析；arm64 或其他架构失败，文案是「没有匹配的控制器版本」。
- 同一云区域里，正在安装或已经存在的 IP 拒绝，不新建第二台。失败和超时后释放占位。台数用尽、5 倍失败停用、撤销、过期和停用的规则不变。
- Windows 结果阶段为 `download` 时，固定文案是「下载控制器包失败」。Linux 的「下载安装脚本失败」不变。`install` 和 `interrupted` 继续使用现有文案。

### 操作日志

- 生成使用 `create`，复制使用 `execute`，撤销使用 `update`。应用标识使用现有 `node`。
- 日志能看出操作者、动作和批次。明细可以有批次编号、云区域和操作系统。明细、摘要和失败原因都不含命令正文、令牌、NATS 密码、私钥或引导程序内容。
- Linux 和 Windows 共用这三个接口，因此 Linux 的生成、复制和撤销也写同样的日志。日志写入失败不改变接口原来的成功或失败结果。

### 不做

- 不替代 Windows 远程安装，也不替代逐台手动安装。
- 不做 Windows arm64、IPv6，也不做不传 `--node_ip` 的自动猜 IP。
- 不做网段白名单、事先导入允许清单、安装审批。
- 不把批量安装登记成新的安装方式。
- 不向 OpenAPI 网关暴露批次生成、复制、下载或受理。
- 不在本需求里做安装维护页的三个页签。维护页上架时，Windows 批次进入「批量命令」页签，复制和撤销规则与 Linux 相同。
- 不把引导程序改成按控制器版本存储，也不新做一套 HTTPS 包下载来替换会话里的现有下载。

## Testing Decisions

好的测试只看外部行为：页面给出的文件名和命令、受理后的节点、拒绝文案、日志里没有秘密。不断言令牌缓存键或内部表结构。

最高缝是批量受理接口，以及引导程序在受理前的本机检查和它提交的字段。引导程序的服务安装仍由现有 Windows 安装测试覆盖。页面验证 Windows x86_64 出现批量命令、生成后同时有下载和含 `--node_ip` 的短命令、复制会先请求复制接口。

必须覆盖：

- 新 IP 受理后出现 Windows 节点，安装方式为手动，名称为主机名，IP 为参数值，目录为 `C:\fusion-collectors`。
- 同一 IP 再受理被拒绝，节点数不增加。
- 撤销后新 IP 被拒绝，已装节点还在。
- 其他组织不能使用该批次，也不能下载或复制。
- Windows 命令含批次令牌、`--node_ip`、程序名、`--require-https` 和 `--skip-tls`，不含 NATS 密码。
- Linux 命令文本保持原样。
- 所选版本没有 Windows x86_64 包时，生成或受理失败，文案是「没有匹配的控制器版本」。
- 引导程序对象不存在时，Windows 批次不能生成，文案是「没有匹配的引导程序」。
- Windows 的下载阶段失败文案是「下载控制器包失败」。Linux 下载阶段文案不变。
- 未传 `os` 的 Linux 受理仍然成功。向 Windows 批次提交 `os=linux` 或空 `os` 被拒绝，且不建节点。
- 生成、复制、撤销各写一条操作日志，完整日志文本不含命令正文、批次令牌和 NATS 密码。
- 引导程序在本机地址不匹配、主机名为空或架构不是 amd64 时不发起受理；匹配时提交 `os=windows` 和 `cpu_architecture=x86_64`。
- `--bulk-token` 与 `--url` 不能同时使用。远程安装原有参数测试保持通过。

## Evidence

2026-11-30 本机验证。未为单测拉起 Postgres、Redis 或 NATS。

指定服务端命令：

`cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/node_mgmt/tests/test_bulk_install_command.py apps/node_mgmt/tests/test_windows_remote_bootstrap.py --no-cov`

失败，退出码 1。测试没有开始。`server/.env` 的 `INSTALL_APPS` 不含 `cmdb`，pytest 加载该文件后 `apps.monitor` 在启动时导入 cmdb 模型，`django.setup()` 报 `RuntimeError: Model class apps.cmdb.models.auto_relation_pending.AutoRelationPending doesn't declare an explicit app_label and isn't in an application in INSTALLED_APPS.`

同一条 pytest，把已有 `INSTALL_APPS` 补上 `cmdb`（`system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,alerts,rum,cmdb`）。pytest-dotenv 不覆盖已经设置的环境变量：

退出码 0。`108 passed in 18.42s`。

引导程序：

`cd agents/sidecar-installer && go test -count=1 -timeout 180s .`

退出码 0。`ok sidecar-installer`。新增批量模式测试通过，包括 `TestBulkModeRejectsURLFlags`、`TestBulkHostChecksDoNotEnroll`、`TestBulkEnrollSubmitsWindowsFields`、`TestBulkEnrollRejectsHTTPBeforeSending`、`TestBulkSessionURLStripsSlash`、`TestBulkFailureStageMapping`、`TestBulkResultRetriesAndKeepsExitCode`、`TestBulkSuccessReportOmitsStage`、`TestBulkResultClientTimeouts`、`TestBulkStderrRedactsSecrets`、`TestEmitBulkResultReportsOnce`。既有 `TestResolveConfigURLRejectsAmbiguousInputs` 等 setup-worker 测试仍通过。

安装向导：

`cd web && pnpm exec vitest run 'src/app/node-manager/(pages)/cloudregion/node/controllerInstall/installConfig/__tests__/bulkInstall.test.ts' 'src/app/node-manager/(pages)/cloudregion/node/controllerInstall/installConfig/__tests__/bulkArchitectureField.test.tsx' 'src/app/node-manager/(pages)/cloudregion/node/controllerInstall/installConfig/__tests__/windowsBulkCommand.test.tsx'`

退出码 0。`Test Files 3 passed (3)`，`Tests 18 passed (18)`。

验收补了一处：引导程序下载改为带登录凭据的请求，不再使用不带凭据的普通链接。失败事件在写出前去掉安装令牌、会话地址和包地址。补测 `windowsBulkCommand.test.tsx` 5 项通过，`go test -run TestRedactBulkEvent` 通过。

2026-11-30 本机全链路验收（Docker 底座 + `dev-server` 8443 + `pnpm dev`）：

- 页面：Windows x86_64 显示批量命令；生成后命令形状符合约定；引导程序经登录请求下载（7,053,312 字节）；复制先调复制接口再写剪贴板；生成、复制、撤销各写一条 node 操作日志。
- 安装程序：用本次源码编出 darwin/amd64 版模拟目标机。IP 不在网卡、IP 不合法、arm64 三种情况都在受理前本地报错；正常执行时受理、取会话、经 NATS 下载控制器包、解包都成功，在无 `sc.exe` 的服务步骤失败，回报为「安装器执行失败（退出码 1）」，占位节点已删除，进度页可见；输出不含批次令牌、会话地址和 NATS 凭据。撤销后同一令牌再执行返回「批量命令已撤销」。
- 修复：Linux ARM64 选中批量命令后切到 Windows，会用旧架构判断而退回远程安装。改为只由平台归一化 effect 判断，补测 `keeps the bulk command when switching from Linux ARM64 to Windows`。安装向导测试 62 项通过。
- 发布前提：服务端只检查引导程序对象存在，不校验版本。上线前必须用本次源码重新构建并上传 `bklite-controller-bootstrap.exe`，否则目标机会因不认识 `--bulk-token` 失败。
