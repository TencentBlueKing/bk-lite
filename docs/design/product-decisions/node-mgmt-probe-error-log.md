# 节点管理探针错误日志产品决策记忆

- 最近更新：2026-12-02
- 当前规格：`specs/changes/node-mgmt-probe-error-log/spec.md`
- 下一期规格：`specs/changes/node-mgmt-probe-log-beats-vector/spec.md`

## 产品定位

单台节点、单个探针的现场排障：不登录主机，就能看到该探针最近几分钟的错误和警告。不是日志中心，不做检索、下载或实时滚动。

## 已确认范围

- 入口为采集器详情抽屉的「日志」页签，与「配置」并列。不另做弹窗或「日志查询」按钮。
- 只展示错误和警告。Telegraf 认 `E!` / `W!`。时间窗为 1 到 60 的整数分钟，输入超过 60 按 60。相同内容合并，显示次数和首末时间，保留插件名。
- 已实现 Telegraf，Linux 和 Windows 都覆盖，只认默认安装目录。
- 下一期扩展 Filebeat、Auditbeat、Packetbeat、Winlogbeat 和 Vector。页面和读取边界不变，按日志家族加行规则。Beats 读产品默认的 ndjson 子目录，并补上 stderr 里的 `Exiting:`。Vector 仍读 sidecar stderr。
- 能看节点就能看日志（`cloud_region_node-View`），只读，不写操作日志。

## 已确认设计决策

- 由节点上的 NATS Executor 用 Go 标准库读取，新增主题 `local.read_probe_log.{node_id}`。原因：不依赖宿主机的 shell 和命令，各操作系统、精简镜像上表现一致。
- 请求只带采集器名、服务端解析出的配置 ID 和分钟数；目录编译进执行器。原因：防止变成任意文件读取。
- 读该探针后端的 `_stderr` 文件，不读 stdout，也不扫描整个目录。原因：sidecar 按「采集器名-配置ID」分文件；解绑后的旧配置会留下文件。
- 在节点上全量合并后返回最多 50 组，不先截断行数。原因：Telegraf 每个采集周期重复打同一错误，先截断会让次数和时间窗失真。
- 方括号可选，没有插件名的行显示为 `agent`。原因：启动失败等 agent 级错误没有插件名，而这正是探针异常时最需要看的。
- 返回 `covered_from`，页面说明实际覆盖范围。原因：sidecar 重启探针会清空 stderr，「没有记录」不等于「没有错误」。
- `NoRespondersError` 显示「执行器未响应」，超时显示「读取超时」；两者都不退回 shell。原因：旧版执行器没有订阅时，NATS 会立即报没有订阅方，不会超时。
- 不把日志放进 sidecar 心跳。原因：心跳 10 秒一次，带正文会让每次状态上报都变成传文件。
- 正文在服务端脱敏，不记入服务端日志。原因：`E!` 行可能带连接串或口令。

## 明确后置

- OTel-Collector、各类 Exporter、Ansible-Executor、NATS-Executor。这些日志没有稳定的错误行，Ansible 的启动失败已经在运行状态里。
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
- 2026-12-02 曾把 Filebeat、OTel、Vector 整体后置。同日批准下一期做四个 Beats 和 Vector；OTel、Exporter、Ansible-Executor、NATS-Executor 继续后置。

## 决策来源

- 2026-12-01 需求讨论：入口放在抽屉页签，只看 Telegraf 的 `E!` / `W!`，由执行器用 Go 读取。
- 2026-12-02 方案审核：修正文件名、超时语义、合并位置和行规则，补充覆盖范围、按配置 ID 定位和脱敏。同日实现前核对：失败响应沿用现有 RPC 的 `code` 字段并由服务端读原始响应；绑定配置超过 5 个整次失败；接口禁止缓存。
- `specs/changes/node-mgmt-probe-error-log/spec.md`
- 2026-12-02 产品确认：下一期按日志家族扩展，先做四个 Beats 和 Vector。见 `specs/changes/node-mgmt-probe-log-beats-vector/spec.md`。
