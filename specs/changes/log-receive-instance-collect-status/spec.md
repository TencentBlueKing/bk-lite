# 日志接收实例采集状态

Status: implemented

## Problem Statement

交付时打开一条日志接收实例，看不出三件事：配置有没有从 Server 写到节点、节点上对应的采集器进程在不在跑、这条实例有没有日志入库。现有配置状态只说明 Server 侧已经有配置，别人会把它理解成节点上的 Vector 已经应用。

## Solution

在日志接收页点开一条实例，展示配置发布时间、该节点上对应采集器的进程状态、最后一条属于该实例的入库时间。列表不逐行查询最后一条日志。不展示 Vector 已应用或未应用。

## User Stories

1. As a 交付人员, I want to open one log receive instance and see when Server last wrote its node config, so that I can tell whether the config has been published.
2. As a 交付人员, I want that same view to show the collector process status reported by the instance's node, so that I can tell whether the collector is running.
3. As a 交付人员, I want a deleted collector node to be labeled on its own, so that I do not read a missing process as stopped or unknown.
4. As a 交付人员, I want the last ingested log time for this instance only when I open it, so that the instance list does not query the log store row by row.
5. As a 交付人员, I want an access type that does not write this instance's id into logs to say the last log cannot be seen, so that an empty query is not described as no logs.
6. As a 交付人员, I want a Kubernetes receive instance to say publish time and process status do not apply, while the last log is still looked up by instance id, so that a cluster collector is not described as unpublished or node-deleted.
7. As a 日志查看者, I want to open this status when I can already see the instance, so that diagnosis does not require operate permission.

## Implementation Decisions

- 入口是日志接收列表里的实例名称。点名称打开只读抽屉，三行：配置发布时间、采集器进程状态、最后一条入库时间。列表列、列表接口返回和行选择保持不变。
- 新接口挂在现有采集实例集合上，只读，入参只有实例 id。能看见该实例的查看权限即可调用；无权限 403，实例不存在按现有实例接口的缺失语义返回。这是登录后的产品接口，不登记为对外 OpenAPI。
- 响应分成三块，调用方只根据状态渲染文案，不自行推断：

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

- 配置发布时间是 Server 最后一次写入该实例节点配置的时间，取这些配置 `updated_at` 的最大值。日志侧采集配置记录的更新时间不算。没有任何仍存在的节点配置时为 `unpublished`，页面写「未发布」。节点已删除但配置还在时，发布时间照常显示。
- 读取发布时间必须是只返回 id 与时间的窄查询。禁止复用会返回配置正文或环境变量的现有配置读取接口。
- 进程状态只看该实例节点上、名称与该采集方式的采集器相同的那一个采集器。状态码与节点列表一致，包括节点列表会把特定空跑错误显示为正常的规则，以及只有安装记录时显示安装中、未启动、安装失败的规则。上报里和安装记录里都没有这个采集器时为 `unknown`，页面写「未知」。
- `collector_node_removed` 为真时进程状态为 `node_removed`，带上已保存的节点名，页面写「节点已删除」加该名称。此时不再读取节点进程。
- 节点心跳超过现有 60 秒在线窗口时，`reported` 仍保留上次进程状态，并置 `report_stale`。页面在状态后标「上报已过期」。
- 采集方式是 Kubernetes 时，配置发布和进程状态都是 `not_applicable`，页面写「不适用」。即使实例上意外带了节点或配置，也不改这两行。最后一条日志仍按下面的规则查。
- 其他采集方式没有节点、节点记录也不存在、且不是「节点已删除」时，进程状态为 `unknown`。
- 最后一条只在打开这一条时查询一次。查询由服务端用该实例 id 拼出，复用现有 LogsQL 转义，不接受调用方传入的查询语句。时间范围用平台允许的最大查询窗口，默认 30 天。只取该窗口内最大的入库时间，响应和日志都不带日志正文。
- 会把本实例 id 写入日志的采集方式才查询。当前包括 Vector 的 file、docker、kafka_subscribe、kubernetes，Filebeat 的 apache、elasticsearch、mysql、kafka、nginx、mongodb、rabbitmq、redis、postgresql，以及 Winlogbeat 的 winlogbeat、Auditbeat 的 file_integrity、Packetbeat 的 http 和 flows。不在这张表里的采集方式，包括 syslog 和 snmp_trap，`last_log.state` 为 `unsupported`，不访问日志库，页面写「看不了最后一条」。
- 可查询且窗口内没有日志：`empty`，页面写「没有日志」。日志库超时或失败：`unavailable`，页面写「暂时查不到」。失败只由这一处边界记录一条带实例 id、`failed_stage`、`error_type` 的错误，不记录查询结果正文。
- 页面文案走日志模块现有中英文案。进程状态码的中文与节点列表相同：正常、未知、异常、停止、未启动、安装中、安装失败。
- 日志模块通过节点管理的现有调用方式读取节点事实，不直接依赖节点模型。节点侧新增的读取只服务这个状态，不改变现有配置读取的返回。

## Testing Decisions

- 好的测试只看接口响应、页面三行文案和列表响应没有最后一条字段。不断言内部查询次数以外的实现细节；「不访问日志库」和「不读取已删除节点的进程」用替身证明没有发生调用。
- 后端接缝是采集实例状态接口，加上节点侧那条只返回时间和进程事实的读取。先前同类测试是采集实例权限测试和节点配置读取测试。
- 必须覆盖：发布时间取节点配置更新时间而不是日志侧配置记录的更新时间；无节点配置为未发布；多份配置取最晚时间；节点已删除不读进程并返回已存节点名；Kubernetes 前两行为不适用且最后一条仍查询；可查询类型查到时间、查空为没有日志、查询失败为暂时查不到；表外类型不查询日志库；无查看权限 403；列表搜索响应不新增最后一条字段；窄查询的返回里没有配置正文和环境变量。
- 前端接缝是把三块状态渲染成上述中文的纯函数，加上接收页点名称打开抽屉、列表刷新不请求该状态接口。先前同类测试是接收树纯函数测试。
- 验证命令使用仓库现有的 sqlite 单测跑法，只跑本次新增和直接相关的测试。

## Out of Scope

- 不展示 Vector 已应用或未应用，也不读取节点拉取配置的时间。
- 不改 syslog、Trap 的设备身份、来源字段和预置配置。对应事项仍是 p398_1057、p398_1058、p398_1059。
- 不在接收实例列表上增加这三列，也不为列表逐行查询日志库。
- 不把该接口登记为对外 OpenAPI。
- 不补 Kubernetes 集群内容器进程或 DaemonSet 是否已应用。

## Further Notes

- 「没有日志」的含义是平台最大查询窗口内没有，默认窗口 30 天。更早的日志不在本次承诺内。
- 用户确认由本会话负责方案与验收，实现在独立会话完成。Kubernetes 的「不适用」随本次审核确认，不再单独待决。
- 2026-12-07 验收通过。后端 `test_collect_status_facts.py`、`test_collect_instance_collect_status.py`、`test_node_mgmt_forwarding.py` 共 50 项通过。前端接收页测试 3 个文件、6 项通过。本机打开接收页点 `local-nginx`，抽屉为已发布的配置时间、进程「正常」、最后一条入库时间；刷新列表只再请求实例搜索。未提交。
