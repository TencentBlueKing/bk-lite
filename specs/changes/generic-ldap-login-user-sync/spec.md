# 通用 LDAP 登录认证与用户同步（社区版）

Status: implemented

## Problem Statement

社区版集成中心已有内置 Active Directory。它能完成 LDAP 连接、登录和用户同步，但默认规则按 AD 提供：登录标识是 `sAMAccountName` / `userPrincipalName`，用户对象类是 `user`，过滤条件依赖 `objectCategory` 和 `sAMAccountName`。这些默认值不能直接接入 OpenLDAP 等通用目录。

CTeam `p398_1226` 要求新增通用 LDAP，用于目录账号登录，并按目录范围管理用户和组织。验收以 OpenLDAP 为准。现有 AD 类型和已配置实例的登录、同步行为必须保持不变。

## Solution

新增社区内置 Provider `ldap`，显示名「通用 LDAP」，声明 `login_auth` 与 `user_sync`。管理员在集成中心配置目录连接后，可启用登录认证和用户同步。登录页对 `ldap` 绑定使用与 AD 相同的账号密码表单。

## User Stories

1. As a 系统管理员, I want 在社区版集成中心创建「通用 LDAP」实例并配置无加密、LDAPS 或 StartTLS, so that 可以接入 OpenLDAP。
2. As a 系统管理员, I want 加密连接默认校验证书，并可配置内部可信 CA, so that 客户内网目录也能安全连接。
3. As a 系统管理员, I want 连接测试区分连接失败、凭证错误、证书校验失败和 Base DN 不存在, so that 排查时能看到具体原因。
4. As a 目录用户, I want 使用 `uid` 和目录密码登录, so that 不必另建一套本地密码。
5. As a 普通登录用户, I want 登录失败时只看到通用失败提示, so that 目录内部信息不会暴露。
6. As a 系统管理员, I want 按 OpenLDAP 默认规则同步层级或平铺目录, so that 用户和组织进入指定本地根组织，重复同步不重复创建。
7. As a 已使用 Active Directory 的管理员, I want 现有 AD 实例的登录和同步行为保持不变, so that 本期新增不影响存量。

## Implementation Decisions

- Provider 键为 `ldap`，放在 `server/apps/system_mgmt/providers/builtin/ldap/`。能力只有 `login_auth` 与 `user_sync`。
- 基础连接字段：
  - `connection_url`、`bind_dn`、`bind_password`、`timeout`
  - `base_dn`：连接级 Base DN。登录查询范围默认使用它
  - `connection_mode`：`none` | `ldaps` | `starttls`，默认 `ldaps`
  - `verify_cert`：加密连接默认 `true`
  - `ca_cert`：可选内部 CA PEM，按密钥存储
- 登录能力字段：
  - `login_search_base`：可空，空则使用 `base_dn`。与同步 `root_dns` 相互独立
  - `user_object_class`：默认 `inetOrgPerson`
  - `login_auth_identity_field`：默认 `uid`，允许改成其他属性名
- 同步业务字段：
  - `root_dns`：沿用现有多 DN 文本约定
  - `user_object_class` 默认 `inetOrgPerson`
  - `user_filter` 默认 `(uid=*)`
  - `organization_object_class` 默认 `organizationalUnit`
  - 字段映射默认 `username -> uid`，`display_name -> cn`，`email -> mail`
- 登录查找按对象类和登录标识搜索。0 条、多于 1 条、空密码都拒绝。找到唯一用户后用该用户 DN bind。`external_user` 必须带绑定字段，默认 `uid`。
- OpenLDAP 不把 DN 作为普通属性返回。搜索结果里的 `distinguishedName` 为空时，用条目 DN 回填，登录 bind 和用户同步都依赖这个值。
- 复用现有登录绑定和未匹配用户处理。未匹配动作默认拒绝，不自动创建账号。
- 登录失败给普通用户的 `authenticate` 摘要不得包含 DN、过滤器或目录诊断。管理员连接测试把具体原因写入 `detail`。
- 连接测试区分：连不上 `provider.request_failed`，凭证错误 `provider.auth_failed`，证书校验失败 `provider.request_failed` 且 detail 标明证书，Base DN 不存在 `provider.invalid_config` 且 field 为 `base_dn`。
- 用户同步继续产出 `user_list`、`group_list`、`local_root_scope_id`，交给现有 `user_sync_service`。有下级组织时在管理员指定的本地根下生成；没有下级时用户直接归入该根。多个同步范围重叠时按 DN 去重。
- 查询超时、超限或结果不完整时本次同步失败，不修改已同步用户和组织。范围内确实没有用户时，仍按现有全量同步处理。
- `common/ldap.py` 只增加可选 TLS、StartTLS 和自定义查找参数。AD 现有调用签名和默认值不改。`ldap3` 2.9.1 的 `Tls.validate` 默认是 `CERT_NONE`，LDAP 加密连接必须显式 `CERT_REQUIRED`。
- 登录页 `BINDING_PASSWORD_PROVIDER_KEYS` 与移动端 `PASSWORD_PROVIDER_KEYS` 加入 `ldap`。登录日志标签为「通用 LDAP」。
- 不改 AD Manifest、默认过滤、登录标识白名单和 SSL 选项。

## Testing Decisions

- Provider 包测试：manifest 含登录和同步；默认连接模式为 `ldaps`；登录默认标识为 `uid`；同步默认过滤为 `(uid=*)`。
- 登录适配器对 LDAP 打桩：`uid` 登录成功；错密、空密、未找到、多匹配失败；失败摘要不含 DN 或过滤器。
- 连接测试对 LDAP 打桩：区分连接失败、凭证错误、证书校验失败、Base DN 不存在。
- 用户同步适配器对 LDAP 打桩：层级目录生成下级组织；平铺目录用户归入拉取根；重叠 DN 去重；搜索失败返回失败结果。
- 未匹配登录：绑定默认拒绝时，目录认证成功但本地没有用户则不建号。
- 回归：现有 AD provider、LDAP search、provider loader 测试继续通过。
- 前端：`ldap` 绑定走 `binding-password`。
- 云端默认没有 OpenLDAP。真实目录登录不作为本变更的自动化通过条件。

## Out of Scope

- LDAP 用户组及成员关系同步。
- 目录中的账号锁定、禁用状态映射。
- 高级分页和查询性能调优配置。
- 以 OpenLDAP 以外的目录服务作为交付和验收范围。
- 修改现有 Active Directory 集成类型或已配置实例的行为。

## Further Notes

- 需求来源：CTeam `p398_1226`。
- AD 实现对照：`server/apps/system_mgmt/providers/builtin/ad/`。
- 登录绑定未匹配策略见 `specs/changes/login-auth-unmatched-create/spec.md`。
