# 监控链路排查：列表标出卡点，实例页按需排查

Status: implemented

需求：DevOps p398_1110。交互原型：同目录 `interaction-preview.html`。仓库凭据已从节点配置清掉时，采集器步骤直接停住，见下方卡点表。采集间隔对比，以及目标侧的凭据错误、连不上、超时，仍不在本需求里。p398_1099 收进这里。

## Problem Statement

监控从接入到出告警要经过五步：接入、采集器、数据、扫描、通知。用户在实例、策略、告警三个列表里只看到结果，看不出断在哪一步。查原因要分别翻节点管理、时序库、Celery 日志和告警通知记录。

## Solution

三个列表只读取写入时已记下的状态，开销小，也能筛选。重的核对放到实例详情里的「链路排查」页签，用户点了才跑。

每一步统一用一套状态：

| 状态 | 颜色 | 含义 |
|---|---|---|
| `pass` | 绿 | 通过 |
| `warn` | 黄 | 部分异常，后面继续查 |
| `stop` | 红 | 停在这里，后面不再查 |
| `na` / `pending` / `unchecked` | 灰 | 不适用 / 待排查 / 未检查，不算失败 |

## 已核对的事实与由此带来的收窄

- 接入：`Controller.controller()` 在同一个事务里写 `CollectConfig` 和 node_mgmt 配置，失败就整体回滚。所以「预检通过但配置没写到节点、写入超时」不会留下持久状态。接入这一步只判断三件事：
  - 有没有采集配置。
  - 绑定的节点是否已删除，即 `CollectConfig.executor_node_removed`。
  - node_mgmt 侧对应的配置是否缺失。
  手动或派生的实例没有 `CollectConfig`，这一步为 `na`。
- K8s：BK-Lite 拿不到镜像拉取状态。对象类型为 `K8S` 的集群、节点和 Pod 没有 `CollectConfig` 时，接入和采集器仍是 `na`。接入写「采集器装在集群里，不经过节点采集配置」，采集器写「平台看不到集群内采集器是否在跑」。数据这一步只能说明「近 10 分钟无本实例数据」，按顺序核对：先看集群里的采集器是否在运行，再看它能否连上该云区域的 NATS。
- 数据身份：Telegraf 采集模板全部用 `instance_id` 标签写入实例标识。节点 Telegraf 都带全局标签 `agent_id="<node.ip>-<cloud_region>"`。序列上没有配置编号标签。
  - 因此身份核对的做法是：按「这台节点 + 这个插件」查时序库里实际上报了哪些 `instance_id`，再与本实例的标识比对。
  - 不需要到节点上执行。
- 试采：现有 `TelegrafOneShotService` 只接受 `cmdb_*` 配置编号和 `http` 采集，授权签名也只发给 `cmdb.first_collection`。本期不把它推广到监控（见「这次不做」），「试采一次」由上面的时序库核对代替。
- 入组：`PolicyGroupMembership` 是每个实例一行的成员决定，状态有 `member` / `declined` / `skipped` / `failed`。列表上的「未入组」直接读这张表。
- 上报和采集状态：复用 `services/collection_query.py` 的 `query_collection_rows` 和 `_rolled_rows`。
  - 采集失联的定义是「已配置的插件减去已上报的插件」。
  - 10 分钟失联阈值不变。
- 实例详情：`viewModal.tsx` 已有本地页签「监控视图 / 告警列表 / 监控策略」。排查面板作为第四个本地页签「链路排查」加进去。「仪表盘」链接常跳到专业仪表盘，所以不放在那里。

## 一、实例列表

列表位置（yyf，2026-12-02 确认）：三列和「只看有问题」放在集成的接入实例列表 `/monitor/integration/asset`，不放在视图 `/monitor/view`。视图是看指标和仪表盘的资产列表。集成资产页才是接入之后的监控实例，采集模板、采集节点、清配置、改派节点、重新下发都在这一页。

视图列表去掉「上报状态」「采集状态」「卡点」和「只看有问题」，也不再为这三列请求 `chain_status`。告警和策略的深链接仍打开视图上的实例抽屉，并停在「链路排查」。那两处是去看通知或数据，不是去接入列表筛问题。

派生对象不在集成资产页。视图不再标卡点。K8s 派生实例的接入和采集器本来就是 `na`。

数据形状：每个实例一行 `chain_status`，只在列表层计算。

```json
{
  "instance_id": "...",
  "report_status": "normal | lost | null",
  "collect_status": "normal | lost | null",
  "last_sample_at": "ISO8601 | null",
  "lost_plugins": ["插件显示名"],
  "blocker": {"code": "...", "hop": "access|collector|data|scan|ok", "label": "...", "detail": "..."}
}
```

`blocker` 按下表从上往下判定，命中第一条就停：

| code | hop | 列表文案 | 判定 |
|---|---|---|---|
| `access_node_removed` | access | 停在 接入 · 采集节点已删除 | 自动接入实例，任一 `CollectConfig.executor_node_removed=True` |
| `access_config_missing` | access | 停在 接入 · 节点上没有这份配置 | `CollectConfig` 在，但 node_mgmt 的 `CollectorConfiguration` 或 `ChildConfig` 缺失 |
| `collector_node_lost` | collector | 停在 采集器 · 节点失联 | 配置所在节点的心跳超过 node_mgmt 现有离线阈值 |
| `collector_abnormal` | collector | 停在 采集器 · <状态名> | 该节点 Telegraf 采集器的状态码属于 `node_status_filter` 的异常集合 |
| `collector_credential_forbidden` | collector | 停在 采集器 · 没有凭据权限 | 任一采集配置的 `vault_sync_error=forbidden`。口令已从节点配置清掉 |
| `collector_credential_disabled` | collector | 停在 采集器 · 凭据已停用 | 同上，错误码是 `disabled`。同一实例多种码并存时，`forbidden` 优先于 `disabled`，再优先于 `not_found` |
| `collector_credential_not_found` | collector | 停在 采集器 · 凭据找不到 | 同上，错误码是 `not_found` |
| `collector_partial` | data | 采集器部分异常 · N 个插件无上报 | 上报为 `normal`，采集为 `lost` |
| `no_data` | data | 无本实例数据 · 点排查看原因 | 上报为 `lost`，或从未上报 |
| `not_in_group` | scan | 未入组（加入失败时为：未入组 · 加入失败） | 没有成员决定，或 `state != member` |
| `ok` | ok | 采集正常 | 以上都不命中 |

集成资产页的列：

- 保留已有的「采集模板」「采集节点」。它们按插件展示，不换成这三列。
- 「卡点」放在「操作」左边。模板与采集节点按内容收窄，多出来的宽度留给名称。
- 不上报、不采集两列。集成模板的颜色已经按插件表示正常或失联，悬停有上次上报时间。多个插件有的上报有的没有时，卡点显示「部分无上报」。
- 「卡点」显示短状态，不显示「点排查看原因」这类说明。对应关系：无数据、未入组、加入失败、节点已删除、配置缺失、节点失联、采集器异常、没有凭据权限、凭据已停用、凭据找不到、部分无上报、采集正常。
- 「采集正常」是纯文字。其余短状态可以点，在当前页打开只含排查的抽屉，标题是实例名。不打开带监控视图、告警、策略的实例详情，也不跳到 `/monitor/view`。
- 「仅卡点」放在「卡点」列表头，选项是「全部」和「仅卡点」。不放在工具栏开关上。

视图上的「最近样本时间」列保持原样，不因为这次调整增删。

接口：

- `POST /monitor/api/monitor_instance/{monitor_object_id}/chain_status/`
  - 请求体是当前页的 `instance_ids`，最多 200 个。
  - 前端按现有 `display_metrics` 的方式异步加载，不阻塞列表首屏。
  - 数据库查询按页批量做，不按实例循环。
  - 时序库只查当前页，沿用 collection_query 的截止时间。超时时这几列显示「—」，不报错。
- 「只看有问题」走集成资产列表已有的 `list_by_primary_object`，请求体带 `chain_problem=1`。
  - 过滤加在 `InstanceSearch.get_objs_v2` 里，位于名称搜索和可升级过滤之后、分页之前。
  - 复用 `restrict_queryset_to_chain_problems`。它先数授权范围内、已被名称和可升级条件收窄的实例；超过 `INSTANCE_LIST_MAX`（500）时返回原来的错误，不截断，也不查时序库。
  - 视图那条列表不再传这个参数。已有的视图过滤可以留着，前端不再调用。
- `chain_status` 仍只查当前页，在列表返回后另发请求，不挡住资产列表首屏。按 `instance_id` 合并，不覆盖行本身的 `id`。
- 权限与现有集成资产列表一致：用 `list_by_primary_object` 已经按团队范围收窄的 queryset。

## 二、实例详情「链路排查」页签

数据形状：

```json
{
  "instance_id": "...",
  "diagnosed_at": "ISO8601 | null",
  "data_cached_at": "ISO8601 | null",
  "hops": [
    {"key": "access|collector|data|scan|notice", "state": "pass|warn|stop|na|pending|unchecked",
     "summary": "一句结论", "reason": "原因",
     "next_step": "只有一条建议时等于这一句，多条时为空",
     "advice_kind": "action|check|wait|空", "advice_items": ["最多三条"], "evidence": {}}
  ]
}
```

- 打开页签：`GET .../monitor_instance/{id}/chain/`。
  - 接入、采集器两步立即填好，与列表的判定一致。
  - 数据、扫描、通知三步为 `pending`。
- 点「排查」：`POST .../monitor_instance/{id}/chain/diagnose/`。
  - 接入或采集器为 `stop` 时按钮置灰，后面三步为 `unchecked`。
  - 数据为 `stop` 时，扫描和通知为 `unchecked`，不再查询。`warn` 仍继续查扫描和通知。
- 建议分三种，写在 `advice_kind` 和 `advice_items`（yyf，2026-12-08）。只有一条时 `next_step` 仍是这一句；多条时 `next_step` 为空。建议是文字，不从这里跳去节点日志。
  - `action`（先做）一句：节点已删除、配置缺失、节点失联、采集器异常、停止、未启动、安装失败，以及其余采集器状态。身份不一致也是先做：把采集配置里的实例标识改成和上报一致。没有策略覆盖写成「把实例加入已有策略组，或新建一条覆盖它的策略」。
  - `wait`（先等）一句：安装中、时序库暂时不可用、暂时无法核对节点数据、节点数据可能刚恢复。
  - `check`（按顺序核对）两条或三条：采集器未知；近 10 分钟无本实例数据；节点没有插件数据；部分插件无上报。
  - 扫描出现失败、被锁跳过或命中 0 时只给最重的一种，顺序是失败、被锁跳过、命中 0。失败是先做「看该策略最近一次扫描的失败原因」；被锁跳过是先等「等占用的那轮结束」；命中 0 是先做「核对策略实例范围是否包含本实例」。通知渠道的建议仍挂在对应渠道上。
- 排查面板上面是五个环节。通过和不适用在图标下各写一句。停住和部分异常展开成卡片，建议放在浅底条里，标题按类型写成先做、按顺序核对、先等。核对用编号。结论不超过 16 个字时，轨道上这一格显示结论；更长的仍显示状态。待排查和未检查变淡。前面已经停住时，说明改成先处理这一步。
- 数据这一步：
  1. 上报正常、采集正常：`pass`，摘要为「最近样本 HH:MM」。
  2. 采集部分失联：`warn`，列出无上报的插件。按顺序核对：先在 Telegraf 日志里搜这些插件的报错，再核对它们的目标和凭据。
  3. 上报失联、实例有节点：对每个已配置插件（最多 10 个），用插件 `status_query` 的指标名加 `agent_id="<ip>-<region>"` 查近 10 分钟的 `count by (instance_id)`。
     - 节点有该插件数据，但没有本实例标识：`stop`，提示身份不一致。先取最多 5 个不同的上报标识。某个标识等于实例存储键，或等于它第一段拼成的存储键时，写成该实例名称，不借用别的维度去套名称：「节点上报的是 {名称}，本实例是 {名称}」。本实例没有可显示名称时，后半句写成「不是本实例」。这些标识都对不上时，不写存储键或上报原文；本实例有名称就写「节点上报的标识和本实例「{名称}」对不上」，否则写「节点上报的标识和本实例对不上」。先做：把采集配置里的实例标识改成和上报一致。
     - 节点完全没有该插件数据：`stop`，提示「节点 <名称> 近 10 分钟没有该插件数据」。按顺序核对采集器日志、目标是否通、账号和凭据。
  4. 上报失联、实例没有节点：`stop`，提示「近 10 分钟无本实例数据」。对象类型为 `K8S` 时按顺序核对集群采集器是否在运行、能否连上该云区域的 NATS。其他实例按顺序核对推送方是否还在上报，以及实例标识是否一致。
  - 这一步的结果按实例缓存 5 分钟（Django cache），面板上标出缓存时间。
- 扫描这一步：
  - 列出覆盖本实例的已启用策略，包括策略组规则和单策略；可复用「监控策略」页签现有的数据来源。
  - 没有策略覆盖：`stop`，先做「把实例加入已有策略组，或新建一条覆盖它的策略」。
  - 有覆盖：逐条显示策略的 `last_scan_result`（见第三部分）。
    - 有 `failed` / `locked` / `zero_hit`：`warn`，并附原因。建议只取最重的一种。
    - 否则：`pass`。
  - 不缓存，直接查数据库。
- 通知这一步：
  - 取本实例近 24 小时的告警，最多 20 条，汇总 `notice_state`，逐渠道列出结果（见第四部分）。
  - 没有告警：`na`，提示「近 24 小时无告警」。
  - 不缓存。
- 深链接：从策略或告警进入时，跳到 `/monitor/view?...&chain_instance=<id>&chain_hop=scan|notice&policy_id=<id>|alert_id=<id>`。
  - 列表自动打开该实例的详情，并切到「链路排查」页签。
  - 先展示来源那一步，内容来自同一份策略扫描记录或告警通知记录。因为数据源相同，排查前后结论一致。

## 三、策略列表

数据形状：`MonitorPolicy` 新增三个字段，用一个迁移加入。

- `last_scan_result`：CharField，可为空，建索引。取值：
  - `ok`：扫成，且有告警事件。
  - `below_threshold`：扫成，有命中，但没有过线。
  - `zero_hit`：有覆盖实例，但命中 0。
  - `no_instance`：没有覆盖实例。
  - `failed`：失败。
  - `locked`：被锁跳过。
- `last_scan_at`：DateTime，可为空。
- `last_scan_detail`：JSON，默认 `{}`。内容是：

```json
{"stage": "pre_check|query|detect|persist|notify", "error_type": "TimeoutError",
 "reason_code": "query_timeout", "covered": 12, "hit": 0, "new_alerts": 0,
 "locked_since": "ISO8601", "locked_rounds": 3, "window_end": "ISO8601"}
```

只保留最近一次。不存异常原文、查询语句或响应正文。

写入点：

- 成功：在 `_run_scan_and_record_success` 推进 `last_run_time` 的同一次 UPDATE 里一起写，不新增写入次数。
- 回补：回补多个窗口时，只记最后一个窗口的结果。
- 无实例：`_pre_check` 遇到无实例并推进 `last_run_time` 时，写 `no_instance`。
- 失败：在 `scan_policy_task` 持有 traceback 的那一个异常边界写 `failed`。
  - 阶段来自 scanner 的 `_execute_step` 步骤名。
  - 日志遵守 backend-engineering §8。
- 被锁：子类化 `celery_singleton.Singleton`，覆盖 `on_duplicate`。
  - 用条件 UPDATE 写 `locked`，`locked_rounds` 加一；第一次被锁时记 `locked_since`。
  - 下一次扫成后清空这两个值。

前端：单策略列表（`event/strategy/page.tsx`）和策略组规则视图（`event/policy-group/policyGroupRuleView.tsx`）都要改。

- 新增「最近扫描」列，显示结果、时间和覆盖/命中/新告警三个数。
- 单策略列表的「执行时间」改名「上次扫成至」，取值仍是 `last_run_time`。
- 点击「最近扫描」打开抽屉，内容是结论、阶段、原因和下一步。
  - 结果为 `failed` 或 `zero_hit` 时，由 `GET .../monitor_policy/{id}/scan_instances/` 列出覆盖的实例，最多 50 个外加总数。每个实例带卡点，点击按深链接跳到实例页的数据那一步。
- 「只看异常」筛选：`last_scan_result__in=[failed, locked, zero_hit, no_instance]`。

## 四、告警列表

数据形状：`MonitorAlert` 新增 `notice_state` 字段，CharField，可为空，建索引。

- `all_success`：全部成功 n/n，绿。
- `partial_failed`：失败数/总数 · 失败渠道，黄。
- `all_failed`：全部失败 n/n，红。
- `disabled`：未开通知，灰。
- `pending`：待发送，灰。

序列化器返回 `notice_result`：

```json
{"state": "...", "total": 3, "failed": 1, "failed_channels": ["企业微信"],
 "channels": [{"channel_id": 1, "name": "...", "type": "...", "status": "success|failed|retrying|pending",
   "retrying": true, "attempts": 2, "message": "...", "next_step": "..."}]}
```

- 列表接口只返回汇总字段，`channels` 只在详情里返回。
- 每个渠道取最后一次投递结果。
- 告警中心渠道要合并两套记录：
  - 有 `MonitorAlertCenterDelivery`（outbox）时以它为准。
  - 否则用 legacy 的 `alert_center_notified` 和 `alert_center_retry_count`。
  - 未达到最大次数时为 `retrying`，下一步写「等待自动重试」。
- 其他渠道不会自动重试，下一步写要改的配置，例如渠道配置、接收人。
- 写入点：
  - `_persist_notice_logs`。
  - 告警中心 outbox 状态变更。
  - legacy 重试任务更新时。
  三处都重算 `notice_state`。
- 存量告警的 `notice_state` 为空。展示时由序列化器从 `notice_logs` 现算，但不参与筛选。不做存量回填。

前端（`event/alert/page.tsx`）：

- 「通知」拆成「通知设置」和「通知结果」两列。
- 点资产名按深链接进入实例页的通知那一步。
- 告警详情里逐渠道列出结果。
- 新增「只看通知失败」筛选：`notice_state__in=[partial_failed, all_failed]`。

## 这次不做

- 全链路追踪页。
- 在列表里实时算重查询。
- 修改 10 分钟失联规则。
- 修改通知投递和重试逻辑。
- 把 `TelegrafOneShotService` 推广到监控做真正的试采：这需要改主机执行边界、授权和安全评审，另开需求。
- K8s 镜像拉取状态。
- 扫描历史。
- 存量告警回填。

## 测试与验收

后端（sqlite，`--no-cov`）：

- `blocker` 判定表的每一行，以及优先级。
- `chain_status` 只查当前页；时序库超时降级；`chain_problem` 超过上限时报错。
- 数据这一步三种结论的 PromQL 选择器，必须带 `agent_id`。5 分钟缓存命中。
- 扫描结果在成功、回补、无实例、失败、被锁五条路径下的写入。被锁时 `locked_rounds` 递增，扫成后清空。失败时只有一个 traceback 所有者，敏感哨兵不泄露。
- `notice_state` 在三个写入点的重算；outbox 与 legacy 合并；未开通知。
- 新接口按双租户和实例权限做隔离测试。

前端：`pnpm lint`、`pnpm type-check`，以及相关 `pnpm test:*`。

本机全链路验证：先 `make -C deploy/local dev-up`，再起 `dev-server`、`dev-nats`、`dev-celery` 和 `dev-celery-beat`。在浏览器里核对：

1. 集成资产页的正常实例：卡点显示「采集正常」，点开后排查，五步全绿或为 `na`。视图列表不再出现这三列和「只看有问题」。
2. 采集节点被删或配置缺失：显示「停在 接入」，排查按钮置灰。
3. 停掉节点采集器或让心跳过期：显示「停在 采集器」。
4. 实例标识写错：「无本实例数据」，排查后提示身份不一致。结论里写实例名称，不写存储键或上报原文。
5. 实例未入组：显示「未入组」，扫描这一步提示没有策略覆盖。
6. 策略在扫描中途失败：显示失败、阶段和原因；「只看异常」能筛出来。
7. 策略命中 0：抽屉里列出实例，点击能跳到实例页的数据那一步。
8. 并发触发同一个策略：显示被锁跳过，并带「已连续跳过 N 轮」。
9. 通知渠道配置错误：显示「通知结果 1/2 · 渠道名」；「只看通知失败」能筛出来；点资产名能跳到实例页的通知那一步。
10. 关闭通知：显示「未开通知」。
11. 集成资产页「只看有问题」在授权范围超过 500 时提示缩小范围。
12. 打开集成资产页没有明显变慢：列表先返回，卡点列随后填上。视图列表不再多一次 `chain_status` 请求。

## 实现记录（2026-12-02）

代码在工作区，未提交。本机验证造数已删除。相对本文的偏离：

- 单实例链路接口不用路径里的实例 id。实例 id 含括号和点，GET/POST 用 `monitor_object_id` 加 query/body 的 `instance_id`。
- 告警筛选的查询参数是 `notice_state_in`，与现有 `status_in` 一致。
- 采集器没有单独的异常集合。非 0 状态都算异常，严重度顺序是 2、12、3、4、11、10、1。
- 接入或采集器为 stop 时，GET 的后三步保持 `pending`（排查按钮置灰）。`unchecked` 只在 POST 排查时写入。
- 数据步时序库失败记为 `warn`「时序库暂时不可用」，并且不写入 5 分钟缓存。

验收时补的修正：

- 时序库总预算：列表当前页 8 秒，「只看有问题」15 秒，身份核对 10 秒。到点按不可用降级。
- 身份核对查到了本实例标识但上报仍失联时，数据步为 `warn`「上报状态可能刚恢复」。节点上没有数据时，结论里写出插件名。
- 从告警或策略进入时，GET 带 `focus=notice|scan`，用排查同一个函数直接填好来源那一步。
- 通知步只统计开了通知的告警。待发送或等待重试记为 `warn`，不再复用 `pending`（待排查）。
- 策略「最近扫描」与抽屉显示中文结论、阶段、原因、下一步。抽屉里的实例显示实例名，策略实例范围按扫描器同样规则扩展简写标识。
- 列表的卡点请求与指标补齐并行，互不阻塞。深链接实例不在当前页时单独取该实例再打开。

## 已确认（yyf，2026-12-02）

- 「发现」列改名「卡点」。
- 用时序库核对代替试采。
- 扫描只保留最近一次。
- 缓存只覆盖数据这一步。
- 实例列表的三列和「只看有问题」放在集成资产页 `/monitor/integration/asset`。视图列表去掉这些列。点卡点在集成页打开现有排查抽屉。告警和策略的深链接仍进视图上的排查页签。
- 2026-12-03：「只看有问题」改为卡点列头的「全部 / 仅卡点」。列表用短状态。点卡点只打开排查抽屉，不打开实例详情。上报状态和采集状态不单独占列，沿用集成模板上的颜色和悬停说明。
- 2026-12-03：策略列表「上次扫成至」改为「上次完成」，取值仍是 `last_run_time`。最近扫描结果改为「已触发 / 未触发 / 无数据 / 无实例 / 失败 / 被跳过」。数量行改为「实例 · 数据 · 新告警」。已触发表示这轮产生了告警事件；新告警数是新建的告警条数，两者可以一个有、一个是 0。
- 2026-12-08：接入和采集器停住时补一句下一步，面板改成时间线。建议不跳转。
- 2026-12-08：建议分成先做、按顺序核对、先等。原因明确的仍是一句；原因没钉死的最多三条，有先后。多种扫描结果同时出现时只给最重的一种。通知建议仍在渠道行上。
- 2026-12-08：数据停住后不再查扫描和通知。K8s 没有节点采集配置时，接入和采集器改成集群接入的描述；无数据时核对集群采集器和 NATS。
- 2026-12-11：p398_1099 收进本链路。只把仓库凭据下发时已经清掉口令的 `forbidden`、`disabled`、`not_found` 放进采集器步骤，下一步是重新绑定凭据并下发。`apply_failed` 和手填凭据不改变卡点。不比较采集间隔，也不从采集结果猜测凭据错误、连不上或超时。
- 2026-12-11：排查结论、通知条目和扫描抽屉面向用户的文字写名称，不写实例存储键、上报标识、告警编号或策略编号。深链接仍用这些编号定位，不展示。
