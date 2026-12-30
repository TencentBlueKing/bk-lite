# OpenAPI 统一网关 / 对外暴露规范

> 对外 API 的唯一入口是 `/openapi/v1/{service}/*`。本文是**改动网关或暴露接口前的预防性规范**，
> 每条给 **✅ 正确姿势** 与 **❌ 反模式**。
> 与[后端编码规范](backend-engineering.md)、[平台安全](platform-security.md)配套。
> 用法：新增 / 修改对外接口、改 `server/apps/core/openapi/`、或接入外部服务前，对照本文。
> 操作手册见 `docs/openapi-gateway/onboarding.md`；契约冻结清单见
> `specs/changes/openapi-unified-gateway/design.md` 第 8 章。

## 0. 一句话边界

网关负责**认证、审计、路由**；**不负责**接口级授权、调用超时、内部接口限流。
数据可见范围由被暴露函数自身的组织过滤逻辑负责——网关保证身份不可伪造，**保证不了函数用了这个身份**。

控制台审计与进程 INFO 分开：内部 invoke 与外部 ForwardAuth 的一切终态（含认证失败）写入独立调用日志表，控制台「API调用日志」只读查询/导出；冻结的 `openapi_access` INFO 模板保持不变。`_me` / `_docs` / `_provider` 不写该表。表内不存令牌明文、请求正文、响应正文或 `request_sha256`。写库失败不得改变网关 HTTP 响应。该表不经网关对外暴露。

## 1. 对外契约（发布后不可变，改动前先回文档评审）

- ✅ **新增对外能力一律走网关**：内部函数用 `@openapi_expose`，外部服务写 NATS KV 注册表。
  - ❌ 在 app 里新增散落的 `open_api` view / 新开对外端口——绕过统一认证与审计，且不受契约约束。
- ✅ **`path`、暴露 serializer 的字段名与类型、错误码语义、身份头格式**一经发布即冻结；
  请求 schema 只能新增可选字段，响应只能新增字段。
  - ❌ 改名 / 收紧 / 删除已发布字段，或复用旧 `path` 承载新语义——破坏性变更必须以**新 path 或新版本段**发布。
- ✅ **内部实现可自由重构**：函数名、形参名、内部 serializer 与调用链，通过暴露专用 serializer 与
  `param_map` 与契约解耦。
- 内部函数 GET 的数组仍支持逗号分隔。元素本身含逗号时，对声明为 `ListField` 的参数可重复传 `key[]=值`，单元素也使用相同写法，按顺序逐项解码。混用 `key` 和 `key[]` 返回 `SCHEMA_INVALID`。标量、JSON 请求体、权限和组织注入规则不变。
- ✅ 新增错误码只能追加（additive），不得复用或改变既有 code 的语义。

## 2. 内部接口暴露（`@openapi_expose`）

- ✅ **默认全关、显式 opt-in**：未声明装饰器的函数不可经网关调用（404）。
- ✅ **暴露专用 serializer**（`apps/<app>/openapi_serializers.py`），继承
  `OpenAPIRequestSerializer` / `PaginatedRequestSerializer`。
  - ❌ 复用内部业务 serializer——内部迭代改字段会静默破坏对外契约；❌ `fields = "__all__"`。
- ✅ **service 段命名 `^[a-z][a-z0-9-]{0,31}$`**：应用目录名含下划线时须转写（`patch_mgmt` → `patch-mgmt`）。
- ✅ **`inject` 按函数已有的组织参数协议选**：`team_list`（函数收授权组织集合。个人令牌和 JWT 不级联。系统令牌只有 `X-Bklite-Acting-Include-Children` 正好是 `1` 时，才把该用户能看到的子组织展开一次，活动组织留在第一位）、
  `team_list_with_user`（同样注入组织集合，并额外注入只含可信 `user`/`domain` 的 `user_info`。系统令牌再带上这次的 `include_children`）或
  `user_info`（函数自查 `group_list` 并级联；serializer 必须声明字面名 `team` 的锚点字段，
  `team`/`include_children` 会被抽取合并进 `user_info`，不再作为独立参数下传）。
- ✅ **多分支函数只暴露已做组织过滤的分支**：用 `ChoiceField` 的 `choices` 收窄，其余分支自然 400。
  - ❌ 直接暴露含无过滤分支的函数——该分支即为跨租户泄漏通道。
- ✅ **`permission` 与 `permission_app` 成对声明**；`permission_app` 取该应用菜单定义的
  `client_id`（`server/support-files/system_mgmt/menus/<app>.json`），**多数与目录名不同**
  （`patch_mgmt`→`patch`、`alerts`→`alarm`、`system_mgmt`→`system-manager`、`node_mgmt`→`node`、
  `job_mgmt`→`job`、`console_mgmt`→`ops-console`、`operation_analysis`→`ops-analysis`）。
  - ❌ 用应用目录名当 `permission_app`——取值错误**不会报错**。JWT 与 `mode=all` 的超管
    仍在权限位层直通，测不出填错；钥匙名单外即使超管也 403。声明 permission 后**必须用非超管
    实测一次**，并用名单外端点确认 Scope。
- ✅ **`team_free` 仅限无组织维度的公共元信息接口**，须附「响应不含组织字段」断言测试并经安全评审。
- ✅ `GET monitor/instances` 在调用者可见的实例项中返回整数 `interval_seconds`，表示配置的采集间隔（秒）。核对实际到数、采样时间或告警频率时，须分别查证对应数据。
- ✅ 监控按名称查询走新路径 `monitor/metrics/instant-by-name`、`monitor/metrics/range-by-name`（`instance_name` + `metric_name`，可选 `object_name`）。原 `instant` / `range` 仍只收主键，不得改入参。名称必须精确匹配，禁止 `icontains`。
- ✅ 监控单策略配置走 NATS 同口径 OpenAPI：`GET monitor/standalone-policies`、`GET monitor/standalone-policies/detail`、`GET monitor/policies/search`、`GET monitor/condition-metrics`；写操作先 `POST .../preview-create|update|delete` 再 `POST .../apply-create|update|delete`。不开放策略组写接口，不接受原始查询语句。原 `GET monitor/policies` 与 `POST monitor/standalone-policies`（主机快捷创建）保持不变。

### 启动期 fail-closed（契约错误阻断启动，属预期行为）

缺 schema、缺 `inject`、身份参数缺失、`path` 非法、service 名违规、重复注册、
`inject='user_info'` 但 serializer 未声明 `team`、声明 `permission` 却漏 `permission_app`
—— 均在 `AppConfig.ready` 阶段抛 `ImproperlyConfigured`。

- ✅ 契约类校验**继续走 fail-closed 阻断启动**：契约错误是代码缺陷。
  - ❌ 为了「让服务先起来」把这类校验降级为告警——错误会伪装成运行时 500/403，排查成本极高。
- ⚠️ 注册时**不校验** serializer 字段名与函数形参是否匹配，错配在真实调用时抛 `TypeError`
  并被兜底成 500；首次暴露后必须真实调用一次。

## 3. 身份注入不变式（安全红线）

- ✅ **身份只能来自服务端认证结果**（username / 授权组织集合），客户端请求中的身份字段一律丢弃。
- ✅ **选择可以来自客户端**（组织锚点、业务 group 参数），但必须被校验或被函数内既有权限逻辑自然约束。
- ✅ **认证永远从凭据重新推导**，不信任任何入站头、不假设流量必经 Traefik（server 端口在内网仍可达）。
  - ❌ 依据 `X-BK-*` 头判定身份——这些头由网关注入，server 侧只作为审计信息。
- ✅ 组织越权返回 `403 TEAM_OUT_OF_SCOPE`，与普通业务拒绝（400）区分。

## 4. 双租户测试是暴露的准入条件（CI 门禁）

- ✅ 每个暴露端点必须有双租户测试（两个组织身份分别调用，断言读隔离与写归属），
  并登记到 `server/apps/core/openapi/tests/tenant_coverage.py`。
  - ❌ 只测「能调通」——签名合规却 `objects.all()` 的函数会安静跨租户泄漏，请求返回 200 无报错，
    静态检查与类型系统都发现不了。
- ✅ 端点下线时同步清理登记项（`test_governance.py` 会因陈旧登记失败）。
- ⚠️ `testing.py` 提供 `create_api_tenant`（个人令牌）与 `create_system_tenant`（系统 Token
  + acting 用户/组织）。系统 Token 场景须以两个组织的目标用户分别调用并登记。锚点式端点的
  JWT 路径仍需自行构造（参考 `test_gateway.py::make_jwt_tenant`），否则测不到「客户端指定锚点」。

## 5. 外部服务注册与部署侧红线

- ✅ **注册条目只存引用不存明文**：`shared_secret_ref` / `token_ref` 用 `credential:<凭据ID>[#<字段ID>]`
  （系统管理凭据，密文落库，改值无需重建 server）或 `env:VAR`（server 环境变量）形式；
  渲染器只认这两种前缀，其余一律不可解析。
  - ❌ 把密钥明文写进 KV 条目——KV 无加密语义，读权限即等于拿到凭据。
  - ⚠️ `credential:` 解析不做组织范围检查（网关密钥是平台级资源），且只在渲染期查库；
    读侧（`_auth` / `_docs` / `_me`）从快照取已归一化条目，**不得**在请求路径上重新解引用。
- ✅ **`base_url` 允许清单 fail-closed**：清单为空即拒绝一切外部条目；后缀匹配须落在**点边界**
  （`itsm-svc` 不得放行 `evil-itsm-svc`）。清单取 DB（`SystemSettings`，用
  `manage.py openapi_allowlist` 维护，改动一个拉取周期内生效）与环境变量
  `OPENAPI_BASEURL_ALLOWLIST`（存量方式，改动需重建 server）的并集。
  - ❌ DB 读不到时退化成「只剩 env」继续渲染——仅登记在 DB 的主机会整批落选，
    已在线的路由被摘除；必须沿用最近一次成功快照等 DB 恢复。
  - ⚠️ 清单在**一次渲染中只加载一次**并逐条复用；不得在 `validate_entry` 里按条查库
    （provider 每 5 秒被拉一次，按条查库会把渲染放大成 N 次查询）。
- ✅ **注册即封锁直连**：外部服务端口若可绕过 Traefik 直达，统一认证 / 审计 / 限流即成摆设；
  用 `wxc openapi register --probe host:port` 复测验收。
- ✅ **Traefik 中间件链第一跳清除入站 `X-BK-*` 头**；`trusted-header` 模式同时清空转发给上游的
  `Authorization`（否则上游可拿调用方平台令牌冒充其回调平台）。
- ✅ **`_provider` / `_auth` 不得暴露到公网入口**：前者渲染结果内含下游明文密钥，二者的消费方
  只有 Traefik 自身（走 compose 内网直连）。
- ✅ **渲染动态配置时空小节必须省略**：Traefik 解码器拒绝空 map（`routers cannot be a
  standalone element`）并会**整份丢弃**配置，连带合法中间件一起失效；未注册外部服务是常态。
- ✅ 渲染器对坏条目**逐条跳过并告警**，不因单条失败拖垮整份配置。

## 6. 已知边界（新增能力前先确认是否仍然成立）

| 边界 | 现状 |
| --- | --- |
| 调用超时 | `OPENAPI_INVOKE_TIMEOUT` 未接入配置，网关不会中断慢接口 |
| 接口级授权 | 内部端点先查钥匙名单（JWT 跳过；`mode=all` 跳过），再按人的权限位校验。未声明 `permission` 不做菜单校验。超管在权限位层直通，但仍受名单约束；名单外 `403 SCOPE_DENIED`，人的权限位不足 `403 PERM_MISSING`。系统 Token 调外部服务在 `required_roles` 评估前 403 `ROLE_REQUIRED` |
| API 令牌 | 两类均可设过期与 Scope（`{mode: all}` 或 `{mode: allowlist, endpoints}`），明文仅生成时展示一次。个人令牌绑定用户×组织；系统令牌（`bksys_`）不绑定用户/组织，调用须带 `X-Bklite-Acting-User` 和 `X-Bklite-Acting-Team`。只有系统令牌读取 `X-Bklite-Acting-Include-Children`，值正好是 `1` 才展开该用户可见的子组织一次。个人令牌和 JWT 忽略全部 acting 头。存量空 / 旧权限位 JSON 迁成 `mode=all` |
| 限流键 | 限流机制本身未实现（仅外部服务 `rate_limit` 生效）。一旦启用，系统 Token 凭据主体为 `system_id`（按系统分桶，非 acting user）；个人令牌 / JWT 按令牌绑定用户 |
| HA | 注册表（NATS KV）不随主备切换复制，须主备两端各注册 |
| 多 worker | `_me` / `_docs` / `_auth` 的外部服务数据以进程内快照为基础，读侧距上次 KV 对账超过 TTL（`OPENAPI_REGISTRY_CACHE_TTL`，默认 10 秒，0 为每次同步回源）时触发对账，滞后 ≤ TTL + 一次对账耗时。温快照按 stale-while-revalidate 执行：过期读立即返回现有快照、后台线程回源，请求线程不等待 NATS（仅进程冷启动首次对账与 TTL=0 同步，且受 KV 读取整体硬预算约束）；KV 不可达时降级最近快照，故障不被读流量放大。仍不能作为可用性判据：实际可调还取决于 Traefik 已拉取路由 |
| 存量 open_api | 与网关并存，逐步收编；新增能力不得再走存量路径 |
| 控制台调用审计 | 独立 `OpenAPICallLog` 与 `openapi_access` INFO 并存。有 `audit_log-View` 即看全部记录，不按组织裁剪。不存 payload / sha256 |

## 7. 改动网关自身代码时

- ✅ 改 `server/apps/core/openapi/` 前先读 `design.md` 第 8 章冻结清单；**实现与清单冲突时先回文档评审**，
  不得在代码里就地改契约。
- ✅ 涉及 Traefik 渲染输出的改动，必须在真实环境验证 Traefik **确实接受**该配置——
  单元测试只能验证结构，验证不了解码器是否接受（空 map 缺陷即由此漏网）。
- ✅ 部署侧（`bklite-website` 仓库）与 server 侧的契约变更需同步：入口路由、中间件链、
  `providers.http`、令牌 env 落盘（`.env` 是 compose 的插值源，只写 `common.env` 会在重启后失效）。

## 8. 各模块的开放边界与验收

范围为统一网关下的模块接口，包括装饰器注册的函数和 KV 注册的独立服务。页面专用接口、未对外开放的 RPC、NATS 调用和网关控制面沿用各自约束。本文中的“内部接口接入”指平台函数通过网关对外提供能力。

### 8.1 开放决策

1. 写明模块拥有的业务对象、操作和权限。先查 `_docs`，列出最接近的接口和复用限制。同义查询复用现有入口。路径沿用模块已有资源名，字段使用 `snake_case`，同一标识和单位在同一模块保持一致。
2. 允许基础业务操作、授权明细和通用统计。统计须定义分母、分组、去重、采样粒度、缺失值和时间边界。分析同时满足模块核心职责和跨场景通用性时可开放，例如对已发布模型执行推理。
3. 页面拼装、跨模块业务编排、专用报告及其阈值判断由调用方负责。监控可提供磁盘使用率历史与区间最大值。预测磁盘耗尽时间、筛选某份风险报告的对象属于调用方。`GET monitor/metrics/trend` 已从网关移除，调用方通过 `GET monitor/metrics/history` 分页取数并计算趋势。
4. 模块负责人说明适用类型、授权范围与复用理由，平台评审核对职责、兼容性和行为测试。一个入口同时适用多项要求时须全部满足。

### 8.2 按数据形态获取

| 数据形态 | 请求和响应 | 必验行为 |
| --- | --- | --- |
| 可增长的列表、搜索、分组明细 | `page` 从 1 开始，`page_size` 默认 20，最高 500。返回 `count/page/page_size/items`，总数只计授权且匹配的记录 | 先授权再统计和切页。排序含唯一键作为并列项次序。验证空、单条、恰好满页、超过一页、越界页、跨组织和重复排序值。固定数据集取全且不重不漏 |
| 日志、调用链等连续数据 | 省略 `cursor` 取首页，随后原样提交 `next_cursor`，最后一页返回空值。注明条数上限、有效期、排序和筛选范围 | 验证相同时间戳、非法或过期游标、授权与过滤变化、末页。超出服务端预算时说明缩小时间窗的方法 |
| 时序及区间统计 | 明确 `start/end`、时区、开闭区间、步长、跨度、序列和点数上限。实例集合仍须分页或按受限批次读取 | 覆盖窗口衔接、空序列、非法步长、超限、缺失与部分成功。无样本不等于零 |
| 单对象、固定汇总、枚举、受限批量回执 | 明确对象、固定维度或批次上限。单值无需页码，排序取前 N 项须说明取舍和上限 | 集合不能以详情或统计名义无限展开。批量响应须关联原输入并区分逐项结果 |
| 有副作用的操作 | 范围、数量、超时、去重标识、作用域、有效期、同键异参行为和结果核实入口 | 并发、网络超时后重试不重复执行，重放前重新校验授权。批量失败能定位对象。下发到主机还须验证回滚或补偿 |
| 耗时操作 | 提交返回任务标识，明确查询进度、终态和失败原因的方式 | 验证重复受理、派发失败、查询权限、终态及超时后的核实路径 |

已发布接口有更小上限、旧返回层级或无分页默认行为时，保留旧调用，明确写出差异和显式分页用法。固定页场景按生效的 `page_size` 判断结束。无法兼容时按第 1 节开新版本。

### 8.3 契约、错误和审计

- 每个方法和路径均须提供用途、组织口径、权限、请求与成功响应声明及可校验的业务示例。请求和响应逐项说明字段含义、类型、必填与默认值、格式、枚举、单位、时区、空值和缺失含义，覆盖嵌套对象、数组元素和固定字典键。动态属性提供字典来源。只用合成示例，令牌等敏感值用占位符。
- 明确支持的筛选、精确或模糊匹配、默认排序和分页方式。响应示例写业务 `data`，网关加 `result` 和 `data`。兼容旧的业务信封时，按实际层级发布。调用方必须能区分空集合、数据不完整和失败。
- 模块文档列出 HTTP 状态、稳定错误码、补救办法和重试条件。参数非法、权限不足和业务拒绝须先纠正原因。超时后先核对任务状态，无幂等保证的操作禁止自动重放。审计须能关联主体、方法、路径、结果、耗时和错误码。不得记录凭据、请求正文、响应正文或未限制大小的字段。
- 执行第 4 节双租户检查，登记键为 `METHOD service/sub-path`。同一路径的读、改、删单独验收。覆盖无权限的普通用户、总数、嵌套详情、写入归属、伪造身份、敏感字段和审计脱敏。

### 8.4 增量准入与退出

新增或修改的端点按本节验收。结构检查对比目标分支和当前工作区注册表、目录、请求校验、权限及处理函数。跨文件业务逻辑、授权口径或共享依赖变化时，开发者在变更说明列出所有受影响的方法和路径，补跑 `--affected`。评审核准业务边界、资源预算、去重和异常路径。未修改的存量问题分批处理，原有安全检查持续执行。

外部服务逐项提供服务负责人、版本、字段文档、请求与响应样例、双租户及类型对应的行为测试、兼容计划。注册表的 `doc_url` 只作入口。无法读取环境清单或缺少提供方证据时记录为待核验。

废弃须在目录和模块说明标记替代路径，记录公告起止、迁移名单及回退方式。公告期结束、已知调用方迁移完成并核实日志后，经评审移除注册、授权、文档与旧用例。普通删除会触发差异检查，正式下线时随迁移证据评审对应的删除规则和旧路径不可用测试。
