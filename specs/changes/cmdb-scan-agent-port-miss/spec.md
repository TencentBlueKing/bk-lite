# CMDB 扫描在特征端口未命中时仍完成 Agent 发现

Status: done

需求来源：CTeam `p398_1238`。上游 master `dc23818928802bf70c073637c272b9aef61444e7`。

本方案只对照当前 master。已安装 Agent 的主机做资产扫描时，即使启用的特征端口与该机监听端口没有交集，扫描也要正常结束。凭据留空时，已纳管主机仍走 Agent 本地列进程。零命中是合法结果，不再被 15 分钟墙钟判超时。

## Problem Statement

提单描述的故障是：已安装 Agent 的主机扫描失败，状态为超时。目标主机 Agent 正常。启用的特征端口与该机监听端口无交集。

当时的故障链路有两处独立错误。

1. 二阶段进程发现只把「一阶段端口有命中的地址」当作候选。特征端口零命中后，已纳管 Agent 主机被跳过。页面提示凭据留空时由 Agent 在目标机本地执行发现脚本，实现却先等特征端口命中。
2. 跳过进程发现后，待采集列表为空。编排仍把空列表交给调度器。空列表的 `pending` 为 0，该扫描类别不进入待派发集合，调度器认为没有可派发目标，完成 Future 一直不结束。Stargazer 发不出 `stage=done`。Server 在最短 15 分钟墙钟后把执行标成超时。

当前 master 已合入针对同一条链路的修复。`f3a2decd72` 让端口未命中时仍发现已纳管 Agent 上的进程，并让空采集列表不再进入调度器。`d2aa2effa4` 合入 PR #7414。随后 `e277769bd9` 把节点查询改成按 500 分批，查询失败不再当成没有 Agent，并把空列表短路放到关闭检查之后。

2026-12-28 再次拉取 `upstream/master`，提交是 `dc23818928`。扫描编排、调度器和 Server 收口相对 `428b0f4220` 没有变化。在该链路上复核：

- 端口探测全部失败、登录候选包含 `172.18.102.62` 时，编排仍对该主机列进程，并发出 `process` 与 `done`。
- 零命中且带采集凭据时，采集阶段不提交空列表，事件序列只有 `done`。
- 当前调度器对空列表返回 `()`，登记表为空。
- 主机凭据留空时，Server 下发的 `host_login.pool` 实测为 Agent 占位。
- Stargazer 相关回归 9 条通过。Server 收口相关 4 条通过。

## Solution

当前 master 已经按下面的行为工作。本单不再改扫描编排、调度器或 Server 墙钟。

二阶段候选是「端口有命中的地址」加上「不看端口也能登录的地址」。已纳管 Agent 按 IP 和云区域查出，不依赖特征端口命中。纯 SSH 且没有 Agent 节点的地址，仍只在端口有响应时进入，不对整段网段做 SSH。

零命中、进程也没有匹配时，采集列表可以为空。空列表是合法结果。编排只在采集列表非空时调用调度器。调度器自己对长度为 0 的输入直接返回空结果。扫描结束时发出 `done`。Server 收到 `done` 后按完成收口。

节点目录查询失败不是「没有 Agent」。这次扫描以失败收口，已发出的端口命中保留。

## User Stories

1. 作为扫描已纳管 Linux 主机的操作者，当特征端口全部未命中时，我看到任务结束，状态是完成，不是超时。
2. 作为同一操作者，当凭据留空且目标机 Agent 正常时，即使特征端口未命中，扫描仍对该机列进程。进程指纹命中时，结果里出现对应主机。
3. 作为同一操作者，当端口和进程都没有命中时，我看到扫描完成，命中列表为空。
4. 作为扫描未纳管、又没有 SSH 凭据的地址的操作者，我仍然只看到端口探测结果。零命中时任务同样正常结束。
5. 作为扫描页使用者，主机或中间件凭据留空时，提示仍是走节点管理 Agent 在目标机本地执行发现脚本。

## Implementation Decisions

本单确认后不改业务代码。下面记录当前 master 已经落地的行为，作为验收对照。

### 二阶段候选

`ScanOrchestrator._run_stages` 在存在 `host_login`、进程指纹和列进程函数时，先解析登录候选，再计算进程发现主机。

登录候选默认走 `load_agent_nodes`。它按扫描网段 IP 和云区域查已纳管节点。单次不超过 500 个地址。查到的节点直接传给列进程，避免每台主机再查一次目录。

`_process_hosts` 合并两类地址：端口命中主机，以及登录候选主机。`skip_hosts` 仍然排除。

Server 在勾选主机或中间件时下发 `host_login`。主机凭据留空且 SSH 池不可用时，池是 Agent 占位，并带上执行 ID 和云区域。当前 master 实测空主机凭据得到 `{"pool": [{"credential_id": "agent", "port": 22}], "cloud_region": {"id": 1}}`。

列进程时，已纳管 Linux 节点走 `local.execute.<node_id>`。Windows 节点当前直接返回空列表。Windows 二阶段执行器仍按渐进扫描规格后置，不纳入本单。

### 空采集列表

三阶段只在 `unique_hits` 非空时调用 `scan-collect`。调度器 `execute` 在关闭检查之后，若输入长度为 0，直接返回空元组，不登记 Run。

`ScanOrchestrator.run` 在 `finally` 里发布 `done`。成功、扫描失败、节点查询失败都会发。Server `receive_scan_credential_result` 在 `stage=done` 时标记 `scan_done`，并在流水线结束后推动收口。

### 明确不改

- 15 分钟最短墙钟和 2 小时最长墙钟
- 一阶段按特征库端口做 TCP 探测
- 纯 SSH、无 Agent 节点时仍要求端口有响应才进入二阶段
- Windows Agent 列进程
- 把 Agent 扫描改成只扫已纳管节点列表
- 特征库内容和扫描任务创建页布局

## Testing Decisions

测试断言调用方能观察到的结果：扫描是否发出 `done`、已纳管主机在端口未命中时是否仍列进程、空列表是否卡住调度器、Server 是否在收到 `done` 后完成。不断言内部辅助函数改名。

当前 master 已有回归。本单以这些用例作为验收，不新写修复代码：

- `agents/stargazer/tests/test_scan_scheduler.py::test_login_capable_host_without_port_hit_still_lists_processes`
- `agents/stargazer/tests/test_scan_scheduler.py::test_default_login_lookup_passes_node_and_lists_without_port_hit`
- `agents/stargazer/tests/test_scan_scheduler.py::test_no_hits_with_credentials_publishes_done`
- `agents/stargazer/tests/test_scan_scheduler.py::test_empty_collect_list_does_not_block_scheduler`
- `agents/stargazer/tests/test_scan_scheduler.py::test_empty_execute_while_shutting_down_raises`
- `agents/stargazer/tests/test_scan_scheduler.py::test_node_lookup_failure_fails_scan_and_keeps_port_hit`
- `agents/stargazer/tests/test_scan_discover_http.py::test_login_capable_hosts_keep_agent_nodes_without_port_hits`
- `agents/stargazer/tests/test_scan_discover_http.py::test_list_scan_processes_uses_prefetched_node`
- `agents/stargazer/tests/test_scan_discover_http.py::test_list_scan_processes_agent_uses_local_execute`
- `server/apps/cmdb/tests/test_scan_credential_event_nats.py::test_scan_done_event_marks_schedule_and_kicks_finalize`
- `server/apps/cmdb/tests/test_scan_trigger_service.py::test_poll_completes_when_scan_done`
- `server/apps/cmdb/tests/test_scan_trigger_service.py::test_poll_waits_when_scan_in_progress`

详细用例见同目录 `test-plan.md`。2026-12-28 已补齐单元测试和真实链路测试，结果见同目录 `test-report.md`。

## Out of Scope

- 在当前 master 重做已经合入的扫描修复
- 修改 Server 扫描墙钟来掩盖未完成事件
- Windows WinRM 或 Windows Agent 进程指纹执行器
- 未纳管主机在无 SSH 凭据时的远程发现
- 调整特征端口集合作为规避
- 新增 OpenAPI

## Acceptance

- 已纳管 Agent 主机在特征端口零命中时，扫描发出完成事件。
- 同一条件下，凭据留空时仍对该机做 Agent 进程发现。有匹配进程指纹时结果中出现该主机。
- 端口和进程都未命中时，扫描结束，命中为空。
- 空采集列表不再卡住调度器。
- Server 收到 `done` 后可以把执行收成完成；未收到 `done` 时保持运行。

## Further Notes

本轮不改业务代码，不流转 CTeam。测试报告见 `test-report.md`。
