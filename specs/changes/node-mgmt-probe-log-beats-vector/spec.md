# 采集器抽屉日志扩展到 Beats 和 Vector

Status: ready

## Problem Statement

采集器抽屉的「日志」目前只认 Telegraf。Filebeat、Auditbeat、Packetbeat、Winlogbeat 和 Vector 仍显示暂不支持。这些探针异常时，运维同样不能登录主机，也看不到重复出现的失败原因。

## Solution

沿用现有抽屉、时间窗、合并、权限和执行器读取。按日志家族增加行规则：四个 Beats 用同一套规则，Vector 用另一套。其他探针继续显示暂不支持，并且不发请求。

## User Stories

1. As a 节点管理员, I want 在 Filebeat、Auditbeat、Packetbeat、Winlogbeat 或 Vector 的日志页签看到最近的错误和警告, so that 排障方式和 Telegraf 一样。
2. As a 节点管理员, I want Beats 启动即退出的 `Exiting:` 也能出现在列表里, so that 配置没写完、进程没起来时不必只靠心跳那一句。
3. As a 节点管理员, I want 同一条警告合并成一条并保留次数和首末时间, so that Beats 反复打印的 seccomp 之类警告不会刷屏。
4. As a 节点管理员, I want INFO 和调试日志不出现, so that Vector 和 Beats 的正常运行记录不会把错误淹没。
5. As a 没有这台节点权限的用户, I want 这些探针的日志同样读不到, so that 扩大采集器范围不会放宽可见范围。

## Implementation Decisions

- 页面、接口、权限、分钟数、合并上限、脱敏、缓存和失败状态都沿用 Telegraf 日志。采集器名允许 `Telegraf`、`Filebeat`、`Auditbeat`、`Packetbeat`、`Winlogbeat`、`Vector`。其他名字仍在页面本地显示暂不支持，不发请求。
- 请求仍只带采集器名、服务端解析出的配置 ID 和分钟数。目录仍编译进执行器，不接受页面或配置文件里的路径。
- 四个 Beats 的运行日志不在 sidecar 的 `_stderr` 里。产品模板把 `logging.to_files` 指到默认日志根目录下、以采集器小写名命名的子目录，文件是按天命名的 ndjson。执行器只读该固定子目录里普通文件，跳过符号链接。取修改时间最新的一份作为当前文件，再取次新的一份作为轮转文件。每份仍从末尾最多读 256KiB，不是从文件开头读时丢掉第一行。
- Beats 的 ndjson 一行一个对象。保留 `log.level` 为 `error` 或 `warn` 的行，分别对应 `E` 和 `W`。时间用 `@timestamp`。插件名用 `log.logger`，没有时用 `service.name`，再没有时用 `agent`。正文用 `message`。`info` 和其他级别丢弃。打不开或不是 JSON 的行丢弃。
- Beats 在日志器起来之前，失败会写进 sidecar 的 `_stderr`，本机实测是没有时间戳的 `Exiting:` 行。每个配置 ID 仍读当前 stderr 和最新一份轮转 stderr，但只采纳以 `Exiting:` 开头的行，级别为 `E`，插件名为 `agent`，首末时间都用本次 `read_at`。这种行参与合并，不参与 `covered_from`。
- 多个配置 ID 共用同一份 Beats ndjson。ndjson 子目录只读一次，不按配置 ID 重复读。stderr 仍按配置 ID 读。配置 ID 超过 5 个时整次 `read_failed`，与 Telegraf 相同。
- Vector 的运行日志写在 sidecar stderr，本机实测形如「时间、级别、模块路径、冒号、正文」。只保留 `ERROR` 和 `WARN`，对应 `E` 和 `W`。插件名取冒号前的模块路径。没有时间戳的续行丢弃。文件选择与 Telegraf 相同：当前 `_stderr` 加最新一份轮转文件。不另读 Vector 自己的日志目录。
- 合并键、50 组上限、正文 1KB、`covered_from` 的来源规则不变。Beats 的覆盖范围只由当前 ndjson 决定；没有 ndjson 时，退回当前 stderr 里带时间戳的行，再没有则用 `read_at`。Vector 的覆盖范围只由当前 stderr 决定。
- ndjson 子目录和 stderr 都没有可读文件时返回 `no_file`。文件存在但没有错误或警告时，状态仍是 `ready`，页面显示这段时间没有错误或警告。

## Testing Decisions

- 测外部行为：给定文件内容，返回的分组、级别、插件名、次数、截断和 `covered_from` 符合上面的规则。不测内部函数怎么拆行。
- 执行器测试沿用现有探针日志测试：Beats 的 error 和 warn 被保留，info 被丢弃；`Exiting:` 进入分组且不改写 `covered_from`；Vector 的 ERROR 和 WARN 被保留，INFO 被丢弃；符号链接跳过；非法采集器名被拒绝。
- 服务端测试沿用现有探针日志测试：新采集器名会带上服务端解析出的配置 ID 去请求执行器；其他名字不请求；看不见的节点仍是 404。
- 页面测试：这五个名字会请求日志，其他名字仍显示暂不支持。

## Out of Scope

- OTel-Collector、各类 Exporter、Ansible-Executor、NATS-Executor。
- 跟着采集器配置里的 `logging.files.path` 去读用户改过的目录。
- 修改 Beats 或 Vector 的日志配置，让它们改写 stderr。
- 宿主机 shell、任意路径、stdout、下载、检索、实时滚动、作业中心代读。
- 自定义安装目录。

## Further Notes

- 本机容器节点上，Filebeat、Auditbeat、Packetbeat 的 ndjson 已能看到 `info`、`warn`、`error`；stderr 里是 `Exiting:`。Vector 的 stderr 里是带时间的 `INFO` 行。Winlogbeat 只有 Windows 包，本机没有文件。
- 决策记忆：`docs/design/product-decisions/node-mgmt-probe-error-log.md`。
