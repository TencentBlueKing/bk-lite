# 运营分析应用拓扑主机进程圆点

Status: implemented

## Problem Statement

运营分析的应用拓扑已经按 CMDB 关系画出系统、服务、主机和应用服务，主机卡片也能叠整机告警。看不出这台已接入监控的主机上，监控中心实际在盯哪些进程，以及其中哪个进程正在告警。CMDB 主机属性里的 `proc` 是采集快照，不是监控进程，也不能当圆点。

## Solution

只改运营分析应用拓扑。已接入监控的主机节点加高一行，每个圆点是监控中心该主机下、监控视图能看到的一个 Process 实例（未删除且 `is_active=True`）。颜色沿用现有拓扑告警色：无告警为绿，警告为黄，严重或错误为红，告警摘要没取到为灰。悬停显示进程名；点击打开该主机现有详情侧栏，默认进监控 Tab 的进程指标页，并筛这个进程。没有 `monitor_id` 的主机不加高、不画点。CMDB 应用拓扑不变。

## User Stories

1. As a 看大屏的人, I want 已接入监控的主机底部出现它在监控中心的进程圆点, so that 我不用离开拓扑去进程列表。
2. As a 看大屏的人, I want 有活跃告警的进程圆点用告警色, so that 我能区分是整机告警还是某个进程在告。
3. As a 看大屏的人, I want 悬停看到进程名，点击打开主机详情侧栏并落到进程监控页且默认筛这个进程, so that 圆点直接接到监控中心同一套进程视图。
4. As a 看大屏的人, I want 没接入监控的主机保持现在的高度和样子, so that 未接入仍然只表示整机未接入。
5. As a 看大屏的人, I want 进程查询失败时拓扑和整机告警照常出现, so that 圆点不是画图的前提。
6. As a 看大屏的人, I want 一台主机进程很多时只画有限个点并标出剩余数量, so that 主机层高度不被撑开。

## Implementation Decisions

- 图的节点和边仍只来自现有 CMDB 应用拓扑。本变更不读主机 `proc`，不新建进程模型，不增加 `app_topo_layer`，不把进程画成拓扑节点，也不写 `module_link`。
- 挂点只发生在运营分析 `ApplicationTopologyService.build` 已经叠上 `monitor_id` 之后。主机层节点里收集非空 `monitor_id`。其他层不收集。
- 运营分析不 import `apps.monitor.models`、`apps.monitor.views`、`apps.monitor.services`。监控侧新增一个 NATS：入参是这批 Host 的 `monitor_id`，返回这些主机上监控视图可见的 Process（`is_deleted=False` 且 `is_active=True`）。归组用 `extract_monitor_instance_id(process.id)`，它必须等于主机的 `monitor_id`。Process 存储 ID 是 `(主机 logical id, process_name)`。
- 该 NATS 只返回进程身份：`id`、`name`。`name` 取存储 ID 的 `process_name`，没有则用实例名。不返回采集配置正文、pattern、指标序列。登记到监控 NATS 契约和 `apps.rpc.monitor`，不登记为对外 OpenAPI。入参必须是列表且数量封顶；缺调用方身份 fail-closed；只返回调用方可见 Host 实例下的 Process。
- 进程告警复用现有 `query_latest_active_alerts`，查询 ID 用 Process 实例 ID。告警只涂对应圆点，不改主机卡片已有的 `alert_count`、`max_level` 和边框。
- 两次监控调用都走现有 overlay：失败只记一条带 `failed_stage`、`error_type`、拓扑中心 UUID 的错误日志，该节点 `processes` 为空、`process_overflow` 为 0。拓扑本身、主机 `monitor_id` 和整机告警照常返回。
- 主机节点增加：

```text
processes: [{ id, name, alert_count, max_level }]
process_overflow: number
```

`alert_count` 为 `null` 表示这次没取到摘要；`0` 表示无活跃告警；大于 0 时 `max_level` 与现有节点相同。单台最多 12 个槽位：不超过 12 个进程时全部放入 `processes`；超过 12 个时 `processes` 只留 11 条，其余数量放进 `process_overflow`，前端最后一个位置画 `+N`。没有 `monitor_id` 的节点不带这两个字段，或带空列表和 0，前端都不画点。

- 分享页走同一个 `build`，不另写一套进程查询，也不放宽现有拓扑权限。
- 前端只加高「有至少一个圆点或 `process_overflow > 0`」的主机节点，加高约一行圆点。其他节点保持 248×68。连线端点用该节点自己的高度，主机变高后线从新的底边出发。
- 圆点颜色复用 `resolveApplicationTopologyTone`：`normal` 绿，`warning` 黄，`error` 与 `critical` 红，`unknown` 灰。悬停用 Tooltip 显示进程名。超过 12 个时最后一个位置是 `+N`，N 为 `process_overflow`。
- 点击圆点选中该主机并打开现有详情侧栏：默认监控 Tab，嵌入的主机监控视图切到进程指标页，进程筛选为被点中的进程名。点击 `+N` 或主机卡片其余区域仍打开主机详情，不默认进进程页。不跳到监控进程对象独立页。主机原有告警描边、角标不变。

## Testing Decisions

- 后端只断言应用拓扑响应：主机节点带上归到它的进程；另一个主机的进程不会串过来；没有 `monitor_id` 的主机没有圆点数据；进程列表或告警摘要失败时 `nodes`、`links` 和整机告警仍在，该主机 `processes` 为空。不断言 SQL 条数。
- 先前同类测试是 `server/apps/operation_analysis/tests/test_application_topology.py`。监控侧用替身或已有 NATS 契约测试证明新方法只接受 host monitor id 并按 Process 归组。
- 前端接缝是布局纯函数：有进程的主机更高，没有进程的主机和别的层高度不变；从这台主机出发的边起点在加高后的底边。圆点颜色沿用现有 tone，不新造色值。
- 验证用 sqlite 跑运营分析应用拓扑测试和这次新增的监控归组测试，以及对应的前端 `bandModel` 测试。

## Out of Scope

- CMDB 应用拓扑页、主机 `proc` 快照、进程指纹。
- 把 Process 写成 CMDB CI，或给进程补 `cmdb_id`。
- 用进程告警改变主机卡片颜色。
- 在拓扑上展开超过 12 个圆点。
- 点击圆点后跳到监控进程对象独立页；进程监控仍在主机详情侧栏里完成。
- 新增对外 OpenAPI。

## Further Notes

- 原型：`docs/design/app-topo-host-process-prototype.html`。
- 实现顺序见同目录 `plan.md`。
- 约束来自 `specs/capabilities/legacy-ard-modules-operation-analysis.md`：运营分析服务不得新增对 `apps.monitor.models`、`views`、`services` 的直接依赖。
