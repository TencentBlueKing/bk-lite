# 节点管理采集器抽屉：按探针查看最近错误和警告

Status: implemented（2026-12-02）

## Problem Statement

节点上某个探针异常时，运维要登录主机翻日志才知道原因。节点管理只显示心跳带上来的一句 `message` / `verbose_message`，看不到重复出现的失败原因。探针本身异常时往往无法把日志上报到日志中心，所以只能在节点本机读取。

## Solution

在采集器详情抽屉的「日志」页签展示当前选中探针最近 n 分钟的 `E!` / `W!`。由节点上已经在运行的 NATS Executor 用 Go 标准库读取 sidecar 写下的该探针 stderr，在节点上过滤、合并后回传。服务端校验、脱敏后交给页面。不调用宿主机 shell 或命令，不接受用户传入的路径。

第一期只支持 Telegraf。

## User Stories

1. As a 节点管理员, I want 在采集器抽屉切到「日志」就看到该探针最近的错误和警告, so that 我不用登录主机。
2. As a 节点管理员, I want 相同错误合并成一条并显示次数和首末时间, so that 每 10 秒重复一次的错误不会刷屏，也能看出持续了多久。
3. As a 节点管理员, I want Telegraf 启动失败的错误也能看到, so that 探针起不来时我知道是配置还是依赖的问题。
4. As a 节点管理员, I want 页面说明这次实际覆盖到哪个时间点, so that 探针重启清空日志后，我不会把「没有记录」误当成「没有错误」。
5. As a 节点管理员, I want 节点离线、执行器未运行、执行器未响应、读取超时、没有日志文件分开提示, so that 我知道下一步是检查节点、升级执行器还是重试。
6. As a 没有这台节点权限的用户, I want 读不到它的日志, so that 别的团队的主机日志不会泄露给我。

## Facts

- 节点上运行的是 Graylog `collector-sidecar`（`agents/fusion-collector/misc/linux/sidecar.service`）。1.5.0 源码中，exec 类型探针的 stderr 写到 `{log_path}/{采集器名}-{配置ID}_stderr.log`，stdout 写到同目录的 `_stdout.log`。轮转由 lumberjack 完成，文件名为 `{采集器名}-{配置ID}_stderr-{时间}.log`。
- `log_path`：Linux 和容器节点为 `/opt/fusion-collectors/log`，Windows 为 `c:\fusion-collectors\logs`（`agents/fusion-collector/{misc/linux,misc/windows,agent}/sidecar.yml`）。单文件 10MiB，Linux 保留 10 份，Windows 保留 5 份。
- Sidecar 每次重启探针前会清空 stderr 和 stdout（`os.Truncate`），包括崩溃后的自动重试和配置变更引起的重启。连续 3 次启动失败后停止重启，最后一次的输出留在文件里，并写进心跳的 `verbose_message`。
- Telegraf 的 Linux 和 Windows 包都是 `exec` 类型（`server/apps/node_mgmt/support-files/collectors/Telegraf.json`）。Telegraf 会把标准库日志也转到自己的日志器，行格式为 `RFC3339时间 级别! [插件] 正文`，方括号可能没有，例如 `E! Error loading config files: ...`。时间默认是 UTC，开启 `log_with_timezone` 后会带时区偏移。
- 抽屉中选中的一行对应一个 sidecar 后端，由 `collector_id` 加 `configuration_id` 确定。服务端绑定关系在 `CollectorConfiguration`，配置 ID 是 32 位十六进制 uuid。
- 节点 NATS-Executor 的实例 ID 就是节点 ID，现有订阅为 `local.execute.{node_id}` 等。没有订阅方时，nats-py 立即抛出 `NoRespondersError`，不会等到超时。
- 节点心跳间隔小于 60 秒视为在线。状态中 `natsexecutor*` 且 `status == 0` 视为执行器运行中（`NodeService._nats_executor_online`）。

## Implementation Decisions

### 数据形状

执行器请求，主题为 `local.read_probe_log.{node_id}`，信封与现有 RPC 相同：

```json
{"args": [{"collector": "Telegraf", "configuration_ids": ["<32hex>"], "minutes": 15}], "kwargs": {}}
```

执行器响应：

```json
{
  "success": true,
  "instance_id": "<node_id>",
  "result": {
    "read_at": "2026-12-02T07:40:00Z",
    "window_start": "2026-12-02T07:25:00Z",
    "covered_from": "2026-12-02T07:31:12Z",
    "files": 2,
    "truncated": false,
    "groups": [
      {"level": "E", "plugin": "outputs.nats", "message": "...", "count": 54, "first_at": "...", "last_at": "..."}
    ]
  }
}
```

失败时 `success=false`，`code` 为 `invalid_request`、`no_file`、`read_failed` 之一，`error` 为短文本，不带文件内容。

现有 RPC 客户端在 `success=true` 时只把 `result` 返回给调用方，所以成功时 `result` 必须是上面这个对象，不能再包一层，也不能做成字符串。`success=false` 时默认客户端会抛异常并丢掉 `code`。服务端要读原始响应里的 `code`，按它映射状态，不要从异常文本里猜。

服务端接口：`GET /node_mgmt/api/node/{node_id}/probe_log/?collector_id=telegraf_linux&minutes=15`。

```json
{
  "status": "ready",
  "read_at": "...",
  "window_start": "...",
  "covered_from": "...",
  "truncated": false,
  "groups": []
}
```

`status` 取值见下表。非 `ready` 时只返回 `status`。

| status | 判定 | 是否请求节点 | 页面文案要点 |
|---|---|---|---|
| `unsupported` | 采集器名不在允许名单里。允许名单见 `specs/changes/node-mgmt-probe-log-beats-vector/spec.md` | 否 | 暂不支持该探针 |
| `offline` | 节点心跳超过 60 秒 | 否 | 节点离线，读不到本机日志 |
| `executor_stopped` | 状态中 NATS-Executor 不是运行中 | 否 | 执行器未运行 |
| `not_configured` | 该节点没有绑定此采集器的配置 | 否 | 该探针没有绑定配置 |
| `executor_no_response` | `NoRespondersError` | 已请求 | 执行器未响应：可能还没升级到支持日志读取的版本，或没有连上 NATS |
| `timeout` | 15 秒内未返回 | 已请求 | 读取超时，可重试 |
| `no_file` | 执行器 `no_file` | 已请求 | 还没有该探针的 stderr 文件 |
| `read_failed` | 执行器 `read_failed`，或响应无法解析 | 已请求 | 读取失败 |
| `ready` | 成功；`groups` 可以为空 | 已请求 | 列表；空列表为「这段时间没有错误或警告」 |

### NATS Executor（`agents/nats-executor`）

- 新增订阅 `local.read_probe_log.{instance_id}`，与 `local.execute` 并列，进程启动时一起订阅。
- 请求校验：`collector` 必须为 `Telegraf`；`minutes` 只能是 1 到 60 的整数；`configuration_ids` 为 1 到 5 个，每个匹配 `^[A-Za-z0-9_-]{1,100}$`。请求对象用 `DisallowUnknownFields` 解码，多出字段或校验失败都返回 `invalid_request`。
- 日志目录按 `runtime.GOOS` 取编译进程序的常量，不读请求或环境变量。
- 每个配置 ID 读取 `Telegraf-{id}_stderr.log`，以及同前缀中修改时间最新的一份 `Telegraf-{id}_stderr-*.log`。只读普通文件，用 `Lstat` 跳过符号链接和其他类型。所有配置都没有当前文件时，返回 `no_file`。
- 每份文件从末尾最多读 256KiB；没有从文件开头读时，丢掉第一行（可能只读到半行）。读完立即关闭，Windows 上不要长时间占用句柄，以免妨碍 lumberjack 改名。兼容 `\r\n`。
- 行规则：`^(\S+)\s+([EW])!\s+(?:\[([^\]]+)\]\s*)?(.*)$`，时间按 RFC3339（允许带时区偏移）解析。保留 `window_start <= t <= now + 60s` 的行。没有方括号时插件记为 `agent`。`I!` 和 `D!`、没有时间戳的续行、stdout 一律不返回。
- 在节点上按「级别 + 插件 + 正文」合并，统计时间窗内的全部匹配，不预先截断行数。按 `last_at` 从新到旧取前 50 组，超出时 `truncated=true`。正文超过 1KB 截断并加 `…`。
- `covered_from`：只看当前文件实际读到的部分，取其中最早的时间戳（任何级别都算）与 `window_start` 中较晚的那个。当前文件里没有带时间戳的行时，取 `read_at`。轮转文件中的匹配会计入分组，但不用来声明覆盖范围：重启清空日志后，轮转文件和当前文件之间可能有断档。
- 日志：INFO 只记实例 ID、分钟数、文件数、分组数和耗时；失败记 `error_type`。不记正文、文件内容和路径以外的请求体。

### 服务端（`server/apps/node_mgmt`）

- `NodeViewSet` 新增详情动作 `probe_log`（GET），权限为 `@HasPermission("cloud_region_node-View")`。节点从 `get_catalog_node_queryset(request, get_node_permission(request))` 中查找，不在可见范围内时返回 404，与节点不存在相同。
- `minutes` 不是 1 到 60 的整数，或 `collector_id` 为空、不存在，返回 400。
- 按状态表的顺序判定，前四种不发起 NATS 请求。配置 ID 由服务端从 `CollectorConfiguration.objects.filter(nodes=node, collector_id=collector_id)` 中取，不接受页面传入。一个都没有时返回 `not_configured`。超过 5 个时返回 `read_failed`，不截断后继续读。
- 响应带 `Cache-Control: no-store`。这是实时读取，刷新不能命中缓存。
- `apps/rpc/executor.py` 的 `Executor` 增加 `read_probe_log(collector, configuration_ids, minutes, timeout=15)`，命名空间为 `local.read_probe_log`。
- 异常映射：`NoRespondersError` 对应 `executor_no_response`，`RpcTimeoutError` 对应 `timeout`，执行器的 `no_file` / `read_failed` 原样映射，其他异常对应 `read_failed`。只在这个边界记录一次带 traceback 的 ERROR，带 `node_id`、`failed_stage`、`error_type`。
- 再校验每组：`level` 只能是 `E` / `W`，时间可解析，`count` 为正整数，插件名不超过 128 字符，正文不超过 1KB，最多 50 组。不合格的组直接丢弃。
- 脱敏：正文先过 `sanitize_sensitive_data`，再把 URL 里的 `scheme://用户:密码@` 改成 `scheme://***@`，把 `token` / `secret` / `passwd` / `pwd` 的赋值改成 `***`。这些规则放在本功能内，不改共享的 `apps/rpc/sensitive.py`。
- INFO 只在结束时记一行：节点、采集器、分钟数、`status`、分组数。不记正文。
- 只读，不写操作日志；不进 OpenAPI 网关和作业中心；不改 sidecar 心跳协议。

### 页面（`web/src/app/node-manager`）

- 入口、页签、固定高度和「切换探针时保留当前页签」沿用 `collectorDetail/index.tsx` 中已有的实现。
- `ProbeLogPanel` 改为调用新接口，传入节点 ID、采集器 ID 和名称，以及日志页签是否打开。只在日志页签打开时请求；切换探针、改分钟数、点刷新时重新请求。用请求序号丢弃过期响应，读取中禁用刷新。采集器名不在允许名单里时直接显示 `unsupported`，不请求。允许名单见 `specs/changes/node-mgmt-probe-log-beats-vector/spec.md`。分钟框提交时，大于 60 的整数按 60 请求；小于 1、空或不是整数时保持上一次有效分钟。
- 列表直接渲染服务端返回的 `groups`，前端不再解析日志行。「全部 / 错误 / 警告」只筛选已返回的组。时间用 `convertToLocalizedTime` 显示。
- `covered_from` 晚于 `window_start` 时提示：「只覆盖 HH:mm 之后。探针重启过，或日志较多没有读完。」`truncated` 时提示：「只列出最近 50 种」。
- 卡片里写死的中文移到 `locales/{zh,en}.json`。去掉原型说明 `probeLogPrototype`。原型的解析工具 `probeErrorLog.ts`、示例日志 `probeErrorLog.sample.ts` 及其测试删除，Storybook 改用固定的分组数据展示各状态。

## Testing Decisions

- 执行器（Go）：行规则（有无方括号、带时区偏移、`\r\n`、续行）；时间窗边界；合并计数在同一错误超过 100 次时仍准确；超过 50 组时的截断和排序；从中间开始读时丢弃半行；`covered_from` 的三种情况（覆盖整个窗口、文件晚于窗口起点、没有带时间戳的行）；符号链接被跳过；非法配置 ID、分钟数、采集器名和多余字段被拒绝；没有文件时返回 `no_file`；结果里没有 `I!` 和 stdout 内容。
- 服务端：两个团队的权限隔离（看不到的节点返回 404，且不发 NATS 请求）；状态表每一行，包括 `NoRespondersError` 和超时；前四种状态不调用 `Executor`；配置 ID 来自服务端绑定；坏组被丢弃；脱敏哨兵值（URL 密码、`password=`、`token=`）不出现在响应和日志中；日志模板与参数分离、只有一条 traceback。
- 页面：状态到文案的映射；页签未打开时不请求；不在允许名单里的采集器不请求；快速切换探针时过期响应被丢弃；`covered_from` 和 `truncated` 的提示。

## Acceptance

- 一台 Linux 节点和一台 Windows 节点，Telegraf 的一个输出指向不可达地址：15 分钟窗口能看到合并后的 `E! [outputs.*]`，次数随时间增长，没有 `I!`。
- 把 Telegraf 配置改坏，使其启动失败：能看到没有插件名的 `E!`（显示为 `agent`），并出现「只覆盖 HH:mm 之后」的提示。
- 选中 NodeExporter：显示「暂不支持该探针」，服务端没有收到请求。Filebeat、OTel-Collector、Snmptrapd 等已纳入允许名单的采集器会发请求，规则见扩展规格。
- 节点上仍是旧版执行器：显示「执行器未响应」；升级执行器包后能读到日志。停掉执行器：显示「执行器未运行」。
- 换另一个团队的账号：拿不到这台节点的日志。
- 配置页签的主配置、子配置、编辑和搜索保持不变。

## Out of Scope

- 宿主机 shell、`tail` / `grep` / `awk` / `python`，以及任意路径读取。
- 在 sidecar 心跳里携带日志正文。
- Filebeat、Auditbeat、Packetbeat、Winlogbeat、Vector、Ansible-Executor、NATS-Executor、OTel-Collector、Snmptrapd 的日志格式见 `specs/changes/node-mgmt-probe-log-beats-vector/spec.md`。各类 Exporter 仍不在范围内。
- 自定义安装目录。
- 作业中心代读、日志下载、全文检索、实时滚动。
- 重启前被 sidecar 清空的日志的找回。

## Further Notes

- 与外部需求单相比，本规格修正了四处：文件名由 `Telegraf-*.log` / `*.log.*` 改为按配置 ID 的 `_stderr` 文件；「超时即版本不支持」改为 `NoRespondersError` 与超时分开；由「最多 100 行后再合并」改为在节点上全量合并、最多 50 组；行规则改为方括号可选。
- 依赖新版 NATS-Executor 包。新旧版本混用期间，「执行器未响应」是预期状态。
- 决策记忆：`docs/design/product-decisions/node-mgmt-probe-error-log.md`。
