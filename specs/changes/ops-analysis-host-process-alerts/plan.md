# 运营分析应用拓扑：主机进程告警清单

契约：同目录 `spec.md`。

**Goal:** 有监控进程的主机详情增加「进程告警」Tab。主机告警仍只看整机实例；进程告警看这台主机上全部可见 Process 的告警，点中圆点时默认筛到该进程。

**不做:** 新 NATS、改主机卡片告警色、架构图详情、把溢出进程放进下拉。

## 为什么不新增 NATS

拓扑叠色走 NATS，是因为运营分析服务不能 import 监控模型。详情清单已经由浏览器嵌入 `monitor.alertList`，直接请求监控告警 HTTP。进程告警是同一张 `MonitorAlert` 表上的 Process 实例 ID。在这条 HTTP 上增加 `process_host_id`，分页、状态、时间范围和可见性都沿用现有列表。

## 数据

- 全部进程：`process_host_id=<主机 monitor_id>`，不传 `monitor_instance_id`，不传主机 `monitor_object_id`。
- 单个进程：`monitor_instance_id=<Process 实例 ID>`，与现在点开一个实例相同。
- 归组复用圆点的主机前缀和 `extract_monitor_instance_id`，但不要 12 槽位窗口。未删除且 `is_active=True`。

## 改哪些文件

| 文件 | 责任 |
|---|---|
| `server/apps/monitor/services/host_process_index.py` | 按一台主机返回全部可见 Process ID |
| `server/apps/monitor/filters/monitor_alert.py` | `process_host_id` 把告警收口到这些 ID；没有进程时为空集 |
| `server/apps/monitor/tests/test_process_host_alert_filter.py` | 本机、他机、整机、未激活、溢出进程 |
| `web/.../monitor/utils/processHostAlertQuery.ts` | 全部进程时去掉主机实例和主机对象条件 |
| `web/.../monitor/(pages)/view/monitorAlarm.tsx` | 使用上述参数，并在全部进程时加进程名列 |
| `web/.../monitor/components/public/AlertListWidget.tsx` | 接受 `processHostId`，此模式不查单个实例、不给打开链接 |
| `web/.../applicationTopology/detailPanel.tsx` | 主机告警 / 进程告警两个 Tab，进程筛选 |
| `detailTabs` 测试 | Tab 出现条件和默认监控 Tab |
| 运营分析中英文文案 | 只给应用拓扑用的新文案，不改架构图正在用的「告警信息」 |
| `specs/capabilities/legacy-ard-modules-operation-analysis.md` | 补上进程告警 Tab |

## 顺序

1. 监控过滤：`process_instance_ids_for_host` + `process_host_id`，用 sqlite 测结果集。
2. 前端查询整形和告警表进程名列。
3. 详情 Tab 与筛选。点圆点仍先进入监控；进程告警默认值跟随被点中的进程。
4. 更新能力说明。

## 验收

- 有监控进程的主机详情出现「主机告警」和「进程告警」。没有进程的节点、分享态、架构图详情不出现进程告警。
- 主机告警请求仍只带这台主机的 `monitor_instance_id`。
- 全部进程只带 `process_host_id`，不带主机实例 ID 和主机对象 ID；未知主机或没有可见进程时告警为空，不退回全集。
- 点圆点仍先打开监控 Tab。进程告警默认筛到该进程，可回到全部进程。溢出进程出现在全部清单里，并有进程名列。
- 全部进程没有「打开告警」。单个进程沿用该实例的打开链接。
- 主机卡片 `alert_count` 和描边不变。
