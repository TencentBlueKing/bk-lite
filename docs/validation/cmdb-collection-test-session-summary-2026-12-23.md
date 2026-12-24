# 配置采集测试闭环会话汇总

> 日期：2026-12-23
>
> 规格：`specs/changes/cmdb-collection-test-closed-loop/spec.md`
>
> 分支：`enhance/cmdb-collect-detail-sync-wait`
>
> 需求：立即采集报错信息丰富（含 SSL 域名校验），返回时保留原页与筛选
>
> Issue：7576

本文汇总本次会话锁定的需求、改过的对象、测试口径和最终结果。分日验证记录仍保留在：

- `docs/validation/cmdb-collection-test-closed-loop-2026-12-22.md`
- `docs/validation/cmdb-collection-test-closed-loop-2026-12-23.md`
- `docs/validation/cmdb-collection-plugin-test-results-2026-12-22.md`

凭据未写入本文。

## 1. 结论

按 2026-12-23 锁定的口径，本需求可以收口。

- 有真实目标的链路优先真实跑。
- 没有真实目标的链路降级为 mock，只要求链路正常。
- 采集未实现的 12 个插件本轮不管。
- `f5` `manageone` `mssql` `hwcloud` `volcengine` `azure` `azurelocal` `azurelocal_cmdb` `hyperv` 本轮不再测试。
- 监控插件不在本次需求内。

R1 到 R21 都有通过记录。IP 发现不做连通性测试，隔离立即采集已写回。返回交互按规格回到进入前的列表和筛选。

规格状态改为 `done`。

## 2. 锁定的产品口径

方案 B：测试是通用最小探测，立即采集仍做完整采集和写入。

- 除 K8s 和 IP 发现外，已保存配置采集任务和自定义插件都提供测试。
- Linux 和 Windows 用平台通用测试脚本证明通道和主机凭据。自定义脚本在测试时不执行。
- Windows 通道跟该任务正式采集通道走。
- Redis、MongoDB 以及同样带服务凭据的对象，主机通道通过后再测服务凭据。
- 范围同时看 `task_type`、`custom_plugin_pk`，物理服务器再看 `collection_protocol`。
- SSL 每个域名一行，做真实 TLS 握手。过期、自签、主机名不匹配仍算通过。
- Dell Unity 读一次系统信息。IPMI 建立会话后读取电源状态。网络设备配置文件登录，配置了 Enable 时再提权，不执行用户采集命令。
- 范围内对象都补真实最小探测。企业版无探测的对象也补。
- 行失败保留到目标和同步。全部失败或不可达停在资源采集。部分失败时成功目标继续写入，失败目标保持原值，本轮记失败。
- 测试和立即采集共用同一套目标结论、说明码和中文。
- 列表把筛选写进地址。进度页按 `from` 返回。

验收降级见 `docs/design/product-decisions/cmdb-collection-test-mock-chain.md`。

## 3. 改了哪些对象

### 3.1 测试范围和探测

社区版和企业版 overlay 上，范围内插件补了最小探测。测试模式只探测，不拉完整清单，不写 CMDB。

主要入口：

- CMDB：`collect_access_check_service`、范围判断、节点参数里的 `credential_id`
- Stargazer：测试模式、插件 `probe`、脚本通用测试、WinRM 探测、IPMI 探测
- 页面：范围内显示「测试」，K8s 和 IP 发现不显示

### 3.2 立即采集失败上浮

- 全部失败或不可达停在资源采集。
- SSL 失败行带着域名和原因回传，同步跳过失败行。
- 部分失败时成功域名更新，失败域名保持原值，本轮记失败。
- 测试抽屉和立即采集进度使用同一句中文。

### 3.3 返回原列表

列表把插件、关键字、采集状态、页码和每页条数写进地址。从列表或详情进入进度页时带 `from`。返回后仍是原筛选，详情抽屉不自动打开。

### 3.4 采集执行和写回

- 采集执行器同时接受同步和异步 `list_all_resources`。
- 完成轮次查询改用指标名正则，并带 `latency_offset=1ms`。
- IP 发现同一子网再次发现已有 IP 时，已有关联视为成功。
- IP 发现立即采集进度页按子网对象显示目标。该修复已在分支提交 `b4163cc791`。

### 3.5 本轮补测时修掉的缺陷

| 条目 | 原先现象 | 修复 |
|---|---|---|
| R1 | PostgreSQL 错误密码落到 `system_error` | 错误密码记凭据不正确 |
| R2 | 阿里云错误密钥没有显示认证失败 | 错误密钥显示认证失败，并下发 `credential_id` |
| R11 | Redis 错误服务密码仍为 `credential_ok` | 服务密码错误记服务凭据不正确 |
| R18 | 测试抽屉和进度页不是同一句中文 | 两处都写「用户名或密码不正确」 |
| R6 | IPMI 正确账号卡住，或第二次探测失败 | 权限名改成 pyghmi 整数级别。探测结束后清掉 pyghmi 会话 |
| R10 | WinRM 凭据拒绝被记成不可达 | 先识别认证失败，再看 `UNREACHABLE` |
| R16 | 失败 SSL 行没有进 VictoriaMetrics，第一次同步读空 | 失败行回传。完成轮次查询能读到刚写入的样本 |
| IP 发现 | 立即采集写回空，或同子网关联失败 | PromQL、latencyOffset、同子网关联幂等 |

## 4. 测试口径和环境

隔离栈：

| 项目 | 实际值 |
|---|---|
| 隔离 API | `127.0.0.1:8013`，库 `bklite_iso` |
| 隔离 NATS | `127.0.0.1:4222` |
| 本仓库 Stargazer | `127.0.0.1:8083` |
| 采集节点 | `bklite-iso-node`，节点 `iso-node-1` |
| Falkor / VictoriaMetrics | `6380` / `18428` |

本轮没有把「测试」或「立即采集」打到共享实验库。当前 `8011` 和 `3000` 仍指向共享实验环境。

插件级分类：

| 分类 | 数量 | 说明 |
|---|---|---|
| 真实测试 | 7 | `aliyun` `network` `postgresql` `qcloud` `redis` `ssl_cer` `vmware_vc` |
| mock 脚本链路通 | 64 | 脚本输出由本机 mock 提供 |
| mock 协议链路通 | 40 | 含 2026-12-23 同步兼容复测后转通的插件 |
| 采集未实现 | 12 | 本轮不管 |
| mock 未通 | 9 | 本轮不再测试 |
| 范围外 | 1 | `ip` 不做测试，仍支持立即采集 |

`physcial_server` 的 SSH 和 Redfish 走 mock 脚本或协议链路。IPMI 通道在 2026-12-23 用 pyghmi BMC 模拟器补测。WinRM 通道用本机 WinRM mock 和 ansible-executor 补测。

## 5. R1 到 R21

| 编号 | 结果 | 证据 |
|---|---|---|
| R1 | 通过 | 隔离任务 33 正确密码 `credential_ok`。任务 32 错误密码 `credential_rejected` / `credential_user_or_password` |
| R2 | 通过 | 隔离任务 34 错误密钥抽屉写「凭据不正确 / 认证失败」 |
| R3 | mock 链路通 | Dell Unity、NetApp 探测和采集成功 |
| R4 | 链路通 | SNMP 真实目标正确团体名 `credential_ok` |
| R5 | mock 链路通 | Redfish 探测和采集成功 |
| R6 | 通过 | 隔离任务 78 正确账号 `credential_ok`。任务 79 错误密码 `credential_rejected` / `authentication_failed`。任务 80 管理口不可达 `no_response` / `protocol_probe_no_response`。同一长驻 Stargazer 上任务 73 到 75 先跑通一轮 |
| R7 | 链路通 | `bklite.canway.net` 探测 `probe_ok`。错误域名解析失败 |
| R8 | mock 链路通 | Linux 脚本通道探测和采集成功 |
| R9 | mock 链路通 | 本机执行器成功记 `probe_ok` / `local_channel_ok` |
| R10 | 通过 | 隔离任务 81 正确账号 `credential_ok`。任务 82 错误密码 `credential_rejected` / `authentication_failed`。Stargazer 日志为 `module=win_shell`。任务 76、77 先跑通一轮 |
| R11 | 通过 | 任务 36 正确服务密码 `credential_ok`。任务 35 错误服务密码 `service_credential_rejected` |
| R12 | mock 链路通 | 自定义插件走通用测试脚本 |
| R13 | mock 链路通 | 主机配置文件探测成功，不取回正文 |
| R14 | mock 链路通 | 网络设备配置文件登录成功 |
| R15 | 通过 | SSL 错误域名停在资源采集，实例保持原值 |
| R16 | 通过 | 任务 83 `iso-r16d-190358`。正确域名更新为 DigiCert。错误域名保持 `KEEP-R16D-BAD`。进度写「成功 1，失败 1」和失败域名原因。本轮 `failed`，任务 `exec_status=8` |
| R17 | 通过 | 全部不可达停在资源采集，没有完成标记缺失文案 |
| R18 | 通过 | 任务 37 抽屉和进度页都写「用户名或密码不正确」 |
| R19 | 通过 | 返回后仍是第 2 页，关键字和状态都在 |
| R20 | 通过 | 从详情返回后抽屉不自动打开 |
| R21 | 通过 | 第二次动作被拒绝，原记录保持 |

R16 结算日志是「成功 1 条，失败 1 条。有一部分数据没有写入」，`error_code=sync_failed`。这是现有部分成功结算契约。规格要求本轮记失败，没有要求错误码不能是 `sync_failed`。

## 6. IP 发现立即采集

规格排除 IP 发现的连通性测试。隔离任务 43 `iso-ip-discovery-181152` 对 `127.0.0.1/32` 做 TCP 扫描。`access_check` 返回范围外。立即采集写回成功 1 条，IP `127.0.0.1` 保持在线。

## 7. 返回交互

立即采集详情点返回，回到进入详情前的页面，并保留当时的筛选条件。隔离页面证据见 2026-12-23 闭环报告的 R19、R20。实现位于 `collectionListQuery.ts`、列表页和进度页。

## 8. 单元测试

2026-12-23 晚间复测：

| 范围 | 结果 |
|---|---|
| Stargazer 聚焦用例 | 232 passed |
| CMDB 聚焦用例 | 290 passed，2 skipped。skipped 是 Linux watchdog。`test_unregistered_cloud_raises_valueerror` 3 项因本工作区加载了企业版 NodeParams 未纳入，HEAD 同样失败 |
| Web 采集相关用例 | 25 passed |
| Web `pnpm type-check` | 退出码 0 |

2026-12-22 全量记录仍见当日闭环报告。

## 9. 仍后置

- 客户环境真实字段核对
- 12 个采集未实现插件
- 9 个本轮不再测试的 mock 未通插件
- 监控插件

这些项目不挡住本轮收口。
