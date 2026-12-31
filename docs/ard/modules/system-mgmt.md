# 身份认证与权限

代码基线 `0d906e18`。控制台登录后拿到 JWT。处理受保护请求时，Core 调用 SystemMgmt 验证凭据、读取账号和权限，再把用户交给业务视图。视图按操作检查菜单权限，按资源检查组织和数据规则。

[账号与组织模型](../../../server/apps/system_mgmt/models/user.py)用 `(username, domain)` 唯一标识账号。`User.group_list` 保存直属组织 ID，`role_list` 保存个人角色 ID。`Group.parent_id` 连接组织树，`Group.roles` 关联组织角色。下文的双租户用例以组织隔离业务数据，`domain` 用于区分账号。

```mermaid
flowchart TD
    L[控制台登录] --> P[内置账号或认证绑定]
    L --> R[其他域 RPC 认证]
    R -->|匹配本地账号| J[登录 JWT]
    P -->|需要二次验证| O[验证一次性口令]
    P -->|可直接签发| J
    O -->|通过| J
    J --> A[AuthMiddleware 与 AuthBackend]
    A --> V[SystemMgmt.verify_token]
    V --> U[构造 request.user]
    U --> B[业务视图检查菜单和数据范围]
    G[OpenAPI Bearer 凭据] --> I[构造 CallerIdentity]
    I --> D[网关检查调用范围和端点权限]
```

## 控制台登录与会话有效期

[总路由](../../../server/urls.py)将 [Core 路由](../../../server/apps/core/urls.py)挂在 `/api/v1/core/`。以下登录接口都位于 `/api/v1/core/api/`。

1. [`login`](../../../server/apps/core/views/index_view.py) 优先处理登录绑定。`login_with_binding` 调用[集成实例的认证能力](../../../server/apps/system_mgmt/services/login_auth_binding_service.py)。没有绑定时，`domain.com` 走[内置账号登录](../../../server/apps/system_mgmt/nats/login.py)，检查锁定、密码策略和账号状态。其他域由 `bk_lite_login` 查找[命名空间](../../../server/apps/system_mgmt/nats/settings.py)，再调用 `RpcClient.request`。
2. 内置登录和[绑定登录](../../../server/apps/system_mgmt/services/login_auth_binding_service.py#L192)都检查一次性口令（OTP）。开启 OTP 且用户不在白名单时，`get_user_login_token` 先返回 `require_otp` 和 `challenge_id`。此时 `result=true`，还没有令牌。[`verify_otp_login/`](../../../server/apps/system_mgmt/nats/otp.py) 校验口令，成功后注销挑战并签发 JWT。[其他域的 RPC 认证](../../../server/apps/core/views/index_view.py#L1123)成功后，[`bk_lite_user_login`](../../../server/apps/system_mgmt/nats/login.py#L171) 按用户名和域查找本地账号并签发令牌，这条分支不发起本地 OTP 挑战。
3. 内置账号密码错误时，[登录视图](../../../server/apps/core/views/index_view.py)返回 HTTP 200 和 `result=false`。签发成功时，视图返回 `data.token`，同时写入 HttpOnly Cookie `bklite_token`。后续 [Web 请求](../../../web/src/utils/request.ts)通过 `Authorization` 发送 Bearer 令牌。

内置登录和令牌校验都经 [`SystemMgmt`](../../../server/apps/rpc/system_mgmt.py) 调用 [`AppClient.run`](../../../server/apps/rpc/base.py)。它在当前进程导入 [`nats_api`](../../../server/apps/system_mgmt/nats_api.py) 并直接执行函数。这两条路径不等待 NATS 响应。详见 [RPC 调用方式](rpc.md#客户端与消息格式)。

| 事件 | 服务端处理 |
|---|---|
| 签发 | [`console_claims`](../../../server/apps/system_mgmt/utils/login_session.py) 写入账号主键 `user_id`、签发时间 `login_time`、令牌标识 `jti`、`token_use=console` 和到期时间 `exp`。绝对时限为 7 天。 |
| 读取与续期 | [控制台](../../../web/src/context/userInfo.tsx)从 `login_info/` 读取 `idle_deadline`，有用户活动时调用 `POST login_session_heartbeat/`。[心跳](../../../server/apps/system_mgmt/utils/login_session.py)按 `jti` 更新活动时间，间隔不足 30 秒时沿用原值。空闲时限取 `login_expired_time`，默认 24 小时。普通请求不续期。心跳不换发 JWT，也不改变 `exp`。 |
| 第三方兑换 | [`legacy_third_login_exchange`](../../../server/apps/core/views/index_view.py) 校验原令牌并消费兑换码，另签发有效期 24 小时的 `external` 令牌。它不计算控制台空闲时间，调用[心跳返回 401](../../../server/apps/system_mgmt/tests/test_login_idle_session_views.py)。 |
| 改密 | [`_verify_token`](../../../server/apps/system_mgmt/nats/common.py) 拒绝 `login_time` 早于改密时间的 JWT，按秒比较。同秒签发的仍有效。[自助改密](../../../server/apps/system_mgmt/nats/login.py)核对调用人与目标账号后换发令牌。 |
| 退出 | [`POST logout/`](../../../server/apps/core/views/index_view.py) 优先取 Cookie，缺失时取请求体的 `token`。[`revoke_token`](../../../server/apps/system_mgmt/nats/auth.py) 将该 `jti` 写入[黑名单](../../../server/apps/system_mgmt/utils/token_blacklist.py)直至 `exp`，并清除账号验证缓存。退出视图即使撤销失败也会删除 Cookie 并返回成功。 |

活动缓存缺项时，[空闲校验](../../../server/apps/system_mgmt/utils/login_session.py)回退到 `login_time`。读取异常会使验证失败。写入异常只记录告警，客户端收到的期限可能没有写入缓存。

## 受保护请求如何获得身份

按[中间件顺序](../../../server/config/components/app.py)和[请求头配置](../../../server/config/components/drf.py)，普通接口有两条认证路径。

- 携带 `Api-Authorization` 时，[APISecretMiddleware](../../../server/apps/core/middlewares/api_middleware.py) 先调用 [APISecretAuthBackend](../../../server/apps/core/backends.py)，按密钥绑定组织和账号所属组织的交集计算组织角色。成功后设置 `api_pass`，跳过登录 JWT 校验。无效密钥返回 403。
- 其余非豁免请求由 [AuthMiddleware](../../../server/apps/core/middlewares/auth_middleware.py) 从 `Authorization` 取令牌，再调用 [AuthBackend](../../../server/apps/core/backends.py)。普通登录 JWT 通过 `verify_token` 校验。报表渲染令牌单独校验允许访问的范围。

[`verify_token`](../../../server/apps/system_mgmt/nats/auth.py) 先检查签名、有效期、撤销与账号状态，再读取按用户名、域和权限版本缓存的授权信息。未命中时，`build_user_authorization_context` 组装组织、角色和菜单。[账号保存](../../../server/apps/system_mgmt/models/user.py)在事务内更新[权限版本](../../../server/apps/core/utils/permission_cache.py)，提交后清理旧缓存。

`AuthBackend.set_user_info` 按用户名和域更新 [Django 用户](../../../server/apps/base/models/user.py)的组织和角色等字段。`permission`、`rules`、`role_ids` 和 `group_tree` 在请求期间挂到用户对象上。中间件调用 `auth.login` 后，业务视图通过 `request.user` 读取这些值。

[登录认证中间件](../../../server/apps/core/middlewares/auth_middleware.py)对缺少或无效的凭据返回 401，改密失效时附 `PASSWORD_CHANGED`。[验令牌](../../../server/apps/system_mgmt/nats/common.py)发现账号已删除或 `disabled=true` 时，按用户不存在返回 460。传到中间件的数据库 `OperationalError`、`InterfaceError` 返回 503，其他传到该层的异常返回 500。

## 菜单权限与组织数据范围

- [角色计算](../../../server/apps/system_mgmt/nats/common.py)合并个人角色和活动直属组织的角色。[`inherited_role_ids`](../../../server/apps/core/utils/user_group.py) 逐级检查父组织的 `allow_inherit_roles`。不允许继承时停止向上取角色。组织树仍可显示没有授权的祖先节点。
- [角色](../../../server/apps/system_mgmt/models/role.py)的 `menu_list` 关联菜单。[`HasPermission`](../../../server/apps/core/decorators/api_permission.py) 放行超级用户，其他用户须在对应应用拥有至少一项声明权限，否则返回 403。
- [平台管理员和审计员](../../../server/apps/system_mgmt/services/platform_roles.py)在登录授权信息中可见全部活动组织。管理员优先，审计员只获得查看菜单。[`module_admin` 和 `module_auditor`](../../../server/apps/core/utils/module_scope.py) 只在对应应用扩展范围。另有旧式 `<app>--admin` 角色，[认证后端](../../../server/apps/core/backends.py)根据当前路由判断其超级用户标志。
- [`resolve_current_team_data_scope`](../../../server/apps/core/utils/current_team_scope.py) 校验所选组织 `current_team` 仍有效，再由 [`get_authorized_groups_scoped`](../../../server/apps/system_mgmt/nats/users.py) 按账号和应用重算授权。普通用户开启 `include_children` 后只得到[已授权的活动子树节点](../../../server/apps/system_mgmt/utils/group_utils.py)。归档节点会截断路径。
- 分配资源时，`validate_assignable_organizations` 另查 `get_assignable_groups`。普通用户的候选范围包含所属组织及其活动后代，可能比读取范围大。
- [`UserRule`](../../../server/apps/system_mgmt/models/group_data_rule.py) 将账号关联到指定组织和应用的 `GroupDataRule`。填充 `request.user.rules` 的 [`get_user_rules`](../../../server/apps/system_mgmt/nats/permissions.py) 按用户名和组织查询，另含访客规则，未按域过滤。

[业务数据规则查询](../../../server/apps/core/utils/permission_utils.py)会传入域。普通用户在授权范围内没有匹配规则时，[`get_user_rules_by_app`](../../../server/apps/system_mgmt/nats/permissions.py#L163) 返回范围内各组织的完整授权，[`get_user_rules_by_module`](../../../server/apps/system_mgmt/nats/permissions.py#L105) 返回空 `data` 并保留 `team` 供业务层过滤。

例如 [`GET /api/v1/system_mgmt/group_data_rule/get_app_data/`](../../../server/apps/system_mgmt/urls.py) 查询 CMDB 资源时，[视图](../../../server/apps/system_mgmt/viewset/group_data_rule_viewset.py)先检查 `data_permission-View`，再校验表单的 `group_id`。无权访问返回 403。校验通过后，视图将该组织写入 `user_info.team`，不会用 Cookie 中的组织替换它。

组织、会话和审计相关的产品约定见[身份与审计](../../design/product-decisions/identity-access-and-audit.md)。

## 对外入口的身份边界

[OpenAPI 路由](../../../server/apps/core/openapi/urls.py)单独挂在 `/openapi/v1/`。内部端点调用和 `_me` 虽豁免平台登录中间件，仍由 [`authenticate_request`](../../../server/apps/core/openapi/identity.py) 要求显式 Bearer 凭据，构造 `CallerIdentity`。

- 登录 JWT 从 `verify_token` 取得组织列表。个人 API 令牌使用绑定组织。系统令牌要求 `X-BKLite-Acting-User` 和 `X-BKLite-Acting-Team`，并核对被代理账号和直属组织。[系统令牌](../../../server/apps/core/openapi/identity.py#L158)设置 `X-BKLite-Acting-Include-Children: 1` 时，`team_ids` 以指定组织开头，只追加已授权的后代组织。[个人令牌忽略该请求头](../../../server/apps/core/openapi/tests/test_system_token_auth.py#L262)。
- [`dispatch`](../../../server/apps/core/openapi/dispatcher.py#L72) 对非 JWT 凭据检查令牌调用范围，再检查端点声明的菜单权限。注入组织列表时传入全部 `team_ids`。单独注入 `user_info` 时，个人和系统令牌强制用首个组织作为 `team`，登录 JWT 需显式指定组织。业务函数仍负责校验目标资源的组织归属。[网关错误码](../../../server/apps/core/openapi/envelope.py)将认证失败映射为 401，将调用范围、菜单或组织越权映射为 403。
- 外部服务由 Traefik 调用 [`_auth`](../../../server/apps/core/openapi/views.py)。常规转发拒绝系统令牌，检查 API 令牌的服务范围，再校验服务要求的角色。已配置的 `callback_paths` 命中时走独立回调分支，跳过常规 Bearer 认证。

## 可核验用例

| 场景 | 测试断言 |
|---|---|
| [OTP 登录](../../../server/apps/system_mgmt/tests/test_otp_login_flow_service.py)与[空闲会话](../../../server/apps/system_mgmt/tests/test_login_idle_session_service.py) | 首次挑战响应没有令牌。普通请求不推进空闲期限，心跳按时间间隔合并。 |
| [改密](../../../server/apps/system_mgmt/tests/test_password_change_revokes_login_tokens.py)与[退出](../../../server/apps/core/tests/views/test_logout_revokes_login_jwt.py) | 自助改密换发 JWT。退出撤销成功后，同一 JWT 调用 `_me` 从 200 变为 401，错误码为 `AUTH_INVALID`。 |
| [认证故障](../../../server/apps/core/tests/test_auth_dependency_failure_service.py) | 数据库故障返回 503。构造错误响应时不触发惰性会话用户查询。 |
| [组织树](../../../server/apps/system_mgmt/tests/test_group_utils.py)与[数据规则](../../../server/apps/system_mgmt/tests/test_org_scope_permissions.py) | 未获授权的父节点可见，`hasAuth=false`。表单指定未授权组织时，资源查询返回 403。 |
| [系统令牌双租户](../../../server/apps/core/openapi/tests/test_system_token_tenant.py) | 两个组织共用同一系统令牌，按被代理用户分别读取 CMDB 实例。用户与组织不匹配时返回 403 和 `TEAM_OUT_OF_SCOPE`。测试替换了 CMDB 实例存储查询。 |
| [外部服务转发](../../../server/apps/core/openapi/tests/test_external_gateway.py)与[回调](../../../server/apps/core/openapi/tests/test_callback_auth.py) | 系统令牌访问普通外部服务返回 `ROLE_REQUIRED`。只有匹配的回调路径进入回调分支。 |

## 历史分析与演进边界

历史图件记录生成时的实现。下方行号、风险和建议按原分析日期保留，不能据此判断当前状态。

<details>
<summary>2026-08-21 的模块分析、图件与演进建议</summary>

> 分析日期：2026-08-21
> 分析范围：`server/apps/system_mgmt/`，以及其直接依赖的 Django、数据库、Redis、NATS、Celery、外部身份目录和消息渠道边界。
> 分析方式：以“外部身份目录—本地身份事实—组织层级—授权投影—远程消费—通知投递”的完整闭环为主，分析事实所有权、接口信任、事务一致性、并发容量和跨模块耦合，不按单个技术债组织。

## 1. 结论摘要

SystemMgmt 已经不只是一个“系统管理页面”，而是全仓共享的身份与访问基础设施。在同一个 Django App 内，它同时拥有：

1. 用户、登录、密码、OTP、认证绑定和登录审计；
2. 组织树、角色、菜单、应用资源和数据规则；
3. Provider Manifest、能力契约、集成实例和供应商 Adapter；
4. 企业目录同步、组织全量对账、IM 用户映射和同步运行；
5. Email、Bot、Webhook、NATS 等通知渠道；
6. 49 个 NATS handler 组成的远程目录、权限、设置、认证和通知接口；
7. 系统设置、网络白名单、操作日志和错误日志。

不含测试和 migration，模块约有 **22,033 行生产 Python**、**90 个测试文件**，注册 **16 个 DRF Router**。仓内其他 App 的生产代码中，至少有 **86 处导入语句、分布在 69 个文件**直接引用 `apps.system_mgmt`；OpsPilot、Alerts、JobMgmt、Core、CMDB 和 OperationAnalysis 是主要消费者。

SystemMgmt 的成熟度并不低。三项已有设计应明确保留：

- **Provider Runtime 是清晰的扩展 seam**：Manifest、Capability Adapter、Pydantic 结果和稳定错误码隔离了 Feishu、WeCom、AD 等供应商差异；
- **同步 Run 有可靠并发裁决**：唯一 running guard、source 行锁、heartbeat、stale 回收、短事务和锁顺序已经覆盖多数据库差异；
- **权限缓存有正确 fencing**：数据库单调 `UserPermissionVersion` 进入全部权限缓存键，物理删除失败也不会重新激活旧授权。

真正影响后续维护、扩展和安全性的，是四个结构性断点：

- **共享能力泄漏成共享模型**：调用方直接读取 `User`、`Group`、`Channel` 和 `GroupUtils`，身份目录没有形成比 ORM 更稳定的模块接口；
- **授权事实没有收敛**：`User.group_list/role_list` JSON、`Group.roles` M2M、`GroupDataRule.group_id/rules` 和 `UserRule` 同时表达成员、角色与数据范围；
- **远程信任契约处于双轨状态**：带 `current_team` 的 scoped handler 与无 scope legacy handler 并存，且注释明确说明 `actor_context` 仍来自消息体，不构成可信调用身份；
- **通知接口声明幂等键却没有幂等实现**：`dispatch_notification` 强制传 `delivery_key`，但只校验格式，后续没有持久化、唯一约束或 receipt；调用方超时重试可能重复发送。

建议继续保持模块化单体，不要先拆微服务。短期先关闭无签名和无范围入口、补通知 Delivery/Receipt；随后建立稳定 `DirectoryQuery`、`AccessQuery`、`NotificationCommand` 和 `IntegrationAdmin` 接口，逐模块移除跨 App ORM 直引。中期将 Membership、Assignment 和组织 Closure 收敛为规范事实，再删除 JSON 授权投影。

## 2. 图件

- Archify 交互式现状架构：[system-mgmt-current.architecture.html](../diagrams/system-mgmt-current.architecture.html)
- Archify 交互式身份权限数据流：[system-mgmt-identity-access.dataflow.html](../diagrams/system-mgmt-identity-access.dataflow.html)
- Archify 交互式目标架构：[system-mgmt-target.architecture.html](../diagrams/system-mgmt-target.architecture.html)
- Archify 可维护规格：[现状 JSON](../diagrams/system-mgmt-current.architecture.json) · [身份权限数据流最终 JSON](../diagrams/system-mgmt-identity-access.dataflow.json) · [目标 JSON](../diagrams/system-mgmt-target.architecture.json)

身份权限数据流曾交付 760 高度规格；多视口检查发现其在 1440×900 下纵向溢出 14px。依据 Archify 冻结交付规则，原规格 [system-mgmt-identity-access.dataflow.json](../diagrams/system-mgmt-identity-access.dataflow.json) 保留为交付证据，最终规格以 `v2` 为准。三张最终 HTML 均通过 9/9 showcase 检查、0 composition errors/warnings，以及 1440×900、1600×1000、1920×1080、2048×1320 明暗主题视觉检查。

HTML 支持明暗主题、缩放、搜索、关系追踪、聚焦视图、演示和 PNG/SVG 等导出；不依赖 draw.io。

![SystemMgmt 现状模块架构](../diagrams/system-mgmt-current.architecture.light.png)

![SystemMgmt 身份与权限核心数据流](../diagrams/system-mgmt-identity-access.dataflow.light.png)

![SystemMgmt 目标模块架构](../diagrams/system-mgmt-target.architecture.light.png)

## 3. 能力边界与事实所有权

### 3.1 建议明确六个能力域

| 能力域 | 核心职责 | 当前主要落点 | 应拥有的规范事实/规则 |
|---|---|---|---|
| Identity Directory | 用户身份、状态、认证凭据、登录生命周期 | `models/user.py`、login/auth services | Identity、Credential、AccountState、LoginDecision |
| Organization Graph | 组织节点、父子关系、移动、归档和恢复 | `models/user.py::Group`、`group_archive_service.py` | Organization、Closure、ArchiveState、MoveInvariant |
| Membership & Assignment | 用户成员关系、角色授予和数据范围授予 | User JSON、Group.roles、GroupDataRule、UserRule | Membership、RoleGrant、DataScopeGrant |
| Access Policy | 策略编译、继承、版本、查询和 explain | NATS permissions、GroupUtils、permission cache | PolicySchema、CompiledProjection、Generation、Decision |
| Integration Runtime | 集成实例、Provider 能力、目录/IM 同步运行 | `providers/`、`user_sync_service.py`、IM services | Integration、Capability、SyncRun、Checkpoint |
| Notification Delivery | 渠道能力、投递命令、幂等、receipt、重试和死信 | `nats/channels.py`、channel utils | Delivery、TargetReceipt、Attempt、ProviderResult |

HTTP、Login、NATS 和 Celery 都应只是 Interface/Job Adapter；它们不能再次定义用户范围、组织继承、幂等和通知终态。

### 3.2 SystemMgmt 不应继续把 ORM 当公共 API

当前调用方可以直接：

```text
from apps.system_mgmt.models import User, Group, Channel
from apps.system_mgmt.utils.group_utils import GroupUtils
```

这使调用方同时依赖表结构、JSON 表示、软删除语义、树遍历算法和缓存失效规则。任何 Membership 规范化或组织树索引优化都会变成全仓迁移。

目标公共面应收敛为：

```text
DirectoryQuery.get_users(scope, fields, page)
DirectoryQuery.get_organizations(scope, relation)
AccessQuery.authorize(principal, action, resource, context)
AccessQuery.explain(...)
NotificationCommand.submit(delivery_key, channel, targets, content)
IntegrationAdmin.run_sync(source, trigger, budget)
```

接口返回稳定 DTO，不返回 Django QuerySet、模型实例或 `group_list` 原始 JSON。

## 4. 现状代码结构

### 4.1 规模与热点

较大的生产文件包括：

| 文件 | 行数 | 主要职责 |
|---|---:|---|
| `services/user_sync_service.py` | 1,513 | Run、Provider 调用、心跳、用户/组织同步、全量对账、缓存失效 |
| `providers/adapters/feishu.py` | 1,458 | 飞书认证、分页、字段映射和能力实现 |
| `providers/adapters/wecom.py` | 992 | 企业微信能力实现 |
| `viewset/user_viewset.py` | 862 | 用户 CRUD、权限和批量操作入口 |
| `nats/channels.py` | 795 | 渠道查询、组织范围、公开投递、内部认证和具体发送 |
| `services/im_notification_service.py` | 505 | IM 映射同步与 Run |
| `viewset/group_viewset.py` | 500 | 组织管理和归档入口 |
| `tasks.py` | 498 | 密码、邮件、同步等任务 |
| `services/group_archive_service.py` | 488 | 组织子树锁定、归档、恢复和删除 |
| `nats/users.py` | 426 | scoped/legacy 用户目录和用户初始化 |
| `providers/adapters/ad.py` | 407 | AD 目录能力实现 |
| `utils/group_utils.py` | 400 | 树遍历、范围过滤和树 DTO |
| `nats/permissions.py` | 291 | 远程权限规则读取和变更 |

大文件不是统一问题：`user_sync_service.py` 和 `group_archive_service.py` 的相当部分复杂度来自真实并发不变量；`nats/channels.py`、`nats/users.py` 和 `nats/permissions.py` 则更像第二套 Application Layer，把协议、鉴权、ORM 查询和业务规则揉在 handler 文件中。

### 4.2 Provider Framework 是应深化的深模块

Provider Runtime 已具备：

- manifest 和 provider registry；
- capability adapter registry；
- Pydantic `CapabilityExecutionResult/Error`；
- 稳定、可判定 retryable 的错误；
- `capability_contract_service.py` 对 capability 状态、字段映射、schedule 和 IM mapping 的集中校验。

因此不建议为了缩短 Feishu/WeCom 文件而先拆 provider。优先让 Adapter 隐藏分页、限流、token 和供应商字段，向 Integration Runtime 暴露统一的 paged snapshot/cursor；不要把供应商分页与重试重新泄漏到同步服务。

### 4.3 同步 Run 的可靠性基础正确

用户同步 stale timeout 默认 6 小时，并根据数据库能力选择 `select_for_update`、`skip_locked` 或条件更新；Provider 阻塞期间用独立连接续 heartbeat，见 [user_sync_service.py:27](../../../server/apps/system_mgmt/services/user_sync_service.py#L27) 和 [user_sync_service.py:56](../../../server/apps/system_mgmt/services/user_sync_service.py#L56)。

写入阶段对 running 状态做 fencing，Run 被回收后旧 worker 不能继续落库，见 [user_sync_service.py:124](../../../server/apps/system_mgmt/services/user_sync_service.py#L124)。组织归档也有稳定锁集合、明确锁顺序和 `transaction.on_commit` 缓存失效。

这些机制应沉淀为共享 `SyncRunKernel`，同时供 UserSync 和 IMNotificationSync 使用；不要在重构时退回“Celery task 是否在跑”这种进程内状态判断。

## 5. 身份、权限与通知数据流

### 5.1 外部目录同步流

```text
IntegrationInstance + UserSyncSource
  → Capability Contract 校验
  → 创建唯一 RUNNING UserSyncRun
  → Provider Adapter 拉取 user_list + group_list
  → 完整结果留在本轮内存
  → 构造 child_map，递归同步组织
  → 用户按 batch 标准化与 upsert
  → 全量对账 stale 用户/组织
  → 推进受影响用户 Permission Version
  → Run success / partial / failed
```

当前 Provider 结果直接读取完整 `user_list` 和 `group_list`，见 [user_sync_service.py:531](../../../server/apps/system_mgmt/services/user_sync_service.py#L531)；组同步又构建完整 `child_map` 并递归 walk，见 [user_sync_service.py:1250](../../../server/apps/system_mgmt/services/user_sync_service.py#L1250)。

这在中小目录可接受，但容量近似：

```text
内存 = O(U + G + provider payload)
组织构建 = O(G) + 若干父节点名称查询
用户写入 = O(U / batch) 次事务与缓存代际推进
```

增长到十万级用户、多来源并行或 Provider 响应很大时，应支持 cursor/page checkpoint、每页输入摘要和 Run budget。全量删除对账只能在所有页面完成并校验 snapshot token 后执行，不能在单页失败时误删未出现用户。

### 5.2 授权事实与读取流

当前授权关系同时存在：

```text
User.group_list JSON                 用户所属组织投影
User.role_list JSON                  用户直接角色投影
Group.roles M2M                      组织角色授予
Group.allow_inherit_roles            组织继承开关
GroupDataRule.group_id + rules JSON  组织数据规则
UserRule(username, domain, rule)      用户规则关联
```

`User` 的两个 JSON 字段见 [user.py:17](../../../server/apps/system_mgmt/models/user.py#L17)，`Group.parent_id` 是没有 FK 的整数且同时持有 roles，见 [user.py:80](../../../server/apps/system_mgmt/models/user.py#L80)；数据规则又用 raw `group_id` 和 JSON，见 [group_data_rule.py:4](../../../server/apps/system_mgmt/models/group_data_rule.py#L4)。

读取时，`GroupUtils` 每次把全部活动组织的 `(id, parent_id)` 载入内存再遍历，见 [group_utils.py:22](../../../server/apps/system_mgmt/utils/group_utils.py#L22)；旧接口仍明确标注 N+1，见 [group_utils.py:104](../../../server/apps/system_mgmt/utils/group_utils.py#L104)。scoped NATS 查询还为每个组织构造一个 `group_list__contains` OR 条件，见 [users.py:142](../../../server/apps/system_mgmt/nats/users.py#L142)。

建议用 ORM 维护跨数据库兼容的 closure 表：

```text
OrganizationClosure(ancestor_id, descendant_id, depth, generation)
Membership(user_id, organization_id, state, source)
RoleAssignment(subject_type, subject_id, role_id, scope_id)
DataScopeAssignment(subject_type, subject_id, policy_id, scope_id)
```

禁止 raw SQL；组织 move/archive 只能经 Organization Graph service，在一个事务内更新规范关系、closure generation 和受影响权限代际。

### 5.3 权限缓存 fencing 应保留

`UserPermissionVersion` 是独立于用户生命周期的数据库单调代际，见 [user.py:69](../../../server/apps/system_mgmt/models/user.py#L69)。缓存模块明确将该代际嵌入权限和 token key，并在事务内推进，见 [permission_cache.py:47](../../../server/apps/core/utils/permission_cache.py#L47)。

这比单纯 Redis `delete_pattern` 更可靠：即使事务提交后的物理删除失败，旧 key 也不再匹配新 generation。后续 Policy Projection 应复用这个思想，将 key 进一步收敛为：

```text
access:{principal}:{organization}:{application}:{policy_generation}:{query}
```

### 5.4 通知投递缺少真实幂等边界

`dispatch_notification` 要求 `delivery_key` 非空且不超过 384 字符，见 [channels.py:405](../../../server/apps/system_mgmt/nats/channels.py#L405)。但校验之后，函数直接解析渠道、接收人和内容并调用 `send_msg_with_channel`，见 [channels.py:494](../../../server/apps/system_mgmt/nats/channels.py#L494)；`delivery_key` 没有进入任何查询、唯一约束、Outbox 或 Receipt。

因此当前真实语义是：

```text
调用方超时 / NATS 重试
  → 同一个 delivery_key 再次进入
  → 再次调用 Email/Bot/Webhook/NATS provider
  → 可能重复通知
```

应建立：

```text
NotificationDelivery(producer, delivery_key, payload_hash, status)
  UNIQUE(producer, delivery_key)
NotificationTargetReceipt(delivery_id, target_key, status, attempts, provider_receipt)
NotificationOutbox(delivery_id, target_receipt_id, next_attempt_at, lease_owner)
```

同 key、同 payload 返回已有结果；同 key、不同 payload 失败关闭。外部 Provider 未必支持 exactly-once，因此系统承诺应是“数据库唯一接收 + 每目标可恢复 at-least-once + 有 receipt 的重复抑制”，不能声称绝对 exactly-once。

## 6. 结构性不合理设计与影响

| 优先级 | 架构主题 | 现状 | 维护/扩展影响 | 并发/性能/安全影响 |
|---|---|---|---|---|
| P0 | 通知幂等契约缺失 | `delivery_key` 只校验不持久化，成功后直接返回 delivered | 每个调用方各自维护 ledger、重试和补偿，语义持续分叉 | 超时重试可重复发信/发 Bot/复制告警；无统一 receipt 和死信 |
| P0 | 内部事件认证默认兼容放行 | `ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH` 默认 `true`；无签名请求可走 warning 后放行 | 新调用方容易继续依赖旧路径，兼容窗口无法自然退出 | 消息总线 ACL 或 subject 配置错误时，业务代码不能独立证明调用身份 |
| P0 | scoped 与 legacy NATS 双轨 | `get_group_users/get_all_users/search_users` 等无可信 scope 接口仍注册；scoped 的 actor_context 来自消息体 | 每次新增远程能力都要判断信任模型和兼容路径 | 可枚举范围依赖总线外部信任；调用方声明不能作为授权主体 |
| P1 | 授权事实重复 | User JSON、Group M2M、raw group_id、规则 JSON 和 UserRule 并存 | 表示迁移和规则变更需要多处同步；调用方理解内部 shape | 更新遗漏导致授权漂移；JSON contains/overlap 的数据库差异与查询成本上升 |
| P1 | 组织图没有规范关系层 | `parent_id` 是整数，不具 FK；后代查询加载整棵树，旧接口递归 N+1 | cycle、orphan、move 和 archive 不变量散落在 service/helper | 高频 scope 查询 O(G)；深树递归与大 OR 条件增加延迟和内存 |
| P1 | 跨模块模型直引 | 86 处生产导入、69 个文件依赖 SystemMgmt 内部实现 | 任何表/JSON/软删除变化形成全仓修改，无法局部测试 | 调用方可绕过统一 scope、缓存失效和审计入口 |
| P1 | NATS handler 成为第二应用层 | 49 个 handler 内含鉴权、ORM、DTO、发送和兼容逻辑 | HTTP 与 NATS 同一能力容易行为漂移，契约无法版本化 | unbounded query/page、消息身份和重试策略不统一 |
| P1 | 完整目录快照同步 | Provider 返回完整 user/group list，本轮构建完整 child map | 不易断点续跑、按页审计或限制单次资源 | 大目录占用 O(U+G) 内存；失败后重拉全部，长 Run 扩大 stale 窗口 |
| P2 | 模型保存含基础设施副作用 | `User.save()` 在事务内直接清权限缓存 | 任意 profile 更新都会触发权限代际/缓存路径，模型难复用 | 大批更新若未走 bulk 路径会产生高频 cache/DB 操作 |
| P2 | Provider Adapter 体量大 | Feishu 1,458 行、WeCom 992 行 | 能力增多后单文件导航困难 | 主要风险可由分页预算和端口测试控制，不应优先机械拆分 |

内部认证兼容开关默认值见 [internal_event_auth.py:129](../../../server/apps/core/utils/internal_event_auth.py#L129)。SystemMgmt 的 `_accept_internal_request` 在签名失败且未传 auth 时检查该兼容开关并放行，见 [channels.py:315](../../../server/apps/system_mgmt/nats/channels.py#L315)。legacy 目录接口代码已明确标为限时风险接受，截止 2026-09-04，见 [users.py:25](../../../server/apps/system_mgmt/nats/users.py#L25)。

## 7. 目标架构

目标仍是一个 Django 模块化单体，但内部依赖只能朝向稳定接口：

```text
HTTP / Login / NATS v2 / Celery
  → SystemMgmt Application Interface
      → Identity Directory
      → Organization Graph
      → Membership & Assignment
      → Policy Compiler & Query
      → Integration Sync Runtime
      → Notification Delivery

Canonical Directory Store
  → Access Projection Store(generation)
  → Versioned Read Cache

SyncRun / Checkpoint + Notification Outbox / Receipt
  → Provider & Channel Ports
```

### 7.1 深模块接口

每个 Module 要隐藏不变量，而不是只把文件搬目录：

- `IdentityDirectory` 隐藏账号状态、密码、OTP、认证绑定和用户生命周期；
- `OrganizationGraph` 隐藏 cycle/orphan 检查、closure、move、archive 和 restore；
- `AssignmentService` 隐藏 Membership、RoleGrant 和 DataScopeGrant 的唯一性与来源；
- `PolicyService` 隐藏继承、schema version、compile、generation 和 explain；
- `SyncRuntime` 隐藏 provider cursor、checkpoint、budget、heartbeat 和 reconciliation；
- `NotificationDelivery` 隐藏 delivery claim、目标 receipt、attempt、retry 和 dead letter。

### 7.2 什么时候才考虑拆服务

至少满足以下两项再考虑把身份/通知拆出 Django 进程：

- 需要独立部署、独立 SLO 或独立安全团队治理；
- 授权查询吞吐明显高于业务模块并需要独立扩缩；
- 企业目录同步与 Web 请求存在持续资源争抢，队列舱壁仍不能满足；
- 多个仓库/产品共同消费且版本契约已经稳定。

在此之前，先用应用接口、端口、队列和表级事实边界解决耦合。过早网络化只会把当前 ORM/JSON 耦合变成 RPC payload 耦合。

## 8. 优化路线与优先级

### 8.1 P0：1—2 个迭代内

#### A. 落通知 Delivery、Receipt 和 Outbox

1. 新增 `(producer, delivery_key)` 唯一约束和 `payload_hash`；
2. `dispatch_notification` 只做命令校验与 claim，不在 NATS handler 内直接调用 Provider；
3. 每个渠道/接收目标形成 TargetReceipt，Worker 使用短 lease 领取；
4. 重试读取已有 receipt，区分 retryable、permanent failure 和 unknown；
5. Alerts、APM、OperationAnalysis 等调用方删除各自“收到 response 即成功”的重复判定。

验收：同 key 并发 100 次只产生一个 Delivery；对每个目标最多一个 active attempt；worker 崩溃后可恢复；同 key 不同 payload 失败关闭。

#### B. 关闭无签名内部事件默认放行

1. 把兼容开关默认值改为 false；
2. 盘点调用方并配置 caller-specific current/previous key；
3. unsigned 请求只计量和拒绝，不再 silent fallback；
4. 删除跨域命名的 `ALERTS_...` 全局开关，改为 SystemMgmt InternalEventAuth policy；
5. 保留密钥轮换窗口，不保留无签名窗口。

#### C. 完成 NATS v2 scoped cutover

1. principal 由 NATS transport/ACL 注入，禁止从消息体 `actor_context` 自证身份；
2. 所有目录查询必须包含 audience、tenant/current_team、字段白名单和 page limit；
3. 2026-09-04 前移除 `get_group_users/get_all_users/search_users` 等 legacy subject；
4. 注册表测试从“必须保留 legacy”改为“legacy 不得注册”；
5. 对拒绝、越权和返回行数建立指标。

### 8.2 P1：2—4 个迭代

#### D. 建立 SystemMgmt Application Interface

先在当前 App 内建立 Facade/Port，再逐消费者迁移：

1. Core/current_team 与认证后端；
2. Alerts、CMDB、JobMgmt；
3. OpsPilot、OperationAnalysis；
4. Monitor、Log、PatchMgmt、NodeMgmt；
5. 删除外部 `from apps.system_mgmt.models/utils` 直引门禁。

每迁移一个调用方，都应删除旧导入，不保留长期双入口。

#### E. 规范化 Membership、Assignment 和 Organization Closure

1. 新表和约束先建好；
2. 用管理命令 dry-run 校验 JSON、M2M 与规则间差异；
3. 一次性 backfill，生成 reconciliation 报告；
4. 短维护窗口切换唯一写入口和读取投影；
5. 验证权限代际、API token、菜单和数据范围；
6. 删除 JSON 双写与旧读取，避免长期影子设计。

Closure 使用 Django ORM 维护，禁止 raw SQL；需要覆盖 move、archive、restore、cycle、并发 move 和大子树测试。

#### F. 版本化 Policy Projection

把自由 JSON 规则升级为带 schema version 的 typed policy：

```text
PolicyDefinition(schema_version, application, action, resource_type, expression)
PolicyGeneration(version, status, compiled_at)
CompiledGrant(principal, organization, application, action, resource_scope, generation)
```

读取只查 active generation；重建失败不污染在线授权；`explain` 返回命中的 grant、继承链和 generation。

### 8.3 P2：中长期

- Provider 改为分页/cursor 协议，Run 持久化 page checkpoint、snapshot token 和 resource budget；
- UserSync、IMSync、通知投递使用独立 Celery queue、并发上限和 SLO；
- 将 `User.save()` 中的权限副作用移到显式 application command，普通 profile 更新只失效必要投影；
- 对 Integration Adapter 按 capability 文件拆分，但保持一个 Provider Facade；
- 建立目录、授权和通知 contract tests，供所有仓内消费者复用。

## 9. 开发同学后续设计提醒

1. **消息体不能自证身份**：`actor_context`、`is_superuser`、organizations 等字段只能是请求参数；可信 principal 必须来自认证/传输层。
2. **所有公共目录接口必须显式 scope**：没有 tenant/current_team、字段白名单和 page limit 的新接口不得合入。
3. **不要再暴露 ORM/QuerySet**：跨模块返回 DTO 或 ID；禁止新增 `apps.system_mgmt.models` 外部导入。
4. **组织变更只能走一个入口**：禁止直接改 `parent_id`、`is_delete`、Membership 或 Group roles；Application Service 负责不变量、closure 和 permission generation。
5. **权限正确性不能只依赖 Redis delete**：任何授权变更必须在同一数据库事务推进 generation，物理清理只做资源回收。
6. **幂等键必须进入唯一约束**：只校验 key 格式不等于幂等；需要 payload hash、receipt、attempt 和冲突语义。
7. **外部发送先记录意图**：数据库提交后由 Outbox Worker 执行；不要在业务事务、NATS handler 或 model save 内直接发消息。
8. **同步删除必须在完整快照之后**：分页中途、Provider 部分失败或 snapshot token 变化时禁止执行 stale reconciliation。
9. **保持多数据库兼容**：组织 closure、claim、批量迁移统一使用 Django ORM，遵守仓库禁止 raw SQL 的红线。
10. **大文件按不变量拆，不按行数拆**：Provider Adapter、Sync Run、Organization Graph 可大，但外部接口必须窄，事务边界必须可测试。
11. **不保留长期双读双写**：迁移可以有 dry-run、backfill 和短切换期，但验收后立即删除 JSON 影子投影和 legacy subject。
12. **失败必须可观测**：至少记录 caller、scope、generation、delivery_key、run_id、checkpoint、retryable code 和拒绝原因，严禁记录密码、token 或 provider secret。

## 10. 建议验收指标

| 主题 | 指标 |
|---|---|
| 模块边界 | SystemMgmt 外部生产代码直接导入 model/utils 数量最终为 0 |
| 远程授权 | legacy subject 注册数为 0；100% 请求具有 transport principal 与显式 scope |
| 通知可靠性 | delivery claim 冲突率、重复抑制数、receipt 终态率、unknown/死信积压可观测 |
| 组织查询 | 后代/祖先查询不再每请求加载全表；P95 与组织总量增长近似稳定 |
| 权限一致性 | 任意授权变更提交后旧 generation 立即不可读；缓存删除失败测试仍通过 |
| 同步容量 | 峰值内存受 page budget 约束；可从 checkpoint 恢复；不完整快照不执行删除 |
| 迁移正确性 | Membership/Assignment backfill 差异为 0；无长期双写和 fallback |
| 安全 | unsigned 内部事件拒绝率可观测且最终为 0；无消息体自声明提权路径 |

## 11. 推荐先做什么

第一批改动不要同时重写身份表和权限引擎。建议顺序：

```text
Notification Delivery/Receipt
  → InternalEventAuth 默认拒绝
  → NATS v2 scoped cutover
  → SystemMgmt Application Interface
  → Membership/Assignment + Organization Closure
  → Policy Projection generation
  → Provider 分页 checkpoint 与队列舱壁
```

前三项直接消除重复通知和远程信任风险；Application Interface 为后续事实迁移建立可控 seam；最后再替换 JSON 授权表示，能避免全仓消费者与数据库模型同时震荡。

</details>
