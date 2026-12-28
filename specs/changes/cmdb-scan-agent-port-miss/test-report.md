# CMDB 扫描端口未命中仍完成 Agent 发现测试报告

日期：2026-12-28。对应 [spec.md](./spec.md) 与 [test-plan.md](./test-plan.md)。对照提交是 `upstream/master` `dc23818928802bf70c073637c272b9aef61444e7`。扫描实现相对 `428b0f4220` 没有变化。本轮不改扫描编排、调度器或 Server 收口代码。

## 结论

当前 master 上，提单描述的超时链路已经断开。已纳管 Linux Agent 主机在特征端口全部未命中时，扫描仍对该机列进程；有 `mysqld` 时写出进程命中；没有命中时也发出 `done`。Server 收到 `done` 后把执行收成完成，状态不是超时。Windows 实机复测表明：端口未命中时扫描同样结束，但不会列出 Windows 进程。

- Stargazer：新增链路 14 条，加上原有扫描回归 29 条，**43 passed**。
- Server：新增 8 条，加上原有收口与触发回归，合计 **46 passed**。
- 真实链路：Server 用空主机凭据触发扫描，拿到真实下发载荷；Stargazer 用这份载荷跑真实 `CollectionApplication.submit_scan`、调度器、节点查询和列进程；事件再交回 Server `receive_scan_credential_result` 与 `poll_scan_finalize`。主路径执行状态是 `completed`。

第一轮链路测试替换了 TCP、节点目录和 Agent 执行。2026-12-28 又对开发环境里的真实 Windows 节点做了实机复测，见下文「Windows 实机复测」。

## 环境

- 代码：独立 worktree，HEAD `dc23818928`，基于最新 `upstream/master`。
- 数据库：本机开发用 PostgreSQL，pytest `--reuse-db`。
- Server 默认 pytest 会生成覆盖率 HTML。本轮关掉覆盖率后进程正常退出。

## 命令与原始计数

Stargazer：

```bash
cd agents/stargazer
.venv/bin/python -m pytest tests/test_scan_agent_port_miss_chain.py tests/test_scan_scheduler.py tests/test_scan_discover_http.py -q
```

原始结果：`43 passed, 1 warning in 0.73s`。其中新增链路文件 14 条。

Server：

```bash
cd server
.venv/bin/python -m pytest apps/cmdb/tests/test_scan_agent_port_miss_chain.py apps/cmdb/tests/test_scan_credential_event_nats.py apps/cmdb/tests/test_scan_trigger_service.py -p no:cov -p no:html --override-ini='addopts=-q --import-mode=importlib --reuse-db --color=yes'
```

原始结果：`46 passed in 76.65s`。其中新增文件 8 条，含 `test_real_chain_covers_port_miss_scenarios`。

场景清单复跑：

```bash
cd agents/stargazer
.venv/bin/python tests/scan_agent_port_miss_harness.py --all
```

13 个发现场景都在 8 秒内结束，最后一条事件都是 `done`。

## 链路

```text
ScanTask 空主机凭据
  -> trigger_scan_execution
  -> 下发 host_login.pool = [{credential_id: agent, port: 22}]
  -> Stargazer /api/collect/scan_discover
  -> CollectionApplication.submit_scan
  -> 端口探测
  -> 按 IP 查已纳管节点
  -> Agent local.execute 列进程
  -> 进程指纹匹配
  -> 有命中才采集
  -> stage=done
  -> receive_scan_credential_result
  -> poll_scan_finalize = completed
```

主路径实测事件顺序是 `process`、`collect`、`done`。进程命中主机是 `172.18.102.62`，端口是 `0`，NATS 主题是 `local.execute.node-62`。Server 写入 MySQL 命中，置信度 `medium`，执行状态 `completed`。

## 场景结果

| 场景 | 观察结果 | 执行收口 |
|---|---|---|
| 端口未命中，Linux Agent，进程有 `mysqld` | 列 `172.18.102.62`，发出 `process`，端口 `0`，随后主机采集 | `completed`，有 MySQL 命中 |
| 端口未命中，Agent 在线，进程不匹配 | 列了进程，没有 MySQL 命中，仍发出 `done` | `completed`，清单为空 |
| 端口未命中，Agent 返回空进程列表 | 只有 `done`，不进入采集 | `completed` |
| 端口未命中，没有 Agent | 不列进程，只有 `done` | `completed` |
| 未纳管且只有 SSH，端口未命中 | 不对整段网段做 SSH，只有 `done` | 扫描结束 |
| 混合网段：Agent、跳过地址、未纳管地址、端口命中地址 | 只对 Agent 主机列进程；跳过地址和未纳管地址不列；端口命中地址发出 `port` | 扫描结束 |
| 跳过列表中的 Agent 主机 | 不列该地址 | 扫描结束 |
| Windows Agent，端口未命中 | 模拟节点返回空进程列表，仍发出 `done` | 扫描结束 |
| Windows 实机 `10.10.41.98`，端口未命中 | 节点能查到，扫描不调用 `local.execute`，事件只有 `done` | 扫描结束，没有进程命中 |
| 节点目录查询失败 | 保留已发出的端口命中，`done.status=failed`，`error_code=node_lookup_failed` | 收到 `done` 后执行收成 `completed`，不是超时 |
| 任务没有 `host_login` | 端口未命中时不列进程，仍发出 `done` | 扫描结束 |
| Agent `local.execute` 失败 | 没有进程命中，仍发出 `done` | 扫描结束 |
| 端口命中、没有 Agent、有 SSH | 走 `ssh.execute.ap-1`，发出 `process` | 扫描结束 |
| 零命中且带采集凭据 | 采集列表为空，调度器不挂起，只有 `done` | `completed` |
| 未收到 `done` 且未到墙钟 | 执行保持 `running` | `waiting` |
| 未收到 `done` 且已过墙钟 | 执行变为 `timed_out` | `timed_out` |
| 主机凭据填写 SSH | 下发池保持 SSH 凭据，不改成 Agent 占位 | 下发契约成立 |

HTTP 入口 `scan_discover` 在真实 `CollectionApplication` 上返回 202。后台跑完后发出 `process` 与 `done`。

## 与提单症状的对应

1. 特征端口与监听端口无交集时，已纳管 Linux Agent 仍被列进程。主路径实测主题是 `local.execute.node-62`。
2. 零命中不再把空采集列表送进会挂起的调度路径。`empty_collect_with_credentials` 在 8 秒内发出 `done`。
3. Server 在收到 `done` 后完成执行。只有缺少 `done` 且墙钟到期时才超时。

## Windows 实机复测

日期：2026-12-28。代码仍是扫描链路未再改动的 master。本机 Stargazer 进程没有单独拉起，测试直接调用当前仓库里的真实扫描函数，经开发环境 NATS 访问已纳管节点。

目标机：

- IP `10.10.41.98`
- 节点 ID `62156872bd35483795253de3339189b9`
- `operating_system=windows`
- `natsexecutor_windows` 在线
- 主机名实测 `LAPTOP-T9UK50I2`

对照机：Linux 节点 `10.10.41.149`，同一套 `list_scan_processes` 能列出 468 行进程，其中有 `mysqld`。

### 扫描路径实测

1. `load_node_infos(['10.10.41.98'], collect_task_id=5, cloud_region_id=1)` 返回该 Windows 节点。
2. `load_agent_nodes` 把 `10.10.41.98` 算作可登录地址。端口未命中时，这台机器会进入二阶段候选。
3. 本机对 `10.10.41.98` 探测 22、80、443、445、1433、3306、3389、5985、8080，全部关闭。这是实机上的特征端口未命中。
4. `list_scan_processes('10.10.41.98', node=windows_node)` 返回 `[]`，没有发出 `local.execute.62156872bd35483795253de3339189b9`。
5. 真实 `ScanOrchestrator` 扫描 `10.10.41.98`，事件只有 `done/success`。没有 `port` 命中，也没有 `process` 命中。

原因在 `agents/stargazer/core/scan/process_list.py`：节点 `operating_system` 含 `win` 时直接返回空列表。

### Agent 本身能不能列出 Windows 进程

同一台 Windows 节点上，绕开扫描封装、直接 `local.execute`：

| 命令 | shell | 结果 |
|---|---|---|
| `hostname` | powershell | 成功，返回 `LAPTOP-T9UK50I2` |
| 扫描当前使用的 `ps -eo args --no-headers` | sh | 失败，目标机没有 `sh` |
| 同一条 Linux `ps` | powershell | 失败，PowerShell 把 `ps` 当成 `Get-Process`，不接受 `-eo` |
| `wmic process get CommandLine` | cmd | NATS 超时 |
| `Get-CimInstance Win32_Process ... CommandLine` | powershell | 成功，234 行 |
| `tasklist` | cmd | 成功，257 行 |
| `Get-Process` 进程名 | powershell | 成功，254 行 |

把实机进程输出交给当前 `match_process_fingerprints`，MySQL、Nginx、Redis、MSSQL 的 Linux 规则都没有命中。16 个内置 `windows_image` 在这台机器的进程名和命令行里也都不存在。这台是笔记本，没有跑这些服务进程。

补充对照：Linux 规则 `mysqld|mariadbd` 能匹配 `mysqld.exe` 命令行。IIS 的 `linux_process` 为空，即使列出 `w3wp.exe`，当前匹配函数也不会命中。特征库已经下发 `windows_image`，扫描匹配函数目前不读这个字段。

### Windows 结论

当前 master 在真实 Windows Agent 主机上，端口未命中时扫描会结束，不会超时。它不会列出 Windows 进程，因此也不会因为 Windows 进程发现出 MySQL、IIS 这类资产。Agent 通道本身能执行 PowerShell 列进程，但扫描没有走这条命令。

## 当前 master 上记下的相邻行为

- Windows Agent 列进程仍返回空列表。实机复测与代码一致。
- `stage=done` 且 `status=failed` 时，Server 仍把 `scan_done` 标成真，随后按完成收口。端口命中保留。这是当前收口实现，本轮没有改。
- 纯 SSH、没有 Agent 节点时，仍要等端口命中才进入二阶段。

## 未运行

- 客户现场复测。
- 修改 15 分钟墙钟。
- 扫描页操作。
- 在装有 MySQL 或 IIS 的 Windows 服务器上核对进程命中。本次实机是笔记本 `LAPTOP-T9UK50I2`。

## 新增文件

- `agents/stargazer/tests/scan_agent_port_miss_harness.py`
- `agents/stargazer/tests/test_scan_agent_port_miss_chain.py`
- `server/apps/cmdb/tests/test_scan_agent_port_miss_chain.py`
