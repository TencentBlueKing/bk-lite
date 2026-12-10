# 运营分析应用拓扑：主机监控进程圆点

契约：同目录 `spec.md`。

**Goal:** 只改运营分析应用拓扑。主机节点加高，底下一颗圆点对应监控中心该主机上、监控视图可见的一个 Process；颜色表示这个进程实例有没有活跃告警；悬停看名字，点击打开主机详情并落到进程监控页且筛这个进程。

**不做:** CMDB 拓扑、`proc` 快照、新模型、新分层、`module_link`、把进程画成独立节点。

## 为什么这样最小

图仍然是 CMDB 关系。主机节点上已经有 `monitor_id`（Host 的监控实例 ID）。监控 Process 的存储 ID 是 `(主机 logical id, process_name)`，`extract_monitor_instance_id` 还原出来就是主机的 `monitor_id`。告警摘要已有 `query_latest_active_alerts`，并且进程告警只认进程实例 ID，不算进主机告警。

运营分析服务禁止直接 import `apps.monitor.models/services`。所以只在监控侧加一个按主机 ID 批量列出 Process 的 NATS，运营分析沿用现在的 overlay：失败记日志，图照常返回，圆点为空。

## 数据

主机节点附加：

```text
processes: [
  { id, name, alert_count, max_level }
]
```

- `id`：Process 的 MonitorInstance.id
- `name`：`process_name`（存储 ID 第二段；没有则用实例名）
- `alert_count` / `max_level`：与现有节点相同。`null` 表示没查到（灰），`0` 表示无告警（绿），大于 0 按 `max_level` 红或黄
- 只挂在 `model_id == host`（或 `app_topo_layer == host` 且已有 monitor_id）的节点
- 单台最多 12 个槽位：不超过 12 个时全画点；超过则返回 11 条，`process_overflow` 为其余数量，前端最后一格画 `+N`
- 未接入（没有 monitor_id）的主机不画点

## 改哪些文件

| 文件 | 责任 |
|---|---|
| `server/apps/monitor/nats/` 新方法，并登记 `contracts.py`、`apps/rpc/monitor.py` | 入参 host monitor id 列表，返回按 host id 分组的进程摘要 |
| `server/apps/operation_analysis/services/application_topology.py` | 拓扑和主机告警之后，再拉进程并写入 host 节点 |
| `server/apps/operation_analysis/tests/test_application_topology.py` | 匹配、未接入、监控失败不挡图 |
| `web/.../applicationTopology/types.ts`、`bandModel.ts` | 字段和主机行高 |
| `web/.../applicationTopology/graphView.tsx` | 圆点、tooltip、点击选中 |
| `web/.../applicationTopology/detailPanel.tsx` | 主机详情里列出被点中的进程；不新开抽屉 |
| `bandModel` 测试 | 只有主机变高，边从主机底边出发 |

## 顺序

1. 监控 NATS：给定若干 Host `monitor_id`，只查监控视图可见的 Process（未删除且 `is_active=True`），用 `extract_monitor_instance_id(process.id)` 归组。不要扫全表后再在运营分析里过滤；查询放在监控侧，按这些 host id 收口。
2. 运营分析 `build()`：收集图上主机的 `monitor_id`，调上面的 NATS，再对返回的进程 id 调现有 `query_latest_active_alerts`。两步都走 `_call_overlay`，失败则 `processes=[]`。
3. 布局：`APPLICATION_TOPOLOGY_NODE.height` 仍是 68。主机额外加一行圆点高度（约 28）。`buildApplicationTopologyEdges` 用每个节点自己的高度算端点，避免主机变高后线还从图标中线拉出。
4. 圆点：绿 / 黄 / 红 / 灰对应 normal / warning / critical / unknown。悬停 Tooltip 为进程名。点击选中该主机，打开现有详情侧栏，默认监控 Tab 的进程指标页并筛这个进程。主机卡片原有告警描边不动。
5. 测试：一台主机两个进程且一个有告警；一台没有 monitor_id；NATS 失败时 nodes/links 仍在且 processes 为空。前端测主机带高和边的起点。

## 验收

打开运营分析应用拓扑大屏：已接入主机底部出现监控视图可见的进程圆点；监控里看不到的进程（如未激活的 python）不画点；有进程告警的点为红或黄；未接入主机没有点；悬停看到进程名；点一个圆点打开主机详情侧栏并落到进程监控页，默认筛这个进程。CMDB 应用拓扑页不变。
