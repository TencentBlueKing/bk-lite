# 集成中心 Teams 登录、同步与事故建群

Status: done

对应 CTeam 需求 `p398_1248`。在现有企业版 `teams` 实例上增加 `login_auth`、`user_sync`、`im_group`。一对一 `im_notification` 与群聊小助手 `teams_bot` 保持不变。

## Problem Statement

企业 Microsoft 365 / Teams 租户已经能用 BK-Lite 发一对一通知，但员工还不能用工作账号登录，管理员也不能把租户用户同步进指定本地根组织，事故协同也不能选 Teams 建群。登录、同步、建群都要落在同一条企业版 Teams 实例上，不能另做一套页面或状态机。

## Solution

管理员在现有 Teams 实例上启用登录认证、用户同步和群协作。登录走登录页 Entra 授权码，复用现有登录绑定；未匹配用户默认拒绝。用户同步拉取本租户 Member，不生成下级组织，全部进入管理员指定的本地根组织。事故协同按现有 Incident IM 状态机发现声明了 `im_group` 的通道，由 Teams 适配器建 Graph 群聊、拉人和发消息。

## User Stories

1. As a 系统管理员, I want 在现有 Teams 实例上启用登录认证, so that 员工从登录页跳转本租户 Entra 授权，而不使用个人 Microsoft 账号。
2. As a 员工, I want 用已同步或已匹配的工作账号登录, so that 来宾、个人账号和未匹配用户进不了控制台。
3. As a 系统管理员, I want 把 Teams 工作账号同步进我指定的本地根组织, so that 不必按部门或安全组生成下级组织。
4. As a 事故负责人, I want 在事故协同里选择已就绪的 Teams 通道建群, so that 已映射成员进入同一个 Graph 群聊并收到后续消息。
5. As a 安全与合规相关的实现约束受众, I want 日志和接口回显不出现客户端密钥、用户密码、access token 或授权码, so that 生产日志可开给运维看。

## Implementation Decisions

- 包仍放在 `enterprise/server/apps/system_mgmt/enterprise/providers/builtin/teams/`。社区 builtin 不含 `teams`。社区 loader 继续在企业 overlay 存在时扫描该包。
- 基础连接字段变更时重置 `login_auth`、`user_sync`、`im_notification`、`im_group`。
- 基础连接 `tenant_id` 必须是目录 GUID。域名、`common` 等非 GUID 在配置校验阶段拒绝。
- 登录走授权码，不走委托通知账号，不做 Tab SSO / JSAPI。授权地址使用实例 `tenant_id`，不用 `common`。默认授权地址 `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize`。启动登录时把当时算出的完整 `redirect_uri` 写入认证请求；回调复用该值再传给 `authenticate`，不按回调请求 Host 重算。
- 登录成功后读取当前用户。稳定身份是 Graph `id`。默认外部匹配字段 `id`。Guest、`#EXT#`、个人账号和租户不匹配一律拒绝。未匹配用户沿用绑定默认拒绝，不自动建号。
- 用户同步复用现有目录 Member 列表。`list_departments` 返回空列表。用户不带下级 `department_ids`。同步表单声明 `root_scope`，`input_mode` 为 `manual_input`；适配器 `resolve_root_scope_value` 固定返回 `__local_root__`。缺字段不得回落到 `department_select`。
- 同步用户对象带 `id`、`user_id`（同 Graph `id`）、`name`、`mail`、`email`（同 `mail`）、`userPrincipalName`、`mobile`。用户名默认映射 Graph `id`。账号关联拉人继续只服务 IM 映射，不创建平台用户。
- `im_group` 实现现有 `BaseIMGroupAdapter`。成员标识用 Graph 用户 `id`，与账号关联默认接收字段一致。建 `chatType=group`，`topic` 用事故名称。Graph 群聊至少 2 人，适配器把委托账号算进去；事故侧仍保持至少一名负责人已映射即可建群。发送继续走委托用户令牌，与一对一相同。
- 事故协同入口走 `IncidentIMChannelGateway`，按 manifest 是否声明 `im_group` 且存在 adapter 发现通道。不为 Teams 另写事故状态机。不改社区 `IMGroupRuntimeService`。
- 适配器返回 `chat_id`、`joined_member_ids`、`invalid_member_ids`、`failed_member_ids`；群不存在时用 `provider.group_not_found`。
- 前端登录页、集成中心、用户同步和事故协同按现有 manifest / 通道列表出入口，不新做 Teams 专用页面。
- 日志沿用现有 Teams 稳定模板；不得记录密钥、密码、token、授权码或响应正文。

Entra 应用需登记平台回调地址。登录需委托权限 `User.Read`；用户同步需应用程序权限 `User.Read.All`；事故建群需应用程序权限 `Chat.Create` 和 `ChatMember.ReadWrite.All`；确认已有群需应用程序权限 `Chat.ReadBasic.All`；发消息需委托权限 `User.Read` 和 `ChatMessage.Send`。委托账号仍须允许无 MFA 的 ROPC，供发消息使用。

## Testing Decisions

- 只测对外行为：manifest 能力集合、授权 URL 含租户且不含 `common`、换票与拒绝来宾、同步不建下级组织且根范围是 `__local_root__`、建群时带上委托账号、拉人、发消息、群不存在错误码、日志不含密钥。
- 企业定向测试：`apps/system_mgmt/enterprise/tests/test_teams_*.py`。现有一对一测试继续通过。
- 社区：`test_provider_loader.py` 的社区包集合不变；集成中心展示契约随 pack 描述更新。
- 事故协同现有飞书/企微测试继续通过。不把真实 Microsoft 租户闭环作为本机单测门禁。

## Out of Scope

- Teams 客户端内打开控制台、Tab SSO、Azure Bot、应用包上架。
- 按部门或安全组生成下级组织。
- 改造一对一 HTML 通知和群 Webhook Adaptive Card。
- 个人免费 Teams、世纪互联专项。
- 移植 WeOps 未验签 JWT 免登和 Excel 导入。

## Further Notes

产品决策见 `docs/design/product-decisions/system-mgmt-teams-provider.md`。上一期通知规格见 `specs/changes/teams-im-notification-provider/spec.md`。事故建群状态机见 `specs/changes/enterprise-incident-im-group/spec.md`。
