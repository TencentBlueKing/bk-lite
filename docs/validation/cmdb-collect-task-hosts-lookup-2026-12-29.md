# 采集任务主机列表回查场景验证

> 执行日期：2026-12-29
>
> 规格：`specs/changes/cmdb-collect-task-hosts-lookup/spec.md`
>
> 分支：`fix/p398-1355-collect-task-hosts`，含扫描保持内联、任务 ID 只接受正整数的跟进修复
>
> Issue：#7743，PR：#7744

## 1. 结论

本次修复后的主链路可用。小任务继续内联目标列表；持久化采集任务达到 400 个目标或 6000 字节后改走 NATS 回查；扫描任务即使目标很长也继续内联，不会拿同号采集任务的主机列表替换扫描目标。

实测覆盖了下发 Header、Telegraf one-shot、Stargazer `collect_info` / `probe`、NATS `access_check`、NATS 回查、失败关闭、扫描碰撞和未登录权限。临时任务已从实验库删除，任务总数回到 34。

未跑到的环境：真实 600 台 Windows 主机采集、页面立即采集、旧版 Stargazer 混部、已登录但无执行权限的账号。这些在下文单独列出。

## 2. 环境

| 项目 | 实际值 |
|---|---|
| 代码 | worktree `fix/p398-1355-collect-task-hosts` |
| 实验库 | PostgreSQL `10.10.41.149:5432` / `bklite` |
| 隔离 NATS | Docker `nats:2.10-alpine`，本机 `127.0.0.1:14222`，namespace `p3981355` |
| NATS listener | worktree `manage.py nats_listener` |
| Stargazer | worktree Sanic `127.0.0.1:18083` |
| API | worktree Uvicorn `127.0.0.1:18015` |
| Telegraf | Docker `telegraf:1.34.0-alpine` |
| Redis | 本机 `6379` |

实验库只用于克隆临时任务和读取现有任务 Header。临时任务名前缀 `p398-1355-verify-`，`enabled=False`。没有对现有真实任务调用 `collect_now`。

## 3. 单测

Server 相关用例 258 通过。覆盖 Header 阈值、NATS 正整数 ID、扫描 300 段保持内联、立即采集、access_check、采集权限。

Stargazer 相关用例 50 通过。覆盖回查还原、`collect_info` / `probe` / `access_check`、失败关闭。

`apps/cmdb/tests/test_scan_collect_generate.py` 19 失败。失败原因是测试补丁 `apps.cmdb.permissions.inst_task_permission.get_cmdb_rules`，当前模块没有这个属性。与本次主机列表改动无关。

## 4. 真实场景

下列结果均为本次进程实测。

### 4.1 现有任务下发

| 任务 | 结果 |
|---|---|
| 7 主机，2 台 | 内联 `cmdbhosts`，Header 582 字节 |
| 28 Windows 自定义脚本，1 台 | 内联，Header 870 字节 |
| 29 Linux 自定义脚本，1 台 | 内联，Header 804 字节 |
| 15 VMware，1 台 | 内联 `cmdbhostname`，Header 690 字节 |
| 39 MySQL，1 段 | 内联，Header 635 字节 |
| 44 SSL 证书，1 台 | 内联，Header 639 字节 |
| 2 阿里云、3 腾讯云 | 仍内联空 `cmdbhosts`。这是现有云任务 `get_hosts()` 行为，本次未改 |

### 4.2 采集任务阈值

| 场景 | Header | Stargazer | NATS 回查 |
|---|---|---|---|
| 主机 2 / 100 / 399 台 | 内联 | 202，目标数分别为 2 / 100 / 399 | 0 次 |
| 主机 400 台 | `cmdbquery_task_hosts=1`，Header 574 字节 | 202，目标数 400 | 1 次，还原 400 台 |
| 主机 250 个长主机名，9999 字节 | 改走查询，Header 574 字节 | 202，目标数 250 | 发生回查 |
| Windows 自定义脚本 100 台 | 内联 | 202 | 0 次 |
| Windows 自定义脚本 600 台 | 查询，Header 841 字节 | 202，目标数 600 | 发生回查 |
| Linux 自定义脚本 100 台 | 内联 | 202，目标数 100 | 0 次 |
| Linux 自定义脚本 400 台 | 查询 | 202，目标数 400 | 发生回查 |
| MySQL 2 段 | 内联 | 202，目标数 2 | 0 次 |
| MySQL 400 台 | 查询 | 202，目标数 400 | 发生回查 |
| 火山云单地址 | 内联 `cmdbhost` | 202，目标数 1 | 0 次 |
| 旧路径 600 台仍内联 | Header 8644 字节 | HTTP 413；Telegraf one-shot 退出码 1，日志含 413 | 0 次 |

400 台和 600 台查询路径的 Telegraf one-shot 退出码均为 0。`probe` 在 2 台内联和 400 台查询上都返回 202。

NATS 直接回查：400 台、600 台、字符串 ID `"<task_id>"` 成功；返回列表与任务 `get_hosts()` 一致；响应不含 password / secret。VMware 回查字段为 `hostname`，400 个地址。火山云回查字段为 `host`。

### 4.3 扫描

扫描 Header 由 `build_scan_collect_headers()` 生成，`cmdbcollect_task_id` 故意设成刚创建的 2 台采集任务 ID。

| 场景 | Header | Stargazer | NATS 回查 |
|---|---|---|---|
| 网络扫描 8 段 | 内联 | 202 | 0 次 |
| 网络扫描 300 段 | 内联，目标串 6873 字节，Header 7554 字节 | 202，目标数 300 | 0 次 |
| 物理服务器扫描 300 段 | 内联，Header 7597 字节 | 202，目标数 300 | 0 次 |
| 主机扫描 8 台 | 内联 | 202，目标数 8 | 0 次 |
| 网络扫描 400 段 | 仍内联，Header 9844 字节 | 413 | 0 次 |
| 主机扫描 400 台 | 仍内联，Header 9749 字节 | 413 | 0 次 |

300 段网络扫描没有被换成同号采集任务的 2 台主机。生产主机扫描批次是 8，不会碰到 400 阈值。400 段扫描超过 8192 字节是扫描继续内联后的原有上限，本次没有改扫描回查。

### 4.4 失败关闭

| 场景 | 结果 |
|---|---|
| 查询任务 999999 | HTTP 503 |
| 查询任务 ID `0` | HTTP 503 |
| 查询但缺少 `cmdbcollect_task_id` | HTTP 503 |
| NATS 回查 `True` / `False` / `1.9` / `0` / `-1` / `"0"` / `"-1"` / `"1.9"` / `"abc"` | 失败 |
| 停掉 listener 后再发 400 台查询 | HTTP 503，`admission_unavailable` |
| listener 恢复后再发同一请求 | 202，目标数 400 |

### 4.5 access_check

| 场景 | 结果 |
|---|---|
| 2 台内联任务 | `accepted`，NATS 回查 0 次 |
| 400 台查询任务 | `accepted`，发生回查 |
| 查询任务 999999 | 未接纳 |

第一次对刚跑过正式采集的任务做 access_check 时，Stargazer 返回 `periodic_in_progress`。这是正式采集占用，不是回查失败。换新任务后内联 access_check 通过。

### 4.6 权限

未带 Token 调用 `POST /api/v1/cmdb/api/collect/7/collect_now/`、任务详情和列表，均返回 401 `Please provide Token`。`collect_now` 仍走 `auto_collection-Execute` 和对象权限。数据权限用例在单测中通过。

NATS `cmdb_get_collect_task_hosts` 实测不校验调用方和组织。知道任务 ID 就能取回主机列表。这与现有 `cmdb_get_custom_script` 同类，本次没有加组织校验。

### 4.7 VMware 多地址

VMware 400 台会改走查询，NATS 能还原 400 个 hostname。`collect_info` 返回 202，但 `X-Target-Count` 为 1。同样内联 2 个 hostname 时目标数也是 1。Stargazer 只拆 `hosts`，`hostname` 整串当作一个目标。这是现有接纳逻辑，内联和查询结果一致。

## 5. 未跑到的环境

- 没有对真实 600 台 Windows 主机做端到端采集。600 台场景用实验库临时任务和假 IP，验证的是 Header、Telegraf、Stargazer 接纳和回查。
- 没有在页面上点立即采集。页面入口最终仍生成同一套 NodeParams Header。
- 没有拉起旧版 Stargazer 做混部。规格仍要求先发 Stargazer，再发 Server。
- 没有用无执行权限的登录账号打真实 API。未登录已测 401；对象权限由单测覆盖。
- 没有把扫描改成按 `ScanFamilyRun` 回查。

## 6. 清理

临时采集任务已删除。验证用 NATS、listener、Stargazer、API 进程在记录完成后停止。
