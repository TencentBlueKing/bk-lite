# OpsPilot 内置工具改走 OpenAPI

Status: ready

## Problem Statement

运维人员在 OpsPilot 里查 CMDB、日志、告警和监控时，内置工具经 RPC 调用同一套业务。返回体积受消息通道限制。同一查询要同时维护通道处理和页面接口。模型也看不到自己当前能调用哪些网关接口。

## Solution

OpsPilot 用一把内置系统令牌调用 OpenAPI 网关。运行时写入当前提问人、当前组织和是否包含子组织。模型只看到一个 HTTP 工具。它先读取自己有权调用的接口目录，再按目录里的方法和路径发起调用。被目录覆盖的内置子工具删除。MLOps 保留。监控策略改走 `specs/changes/opspilot-monitor-policy-http/spec.md`。

## User Stories

1. As a 运维人员, I want 模型查询我有权限的 CMDB、日志、告警和监控, so that 结果停在我的当前组织里，并且包含子组织时和页面看到的范围一致。
2. As a 运维人员, I want 从企业微信、微信智能机器人、钉钉或飞书进来时不展开子组织, so that 即时消息通道保持当前组织本身。
3. As a 运维人员, I want 模型看不到系统令牌，也不能自己填写用户或组织, so that 它不能冒充别人或换一个组织。
4. As a 运维人员, I want 模型先拿到我有权调用的接口和参数说明, so that 它不会去调用令牌范围以外的接口。
5. As a 运维人员, I want 用主机名、IP 或应用名跨模型查找资产，再看相邻关系, so that 不知道模型时也能找到对象并沿着拓扑走一步。
6. As a 运维人员, I want 看到主机当前资源、一段时间的资源排行，以及实例上确实有数据的指标, so that 目录里的指标定义不会被当成这台机器已有数据。
7. As a 运维人员, I want 查看监控策略产生的当前告警和历史片段, so that 这些结果和告警中心的统一告警列表分开。
8. As a 平台管理员, I want 初始化重复执行时更新这把内置令牌的范围, so that 后加的接口会进入同一把令牌，而页面上另建的同系统令牌保持不动。

## Implementation Decisions

### 内置令牌

- 系统 ID 和名称都是 `opspilot-built-in`。初始化只处理这一行。同系统 ID、其它名称的令牌不改。
- 行不存在时创建。创建时启用，过期时间为空，创建人是 `system`。
- 行已存在时，每次初始化都写入当前派生哈希和当前指定接口范围。启用状态、过期时间和创建人不改。
- 明文不入库，也不打印。库里的 `secret_hash` 仍是现有的 `sha256$` 哈希。
- 明文由 `SECRET_KEY` 派生，每次计算结果相同。形式是 `bksys_` 加上 HMAC-SHA256 的十六进制摘要。密钥是 `SECRET_KEY` 的 UTF-8 字节。消息是 UTF-8 字符串 `opspilot-built-in`。摘要正好 64 位十六进制，符合现有系统令牌格式。
- `SECRET_KEY` 变化后，下一次初始化把哈希更新成新派生值。运行时用同一个算法组装 `Authorization`。
- 运行时按系统 ID 和名称读取这一行。行不存在、已禁用、已过期，或库中哈希和当前派生值不一致时，HTTP 工具返回错误并且不发请求。请求路径不创建或修改这行。
- 命令放在 OpsPilot，由 `batch_init` 的 OpsPilot 初始化步骤调用。命令失败时记录警告并继续，不阻断服务启动。OpenAPI 注册契约错误仍然阻断启动。
- 启动日志和命令输出不包含令牌明文。

范围的形状如下。

```json
{"mode": "allowlist", "endpoints": ["GET cmdb/instances"]}
```

`endpoints` 使用 `方法 路径`。页面上改过这一行的指定接口时，下次初始化用代码里的名单覆盖。

### 调用身份和子组织

- HTTP 工具的主机固定为 OpenAPI 网关。模型只提供方法、路径和正文。
- 运行时写入 `Authorization`、`X-Bklite-Acting-User`、`X-Bklite-Acting-Team` 和 `X-Bklite-Acting-Include-Children`。模型传入的用户、组织或包含子组织被覆盖。
- 身份来自已经验证的调用快照，包含用户名、域、当前组织和 `include_children`。
- 常规 Web、平台和带登录态的技能测试使用调用快照里已经取到的 cookie 值。cookie 中 `include_children` 等于 `1` 时为真。
- 企业微信、微信智能机器人、钉钉和飞书保持假。快照里没有该值时也是假。个人 API 密钥调用继续强制为假。
- 新头只对系统令牌生效。值正好是 `1` 时为真。缺失或其它值都是假。个人令牌和 JWT 忽略全部 `X-Bklite-Acting-*` 头，包括这个新头。
- 网关调用不转发浏览器 cookie。
- acting 组织仍然必须是调用人的直接组织。真不表示全部组织。展开使用和页面相同的组织计算，并且只包含该用户能看到的组织。
- 系统令牌且新头为真时，注入给接口的组织 ID 列表是展开后的列表。个人令牌和 JWT 的注入保持现在的不级联行为。
- CMDB 和告警的 OpenAPI 认证接受这份组织列表，不再要求活动组织数量正好是 1。它们把 `include_children` 交给和页面相同的权限计算。实例和告警的查询形状不变。
- 日志和监控继续按注入的组织 ID 列表过滤。它们不把列表折成一个组织，也不在列表之外再做一次子组织展开。
- 控制台页面的 ViewSet 不改。

### 目录

- 新增 `GET system-mgmt/openapi-catalog`。它进入内置令牌的指定接口名单。
- `_docs` 和系统管理里的 API 文档页保持全量目录，并且继续不按令牌名单过滤。
- 这个 GET 不要求 `openapi_docs-View`。它不声明菜单权限，因此权限位检查不拒绝这次调用。
- 返回值是内置令牌名单和当前 acting 用户权限的交集。每一项包含方法、路径、摘要和请求参数说明。权限判断和网关调用同一接口时使用的判断相同。
- 目录不包含它自己。没有交集时返回空列表。超管看到名单里除目录本身以外的全部接口。
- HTTP 工具的说明只写死这条目录路径。模型先调用目录，再选择返回里的一个接口。

### 指定接口名单

名单包含下面已有的 24 个接口、目录，以及后文的 11 个新查询。

- `GET cmdb/models`
- `GET cmdb/model`
- `GET cmdb/model-attributes`
- `GET cmdb/model-associations`
- `GET cmdb/instances`
- `GET cmdb/instance`
- `POST cmdb/instance-create`
- `PUT cmdb/instance`
- `DELETE cmdb/instance`
- `POST cmdb/instance-batch-update`
- `POST cmdb/instance-batch-delete`
- `GET cmdb/instance-associations`
- `POST cmdb/instance-associations`
- `DELETE cmdb/instance-association`
- `GET log/groups`
- `GET log/search`
- `GET alerts/list`
- `GET alerts/detail`
- `GET alerts/events`
- `GET monitor/objects`
- `GET monitor/instances`
- `GET monitor/metrics`
- `GET monitor/metrics/instant`
- `GET monitor/metrics/range`
- `GET system-mgmt/openapi-catalog`

以下接口不进入名单。节点、系统管理的其它接口、流程、告警的确认、分派、关闭和屏蔽，日志采集和 Kubernetes 采集，监控插件、集成和集群采集器，`GET cmdb/classifications`，`POST cmdb/instance-batch-create`，`GET cmdb/module-data`，以及现有的监控策略读取接口。

### 新增查询

11 个新查询都是 `GET`。它们暴露已经存在的查询行为，不增加工具层的下一步提示。每个新接口声明和对应控制台能力相同的权限对，并带双租户测试。

CMDB 全文检索三个接口使用 `search-View`，应用是 `cmdb`。两个拓扑接口使用 `asset_info-View`，应用是 `cmdb`。

- `GET cmdb/fulltext-search` 在调用人没有指定模型时，按关键字跨模型查找。
- `GET cmdb/fulltext-search/stats` 返回命中的模型和数量。
- `GET cmdb/fulltext-search/by-model` 在模型已知时返回该模型的命中。
- `GET cmdb/topo/lite` 返回一个实例的相邻关系。
- `GET cmdb/topo/expand` 从相邻节点再走一层，不回到父节点的整图。

监控六个接口使用 `view_list-View`，应用是 `monitor`。

- `GET monitor/metrics/history` 按实例分页返回历史采样点。OpsPilot 在本地计算当前值、变化和到达阈值的天数，趋势问答与报告只向模型提供摘要。
- `GET monitor/hosts/snapshot` 返回主机当前的 CPU、内存和磁盘。
- `GET monitor/hosts/top` 接收明确的起止时间。它不接受口语里的最近 N 分钟。
- `GET monitor/instances/metrics` 返回该实例实际有数据的指标。
- `GET monitor/policy-alerts/active` 返回监控策略的当前告警。
- `GET monitor/policy-alerts/segments` 返回历史片段的次数、级别和时间。`GET alerts/list` 仍是告警中心，不代替这两个接口。

### 已有接口的增量

- 实例列表和实例详情的响应增加 `monitor_id`。没有监控身份时不返回该字段。不新增单独的查询接口。
- `GET monitor/metrics/range` 增加可选的实例 ID 列表。未传列表时，现有的单个 `instance_id` 仍然有效。两者同时出现时，请求按参数非法拒绝。最大 6 小时的窗口不变。
- `GET log/search` 保持最长 1 小时和最多 100 行。关键字到 LogsQL 的转换留在智能体侧，由模型按该接口已发布的请求说明填写。不新增日志搜索接口。

### 删除的内置工具

- CMDB、日志和告警三组内置工具删除。原来启用了这些工具的技能改为启用 HTTP 工具。
- 监控工具中，对象、实例、指标、趋势、主机快照、主机排行、策略告警和告警片段这些子工具删除。
- 监控策略工具随后整组删除，查询、预览和保存改走 `monitor/policy-admin`。无人值守会话不能修改策略的限制改由 HTTP 会话执行。
- MLOps 的时序预测和日志聚类保留，本次不把它们做成网关接口。
- 删除 OpsPilot 子工具不删除其它模块仍在使用的 NATS 处理函数。

## Testing Decisions

测试观察调用方能看到的 HTTP 状态、错误码、目录内容和令牌行上的范围与哈希。不把断言绑在私有函数的调用次数上。

- 网关测试沿用现有系统令牌认证、指定接口拒绝和个人令牌忽略 acting 头的做法。新头为 `1` 时组织范围和页面一致。缺失或其它值时不展开。个人令牌和 JWT 带上新头也不展开。
- 目录测试覆盖有权限、无权限、超管和名单外接口。无 `openapi_docs-View` 的用户仍能调用目录。`_docs` 仍返回全量目录。
- 每个新接口按现有双租户网关测试登记。两个组织分别调用，读到的数据互相隔离。
- CMDB 和告警在包含子组织时接受多个组织 ID，并且不再返回「用户未关联活动团队」。查询结果的字段形状保持原契约，只允许新增字段。
- 令牌命令测试沿用现有 ITSM 系统令牌命令的做法。重复执行后哈希和范围一致。另一个名称的同行不被修改。输出和日志不含 `bksys_` 明文。
- OpsPilot 工具测试确认运行时覆盖模型传入的用户、组织和包含子组织，并且在令牌行不可用时不发出网关请求。

## Out of Scope

- 不把 MLOps 预测和聚类做成网关接口。
- 不新增第二套日志搜索接口，也不放宽 `GET log/search` 的 1 小时和 100 行限制。
- 不修改控制台 ViewSet、`_docs`、系统管理 API 文档页，以及个人令牌和 JWT 对 acting 头的忽略规则。
- 不把告警写操作、节点、流程、日志采集、监控插件、监控集成、集群采集器、CMDB 分类、批量创建和模块数据放进内置令牌。
- 不在令牌表增加可还原明文，也不在请求正文里为每个接口增加 `include_children`。
- 不删除仍被其它模块调用的 NATS 处理函数。
- 本变更当时不改监控策略工具。后续策略 HTTP 变更把保存放进现有确认卡，选项仍是确认执行和取消。
- 不新做一套工具结果截断。大结果继续使用现有的工具结果压缩。

## Further Notes

下面几项在对话里没有单独拍板，按现有网关和启动规则写入本规格。

- 初始化命令失败只警告并继续。这和 OpsPilot 里其它可重建初始化一致。
- 目录响应不包含目录自己，避免模型把它当成业务接口反复调用。
- 单个 `instance_id` 和实例 ID 列表同时出现时拒绝请求。
- 当前策略查询和修改走 `monitor/policy-admin`，这些路径在指定接口名单里。监控内置工具已退役。
- 新的 acting 头是网关契约的增量。同一次变更要更新 OpenAPI 网关能力说明和冻结契约清单。已发布字段只增不改。
