# 身份、授权与审计的产品边界

本文保留身份相关的长期安全决策。内容来自旧能力文档，代码对照基线为 `517f0dbc`。标为验收边界的内容不能仅凭本文认定已通过生产验证。

## 认证完成后才授予访问

启用 OTP 的账号先验证密码，再验证一次性 challenge。第一阶段只能返回 challenge 和 `temporary_pwd`，不得签发访问令牌或设置登录 Cookie。challenge 有五分钟有效期，成功使用后失效。失败次数同时按账号和来源计数，不能靠轮换转发头绕过账号限制。OTP 绑定、二维码生成只操作已认证的 `request.user`，不得接受其他用户名来修改密钥。重新生成二维码会废弃原绑定。

临时密码账号即使完成 OTP，也必须先改密码才能访问受保护资源。这是服务端访问边界，前端跳转不能单独证明限制有效。登录成功日志以完成认证并签发凭据为准，进入 OTP 挑战不算成功。

登录 Cookie 由服务端设置和清除，保留 `HttpOnly`、`Secure`、`SameSite=Lax`、根路径及登录有效期。前端不能用 `document.cookie` 写入登录令牌。新令牌带唯一 `jti` 和标准 `exp`，注销撤销当前令牌并清理授权缓存。撤销记录只需保留到令牌自然过期。

旧文档的“一个发布周期内接受无 jti/exp 的令牌”是迁移安排，不能升级为永久兼容承诺。本次没有确定其移除版本，也没有验证缓存故障时注销是否仍可靠。

## API Token 不能绕过授权

API Token 与 Web Token 使用相同的用户角色、组织继承和菜单权限。`api_pass` 仅表示已经完成一种认证，不是跳过 `HasRole` 或 `HasPermission` 的授权凭据。普通用户缺少权限返回拒绝，超级管理员沿用既有权限例外。不要把其他模块的容量、数据边界也推断成超级管理员可绕过。

权限缓存绑定独立且单调推进的用户权限代际。角色、组织继承、角色菜单或应用授权变更，要在同一事务推进代际。旧计算结果不能写入新代际，跨 Worker 的旧缓存也不能继续生效。删除并重建同名同域用户不能复用旧权限。停用基础用户或系统用户后，API Secret 立即失效；恢复有效主体可以继续使用原密钥。

首次发布版本化权限缓存必须排空旧 Worker，回滚也先排空新 Worker。具体操作继续查阅 `docs/operations/api-token-permission-cache-rollout.md`。不通过删除或改写 API Secret 完成回滚。

创建对象时，提交的组织必须在操作者可管理范围内。更新时校验新增组织。未提交组织字段不额外变更组织，移除已有组织不要求新增组织授权。这些字段规则不替代对象自身的访问权限。

外部应用与默认 `user` 角色在同一事务创建，失败一起回滚。删除外部应用同步清理对应角色，内置应用不可借此删除。只有获授应用角色的用户才看到外部应用入口。

## 审计保留当时事实

操作日志保留对象名称快照和实际结果。`success` 表示生效，`accepted` 仅表示受理，`failure` 表示失败，空值表示未记录。失败后重试成功是两条记录，不把失败覆盖成成功。变更来自已生效的 `before_data` 和 `after_data`，不能从请求值或摘要推断。

操作日志写入、读取和导出统一递归隐藏密码、令牌、密钥和 OTP 字段，旧数据读取同样要脱敏。日志写入失败不改变主业务返回值。失败原因使用返回给用户的有界原因，不能借此保存原始异常 payload。用户操作审计与运行日志职责不同，不能把任务最终结果倒填为“提交成功”。

无法匹配平台用户的登录失败记录只对根组织 `Default` 的超级管理员可见。其他组织不能看到这些未归属记录；用户已删除也不能把历史成功记录作为未归属失败记录开放。

## 已核对的代码入口

`server/apps/core/decorators/api_permission.py` 的两个装饰器没有 API Token 直接放行分支。`server/apps/system_mgmt/otp_challenge.py` 有账号级计数和 challenge 生命周期。`server/apps/system_mgmt/utils/token_blacklist.py` 实现撤销缓存。对应回归入口包括 `test_otp_login_flow_service.py`、`test_otp_security_policy.py`、`test_permission_version_invalidation.py` 和 `test_operation_log_write_and_query.py`，均在 `server/apps/system_mgmt/tests/`。本次只读代码与测试入口，没有运行认证集成测试。

## 谁可以创建账号和改变归属

- **能登录不等于允许建号。** 内置账号不走自动创建。外部登录以具体认证绑定的策略为准。飞书、企微、蓝鲸默认拒绝未匹配用户，管理员可以明确改为创建。微信的默认动作及空组织例外单独保留。绑定未指定组织时，新用户加入 `OpsPilotGuest`。需要补查目录时，接口失败不得建号，成功返回空档案则可用已确认的身份建号。已有用户只追加明确指定的组织，不用登录资料覆盖角色、联系方式或原有组织。此决定取代早期按厂商写死的限制。[登录绑定](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/login-auth-unmatched-create/spec.md#L26-L34) [取代范围](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/login-auth-unmatched-create/spec.md#L55-L59)
- **同步源管本源归属，管理员管本地追加项。** 重同步更换本源部分，保留本地部分。手工保存不能移除本源组织或混入另一同步源的组织。只有完整同步成功才能对账删除，不能因单批失败把缺少的用户当作离职。外部禁用值缺失或不可识别时，不能把本地已禁用账号重新启用。源侧删除账号后，追加的本地组织也不能维持访问。[分工](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/synced-user-append-local-org/spec.md#L22-L34) [禁用和对账](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/user-profile-fields-and-sync-disable/spec.md#L36-L40)
- **多目录切换要保住原授权。** AD 从单个起始目录改为多个时复用现有根及匹配的组织 ID，避免重建整棵树破坏已经分配的权限。重叠目录按完整 DN 去重，不能把同名的不同目录对象当成同一个 DN。[目录选择](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/ad-user-sync-multi-pull-dn/spec.md#L34-L40)
- **同步的组织层级由目录维护。** 根组织改名要同步写回同步源配置，避免下次拉取重复创建根。同步子组织不能在平台随意改名。组织托管不取消平台对角色和实例规则的管理权。本地追加组织按后来的分工执行。[托管边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/docs/superpowers/plans/2026-07-30-sync-managed-organization-guards.md#L5-L16) [组织服务入口](../../../server/apps/system_mgmt/viewset/group_viewset.py)
- **批量编辑默认只追加。** 同一人、组织、应用的既有规则不同就需要确认覆盖，离开组织后残留的规则也算。先剔除无权处理的用户。其余人中只要还有未确认冲突，整批剩余项都不写。确认后只替换冲突位置，每人单独提交，不能借批量操作改变特权身份。[冲突处理](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/user-batch-edit/spec.md#L33-L42)

## 归档与数据修复

归档要能撤销。保留成员与归档组织的关联，但在正常授权和组织选择中隐藏该组织。恢复或永久删除时重新验证归档根权限，恢复包含完整子树。永久删除前检查受影响成员仍有活动组织，提醒管理员先处理业务资产。外部目录再次同步不能保证找回被永久删除的原 ID。[操作权限](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/organization-archive/spec.md#L48-L54) [恢复和永久删除](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/organization-archive/spec.md#L94-L109)

未归属资源只能由持久化身份为超级用户的操作者显式切换查看。单独列出零组织关联的对象，不与常规结果合并。重新分配仍须校验组织，不能移除最后一个关联。Sidecar 上报空组织名单按未上报处理，避免瞬时缺失变成清空授权。[查询例外](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/unassigned-instance-repair/spec.md#L26-L36) [修复边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/unassigned-instance-repair/spec.md#L40-L51)

## 会话恢复不重放业务操作

控制台的空闲时间只依据用户操作，后台轮询不能保活。续期不改变原登录时刻，以免破坏改密失效规则。控制台凭据最长七天。第三方凭据单独签发，兑换后固定二十四小时，互不续期、互不代替对方退出。参见[会话实现](../../../server/apps/system_mgmt/utils/login_session.py)与[隔离理由](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/login-idle-timeout/spec.md#L83-L89)。

跨窗口通知只触发复核。每个窗口自行验证前端会话、后端凭据和原账号是否一致。同一账号可保留草稿，切换账号不得把旧草稿带入新身份。失效期间的保存、删除、任务执行均须用户重新提交。[用户意图与写入边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/cross-window-session-recovery/spec.md#L29-L44)

外部登录回跳由服务端验证主机，未命中许可名单则留在站内。回调仅携带一次性兑换码和关联状态，不能把平台令牌放进 URL。外站自行校验状态无法替代平台对回跳目标的校验。[回跳决定](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/legacy-third-login-token-hijack-fix/spec.md#L25-L48)

## 通知渠道包与集成包

上传 Provider 包意味着允许代码在服务进程内执行。企业版的操作权限、上传前审查和包格式校验各自解决不同问题。压缩包校验无法替代代码审查，社区版存在数据表也不代表提供企业版上传入口。[信任边界](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/integration-provider-pack-upload/task.md#L94-L110) [版本范围](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/integration-provider-pack-upload/task.md#L5-L7)

通知渠道按渠道实例发送，不把集成实例的核验状态当成发送开关。替换不能改变包的用途。已有实例时还须保持投递模式，原包无法读取就不能替换。任一收件人未被受理时整次发送报告失败，避免自动重发已经受理或结果未知的消息。[替换条件](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/notification-channel-packs/spec.md#L7-L21) [发送语义](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/notification-channel-packs/spec.md#L37-L43)
