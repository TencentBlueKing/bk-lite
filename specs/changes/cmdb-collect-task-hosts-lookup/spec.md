# CMDB 采集任务主机列表按阈值改走 NATS

Status: done

## Problem Statement

配置采集把 `get_hosts()` 拼出的目标列表放进 Telegraf HTTP Header。Sanic 默认请求头上限是 8192 字节。任务目标一多，Header 超过上限，Stargazer 返回 413，立即采集显示指令没有下发到节点。

每次都拆成单机配置会放大配置份数。每次都走 NATS 会让小任务也依赖监听进程。

## Solution

小任务继续把完整目标列表放进 Header。持久化采集任务在目标个数达到 400，或目标字符串达到 6000 字节时，Header 只带 `cmdbquery_task_hosts=1` 和已有的 `cmdbcollect_task_id`，不再带长列表。Stargazer 看到该参数后，经 NATS `cmdb_get_collect_task_hosts` 取回与 `get_hosts()` 相同的字段名和列表，再进入原有接纳逻辑。

扫描任务使用 `ScanShot`，其 ID 来自 `ScanFamilyRun`，与 `CollectModels.id` 不是同一张表。扫描 Header 继续内联目标列表，不走这次回查。

`collect_task_id` 只接受正整数。查询失败时拒绝本次请求，不拿空列表继续采集。日志不写主机列表。

先发 Stargazer，再发 Server。旧 Stargazer 不认识该参数，会在缺少目标列表时按逻辑目标接纳。

## 数据形状

Header 两种互斥形态：

1. 内联：`cmdbhosts` / `cmdbhostname` / `cmdbhost` 仍是 `get_hosts()` 的原值。不带查询参数。
2. 查询：`cmdbquery_task_hosts=1`，省略上述长列表。`cmdbcollect_task_id` 仍在。

NATS 请求沿用自定义脚本的信封：`{"args": [{"collect_task_id": <id>}], "kwargs": {}}`。

NATS 成功结果只含：

```json
{"host_field": "hosts", "hosts": "10.0.0.1,10.0.0.2"}
```

`host_field` 只能是 `hosts`、`hostname`、`host`，与该任务 `get_hosts()` 的返回键一致。VMware 仍回 `hostname`，云平台仍回 `host`。

## 切换条件

对 `get_hosts()` 返回的字符串：

- 逗号分隔后的非空段数 `>= 400`，或
- UTF-8 字节数 `>= 6000`

满足任一条件即改走查询。空列表和单值地址保持内联。CIDR 和 IP 段按一段计算。只有 `CollectModels` 任务走查询；扫描等临时对象即使超过阈值也继续内联。

400 低于实测 537 台仍能通过的数量。6000 字节挡住台数不多但名字很长的列表。

## 链路

```mermaid
sequenceDiagram
  participant CMDB as CMDB
  participant Node as Telegraf
  participant SG as Stargazer
  participant NATS as NATS listener

  CMDB->>Node: 下发子配置 Header
  Node->>SG: GET collect_info 或 probe
  alt 未带查询参数
    SG->>SG: 使用 Header 内目标列表
  else cmdbquery_task_hosts=1
    SG->>NATS: cmdb_get_collect_task_hosts
    NATS->>SG: host_field 与 hosts
    SG->>SG: 写回原字段后接纳
  end
```

`collect_info`、`probe`、以及 NATS `access_check` 都在构造采集请求前完成这次还原。

## 验收

- 100 台主机的 Header 仍含完整 `cmdbhosts`，不含 `cmdbquery_task_hosts`。
- 400 台及以上，或目标字符串达到 6000 字节时，Header 含 `cmdbquery_task_hosts=1`，不含长列表。
- 扫描任务即使目标字符串达到 6000 字节，Header 仍含完整目标列表，不含 `cmdbquery_task_hosts`。
- Stargazer 在带查询参数时调用 NATS，还原后的目标数与任务一致。
- 未带查询参数时不调用该 NATS。
- NATS 失败、任务不存在、任务 ID 不是正整数、返回字段非法时，请求失败，不按空目标继续。
- 日志不含主机列表。
