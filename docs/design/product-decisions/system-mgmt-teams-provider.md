# 系统管理 Teams 集成产品决策记忆

- 最近更新：2026-12-31

## 产品定位

在系统管理集成中心新增 **BK-Lite 企业版** Microsoft Teams provider，复用现有
`IntegrationInstance` 与 IM 通知渠道，而不是平移 WeOps IM 插件或 CMSI 通道。
对象是 **Microsoft 365 工作租户中的企业 Teams**（Entra 工作/学校账号），不含个人免费 Teams。
社区版 builtin 不含该 provider。

## 已确认范围

- 一对一 `im_notification` 已交付：集成实例、连接测试、账号关联，以及按关联结果发送。关联规则见 `docs/design/product-decisions/im-account-association.md`。
- 发送形态对齐 WeOps 通知：一个委托工作账号对多个收件人分别建立 1:1 私聊（多次一对一，不是群发）。
- 本次交付登录页 Entra 授权码 `login_auth`、扁平 `user_sync`，以及事故协同 `im_group`。
- Bot、Tab SSO、在 Teams 里打开控制台仍不做。

## 已确认设计决策

- 「在 Teams 里打开 BK-Lite」属于单点登录 / Tab 免登，与 `login_auth` 授权码回调不是同一条链路；本次仍不做，也不因登录或建群去上架 Teams 应用包。
- 通知走 Graph + 委托账号 ROPC（与 WeOps `send_teams_weops` 同类），BK-Lite 只需出站访问 Entra / Graph；不要求 Bot Messaging endpoint。
- 收件人必须是本租户工作账户（Graph 用户对象 id）。个人 Teams 账号、未入目录的外部联邦用户不在接收范围内。
- 外部稳定身份与接收标识使用 Graph 用户 `id`；邮箱可用于匹配，不作为主键。
- Entra 应用（租户 ID、客户端 ID、客户端密钥）放在基础连接；委托工作账号 UPN 与密码放在 IM 应用通知连接配置。应用令牌仍用于拉用户和建 chat，委托账号用于发消息。登录不使用该委托账号。
- 账号关联更新拉人对齐飞书 `page_size`：第一页自报 `$top=999` 且 `$filter=userType eq 'Member'`，跟 `@odata.nextLink`，100 页帽，超限失败不截断。不靠 Graph `@odata.count` 驱动分页。两到三万工作账号约 21–31 页。通知渠道不再自己同步映射。
- 基础连接 `tenant_id` 必须是目录 GUID。域名、`common` 等非 GUID 在配置校验阶段拒绝。
- 登录走授权码，不走委托通知账号。授权地址使用实例 `tenant_id`，不用 `common`。启动登录时保存当时算出的完整 `redirect_uri`，回调复用该值换票。个人账号、来宾和未匹配用户默认拒绝，不自动建号。
- 用户同步只拉 Member，不生成下级组织；用户进入管理员指定的本地根组织。根范围字段用本地哨兵 `__local_root__`，不提供部门树。
- 事故建群复用现有 Incident IM 状态机。Graph 群聊至少 2 人，由适配器把委托账号算进去。
- Entra 应用需登记平台回调地址。登录需委托权限 `User.Read`；用户同步需应用程序权限 `User.Read.All`；事故建群需应用程序权限 `Chat.Create` 和 `ChatMember.ReadWrite.All`；确认已有群需应用程序权限 `Chat.ReadBasic.All`；发消息需委托权限 `User.Read` 和 `ChatMessage.Send`。委托账号仍须允许无 MFA 的 ROPC，供发消息使用。

## 明确后置

- Teams 客户端内嵌控制台、Tab SSO、从 Teams 应用入口免登。
- Azure Bot、应用包上架、公网 Messaging endpoint。
- Adaptive Card 一对一通知、Tab 深链、中国区 21Vianet。
- 个人免费 Teams、来宾/外部访问用户作为通知或登录对象。
- 按部门或安全组生成下级组织。

## 仍待确认

- 无。

## 已替代决策

- 2026-08-27 曾把登录页 Entra 授权码列为已确认首期范围；2026-09-08 收窄为仅通知渠道，登录整段后置。
- 通知通道曾在 Bot 与 ROPC 之间待确认；2026-09-08 按实施成本与 WeOps 对照，首期定为 ROPC + 多次 1:1。
- 2026-11-13 仍把 `login_auth`、`user_sync`、`im_group` 列为后置；2026-12-30 按 `p398_1248` 纳入本次范围。

## 决策来源

- 2026-08-27：用户确认 Teams 内打开 BK-Lite 不在范围内。
- 2026-09-02：对照 WeOps 后确认 ROPC 比 Bot 更适合内网出站；Bot 需入站入口。
- 2026-09-08：用户确认要做 Teams provider，首期只做通知渠道，且对象为企业版 Teams。
- 2026-09-09：用户确认只把委托 UPN/密码挪到 IM 应用通知 Tab，Entra 三项留在基础连接。
- 2026-09-14：用户确认当前租户约两到三万工作账号；拉人按 `$top=999` + Member 过滤，不靠 Graph 总数。
- 2026-12-30：用户确认本次补齐工作账号登录、同步进指定本地根组织，以及事故协同建群。
