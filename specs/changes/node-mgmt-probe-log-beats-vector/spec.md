# 采集器抽屉日志扩展到 Beats、Vector 和两个 Executor

Status: implemented（2026-12-03）

## Problem Statement

采集器抽屉的「日志」原先只认 Telegraf。Filebeat、Auditbeat、Packetbeat、Winlogbeat、Vector、Ansible-Executor、NATS-Executor、OTel-Collector 和 Snmptrapd 也要能看到最近的错误和警告。这些探针异常时，运维同样不能登录主机，也看不到重复出现的失败原因。

## Solution

沿用现有抽屉、时间窗、合并、权限和执行器读取。按日志家族增加行规则：四个 Beats 用同一套，Vector 用 sidecar stderr，Ansible-Executor 用它自己的 Python 日志，NATS-Executor 用它自己写到标准输出的 slog，OTel-Collector 用 otelcol 默认写到 stderr 的 zap 文本，Snmptrapd 用 net-snmp 写到标准输出的无时间戳行。其他探针继续显示暂不支持，并且不发请求。

## User Stories

1. As a 节点管理员, I want 在这些探针的日志页签看到最近的错误和警告, so that 排障方式和 Telegraf 一样。
2. As a 节点管理员, I want 进程没起来时的启动失败也能出现在列表里, so that 不必只靠心跳那一句。
3. As a 节点管理员, I want 同一条警告合并成一条并保留次数和首末时间, so that 反复打印的警告不会刷屏。
4. As a 节点管理员, I want INFO 和调试日志不出现, so that 正常运行记录不会把错误淹没。
5. As a 没有这台节点权限的用户, I want 这些探针的日志同样读不到, so that 扩大采集器范围不会放宽可见范围。

## Implementation Decisions

- 页面、接口、权限、分钟数、合并上限、脱敏、缓存和失败状态都沿用 Telegraf 日志。采集器名允许 `Telegraf`、`Filebeat`、`Auditbeat`、`Packetbeat`、`Winlogbeat`、`Vector`、`Ansible-Executor`、`NATS-Executor`、`OTel-Collector`、`Snmptrapd`。其他名字仍在页面本地显示暂不支持，不发请求。
- 请求仍只带采集器名、服务端解析出的配置 ID 和分钟数。目录仍编译进执行器，不接受页面或配置文件里的路径。不扫描整个日志根目录。
- 四个 Beats 的运行日志不在 sidecar 的 `_stderr` 里。目录按产品模板编译进执行器，不跟 sidecar 的 `log_path` 走。Linux 是 `/opt/fusion-collectors/log/{小写名}`。Windows 是 `C:\fusion-collectors\log\{小写名}`。sidecar 自己的 stderr 和 stdout 在 Windows 上仍是 `C:\fusion-collectors\logs`，Beats 的 ndjson 不读这个目录。执行器只读该子目录里的普通文件，文件名是 `{小写名}-YYYYMMDD.ndjson` 或轮转后的 `{小写名}-YYYYMMDD-{序号}.ndjson`，跳过符号链接和其他文件。取修改时间最新的一份作为当前文件，再取次新的一份作为轮转文件。每份仍从末尾最多读 256KiB，不是从文件开头读时丢掉第一行。
- Beats 的 ndjson 一行一个对象。键是扁平字符串：`log.level`、`@timestamp`、`log.logger`、`message`、`service.name`。保留 `log.level` 为 `error` 或 `warn` 的行，分别对应 `E` 和 `W`。时间用 `@timestamp`，格式是 zap 的 ISO8601：`2006-01-02T15:04:05.000Z0700`。UTC 写成 `Z`，其他时区写成 `+0800` 这种不带冒号的偏移，毫秒固定 3 位。解析要接受这两种，再套用时间窗。插件名用 `log.logger`，没有时用 `service.name`，再没有时用 `agent`。正文用 `message`。`info` 和其他级别丢弃。打不开或不是这一行完整 JSON 的行丢弃。
- Beats 在日志器起来之前，失败会写进 sidecar 的 `_stderr`，本机实测是没有时间戳的 `Exiting:` 行。每个配置 ID 仍读当前 stderr 和最新一份轮转 stderr，但只采纳以 `Exiting:` 开头的行，级别为 `E`，插件名为 `agent`。这种行没有事件时间，不受分钟窗限制，每次读取都显示；首末时间都用本次 `read_at`。它参与合并。日志器已经起来时，同一句还会在 ndjson 里成为一条带时间的 `error`，两条都保留。
- 多个配置 ID 共用同一份 Beats ndjson。ndjson 子目录只读一次，不按配置 ID 重复读。stderr 仍按配置 ID 读。配置 ID 超过 5 个时整次 `read_failed`，与 Telegraf 相同。
- Vector 的运行日志写在 sidecar stderr。文本行是「UTC 时间、5 字符宽的大写级别、tracing target、冒号、正文」。时间固定为 `2026-12-02T10:20:51.317740Z` 这种 6 位小数且字面量 `Z` 的 UTC。只保留级别 `ERROR` 和 `WARN`，对应 `E` 和 `W`，并套用时间窗。插件名是正文前的那个 target；span 会在它前面再写 `名字:`，不要把 span 名当成插件。正文里的换行会使后面的行没有时间戳，那些行丢弃。sidecar 把 stderr 写进文件，按无颜色的文本解析。文件选择与 Telegraf 相同：当前 `_stderr` 加最新一份轮转文件。不另读 Vector 自己的日志目录。
- Ansible-Executor 的运行日志由进程内的 Python logging 写到 stderr。行首时间是 `2006-01-02 15:04:05,000`，没有时区，毫秒前是逗号；后面是级别和 `[ansible-executor]`，再是正文。按执行器所在机器的本地时区解析，再套用时间窗。`WARNING` 对应 `W`，`ERROR` 和 `CRITICAL` 对应 `E`。插件名固定为 `ansible-executor`。紧跟在一条已保留日志后面的、没有时间戳的行并进该条正文，直到下一条带时间的日志；合并后再按 1KB 截断。`INFO` 和 `DEBUG` 丢弃，它们后面的无时间戳行也丢弃。
- Ansible-Executor 在日志器起来之前崩溃时，stderr 是没有时间戳的 Python traceback，末尾有 PyInstaller 的 `Failed to execute script`。这时只产生一条 `E`，插件名为 `ansible-executor`，正文取最后一条异常和这行 PyInstaller 错误。处理方式与 `Exiting:` 相同：不受分钟窗限制，首末时间用 `read_at`。
- NATS-Executor 的运行日志用 slog 默认文本写到标准输出，不写 stderr。只读该配置的 `_stdout` 当前文件和最新一份轮转文件，不读其他采集器的 stdout。`time=` 是带时区的 RFC3339，可以有小数秒。`level=WARN` 对应 `W`，`level=ERROR` 对应 `E`。正文取 `msg=` 的值，有引号时去掉引号并还原转义。`INFO` 和 `DEBUG` 丢弃。插件名固定为 `nats-executor`。stderr 里从 `panic:` 开始的文本连同后面的栈合成一条 `E`，处理方式与 `Exiting:` 相同。
- OTel-Collector 的运行日志是节点包 `bklite-otelcol`（otelcol 0.153.0）的默认日志，写到 sidecar stderr，文件选择与 Telegraf 相同。一行是制表符分隔的「时间、小写级别、调用位置、正文」，正文后可以再跟一个 JSON 对象。时间与 Beats 相同，是 `2006-01-02T15:04:05.000Z0700`。`warn` 对应 `W`，`error`、`dpanic`、`panic`、`fatal` 对应 `E`，并套用时间窗。`info` 和 `debug` 丢弃，包括导出重试和健康检查打出的整份配置。插件名优先取 JSON 的 `otelcol.component.id`，否则取 `id`，再否则取调用位置里 `/` 之前、去掉 `@版本` 的那段，都没有时用 `otelcol`。正文用日志正文；JSON 里的 `error` 字符串还不在正文里时，追加在后面。不把整段 JSON 放进正文。没有时间戳的续行丢弃。
- Snmptrapd 由采集器参数 `-Lo` 把 net-snmp 日志写到标准输出。只读该配置的 `_stdout` 当前文件和最新一份轮转文件，不读 trap 转发内容，也不读其他采集器的 stdout。这些行没有时间和级别词。以 `Warning:` 开头的是 `W`。以 `MIB search path:` 开头、包含 `Cannot find module (`、包含 `couldn't open `、或包含 `: At line ` 的是 `E`。`NET-SNMP version`、`Stopping snmptrapd`、`Created directory:` 丢弃。插件名固定为 `snmptrapd`。这些行按无时间戳的启动失败处理：不受分钟窗限制，首末时间用 `read_at`。
- 合并键、50 组上限、正文 1KB 和脱敏不变。带时间戳的行先决定覆盖范围：Beats 用当前 ndjson，没有 ndjson 时用当前 stderr；Vector、Ansible-Executor 和 OTel-Collector 用当前 stderr；NATS-Executor 用当前 stdout。这些行可以是任意级别。Snmptrapd 的行没有时间戳，不参与覆盖范围。没有任何带时间戳的行时，`covered_from` 取 `read_at`。若返回的分组全部是无时间戳的启动失败，`covered_from` 改取 `window_start`。页面仍只比较 `covered_from` 是否晚于 `window_start`，因此这种情况下不提示「只覆盖某时刻之后」。有带时间的错误或警告时，覆盖范围仍由那些带时间戳的行决定。
- 该家族应读的文件都不存在时返回 `no_file`。文件存在但没有错误或警告时，状态仍是 `ready`，页面显示这段时间没有错误或警告。

## Testing Decisions

- 测外部行为：给定文件内容，返回的分组、级别、插件名、次数、截断和 `covered_from` 符合上面的规则。不测内部函数怎么拆行。
- 执行器测试沿用现有探针日志测试。Beats 的 error 和 warn 被保留，info 被丢弃；`@timestamp` 的 `Z` 和 `+0800` 都能进时间窗；目录里不是 `{名}-日期.ndjson` 的较新文件不被读取。`Exiting:`、Ansible 的无时间戳崩溃和 NATS 的 panic 都进入分组，早于时间窗也仍然返回。只有这些分组时 `covered_from` 等于 `window_start`；同时还有带时间的错误时，`covered_from` 仍来自带时间戳的行。Vector 的 ERROR 和 WARN 被保留，INFO 被丢弃；带 span 前缀时插件名仍是 target。Ansible 的 WARNING 和 ERROR 按 `2006-01-02 15:04:05,000` 的本地时间进入时间窗，紧随的 traceback 并进同一条。NATS 只从自己的 stdout 取 WARN 和 ERROR，`msg` 的引号不留在正文里。OTel 的 `warn` 和 `error` 被保留，`info` 里的配置 JSON 不进入正文；插件名优先用组件 id，`error` 字符串追加到正文。Snmptrapd 的 MIB 缺失和 `couldn't open` 是 `E`，`Warning:` 是 `W`，版本行丢弃；只有这些行时 `covered_from` 等于 `window_start`。符号链接跳过。非法采集器名被拒绝。
- 服务端测试沿用现有探针日志测试：新采集器名会带上服务端解析出的配置 ID 去请求执行器；其他名字不请求；看不见的节点仍是 404。脱敏哨兵不出现在这些新家族的正文里。
- 页面测试：这九个名字会请求日志，其他名字仍显示暂不支持。`covered_from` 等于 `window_start` 时不出现「只覆盖」。

## Out of Scope

- 各类 Exporter。
- 跟着采集器配置里的 `logging.files.path` 去读用户改过的目录。
- 修改这些探针的日志配置或日志库。
- 读取 Telegraf、Beats、Vector、Ansible-Executor、OTel-Collector 的 stdout。Snmptrapd 和 NATS-Executor 以外的采集器也不读 stdout。
- 宿主机 shell、任意路径、下载、检索、实时滚动、作业中心代读。
- 自定义安装目录。

## Verification

2026-12-03 本机执行，均通过：

- `cd agents/nats-executor && GOTOOLCHAIN=go1.26.10 go test ./local -count=1 -run 'TestReadProbeLog'` → `ok nats-executor/local 0.798s`
- `cd server && INSTALL_APPS=system_mgmt,console_mgmt,node_mgmt,monitor,log,apm,alerts,rum,cmdb DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/node_mgmt/tests/test_probe_log.py --no-cov -q` → `15 passed in 36.80s`
- `cd web && pnpm exec vitest run src/app/node-manager/components/probe-error-log/__tests__/ProbeLogPanel.test.tsx` → `Test Files 1 passed`，`Tests 10 passed`

2026-12-04 把 OTel-Collector 和 Snmptrapd 纳入后，同一组命令再次通过：Go `ok nats-executor/local`，服务端 `15 passed`，页面 `10 passed`。本机 fusion-collector 抽屉在 60 分钟窗口里读到了这两个家族的真实日志。Winlogbeat 只有 Windows 包，这台 Linux 节点没有绑定。

## Further Notes

- 版本以 fusion-collector 镜像里的二进制为准，仓库文本没有写死探针版本。Linux 上 `filebeat`、`auditbeat`、`packetbeat version` 都是 9.1.5，日志库是 `elastic-agent-libs v0.24.0`。同一镜像里的 Windows `filebeat.exe`、`auditbeat.exe`、`packetbeat.exe` 是 devel 构建，日志库是 `v0.26.2`；`winlogbeat.exe` 的日志库是 `v0.40.0`。这三版 `logp/encoding.go` 的字段相同，轮转文件都是 `.ndjson` 加 `YYYYMMDD`。字段来自 `ecszap`：`@timestamp`、`log.level`、`log.logger`、`message`，另外写入 `service.name`。`libbeat/cmd/instance/beat.go` 在失败时同时写 `logp.Critical("Exiting: %v")` 和 stderr 的 `Exiting: %v\n`；日志器已经起来时，ndjson 里也会有一条带时间的 `error`。
- Linux `vector --version` 是 `0.34.0`，提交 `c909b66`，即 tag `v0.34.0`。Windows `vector.exe` 内嵌 `0.55.0`，提交 `cf8de83`，即 tag `v0.55.0`。两者都用 `tracing_subscriber::fmt` 的默认文本格式写 stderr，分别是 tracing-subscriber 0.3.17 和 0.3.22，时间、级别和 target 的排版相同。日志 DaemonSet 的 `vector:0.39.0-debian` 和 grok 测试的 `timberio/vector:0.48.0-debian` 不是节点探针。
- 149 环境的 Windows 节点 `10.10.41.98` 上，已下发配置里 Filebeat、Packetbeat、Winlogbeat 的 `logging.files.path` 分别是 `C:\fusion-collectors\log\filebeat`、`C:\fusion-collectors\log\packetbeat`、`C:\fusion-collectors\log\winlogbeat`。这台节点没有 Auditbeat。Vector、Telegraf、NATS-Executor 的主配置没有另写日志目录，运行日志仍走 sidecar 文件。
- 本机容器节点上，Filebeat、Auditbeat、Packetbeat 的 ndjson 已能看到 `info`、`warn`、`error`；stderr 里是 `Exiting:`。Vector 的 stderr 里是带时间的 `INFO` 行。Ansible-Executor 的 stderr 里是没有时间戳的 Python traceback。NATS-Executor 的 slog 行在它自己的 stdout 文件里。Winlogbeat 只有 Windows 包，本机没有文件。大版本升级后要按新 tag 再对一次日志库。
- 决策记忆：`docs/design/product-decisions/node-mgmt-probe-error-log.md`。
