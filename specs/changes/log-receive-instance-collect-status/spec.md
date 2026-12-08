# 日志接收实例采集状态

Status: implemented

## Problem Statement

日志接收列表上看不出三件事：配置有没有从 Server 写到节点、节点上对应的采集器进程在不在跑、这条实例有没有日志入库。打开一条才能看到这三项，交付要逐条点开。现有配置状态只说明 Server 侧已经有配置，别人会把它理解成节点上的 Vector 已经应用。

## Solution

在日志接收列表的当前页展示配置发布时间、采集器进程状态和最后一条入库时间。进程状态并进采集器列。点名称仍打开只读抽屉，三行与列表同一套文案规则。不展示 Vector 已应用或未应用。

## User Stories

1. As a 交付人员, I want the receive list to show when Server last wrote each instance's node config, so that I can see unpublished configs without opening every row.
2. As a 交付人员, I want the collector column to include that node's collector process status, so that the status sits with the collector it describes.
3. As a 交付人员, I want a deleted collector node to stay labeled on the node column, so that the collector column does not repeat the same label.
4. As a 交付人员, I want the last ingested log time on the current page, so that I can scan this page without a log query per row or for the whole collection.
5. As a 交付人员, I want an access type that does not write this instance's id into logs to say the last log cannot be seen, so that an empty query is not described as no logs.
6. As a 交付人员, I want a Kubernetes receive instance to say publish time and process status do not apply, while the last log is still looked up by instance id, so that a cluster collector is not described as unpublished or node-deleted.
7. As a 日志查看者, I want to see this status when I can already see the instance, so that diagnosis does not require operate permission.
8. As a 交付人员, I want the name to still open the three-line drawer, so that I can read the same facts together.

## Implementation Decisions

- 接收列表列顺序是名称、采集节点、采集方法、采集器、配置发布时间、最后入库时间、所属组织、操作。采集器列用节点列表控制器同一种标签：文字是采集器名，颜色表示进程状态，悬停看到状态文案。颜色与节点列表的采集器状态一致。
- 点名称仍打开只读抽屉，三行是配置发布时间、采集器进程状态、最后一条入库时间。抽屉继续用打开这一条时的单实例读取。
- 列表在实例搜索成功后，用当前页的实例 id 再请求一次批量状态。搜索、翻页和定时刷新都是这样，不按行请求。实例搜索响应不增加这三项。`page_size` 为全部或最多 500 的搜索不查最后一条。
- 接收列表分页器默认可改每页条数，默认 20，最大 100。批量状态只接受当前页已经过查看权限过滤的实例 id，最多 100 个。超过 100 个不查询日志库。无查看权限 403，实例不存在按现有实例接口的缺失语义返回。这是登录后的产品接口，不登记为对外 OpenAPI。
- 单实例响应与批量里的每一项都分成三块，调用方只根据状态渲染文案，不自行推断：

```text
config_publish.state: published | unpublished | not_applicable
config_publish.published_at: 时间或空

collector_process.state: reported | node_removed | not_applicable | unknown
collector_process.status: 节点列表同口径的状态码或空
collector_process.report_stale: 布尔
collector_process.removed_node_name: 字符串

last_log.state: found | empty | unsupported | unavailable
last_log.ingested_at: 时间或空
```

- 配置发布时间是 Server 最后一次写入该实例节点配置的时间，取这些配置 `updated_at` 的最大值。日志侧采集配置记录的更新时间不算。没有任何仍存在的节点配置时为 `unpublished`，页面写「未发布」。节点已删除但配置还在时，发布时间照常显示。当前页的发布时间一次按配置 id 批量读取。
- 读取发布时间必须是只返回 id 与时间的窄查询。禁止复用会返回配置正文或环境变量的现有配置读取接口。
- 进程状态只看该实例节点上、名称与该采集方式的采集器相同的那一个采集器。同一节点上同一个采集器只有一个进程，当前页里对应的多行显示同一个状态。状态码与节点列表一致，包括节点列表会把特定空跑错误显示为正常的规则，以及只有安装记录时显示安装中、未启动、安装失败的规则。上报里和安装记录里都没有这个采集器时为 `unknown`，页面写「未知」。当前页按节点去重后批量读取，不按行各打一次节点调用。
- 列表上，`collector_node_removed` 为真时采集器列只显示采集器名，不显示进程标签，也不写「节点已删除」。采集节点列继续显示「节点已删除」和已保存的节点名。抽屉里这一行仍写「节点已删除」加该名称。此时不再读取节点进程。
- 节点心跳超过现有 60 秒在线窗口时，`reported` 仍保留上次进程状态，并置 `report_stale`。列表把「上报已过期」放进采集器标签的悬停文案。抽屉在状态后标「上报已过期」。
- 采集方式是 Kubernetes 时，配置发布和进程状态都是 `not_applicable`，页面写「不适用」。即使实例上意外带了节点或配置，也不改这两处。最后一条日志仍按下面的规则查。
- 其他采集方式没有节点、节点记录也不存在、且不是「节点已删除」时，进程状态为 `unknown`。
- 最后一条对当前页里会写入实例 id 的行，按实例各查一次最大入库时间，查询语句与打开单条时相同。不把这一页合成一次按实例分组的聚合。查询由服务端拼出，复用现有 LogsQL 转义，不接受调用方传入的查询语句。时间范围用平台允许的最大查询窗口，默认 30 天。响应和日志都不带日志正文。
- 会把本实例 id 写入日志的采集方式才查询。当前包括 Vector 的 file、docker、kafka_subscribe、kubernetes，Filebeat 的 apache、elasticsearch、mysql、kafka、nginx、mongodb、rabbitmq、redis、postgresql，以及 Winlogbeat 的 winlogbeat、Auditbeat 的 file_integrity、Packetbeat 的 http 和 flows。不在这张表里的采集方式，包括 syslog 和 snmp_trap，`last_log.state` 为 `unsupported`，不进入这次查询，页面写「看不了最后一条」。
- 可查询且窗口内没有日志：`empty`，页面写「没有日志」。这一页的日志查询超时或失败：该页可查询行的 `last_log.state` 为 `unavailable`，页面写「暂时查不到」；同一页的发布时间和进程状态仍然返回。整次批量状态失败时，列表搜索结果保持不变，这三处都写「暂时查不到」，采集器名仍来自搜索结果。失败只由这一处边界记录一条错误，带本页实例 id 的有界列表、`failed_stage`、`error_type`，不记录查询结果正文。
- 页面文案走日志模块现有中英文案。进程状态码的中文与节点列表相同：正常、未知、异常、停止、未启动、安装中、安装失败。
- 日志模块通过节点管理的现有调用方式读取节点事实，不直接依赖节点模型。节点侧新增的读取只服务这个状态，不改变现有配置读取的返回。

## Testing Decisions

- 好的测试只看接口响应、列表三处文案、抽屉三行文案，以及实例搜索响应没有这三项。不断言内部查询次数以外的实现细节；「不访问日志库」「超过一页不查日志库」和「不读取已删除节点的进程」用替身证明没有发生调用。
- 后端接缝是单实例状态接口和当前页批量状态接口，加上节点侧那条只返回时间和进程事实的读取。先前同类测试是采集实例权限测试和节点配置读取测试。
- 必须覆盖：发布时间取节点配置更新时间而不是日志侧配置记录的更新时间；无节点配置为未发布；多份配置取最晚时间；节点已删除不读进程并返回已存节点名；Kubernetes 前两处为不适用且最后一条仍查询；可查询类型查到时间、查空为没有日志、查询失败为暂时查不到且发布时间和进程状态仍在；表外类型不查询日志库；同一页多个可查询实例各查自己的最大入库时间，不发起按实例分组的聚合；超过 100 个实例不查询日志库；无查看权限 403；实例搜索响应不新增这三项；窄查询的返回里没有配置正文和环境变量。
- 前端接缝是把三块状态渲染成上述中文的纯函数，加上接收列表的采集器标签、发布时间列、最后入库时间列。节点已删除的行，采集器列不出现「节点已删除」。列表刷新先搜索再请求一次批量状态，不按行请求。点名称仍打开抽屉。先前同类测试是接收页状态测试。
- 验证命令使用仓库现有的 sqlite 单测跑法，只跑本次新增和直接相关的测试。

## Out of Scope

- 不展示 Vector 已应用或未应用，也不读取节点拉取配置的时间。
- 不改 syslog、Trap 的设备身份、来源字段和预置配置。对应事项仍是 p398_1057、p398_1058、p398_1059。
- 不把这三项写进实例搜索响应，也不为一次取全部或超过当前页上限的搜索查询日志库。
- 不把该接口登记为对外 OpenAPI。
- 不补 Kubernetes 集群内容器进程或 DaemonSet 是否已应用。

## Further Notes

- 「没有日志」的含义是平台最大查询窗口内没有，默认窗口 30 天。更早的日志不在本次承诺内。
- 抽屉单条读取已在 `31270e9fe6` 实现。2026-12-07 用户确认改为当前页列表展示。
- 2026-12-07 列表验收：后端 `test_collect_status_facts.py`、`test_collect_instance_collect_status.py`、`test_node_mgmt_forwarding.py` 共 57 项通过。前端接收页测试 3 个文件、8 项通过。本机日志接收列表四行均带配置发布时间、采集器旁的「正常」和最后入库时间；点 `local-nginx` 抽屉与该行一致（发布时间 2026-12-04 10:36:27，进程正常，最后入库 2026-12-04 10:36:57）。为加载新的节点读取，已重启本机 NATS listener。
