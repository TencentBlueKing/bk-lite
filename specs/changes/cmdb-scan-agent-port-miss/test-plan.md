# CMDB 扫描在特征端口未命中时仍完成 Agent 发现测试方案

Status: done

对应规格：`specs/changes/cmdb-scan-agent-port-miss/spec.md`。
测试报告：`specs/changes/cmdb-scan-agent-port-miss/test-report.md`。

本文件定义当前 master 上的验收测试。2026-12-28 已按本方案补齐单元测试和真实链路测试，并在 `dc23818928` 复跑。

## 1. 测什么

已纳管 Agent 主机在特征端口零命中时，扫描正常结束，并继续做 Agent 进程发现。零命中是合法结果。空采集列表不得把调度器卡住。Server 在收到完成事件后收口。

每个用例同时核对：

- 扫描是否发出 `stage=done`
- 已纳管主机在端口未命中时是否仍被列进程
- 执行在收到 `done` 后是否完成，未收到时是否保持运行
- 不应变化的相邻结果，例如端口命中路径、纯 SSH 路径、节点查询失败收口

## 2. 测试数据

| 对象 | 用途 |
|---|---|
| `172.18.102.62` | 提单中的主机地址。端口探测全部失败 |
| `172.18.102.63` | 同网段跳过地址，证明 `skip_hosts` 仍生效 |
| `172.18.102.64` | 未纳管地址 |
| `172.18.102.65` | 端口命中、无 Agent 的地址 |
| `172.18.102.66` | Windows Agent 地址 |
| 特征端口 `3306` / 进程 `mysqld` | 端口未命中后仍可靠进程指纹发现 MySQL |
| Agent 占位凭据 `credential_id=agent` | 对应页面「凭据留空走 Agent」 |
| 已纳管节点 `node-62` | 默认登录查询把节点传给列进程 |
| 空采集列表 `[]` | 锁住调度器不得登记零目标 Run |
| 空主机凭据任务 | 证明 Server 仍下发 Agent 占位登录通道 |

Windows 主机只核对扫描仍能结束。Windows 列进程本身仍后置。

## 3. 自动化用例

### 3.1 Stargazer 发现与调度

原有回归继续保留。新增文件：

- `agents/stargazer/tests/test_scan_agent_port_miss_chain.py`
- `agents/stargazer/tests/scan_agent_port_miss_harness.py`

新增链路使用真实 `CollectionApplication.submit_scan`、调度器、`load_agent_nodes` 和 `list_scan_processes`。只替换 TCP 连接、节点目录和 Agent/SSH 执行。

覆盖场景：

1. 端口未命中，Linux Agent 返回 `mysqld`
2. 端口未命中，进程不匹配
3. Agent 返回空进程列表
4. 没有 Agent
5. 未纳管 SSH 主机在端口未命中时不被列进程
6. 混合网段
7. 跳过地址
8. Windows Agent 仍发出 `done`
9. 节点查询失败
10. 没有 `host_login`
11. Agent 执行失败
12. 端口命中后的 SSH 回退
13. 零命中且带采集凭据时不挂起
14. HTTP `scan_discover` 接纳后真实应用发出 `done`

### 3.2 Server 收口与登录通道

新增文件：`server/apps/cmdb/tests/test_scan_agent_port_miss_chain.py`

1. 空主机凭据下发 Agent 占位
2. SSH 凭据不被改成 Agent 占位
3. 仅进程命中后收到 `done`，执行完成且不是超时
4. 零命中收到 `done`，执行完成且清单为空
5. 未收到 `done` 且未到墙钟，执行保持运行
6. 未收到 `done` 且已过墙钟，执行超时
7. 失败 `done` 仍标记 `scan_done`，端口命中保留
8. 真实链路：Server 下发载荷进入 Stargazer 发现，事件回到 Server 收口

### 3.3 复跑命令

```bash
cd agents/stargazer
uv run pytest tests/test_scan_agent_port_miss_chain.py tests/test_scan_scheduler.py tests/test_scan_discover_http.py -q
```

```bash
cd server
uv run pytest apps/cmdb/tests/test_scan_agent_port_miss_chain.py apps/cmdb/tests/test_scan_credential_event_nats.py apps/cmdb/tests/test_scan_trigger_service.py -p no:cov -p no:html --override-ini='addopts=-q --import-mode=importlib --reuse-db --color=yes'
```

## 4. 不在本方案里当作通过条件的内容

- Windows Agent 列进程实现
- 未纳管且无 SSH 凭据的主机发现
- 修改墙钟时长
- 扫描页改版
- 客户现场复测

## 5. 测试报告

见 [test-report.md](./test-report.md)。
