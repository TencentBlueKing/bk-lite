# 节点管理探针错误日志产品决策记忆

- 最近更新：2026-12-02
- 下一期规格：[历史记录 node-mgmt-probe-log-beats-vector](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/node-mgmt-probe-log-beats-vector/spec.md)

## 产品定位

单台节点、单个探针的现场排障：不登录主机，就能看到该探针最近几分钟的错误和警告。不是日志中心，不做检索、下载或实时滚动。

## 已确认范围

- 入口为采集器详情抽屉的「日志」页签，与「配置」并列。不另做弹窗或「日志查询」按钮。
- 只展示错误和警告。Telegraf 认 `E!` / `W!`。时间窗为 1 到 60 的整数分钟，输入超过 60 按 60。相同内容合并，显示次数和首末时间，保留插件名。
- 已实现 Telegraf，Linux 和 Windows 都覆盖，只认默认安装目录。
- 下一期扩展 Filebeat、Auditbeat、Packetbeat、Winlogbeat、Vector、Ansible-Executor 和 NATS-Executor。页面、权限和合并规则不变，按日志家族加行规则。Beats 的 ndjson 在 Linux 的 `/opt/fusion-collectors/log/{小写名}` 和 Windows 的 `C:\fusion-collectors\log\{小写名}`，并补上 stderr 里的 `Exiting:`。Vector 和 Ansible-Executor 读 sidecar stderr。NATS-Executor 的运行日志在它自己的 stdout，只取 WARN 和 ERROR。没有事件时间的启动失败每次都显示。返回分组全部是这类失败时，`covered_from` 取 `window_start`，页面不提示覆盖不足。
- 能看节点就能看日志（`cloud_region_node-View`），只读，不写操作日志。

## 已确认设计决策

- 由节点上的 NATS Executor 用 Go 标准库读取，新增主题 `local.read_probe_log.{node_id}`。原因：不依赖宿主机的 shell 和命令，各操作系统、精简镜像上表现一致。
- 请求只带采集器名、服务端解析出的配置 ID 和分钟数；目录编译进执行器。原因：防止变成任意文件读取。
- Telegraf、Vector、Ansible-Executor 读该后端的 `_stderr`。NATS-Executor 只读它自己的 `_stdout`，因为源码把 slog 写到标准输出。四个 Beats 只读默认日志子目录中的 ndjson，不跟随配置里改过的路径。不读其他采集器的 stdout，也不扫描整个日志根目录。原因：sidecar 按「采集器名-配置ID」分文件；解绑后的旧配置会留下文件；Telegraf 的 stdout 可能带连接凭据。
- 在节点上全量合并后返回最多 50 组，不先截断行数。原因：Telegraf 每个采集周期重复打同一错误，先截断会让次数和时间窗失真。
- 方括号可选，没有插件名的行显示为 `agent`。原因：启动失败等 agent 级错误没有插件名，而这正是探针异常时最需要看的。
- 返回 `covered_from`，页面说明实际覆盖范围。原因：sidecar 重启探针会清空 stderr，「没有记录」不等于「没有错误」。
- `NoRespondersError` 显示「执行器未响应」，超时显示「读取超时」；两者都不退回 shell。原因：旧版执行器没有订阅时，NATS 会立即报没有订阅方，不会超时。
- 不把日志放进 sidecar 心跳。原因：心跳 10 秒一次，带正文会让每次状态上报都变成传文件。
- 正文在服务端脱敏，不记入服务端日志。原因：`E!` 行可能带连接串或口令。

## 明确后置

- 各类 Exporter。节点包不包含它们的日志格式。
- 自定义安装目录。
- 日志下载、全文检索、实时滚动。
- 作业中心代读。

## 仍待确认

无。

## 已替代决策

- 2026-12-01 曾定「文件匹配 `Telegraf-*.log` 加最新的 `*.log.*`」。2026-12-02 按 collector-sidecar 源码改为 `Telegraf-{配置ID}_stderr.log` 加最新的 `_stderr-*.log`。
- 2026-12-01 曾定「执行器在线但超时即显示版本不支持」。2026-12-02 改为 `NoRespondersError` 与超时分开提示。
- 2026-12-01 曾定「最多返回 100 行，由页面合并」。2026-12-02 改为在节点上合并，最多返回 50 组。
- 2026-12-02 曾定时间窗只有 5 / 15 / 30 / 60。同日改为 1 到 60 的整数，超过 60 按 60。
- 2026-12-02 曾把 Filebeat、OTel、Vector 整体后置。同日先批准四个 Beats 和 Vector。2026-12-03 改为同时做 Ansible-Executor 和 NATS-Executor，因为两者源码在本仓库。2026-12-04 把 OTel-Collector 和 Snmptrapd 纳入：节点包是本仓库的 `bklite-otelcol` 0.153.0，默认日志写 stderr；Snmptrapd 由采集器参数 `-Lo` 把 net-snmp 日志写到 stdout。Exporter 继续后置。

## 决策来源

- 2026-12-01 需求讨论：入口放在抽屉页签，只看 Telegraf 的 `E!` / `W!`，由执行器用 Go 读取。
- 2026-12-02 方案审核：修正文件名、超时语义、合并位置和行规则，补充覆盖范围、按配置 ID 定位和脱敏。同日实现前核对：失败响应沿用现有 RPC 的 `code` 字段并由服务端读原始响应；绑定配置超过 5 个整次失败；接口禁止缓存。

- 2026-12-02 产品确认：下一期按日志家族扩展，先做四个 Beats 和 Vector。2026-12-03 确认 Ansible-Executor 和 NATS-Executor 一并纳入。同日按镜像里的二进制版本核对官方源码：Linux Beats 9.1.5 与 Windows 包所用的 `elastic-agent-libs` v0.24.0 / v0.26.2 / v0.40.0 行格式一致；Linux Vector 0.34.0 与 Windows Vector 0.55.0 的 stderr 文本格式一致。见 [历史记录 node-mgmt-probe-log-beats-vector](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/node-mgmt-probe-log-beats-vector/spec.md)。
