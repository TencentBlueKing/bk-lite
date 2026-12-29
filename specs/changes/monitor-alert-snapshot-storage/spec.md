# 监控告警快照：降频记录、活跃期入库、结束后归档

Status: done

## 1. 问题

`MonitorAlertMetricSnapshot.snapshots` 是 `S3JSONField`。告警活跃期间，每次策略扫描都追加一个点，并把整份数组重新上传成新对象，再删除旧对象。点数没有上限。

- 单条告警 3.5 万个点时，单对象约 869 KiB，每分钟整份重写一次。
- MinIO 开启版本控制（HA 站点复制的前提）时，删除旧对象只产生删除标记，旧版本继续占盘。现场 `/data` 最高约 29 GB/天，盘满后 VM 退出。
- 快照读出 `None`（对象丢失或 MinIO 临时失败）时，`_update_alert_snapshot` 抛 `TypeError`，同策略排在后面的告警本轮都不写快照。

目标：快照写入量由“状态变化 + 稀疏定期点”决定，不随告警时长线性放大，也不依赖部署侧是否开启版本控制。

## 2. 已确认的产品决策

1. 不设条数上限。
2. 级别没变就降频，级别变化和生命周期事件立即记录。
3. 活跃告警的点存 PG，告警结束后归档到 MinIO，再删除 PG 中的临时点。
4. 分档按告警已持续时间：前 30 分钟每次扫描都记；30 分钟到 1 天每 10 分钟一次；超过 1 天每 1 小时一次。
5. 用户操作（认领、分派、转派、关闭）标在曲线上。这一条**覆盖** `monitor-alert-lifecycle-events` 和 capability 中“认领 / 分派 / 转派不上快照图”的旧约定。操作只从 `MonitorEvent` 读取，不复制进快照。

不做：日志告警和 APM 告警的快照、MinIO 按版本号删除、快照保留期、实时回查 VM、环境变量或页面配置。

## 3. 记录规则（两个切片共用）

纯函数，放 `apps/monitor/services/alert_snapshot_policy.py`，不访问数据库：

```python
def should_record_point(*, alert_id, started_at, scan_time, last_point_time, last_level, level) -> bool
```

| 条件 | 结果 |
|---|---|
| `last_point_time` 为空 | 记录 |
| `scan_time <= last_point_time` | 不记录（重试、乱序） |
| `level` 非空且 `level != last_level` | 记录 |
| 已持续 `< 30min` | 记录 |
| 已持续 `< 1d` | 跨过 600 秒桶才记录 |
| 其余 | 跨过 3600 秒桶才记录 |

- 跨桶：`(epoch(scan_time) + alert_id) // interval != (epoch(last_point_time) + alert_id) // interval`。用桶而不是“差值 >= interval”，是因为扫描时刻有秒级抖动，差值判断会把 10 分钟漂成 11 分钟。加 `alert_id` 是为了让大量告警的定期点错开，不在同一轮集中写。
- `level` 取本轮扫描事件自带的 `level`：`critical/error/warning`、`info`（未命中）、`hold`（介于阈值与恢复阈值之间）、`no_data`。本轮没有事件、靠兜底查询取数时传 `None`，表示未知，不触发级别变化。
- `started_at` 取 `alert.start_event_time`，为空时用 `created_at`。
- 扫描周期大于档位时，自然退化为每次扫描都记。
- 带生命周期 Event 的点（触发、升级、恢复）和告警前点不经过这个函数，始终记录。
- 每个点的字典新增 `level`，其余字段与现有契约一致。旧点没有 `level`，读取方不得依赖它存在。

不需要记录的告警，本轮不得为它发起兜底 VM 查询。

级别未知的点（`level` 为 `None`）不改写快照头上的 `last_point_level`，沿用上一个已知级别。否则下一轮级别恢复已知时会被误判为级别变化。

## 4. 切片 A：只降频，不改表

独立提交，要能单独回移到 6.15。

- `SnapshotRecorder` 用第 3 节的规则决定是否追加；`last_point_time`、`last_level` 从已有数组最后一个非 `pre_alert` 点得到。
- 不追加时不调用 `save()`，不产生 MinIO 写入。
- 快照存在但读出 `None`：跳过这条告警，记一条 WARNING，继续处理其余告警。**不得**当作空数组重写，因为 MinIO 临时失败也返回 `None`，重写会删掉仍然有效的旧对象。
- 单条告警写快照失败不影响同策略其他告警。
- `scanner._record_snapshots` 去掉“本轮没有事件就跳过”的条件，只要有活动告警就进入记录。否则整个策略都无数据时，持续无数据的告警不会留点。
- `Saved snapshot ...` 和逐点日志降为 DEBUG，遵守 `backend-engineering.md` §8。

## 5. 切片 B：活跃期入 PG，结束后归档

### 5.1 数据形状

`MonitorAlertMetricSnapshot` 继续与告警一对一，作为快照头：

| 字段 | 含义 |
|---|---|
| `snapshots` | 已归档内容。空字符串表示还没有归档 |
| `last_point_time`（新增，可空，建索引） | 最近一个 PG 点的时间。**为空表示 PG 中没有待归档的点** |
| `last_point_level`（新增，默认空） | 最近一个点的级别 |

新增 `MonitorAlertSnapshotPoint`：

| 字段 | 含义 |
|---|---|
| `id` | BigAuto |
| `alert` | FK，CASCADE，`related_name="snapshot_points"` |
| `point_type` | `pre_alert / event / info / no_data` |
| `snapshot_time` | 点时间 |
| `event_id` | 生命周期 Event ID，非事件点为空字符串 |
| `data` | JSON，完整的单点字典，与现有 `snapshots[]` 元素同形 |

唯一约束 `(alert, snapshot_time, point_type, event_id)`，同时支撑按告警按时间读取。schema migration 只建表加列，不扫描、不回填历史数据。

快照头创建时显式传 `snapshots=""`。传默认的 `[]` 会向 MinIO 上传一个空数组对象。

### 5.2 写入

- 扫描期**不读也不写** MinIO 快照对象。
- 一次策略扫描：一次查询取出全部活动告警的快照头，内存中判断，再在一个事务里批量建头、`bulk_create(ignore_conflicts=True)` 写点、`bulk_update` 头。SQL 次数不随告警数增长（分批除外）。
- 升级时仍活跃的老告警：头已存在且 `snapshots` 有路径，新点直接写 PG，老内容保持不动。

### 5.3 读取

新增 `apps/monitor/services/alert_snapshots.py`，是读快照内容的唯一入口。`views/monitor_alert.py:get_snapshots` 和 `application3d/query_service.py:metric_series` 都改用它。接口响应结构不变。

- 先读 PG 点，再读快照头和 MinIO 内容，最后按 `(type, snapshot_time, event_id)` 去重，按时间排序。先点后头，才能保证归档正好发生在两次读取之间时不丢点。
- 没有快照头：视为无快照，沿用两处现有返回。
- MinIO 读失败但有 PG 点：返回 PG 点。两者都没有内容且 MinIO 读失败：沿用两处现有的失败表现。

### 5.4 归档

任务 `apps.monitor.tasks.alert_snapshot_archive.archive_ended_alert_snapshots`，每 5 分钟一次，Singleton，队列 `background`。登记到 `monitor/config.py`、`tasks/__init__.py` 和 `celery_runtime/manifest.py`。

候选：`last_point_time` 非空，告警 `status != "new"`，且 `end_event_time` 早于 5 分钟前（为空也算）。用轮询而不是挂在各个关闭入口，因为结束入口至少有 6 处，新增入口也会自动覆盖。

单条归档：

1. 读出 PG 点（记下 id 集合）和头上的旧路径、旧内容，按 5.3 合并。
2. 在事务外上传新对象。不得持有行锁做对象存储 IO（参考 issue #5474 和 `apm/services/snapshots.py:persist`）。
3. 短事务：锁快照头；旧路径与第 1 步不一致则放弃；更新路径；只删除第 1 步记下的点 id；仍有剩余点则保留 `last_point_time`，否则置空。
4. 提交后删除旧对象（如有）。第 3 步放弃或失败时，删除刚上传的新对象。

旧路径非空但内容读出 `None` 时，用 `stat_object` 区分：确认是 `NoSuchKey`，只归档 PG 点，记 WARNING；其他错误一律视为临时失败，本条跳过，下轮重试，PG 点保留。

运行边界：每批 100 条，总时长上限 240 秒；单条失败不影响其他。

- 按 id 游标向后翻页，每条候选每轮最多处理一次，不得每批都从头取。
- 只有**存储不可用**（连接失败、超时、5xx 等）计入“连续 5 条失败就结束本轮”。单条自身的问题（对象存在但内容解不开、路径已被改）跳过即可，不计入。否则排在最前的 5 条坏记录会让后面所有告警永远不归档，PG 点无限累积（验收实测复现）。
- 任务锁必须设 `lock_expiry`（10 分钟）。`celery_singleton` 默认不过期，worker 被强杀后锁永久残留，归档不再执行（验收实测锁 TTL 为 -1）。

INFO 只记一条汇总（归档数、失败数、剩余是否未处理完）。

### 5.5 回滚

回滚到切片 A 的版本时，仍活跃告警的头 `snapshots` 为空，读出 `None`，会被切片 A 跳过，不会报错，但这些告警不再写快照。需要保留曲线时，回滚前先对全部 `last_point_time` 非空的头执行一次单条归档（含活跃告警）。单条归档函数必须可以单独调用。

## 6. 切片 C：曲线上的操作标记

- 告警详情已经请求了事件列表。从中取 `claimed / assigned / reassigned / closed`，在曲线对应时间画竖线，标签复用现有事件动作文案。
- 用竖线而不是数据点，因为操作时刻没有采样值，不能编造一个。
- `closed` 可能晚于最后一个点，横轴右边界要扩到它，不能裁掉。
- 触发、升级、恢复沿用现有触发点圆点，不重复画。
- 单指标图和多条件图都要有。没有这些事件时，图与现在完全一致。
- 相邻标记的文字不能重叠：横向距离不足以放下文字时，后一个标签向下错行。竖线位置不变。
- `lineChart.tsx` 是监控多处共用的组件，新 prop 可选，不传时行为不变。
- 颜色用语义 token，布局遵守仓库 Web UI 硬约束。

### 6.1 稀疏点不能画成断档

图表现有规则是“点距大于中位点距 2 倍即为断档”，断开折线并涂空窗底色，只适用于均匀采样。降频后点距会从 1 分钟变成 10 分钟、1 小时，持续约 40 分钟以上的告警都会被误画成数据缺失（验收实测复现）。

- 告警详情的断档门槛改为 `max(2 × 中位点距, 2 × 该时刻档位间隔)`。档位按后一个点距告警开始的时长取第 3 节的分档，前 30 分钟只用中位点距。
- 真实断档（点距超过上述门槛）仍要断开并涂底色。
- 折线断开和空窗底色必须用同一个门槛。
- 通过 `lineChart.tsx` 的可选 prop 传入；不传时，仪表盘、指标视图、搜索等其他使用方的断档判断完全不变。
- 单指标图和多条件图都适用；无数据告警沿用自己的空窗规则，不受影响。

## 7. 文档

同步改：`CONTEXT.md` 的“监控告警指标快照”、`specs/capabilities/legacy-ard-modules-monitor.md` 的快照描述和存储描述、`monitor-alert-lifecycle-events/spec.md`（注明决策 5 覆盖的条目）、`monitor-alert-storm-protection/spec.md`（5.5 与切片 C 标为由本 change 取代）。

## 8. 测试

断言外部行为，不断言内部函数是否被调用。优先扩展现有 `test_snapshot_recorder_service.py`、`test_policy_scan_scanner.py`、`test_monitor_alert_view.py`、`test_application3d_query_service.py`。

- 规则：三档边界、秒级抖动下不漂移、级别来回变化、未知级别、乱序扫描。
- 用模拟时钟按 1 分钟扫描推进：24 天且级别不变，非事件点为 `30 + 141 + 23*24` 上下 5 个；期间切片 A 的上传次数等于记录次数，切片 B 的上传次数为 0。
- 快照读出 `None` 时，后一条告警照常写，且旧路径不变、旧对象未删。
- 整个策略无数据时，无数据告警按档位留点。
- 归档：正常、重复执行、上传失败、提交前崩溃、归档期间插入新点、老 MinIO 内容合并、`NoSuchKey`、其他存储错误。任何失败路径都不丢 PG 点。
- 读取：活跃、已结束未归档、已归档、老告警（MinIO + PG 混合）、归档与读取交错。
- 1 条和 200 条活动告警的一次扫描，SQL 次数相同。
- 日志回归按 AGENTS.md 要求。
- 归档：最前面 5 条以上坏记录时，后面的正常告警当轮归档完成；存储不可用时仍提前结束；锁有过期时间。
- 前端断档：1 分钟、10 分钟、1 小时三档连续的序列没有断档；其中挖掉 3 小时后只有这一段是断档；不传新 prop 时结果与现在相同。
- 前端：标记的时间、文案、右边界扩展、无事件时不变；现有 `test:monitor-alert-detail-snapshot` 保持通过。

## 9. 验收（由方案负责人独立执行）

真实 PostgreSQL、Redis、VictoriaMetrics、开启版本控制的 MinIO、真实 Celery worker 和 beat，不使用 mock。

| 编号 | 场景 | 通过标准 |
|---|---|---|
| V1 | 真实指标触发告警，按 1 分钟调度连续扫描 | 每次扫描一个点；活跃期 `monitor-alert-raw-data` 中没有该告警的快照对象 |
| V2 | 把告警开始时间改到 2 小时前、2 天前后继续扫描 | 按 10 分钟、1 小时留点 |
| V3 | 指标越过更高阈值、再回落 | 当轮立即留点，不等档位 |
| V4 | 指标恢复，等待归档任务 | MinIO 恰好 1 个对象、1 个版本、0 个删除标记；PG 点为 0；接口返回内容与归档前一致 |
| V5 | 页面认领、关闭 | 曲线出现对应标记；关闭后同样归档 |
| V6 | 归档时停掉 MinIO，再恢复 | PG 点不丢，恢复后自动归档成功 |
| V7 | 用旧代码生成老快照，升级后继续告警并结束 | 老点和新点合并成一份，曲线连续 |
| V8 | 1000 条活动告警 | 与旧代码对比单次扫描耗时、SQL 次数和 MinIO 写入次数 |
| V9 | 全新库和已有数据库分别迁移 | 都成功；`makemigrations --check` 无差异 |

### 9.1 验收结果（2026-12-29，隔离环境实测）

V1–V9 全部通过。

- 留点：持续 50 小时、每分钟扫描的告警共 202 点（按旧逻辑约 3000 点），三档间隔分别为 1、10、60 分钟。
- 归档：真实 beat 触发，恢复约 9 分钟后归档，1 个对象、1 个版本、0 个删除标记，PG 点清零，内容前后一致。
- 老快照：120 个老点与新点合并为 127 点，老点一个不少。
- 1000 条活动告警单轮扫描：MinIO 写入 1000 → 0，SQL 约 4009 → 13，耗时约 16～37 秒 → 约 0.2 秒。
- 全量 monitor 测试：与上游同一基线对比，失败集合一致（419 失败、8 错误均为已有问题），没有新增失败。

已知限制（不在本变更范围）：新建告警时事件原始数据仍同步写 MinIO，MinIO 停机期间新告警建不出来。
