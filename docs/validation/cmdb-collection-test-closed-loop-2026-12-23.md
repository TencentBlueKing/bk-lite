# 配置采集测试闭环验证报告

> 执行日期：2026-12-23
>
> 规格：`specs/changes/cmdb-collection-test-closed-loop/spec.md`
>
> 分支：`enhance/cmdb-collect-detail-sync-wait`
>
> 会话汇总：`docs/validation/cmdb-collection-test-session-summary-2026-12-23.md`
>
> 前序记录：`docs/validation/cmdb-collection-test-closed-loop-2026-12-22.md`
>
> 插件级结果：`docs/validation/cmdb-collection-plugin-test-results-2026-12-22.md`

## 1. 结论

**已完成。** R1 到 R21 按 2026-12-23 口径通过。没有真实目标的条目用 mock 证明链路正常。R6、R10、R16 已在隔离 CMDB 上补跑通过。IP 发现不做连通性测试。隔离任务 43 的立即采集已写回 `127.0.0.1`。规格改为 `done`。

R15、R17、R19、R20、R21 此前已通过。R1、R2、R11、R18 已复测通过。R18 测试抽屉和进度页都写「用户名或密码不正确」，进度停在资源采集，MySQL 版本保持原值。2026-12-23 确认：12 个采集未实现插件本轮不管；`f5` `manageone` `mssql` `hwcloud` `volcengine` `azure` `azurelocal` `azurelocal_cmdb` `hyperv` 本轮不再测试。

凭据未写入本文。

## 2. 环境

本轮没有把「测试」或「立即采集」打到共享实验库。当前 `8011` 和 `3000` 仍指向共享实验环境。R19、R20 的页面观察走隔离 Web。R6、R10、R16 走隔离 API `8013`。

| 项目 | 实际值 |
|---|---|
| 隔离 API | `127.0.0.1:8013`，库 `bklite_iso`，端口 `55432` |
| 隔离 NATS | `127.0.0.1:4222`，JetStream `metrics.>` |
| 本仓库 Stargazer | `127.0.0.1:8083` |
| 采集节点 | 容器 `bklite-iso-node`，节点 `iso-node-1`，Telegraf one-shot |
| Falkor / VictoriaMetrics | `6380` / `18428` |
| MySQL mock | `127.0.0.1:13306` |
| SSL 真实目标 | `bklite.canway.net` |
| SSL 失败目标 | `*.invalid`，解析失败 |
| IPMI mock | pyghmi BMC，UDP `6230`。关闭端口 `6231` |
| WinRM mock | `127.0.0.1:5985`，Basic 认证 |

隔离栈的 API、Stargazer、NATS listener、Celery worker 和 beat 在本轮观察时保持运行。

## 3. 本轮执行范围

2026-12-22 的插件探测和采集结果没有整表重跑。本轮补的是此前缺失的 CMDB 段：任务落库、`collect_now`、节点 one-shot、进度回传、实例写回、页面返回和互斥。晚上又补了此前跳过的 R6、R10、R16。

| 编号 | 入口 | 任务 |
|---|---|---|
| R6 | API 测试 | 第一轮 `iso-r6-*-190311`，id 73 到 75。第二轮 `iso-r6-*-190332`，id 78 到 80 |
| R10 | API 测试 | 第一轮 `iso-r10-*-190311`，id 76、77。第二轮 `iso-r10-*-190332`，id 81、82 |
| R15 | API `collect_now`，进度页复核 | `iso-r15c-150406`，id 13 |
| R16 | API `collect_now` | `iso-r16d-190358`，id 83 |
| R17 | API `collect_now` | `iso-r17c-150406`，id 15 |
| R18 | API 测试和 `collect_now`，抽屉与进度页复核 | `iso-r18d-170719`，id 37 |
| R19 | 隔离页面 | `iso-r19-1-150406`，id 17 |
| R20 | 隔离页面 | 同上 |
| R21 | API 与隔离页面 | API 任务 `iso-r21c-150406` id 20；页面任务 `iso-r19-2-150406` id 18、`iso-r19-3-150406` id 19 |

## 4. R15 到 R21

| 编号 | 通过标准 | 实测 | 结果 |
|---|---|---|---|
| R15 | 停在资源采集。页面看到解析、连接或握手失败。颁发者和时效保持原值 | 进度停在资源采集。记录「解析失败，成功 0，未完成 1。no-such-ssl.invalid 解析失败」。实例仍是 `KEEP-R15C`、`2024-01-01`、`2025-01-01` | 通过 |
| R16 | 正确域名更新。错误域名保持原值。进度有成功数、失败数和失败域名原因。本轮记失败 | 任务 83。采集记录「目标采集结束，成功 1，失败 1。解析失败。no-such-r16d.invalid 解析失败」。正确域名写成 DigiCert `Encryption Everywhere DV TLS CA - G2`，时效 `2026-07-01` / `2027-01-15`。错误域名仍是 `KEEP-R16D-BAD`。同步记录「成功 1 条，失败 1 条。有一部分数据没有写入」。运行阶段 `failed`，任务 `exec_status=8` | 通过 |
| R17 | 停在资源采集。页面不显示「采集已结束，但完成标记没有写入」 | 进度停在资源采集。记录「解析失败，成功 0，未完成 2。no-such-r17c-a.invalid 解析失败；no-such-r17c-b.invalid 解析失败」。两个实例保持原值。没有完成标记缺失文案 | 通过 |
| R18 | 停在资源采集，原因与测试抽屉同一句中文 | 任务 `iso-r18d-170719` id 37。抽屉：结论「凭据不正确」，说明「用户名或密码不正确」。进度页停在资源采集，记录同一句「用户名或密码不正确，成功 0，未完成 1。127.0.0.1 用户名或密码不正确」。MySQL `version` 仍是 `KEEP-R18D` | 通过 |
| R19 | 仍是该插件第 2 页，关键字和状态都在 | 从 `plugin=ssl_cer&name=iso-r19&exec_status=0&page=2&page_size=2` 进入进度页，`from` 带回同一组筛选。点「返回列表」后地址、关键字 `iso-r19`、状态未执行、第 2 页、任务 `iso-r19-1-150406` 都在 | 通过 |
| R20 | 回到原列表和筛选，详情抽屉不自动打开 | 从详情抽屉点「查看立即采集进度」进入同一进度页。返回后仍是原筛选和第 2 页，详情抽屉未打开，地址没有 `taskId` | 通过 |
| R21 | 第二次动作被拒绝。已有测试记录或运行记录保持不变 | 页面上测试进行中时「立即采集」禁用；立即采集进行中时「测试」禁用。API：测试进行中 `collect_now` 返回 409「连通性测试进行中」；采集进行中测试返回 409「任务正在采集」。任务 18 的测试记录仍是 `2026-12-23 15:42:49`，「网络不通 / 解析失败」。任务 20 实例仍是 `KEEP-R21C` | 通过 |

### 4.1 R16 同步和失败行

早先任务 14 第一次同步读空，是因为完成轮次查询在 VictoriaMetrics 默认 latencyOffset 下读不到刚写入的样本。查询改成 `latency_offset=1ms` 后，同步能读到数据。任务 44 仍把本轮记成功，因为失败 SSL 行没有发布到 VictoriaMetrics。失败行回传后，任务 45、56、72、83 都满足通过标准。

任务 83 的结算 `error_code` 是 `sync_failed`。这是部分成功的现有结算契约。规格要求本轮记失败。

### 4.2 R18 中文

2026-12-23 17:07 复测任务 `iso-r18d-170719`。MySQL 错误密码在测试抽屉和立即采集进度都写「用户名或密码不正确」。进度停在资源采集，实例版本没有被改写。

## 5. R1 到 R14

| 编号 | 类型 | 结果 |
|---|---|---|
| R1 | 协议库 | 通过。任务 32 错误密码 `credential_rejected` / `credential_user_or_password`；任务 33 正确密码 `credential_ok` |
| R2 | 云或虚拟化 API | 通过。任务 34 错误密钥抽屉写「凭据不正确 / 认证失败」 |
| R3 | 存储 API | mock 链路通 |
| R4 | SNMP | 链路通 |
| R5 | Redfish | mock 链路通 |
| R6 | IPMI | 通过。任务 78 正确账号 `credential_ok`。任务 79 错误密码 `credential_rejected` / `authentication_failed`。任务 80 关闭端口 `no_response` / `protocol_probe_no_response`。同一 Stargazer 进程上任务 73 到 75 先通过一轮 |
| R7 | SSL | 链路通 |
| R8 | Linux 脚本 | mock 链路通 |
| R9 | 本机执行器 | mock 链路通 |
| R10 | Windows WinRM | 通过。任务 81 正确账号 `credential_ok`。任务 82 错误密码 `credential_rejected` / `authentication_failed`。探测走 `win_shell`，没有改走 SSH |
| R11 | Redis 或 MongoDB | 通过。任务 35 错误服务密码 `service_credential_rejected`；任务 36 正确服务密码 `credential_ok` |
| R12 | 自定义插件 | mock 链路通 |
| R13 | 主机配置文件 | mock 链路通 |
| R14 | 网络设备配置文件 | mock 链路通 |

### 5.1 R6 会话清理

pyghmi 登录失败时 `Command()` 直接抛错，broken session 会留在 `initting_sessions`。下一次同凭据探测会复用该会话，结论落到 `service_unavailable`。探测结束后按主机、用户、密码和端口清掉残留会话。清理后，同一长驻 Stargazer 连续两轮 R6 都通过。

CMDB 下发的 `privilege=administrator` 会先映射成 pyghmi 整数级别 4。管理口无响应且 pyghmi 消息为 `None` 时，记 `protocol_probe_no_response`。

### 5.2 R10 WinRM

R10 用 `hyperv_host` 证明 WinRM 通道，不证明 Hyper-V 清单采集。任务参数使用 `winrm_transport=basic`、`winrm_scheme=http`、端口 `5985`。Ansible 把 WinRM 401 标成 `UNREACHABLE`，分类时先看凭据拒绝片段。

## 6. IP 发现立即采集

规格排除 IP 发现的连通性测试。本轮补的是立即采集写回。隔离 API `8013`，库 `bklite_iso`。扫描目标是本机 `127.0.0.1/32`，TCP 端口 `8013`。没有打共享实验库。

任务 `iso-ip-discovery-181152`，id 43。`access_check` 返回 400，「该采集对象不支持连通性测试」，`out_of_scope`。`collect_now` 后进度记录「目标采集结束，成功 1，未完成 0」「完成标记已写入」「成功 1 条，失败 0 条」。运行阶段 `finished`。任务 `exec_status` 为成功。VictoriaMetrics 有 `ip_info_gauge`，`ip_addr=127.0.0.1`，`collect_status=success`；`ip_scan_info_gauge` 为 `scan_outcome=ok`，`alive_count=1`。IP 实例 `127.0.0.1` 保持在线。详情里更新 1 条成功，`subnet_group_ip` 关联 1 条成功。

这条链路原先写不进去，原因有三处。完成轮次查询用 PromQL `or` 拼接多个指标时，VictoriaMetrics 在带 `time=` 时返回空。隔离 VictoriaMetrics 默认 `search.latencyOffset=30s`，立即采集只等 10 秒，第一次同步读不到刚写入的样本。同一子网再次发现已有 IP 时，图层返回「destination instance already exists association!」，回写把它记成关联失败。这三处已改：多指标查询改成 `__name__` 正则并集；查询带 `latency_offset=1ms`；同一子网已有关联视为成功。任务 38 到 42 是修复前的失败记录。任务 43 是修复后的通过记录。

## 7. 单元测试

| 范围 | 结果 |
|---|---|
| Stargazer 聚焦用例，含 IPMI 会话清理、WinRM 认证分类、SSL 失败行回传 | 232 passed |
| CMDB 聚焦用例，含访问检查、立即采集、IPAM、完成轮次查询、云凭据标识 | 290 passed，2 skipped |
| Web 采集相关用例 | 25 passed |
| Web `pnpm type-check` | 退出码 0 |

`test_unregistered_cloud_raises_valueerror` 3 项在本工作区失败，因为企业版 NodeParams 已注册 `openstack` `manageone` `smartx`。HEAD 同样失败，未纳入上表。

## 8. 收口

R1 到 R21 已通过。采集未实现和上述 9 个 mock 未通插件已确认本轮不管。规格改为 `done`。完整会话汇总见 `docs/validation/cmdb-collection-test-session-summary-2026-12-23.md`。
