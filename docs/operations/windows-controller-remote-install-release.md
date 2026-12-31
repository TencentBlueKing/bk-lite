# Windows 控制器远程安装发布 Runbook

本文面向负责 BK-Lite 构建、镜像发布和环境初始化的运维同学，说明 Windows 控制器远程安装上线后，发布流水线必须增加的产物、镜像、迁移和初始化步骤。

## 1. 发布变更摘要

本功能新增一个独立发布产物：

| 用途 | 产物 | 发布位置 |
|---|---|---|
| Windows 手动安装 | `bklite-controller-installer.exe` | `installer/windows/x86_64/bklite-controller-installer.exe` |
| **Windows 远程安装** | **`bklite-controller-bootstrap.exe`** | **`installer/windows/x86_64/bklite-controller-bootstrap.exe`** |
| Linux 安装 | `bklite-controller-installer` | `installer/linux/<arch>/bklite-controller-installer` |

`bklite-controller-bootstrap.exe` 是无 GUI 的原生安装程序。NodeMgmt 通过云区域内的 Ansible Executor 将它临时分发到目标 Windows 主机，bootstrap 再获取安装会话、下载控制器包并完成事务安装。它不是 Ansible Executor 镜像中的文件，也不能用 Windows GUI 安装器替代。

## 2. 流水线必须改造的内容

发布流水线必须完成以下四项，缺少任意一项都不能开放 Windows 远程安装：

1. 安装器构建任务新增 `bklite-controller-bootstrap.exe` 的归档和对象存储初始化。
2. 重新构建并发布实际部署形态的 Ansible Executor（镜像或 PyInstaller onedir 产物），使其包含固定版本的 WinRM 依赖和 `ansible.windows` collection。
3. Server 发布时执行 NodeMgmt 数据库迁移。
4. 安装器专用 NATS 用户允许读取安装包对象，并允许发布 `installer.progress.>`；Server 用户保持对该 subject 的订阅权限。

建议顺序：构建全部产物和镜像 → 上传 bootstrap → 先滚动发布并验证各云区域 Ansible Executor → 执行数据库迁移 → 发布 Server/Web → 执行验收。新版 Executor 与 bootstrap 先上线可兼容旧 Server；反向顺序会在滚动窗口内触发模块或参数不匹配。

bootstrap 初始化和 Ansible Executor 可用性都是运行期依赖，不应放进 Server 容器启动阶段等待或重试；初始化失败时应终止发布流水线并保留原始错误。

## 3. 构建并归档新增产物

在仓库的 `agents/sidecar-installer` 目录执行：

```bash
make release-artifacts
```

流水线需要归档并发布以下 Windows x86_64 文件：

```text
dist/windows/x86_64/bklite-controller-installer.exe
dist/windows/x86_64/bklite-controller-bootstrap.exe
```

新增产物的预期路径必须是：

```text
agents/sidecar-installer/dist/windows/x86_64/bklite-controller-bootstrap.exe
```

不要归档或发布内部中间文件 `setup-worker.exe`。建议流水线记录 bootstrap 的文件大小和 SHA-256，并确保文件非空；生成的二进制文件不提交到 Git。

`make release-artifacts` 是两个 Windows 产物的原子构建入口；`nsis` 目标会显式先生成图标和原生 worker，流水线不要从历史工作区直接调用 `makensis setup.nsi`，以免把过期 worker 嵌入 GUI 安装器。

当前只支持 Windows x86_64，不要生成或上传 Windows ARM64 bootstrap。

## 4. 初始化对象存储

在具备正式环境配置和对象存储访问权限的 Server 运行环境中执行：

```bash
python manage.py installer_init \
  --os windows \
  --cpu_architecture x86_64 \
  --variant bootstrap \
  --file_path /path/to/dist/windows/x86_64/bklite-controller-bootstrap.exe
```

命令会覆盖 latest 对象：

```text
installer/windows/x86_64/bklite-controller-bootstrap.exe
```

批量安装需要按发布版本的[安装器源码](../../agents/sidecar-installer/bulk_install.go)重建并上传 `bklite-controller-bootstrap.exe`。服务端检查对象是否存在，无法据此确认二进制支持 `--bulk-token`。发布验收要核对重建版本并实测批量安装。

流水线必须将命令失败视为发布失败，不得忽略退出码。上传完成后应校验对象存在、大小非零，并将本次构建记录的 SHA-256 与下载对象进行比对；至少要保留上一版本 bootstrap，以便回滚时重新上传。

该初始化与原 Windows GUI 安装器初始化是两个独立命令，不能互相替代：

```bash
# 原有手动安装器
python manage.py installer_init \
  --os windows \
  --cpu_architecture x86_64 \
  --file_path /path/to/dist/windows/x86_64/bklite-controller-installer.exe

# 新增远程安装 bootstrap
python manage.py installer_init \
  --os windows \
  --cpu_architecture x86_64 \
  --variant bootstrap \
  --file_path /path/to/dist/windows/x86_64/bklite-controller-bootstrap.exe
```

## 5. 构建并发布 Ansible Executor

Ansible Executor 有 Docker 镜像和 PyInstaller onedir 两种交付形态。流水线必须按各云区域的实际部署形态重新构建，不能只更新其中一种后复用旧产物。

### Docker 镜像

在 `agents/ansible-executor` 目录构建镜像：

```bash
make build
```

流水线可按现有镜像仓库和版本规范替换镜像名称及 tag。新镜像必须包含：

- `ansible-core==2.18.6`
- `ansible.windows==3.7.0`
- `pywinrm==0.5.0`
- `cryptography==46.0.5`

### PyInstaller onedir 产物

Fusion Collector 等以冻结程序部署 Executor 的场景，在同一目录执行：

```bash
make package
```

归档完整的 `dist/ansible-executor/` 目录，不能只复制主可执行文件。构建会强制校验以下文件；文件缺失时 `make package` 必须失败：

```text
dist/ansible-executor/_internal/collections/ansible_collections/ansible/windows/plugins/modules/win_copy.ps1
```

注意路径中必须保留 `collections/ansible_collections/ansible/windows` 层级。以下旧的错误层级不可发布：

```text
dist/ansible-executor/_internal/collections/ansible/windows
```

可在非 Windows 构建机执行一次 collection 解析冒烟：

```bash
./dist/ansible-executor/ansible-executor \
  --internal-ansible-cli adhoc -- \
  localhost -i 'localhost,' -c local \
  -m ansible.windows.win_ping -vvvv
```

由于构建机通常没有 PowerShell，该命令最终执行失败是预期结果；日志必须先出现 `Loading collection ansible.windows` 和 `Using module file .../win_ping.ps1`，且不得出现 `couldn't resolve module/action` 或 `was not found in configured module paths`。

不要继续复用旧 Ansible Executor 镜像或 onedir 目录。旧产物可能缺少 WinRM collection、Windows 文件分发能力或执行载荷加密依赖。

建议为所有需要 Windows 远程安装的云区域滚动更新 Ansible Executor。更新完成后，NodeMgmt 必须能找到至少一个状态正常、collector ID 为 `ansibleexecutor_linux` 的 Executor。

### 执行载荷加密密钥

推荐通过密文环境变量为同一 Executor 部署单元注入稳定密钥：

```text
ANSIBLE_PAYLOAD_ENCRYPTION_KEY=<由密钥管理系统注入的随机密钥>
```

同一任务可能被不同副本接管时，各副本必须使用相同密钥。未显式配置时程序会兼容性回退到 NATS 密码派生密钥；如果 NATS 也未配置密码，程序会在状态数据库旁生成权限为 `0600` 的 `<数据库文件>.payload.key`。该本机密钥仅用于兼容单实例或本机状态库场景；多副本共享任务时必须显式注入相同的 `ANSIBLE_PAYLOAD_ENCRYPTION_KEY`。轮换密钥前应确保没有排队或执行中的 Ansible 任务，否则旧的未完成任务载荷将无法解密。

## 6. Server 数据库迁移

本次新增迁移：

```text
server/apps/node_mgmt/migrations/0037_controllertasknode_winrm_fields.py
server/apps/node_mgmt/migrations/0039_merge_cloudregion_and_winrm.py
server/apps/node_mgmt/migrations/0044_encrypt_installer_passwords.py
```

按现有发布流程执行：

```bash
python manage.py migrate --no-input
```

迁移增加 WinRM 配置字段、合并迁移分支，并以稳定主键游标分批加密存量非空 `NATS_INSTALLER_PASSWORD`。每批在事务内锁定并重读目标行，滚动升级时不会用旧值覆盖并发轮换；失败后可安全重跑并从尚未转为 `secret` 的行继续。不要只发布 Server 代码而跳过迁移，否则创建或执行控制器安装任务时会发生数据库字段错误，存量安装密码也会继续保持明文类型。

## 7. 目标环境前置条件

目标 Windows 主机必须满足：

- Windows 10 或 Windows Server 2016 及以上版本。
- PowerShell 5.1 或更高版本。
- 已配置 WinRM listener：默认 HTTPS/5986；仅在页面显式选择 HTTP 时使用 HTTP/5985。自定义端口必须与所选协议一致，不能把 5985 当作 HTTPS 端口，也不能把 5986 当作 HTTP 端口。
- 使用 NTLM 认证。
- Windows 安装与卸载面向可信内网默认跳过证书校验；启用校验时，WinRM 服务端证书必须被 Ansible Executor 所在环境信任。证书校验只适用于 HTTPS。
- 云区域 `NODE_SERVER_URL` 必须使用 `https://` 地址。默认关闭证书校验时，bootstrap 仍拒绝 HTTP、HTTPS 降级重定向和非 HTTPS Server URL，但会跳过 WinRM 与安装服务 HTTPS 的证书链和名称校验；显式启用校验时，目标 Windows 主机必须信任安装服务证书。选择 WinRM HTTP 不影响这条安装会话 HTTPS 要求。
- 防火墙和网络策略允许云区域 Ansible Executor 访问目标主机所选 WinRM 端口（默认 TCP/5986，HTTP 为 TCP/5985）。
- 使用具备安装 Windows 服务和写入 `C:\fusion-collectors` 权限的管理员账号。

当前稳定支持面包括默认 HTTPS/5986 和显式选择的 HTTP/5985，不包括 Basic、Kerberos、CredSSP 和 Windows ARM64。证书校验面向可信内网默认关闭，页面持续展示风险提示，并允许用户为当前 HTTPS 批次显式开启。

### NATS 最小权限

安装会话返回的 `NATS_INSTALLER_USERNAME/PASSWORD` 除 Object Store 下载权限外，还需要：

```text
publish: installer.progress.>
```

Server 使用的 NATS 账号需要：

```text
subscribe: installer.progress.>
```

Windows 远程安装还要求云区域配置 `NATS_PROTOCOL=tls`，并使用受信任的 NATS
服务端证书。该模式不会回退到 `NATS_ADMIN_USERNAME/PASSWORD`，也不会接受
`nats://` 明文地址；未满足时任务会在下载控制器包前快速失败。Windows GUI
手动安装仍沿用既有兼容策略。

bootstrap 只接受 `installer.progress.<32 位小写十六进制 execution_id>`，实时发布失败会自动降级为 Ansible 终态 stdout 回放，不会让安装失败；但页面将无法实时显示下载和解压过程。生产验收必须覆盖实时进度，不能只验证最终成功。

### 安装凭据逐区域切换

`NATS_INSTALLER_CREDENTIALS_MODE` 是云区域级迁移闸，只允许以下值：

- 未配置或 `legacy`：保留 Linux 与 Windows GUI 的管理员凭据兼容回退；Windows 远程安装仍强制使用专用凭据。
- `strict`：所有安装会话缺少任一 `NATS_INSTALLER_USERNAME/PASSWORD` 时均失败关闭，不再下发管理员凭据。

迁移必须逐区域执行：先配置安装专用账号及 Object Store 读取、`installer.progress.>` 发布权限，完成 Linux 自动/手动、Windows GUI/远程安装验证，再把该区域模式改为 `strict`。保存接口会拒绝空值和未知值；切换后应再执行一次缺配探针，确认请求明确失败且响应中没有管理员凭据。

数据库迁移 `node_mgmt.0044_encrypt_installer_passwords` 会把存量非空
`NATS_INSTALLER_PASSWORD` 幂等转为 `secret` 加密存储；保存接口也会忽略客户端选择的明文类型并强制加密，列表仅返回掩码。旧版本已能解密 `secret` 类型，因此代码回滚不需要、也不得把密码恢复为明文。

区域级回滚时先把模式改回 `legacy`，并移除或修正错误的专用用户名/密码；只改模式不会覆盖一组已存在但无法认证的专用凭据，因为安装会话始终优先使用专用账号。配置预检失败不会消耗安装 token；若下载等后续步骤已成功消费 token 后才失败，达到次数上限时需重新签发再验证。回滚不得恢复已轮换的旧管理员密码，也不得删除已验证可用的最小权限账号。

## 8. 发布验收清单

发布完成后逐项确认：

- [ ] 构建日志中同时存在 Windows GUI installer 和 Windows remote bootstrap。
- [ ] 对象存储存在 `installer/windows/x86_64/bklite-controller-bootstrap.exe`，大小和 SHA-256 与本次构建一致。
- [ ] 实际部署的 Ansible Executor 镜像或 onedir 目录为本次构建版本，并包含固定版本的 `ansible.windows`、`pywinrm` 和 `cryptography`。
- [ ] 若发布 onedir 产物，`win_copy.ps1` 位于 `_internal/collections/ansible_collections/ansible/windows/plugins/modules/`，且冻结程序 collection 解析冒烟通过。
- [ ] 所需云区域至少有一个健康的 Ansible Executor。
- [ ] 所需云区域已配置 `NATS_PROTOCOL=tls`、可信 NATS 证书和专用 `NATS_INSTALLER_USERNAME/PASSWORD`。
- [ ] NodeMgmt 的 `0037`、`0038`、`0039`、`0044` 迁移均已应用；抽查存量 `NATS_INSTALLER_PASSWORD` 已为 `secret`，列表响应仅返回掩码。
- [ ] Windows 控制器安装和卸载默认使用 5986、HTTPS 和 NTLM，证书校验开关默认关闭并展示风险提示。失败后重试会带入任务节点保存的端口和证书校验状态，并要求重新输入凭据。
- [ ] 安装执行期间，页面能在 Ansible 任务结束前持续看到下载、解压和服务切换进度，最终回放不产生重复步骤。
- [ ] 使用测试 Windows 主机完成一次全新远程安装。
- [ ] 对已安装主机执行一次升级，确认 `cache`、`logs`、`generated` 被保留。
- [ ] 分别使用不受信任的 WinRM 证书和安装服务 HTTPS 证书测试，确认默认关闭校验时仍只接受 HTTPS URL；显式开启校验后连接会被拒绝，导入对应 CA 后可恢复。
- [ ] 模拟新服务注册失败，确认旧安装和旧服务恢复。
- [ ] 确认目标机 `C:\Windows\Temp` 中本次 bootstrap 和 session 临时文件已清理。
- [ ] 原 Linux 远程安装和 Windows 手动安装各完成一次冒烟验证。

## 9. 常见失败与定位

| 现象 | 优先检查 |
|---|---|
| 文件分发阶段提示对象不存在 | bootstrap 是否执行了 `installer_init --variant bootstrap`，对象路径和架构是否正确 |
| 找不到健康 Executor | 目标云区域是否部署并上报了新版 Ansible Executor |
| `couldn't resolve module/action 'ansible.windows.win_copy'` 或模块不在搜索路径 | 检查冻结产物是否丢失 `ansible_collections` 层级；这是 Executor 打包问题，不是目标 Windows/WinRM 问题，重新执行 `make package` 并发布完整 onedir 目录 |
| WinRM 连接失败 | 所选 scheme/port（默认 TCP/5986 或 HTTP TCP/5985）、防火墙、对应 listener、NTLM、账号权限 |
| `WSManFaultError` fault 170、`请求的资源在使用中` 或 `winrm send_input failed` | 目标机 WinRM/WinRS 是否有未结束操作；等待后重试，确认安全时重启 WinRM 服务，并检查 `MaxShellsPerUser`、`MaxConcurrentOperationsPerUser` 配额和主机负载 |
| 证书校验失败 | 服务端证书链、名称匹配和 Executor 容器 CA 信任 |
| 提示 PowerShell 或 Windows 版本不支持 | 目标机是否满足 Windows 10/Server 2016、PowerShell 5.1+ |
| Executor 启动时提示载荷加密密钥缺失 | 检查 `ANSIBLE_PAYLOAD_ENCRYPTION_KEY` 或 NATS 密码注入 |
| 安装最终成功但页面中途没有实时进度 | 检查安装器 NATS 用户对 `installer.progress.>` 的 publish 权限，以及 Server 用户的 subscribe 权限 |
| Server 报 WinRM 字段不存在 | 检查 NodeMgmt 数据库迁移是否完成 |

## 10. 回滚

应用回滚时：

1. 回滚 Server/Web 和 Ansible Executor 镜像到上一发布版本。
2. 如需恢复对象，使用上一版本 `bklite-controller-bootstrap.exe` 再次执行 `installer_init --variant bootstrap`。
3. 新增数据库字段为向后兼容的增量字段，应用回滚时通常不需要反向迁移；避免在紧急回滚中删除字段。
4. 已上传但未被旧版本引用的 bootstrap 对象可以保留，不影响 Linux 安装或 Windows 手动安装。

单台 Windows 主机安装失败时，bootstrap 会在新服务无法注册时恢复旧安装目录和旧服务。若 Windows 服务管理器连续拒绝停止失败的新服务，任务会以 `manual_recovery_required` 失败并保留 `.bklite-backup`；此状态不可直接自动重试，应先保留现场、人工停止服务并核对旧备份完整性，再恢复或重试。强行替换仍被进程占用的目录不属于安全回滚。
新服务已成功启动但旧备份清理失败时，安装仍按成功处理，并尝试将旧备份改名为 `.bklite-backup-retained-<时间戳>`；运维可在确认新服务稳定后清理该保留目录。
安装目录旁的空文件 `C:\fusion-collectors.bklite-install.lock` 是跨进程安装锁载体，文件存在不表示任务仍在运行；是否占用由操作系统文件锁决定，不要在安装执行期间手工删除。
`C:\fusion-collectors.bklite-install.fence` 以临时文件落盘并原子替换，保存最近一次远程安装的任务节点与 attempt。bootstrap 在任何备份清理/恢复前，以及正常激活或中断恢复的停止服务前后，都会通过 HTTPS 向 Server 重新校验当前租约；停止后的校验失败会重启操作前服务且不切换目录。fence 与本地截止时间是附加防线。该文件不是临时文件，正常运维和重试时不得删除。仅在确认 Server 数据库已回退且当前没有安装任务后，才可按人工恢复流程一并核对。
