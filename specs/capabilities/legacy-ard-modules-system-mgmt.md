# 模块 ARD：System Management（系统管理）

> Migrated from `spec/ARD/modules/system_mgmt.md` as legacy capability evidence.

> 路径 `server/apps/system_mgmt` ｜ API 前缀 `api/v1/system_mgmt/`

## 1. 职责【已实现/已存在】
多租户用户/组/角色/权限管理、登录流程（密码/OTP/外部认证）、权限矩阵、审计日志、系统设置、通知渠道与凭据仓库。

## 2. 数据模型与存储【已实现/已存在 / PostgreSQL】
| 模型 | 文件 | 说明 |
|------|------|------|
| User | `models/user.py` | 用户（username+domain 唯一）。除基础字段外含 `phone`、`last_login`、`password_last_modified`、`password_error_count`、`account_locked_until`、`otp_secret`；`save()` 重写：改密时自动 `password_last_modified=now`、重置 `password_error_count=0`、清空 `account_locked_until`，并清除该用户权限缓存 |
| Group | `models/user.py` | 层级组（parent_id、allow_inherit_roles、M2M Role） |
| Role | `models/role.py` | 角色（app、menu_list） |
| GroupDataRule / UserRule | `models/group_data_rule.py` | 数据级访问规则 |
| Menu / LoginModule / SystemSettings | `models/*.py` | 菜单、登录提供方、系统配置 |
| NetworkWhiteList | `models/network_white_list.py` | SSRF 内网白名单（CIDR、备注、启停），用于放行特定私网网段 |
| SensitiveInfoAuthorization | `models/sensitive_info_authorization.py` | 敏感信息脱敏授权白名单（企业版）：`username`+`domain` 唯一，`sensitive_types`（JSON，限 email/phone）记录被授权可见的敏感字段类型 |
| NetworkWhiteList | `models/network_white_list.py:7` | 网络白名单，CIDR 校验后供权限接口维护并触发缓存失效 |
| OperationLog / UserLoginLog / ErrorLog | `models/*.py` | 审计追踪 |
| CredentialType / Credential | `models/credential.py` | 凭据类型目录与实例仓库；实例对外身份为 `credential_id`（`crd-{type_key}-{uuid}`），密文字段加密存 JSON |

## 3. 接口【已实现/已存在】
DRF Router 注册 13 个路由组：`group`/`user`/`role`/`channel`/`group_data_rule`/`system_settings`/`app`（AppViewSet，应用清单）/`login_module`/`custom_menu_group`/`user_login_log`/`operation_log`/`error_log`/`network_white_list`。企业版路由在 `enterprise/urls.py` 存在时追加合并。
- `network_white_list`【已实现/已存在】：提供内网白名单的 CRUD 接口，按 `network_white_list-View/Add/Edit/Delete` 权限控制；写操作会主动失效白名单缓存并写入操作日志（`viewset/network_white_list_viewset.py:10-55`）。

## 4. 认证与权限【已实现/已存在】
- 真实 NATS handler 分布在 `nats/auth.py`、`nats/login.py`、`nats/otp.py`、`nats/settings.py`、`nats/wechat.py`、`nats/users.py`、`nats/credentials.py` 等子模块；`nats_api.py` 现为旧导入路径兼容导出层，会同步 `_verify_token`、`_build_jwt_payload`、`create_challenge` 等 legacy helper，再转发到真实 handler。
- `wechat_user_register` 只保留为同进程兼容导出：旧微信 HTTP 入口先校验微信 code，再由 `SystemMgmt` 的本地 `AppClient` 调用；它不注册为 NATS subject，远程请求按“无订阅者/无 handler”失败。
- 仓库内 `server`、`web`、`agents`、`algorithms`、`mobile`、部署模板、配置样例和测试未发现该 subject 的合法远程生产者；部署若有仓外消费者，升级前须迁移到已校验 code 的 HTTP 登录链路。
- 此边界调整不迁移数据库或角色数据，也不改变本地函数参数和响应。紧急回滚时可恢复 `nats/wechat.py` 的注册装饰器；回滚会重新暴露未校验调用方身份的入口，只可作为短期止血。
- JWT（含 jti/exp）、OTP（二维码/挑战/限频）、token 黑名单。
- 角色继承：`get_user_all_roles` 沿 `parent_id`+`allow_inherit_roles` 递归汇总；权限缓存 TTL 由 `PERMISSION_CACHE_TTL` 配置（默认 600s），token 信息缓存 TTL 由 `TOKEN_INFO_CACHE_TTL` 配置（默认 60s）。
- 密码策略：`utils/password_validator.py`（失败锁定）。

### 4.1 用户目录远程兼容契约【已实现/限时风险接受】

- 用户目录的四个既有远程调用入口已恢复注册：按组织取用户、按调用方组织范围取用户、取全量用户、按用户名/显示名/邮箱搜索用户。前两者返回基础用户字段；未传组织的非范围入口返回全部基础用户；全量入口返回 `User.display_fields()`；搜索入口按页返回命中总数和用户列表。
- 范围入口依据消息体中的 `actor_context` 查找用户并计算组织范围；超管身份仍由持久化角色判断，而非请求声明。但 `actor_context` 本身尚不是可信调用方身份，因此该入口不得被描述为完整的鉴权边界。
- 四个入口仅为已知仓外消费者限时恢复，禁止新增消费者；风险接受与 NATS 身份/ACL 迁移跟踪见 #4533，截止 2026-09-04。产品使用边界见 [[legacy-prd-系统管理-组织#3.1 跨模块用户目录查询兼容]]，交付状态见 [[legacy-fuctionlist-07-系统管理-功能清单#11. 跨模块用户目录兼容]]。

> 证据来源：server/apps/system_mgmt/nats/users.py:20-38、41-119、156-181　|　同步基线：d2769559　|　【已实现】

### 4.2 凭据仓库跨模块契约【已实现 / 监控引用与改密通知已接线】

- 系统管理拥有类型目录与实例仓库。其它模块只保存 `credential_id`，不存口令。消费可见性为归属向下共享：`group_id ∈ {current_team} ∪ 活动祖先`。台账列表/创建/编辑归属为编辑者授权组织，不按当前节点裁子孙。
- `Credential.secret_version` 为正整数，默认 1。只有 `fields` 密文与原值不相等、`group_id` 变化、停用、启用才加 1；重新填写相同秘密也算变化。只改名称不加。停用/启用走 `set_disabled`，与更新同一套加版本。加版本后在事务提交时通知已注册的消费方；通知失败记 WARNING，不回滚保存。
- 已注册 NATS（RPC 封装 `server/apps/rpc/system_mgmt.py`）：`list_credentials`（无密文分页列表，不附引用计数）、`create_credential`、`resolve_credential`（明文只走这条，页面与 picker 不调用）、`describe_credential`（同一用户/组织/消费范围，不解密，不停用拒绝）、`get_credential_versions`（无 actor，只返回版本）。`list` 与 `resolve` 都不需 `credential-View`，也不新增「使用」权限；`resolve` 由调用方先做业务鉴权，仓库只做已登录、当前组织在授权内、消费范围、未停用、服务端解密；`create` 需 `credential-Add`。HTTP `credential/selectable/` 与 `credential_type/selectable/` 同样不占 View；台账 CRUD 与 `assignable_groups` / `usable_groups` 仍要 View/Add/Edit/Delete。带 `type` 时必须同时带 `category`。
- `describe_credential` 成功体为 `{credential_id, type, name, disabled, secret_version}`。当前组织已归档时返回 `{"result": false, "message": "team_archived"}`。`resolve_credential` 的失败 message 保持原样，归档组织仍走既有本地化文案，不改成 `team_archived`。
- `get_credential_versions` 入参为凭据 ID 列表，最多 100；空列表、非字符串或超过 100 返回 `{"result": false, "message": "invalid"}`。成功体 `data.versions` 的键覆盖每个入参 ID，已删除为 `null`。
- 改密通知方法表（`credential_refresh.py` 的 `CREDENTIAL_REFRESH_NATS_METHODS`）：目前只注册监控 `monitor_refresh_credential_refs`。载荷 `credential_ids`，超时 5 秒。失败日志模板 `event=credential_refresh_notify_failed module=%s failed_stage=rpc error_type=%s id_count=%s`。CMDB 改密联动不在本契约内。
- 引用次数不建账本。契约由系统管理规定，消费方在本模块 NATS 实现同名载荷。方法名：`cmdb_count_credential_refs`、`monitor_count_credential_refs`、`job_count_credential_refs`、`opspilot_count_credential_refs`（共用 namespace，必须前缀）。系统管理用 `RpcClient().run` **直接请求对应模块的方法**（`server/apps/system_mgmt/services/credential_ref_count.py`），不经 `apps/rpc/cmdb.py`、`apps/rpc/monitor.py`，也不经 `apps/rpc/system_mgmt.py`。入参 `{ "credential_ids": [..] }`，上限 100；出参 `{ "result": true, "data": { "counts": { "<id>": n } } }`，入参中的 ID 都要有键，无引用为 `0`。监控侧按采集配置上的非空 `vault_credential_id`、对 `monitor_instance` 去重计数。作业侧按选择系统凭据的 Target 数统计。OpsPilot 按 `LLMSkill.tools` 与 `SkillTools.params` 里非空的 `credential_id` 和 `tls_credential_id` 各计一次，不注册改密通知。系统管理在列表、删除、改组织时定向查询 CMDB、监控、作业和 OpsPilot。列表：成功且 `count > 0` 的模块按模块加总画芯片；至少一家成功且合计 0 显示「0」；所有模块均失败或未接线显示「—」。删除/改组织：只在任一家确认 `count > 0` 时拦截；超时、无订阅者、`result: false` 或合计 0 则放行。
- 页面要引用仓库凭据时，把 `CredentialPicker`（`web/src/components/credential-picker`）嵌进业务原表单的 `Form.Item`，字段值为 `credential_id`；组件自己向系统管理拉可选列表，调用方只传 `category` / `type` 与表单值。监控接入可再传可选 `types`、`snmpVersion`、`boundOption`。不要自绘下拉或复用 `CredentialPickerChrome`。明文仍只走 `resolve_credential`。
- 系统管理不负责消费方如何把解析结果写入节点，也不规定消费方如何从任务表算出 `counts`。监控接入的落 ID、解析与重下发在监控模块。

产品口径见 `docs/design/product-decisions/system-mgmt-credential-vault.md`，交付标识见 [[legacy-fuctionlist-07-系统管理-功能清单#12. 跨模块凭据仓库]]。

> 证据来源：server/apps/system_mgmt/nats/credentials.py、server/apps/rpc/system_mgmt.py、server/apps/system_mgmt/services/credential_ref_count.py、server/apps/system_mgmt/services/credential_refresh.py、server/apps/system_mgmt/models/credential.py、server/apps/monitor/nats/monitor.py、server/apps/opspilot/nats_credential_refs.py　|　【已实现：列表/创建/解析/描述/版本/询问/拦截/监控引用计数/监控改密通知/OpsPilot 按槽计数】

## 5. 通知渠道【已实现/已存在】
`models/channel.py` 的 `ChannelChoices` 定义 10 类渠道：`email`（邮件）、`enterprise_wechat`（企微）、`enterprise_wechat_bot`（企微机器人）、`nats`（NATS 消息）、`feishu_bot`（飞书机器人）、`dingtalk_bot`（钉钉机器人）、`teams_bot`（Teams 机器人）、`custom_webhook`（自定义 Webhook）、`sms`（短信）、`voice`（语音）。邮件、机器人和 Webhook 的发送实现见 `utils/channel_utils.py`。短信和语音按渠道上保存的已审核模板调用腾讯云或阿里云，实现见 `services/cloud_notify/`。BK 用户对接 `utils/bk_user_utils.py`。

IM 应用通知、群聊小助手、智能机器人和事故建群选用的平台用户与外部 IM 身份对应，是独立的账号关联，不再写在渠道上。规则见 `specs/capabilities/im-account-association.md`。

渠道标签是全局 `NotificationTag`（`key`、`value` 唯一），`Channel` 与 `IMNotificationChannel` 各自用关联表保存选中项。配置接口字段为 `tag: ["key:value"]`。候选读取是 `GET /system_mgmt/channel/tag_catalog/`，按页返回，默认 200 条，最多 500 条。对外目录 `GET /openapi/v1/system-mgmt/notification-channels` 同时返回普通渠道和 IM 应用通知，用 `channel_type` 区分，IM 的值是 `im_notification`，并返回同样的 `tag` 数组。查询参数 `tag` 为逗号分隔的整串，命中任意一条即返回。发送接口不接收标签；`channel_type` 必填，为 `im_notification` 时投递对应 IM 渠道，为普通渠道类型时只投递该类型。初始化命令插入 `system` / `itsm`，已有渠道不自动关联。

## 6. 核心数据流 / 任务【已实现/已存在】
`tasks.py` 定义 3 个 Celery 任务：
- `write_error_log_async`：异步写入错误日志到 `ErrorLog`（`bind=True, max_retries=3, default_retry_delay=60`，失败按重试机制重试，超限返回失败）。
- `sync_user_and_group_by_login_module`：按 `LoginModule`（须 enabled）经 `RpcClient` 调用对应 namespace 的 `sync_data`，将外部用户/组同步入库（递归建组、external_id 映射、批量增改删）。
- `check_password_expiry_and_notify`：定时检查密码即将/已过期用户，读取 `pwd_set_validity_period`/`pwd_set_expiry_reminder_days` 系统设置，经 email 渠道发送提醒邮件（validity_days<=0 视为永不过期则跳过）。
- SSRF 白名单缓存【已实现/已存在】：`utils/network_whitelist_cache.py` 以 300 秒 TTL 缓存启用中的规范化 CIDR 列表，白名单 CRUD 成功后主动清除缓存；任何异常返回空列表以保持 fail-closed（`network_whitelist_cache.py:9-32`）。

## 7. 风险 / 待确认
- domain 多租户隔离在所有 ViewSet 是否强制【待确认】。
- 外部登录模块（LDAP/WeChat/BK）配置与回退【推断，需确认覆盖范围】。
- 用户目录远程入口在 2026-09-04 前仍接受消息体中的调用方上下文，缺少可验证的 NATS 调用方身份与 ACL 约束；迁移完成前不应将其作为通用授权服务或扩展给新消费者【待确认：#4533 的迁移验收与退出执行情况】。

> 证据来源：server/apps/system_mgmt/nats/users.py:20-22、82-84、156-171　|　同步基线：d2769559　|　【待确认】

## 2026-07-01 Code-ARD 校准
- `[system_mgmt#20260701-022]` 补录 NetworkWhiteList 模型、路由、CIDR 校验、权限动作与缓存失效；Router 路由组从 12 个更新为 13 个。
- `[system_mgmt#20260701-023]` 认证/权限 NATS API 与 permission cache TTL 证据行号按当前位置更新。

## 8. 证据来源
- 路由：`server/apps/system_mgmt/urls.py:19-39`（含 `app` 路由 `urls.py:26`、`network_white_list` 路由 `urls.py:32`、企业版合并 `urls.py:35-39`）。
- 模型：`server/apps/system_mgmt/models/user.py:7-62`（User 字段与 `save()` 重写）、`models/network_white_list.py:7-20`、`models/sensitive_info_authorization.py:33-42`、`models/channel.py`（ChannelChoices 9 类，含 `sms`、`voice`）、`models/role.py`、`models/group_data_rule.py`、`models/credential.py:7-32`。
- 认证/权限：`server/apps/system_mgmt/nats_api.py:1-109`（兼容导出层）、`nats/auth.py:5-118`、`nats/login.py:5-220`、`nats/otp.py:5-186`、`nats/settings.py:21-79`、`nats/wechat.py:6-48`、`nats/credentials.py:59-138`；缓存 TTL `server/apps/core/utils/permission_cache.py:22,25`。
- Celery 任务：`server/apps/system_mgmt/tasks.py:14`（write_error_log_async）、`tasks.py:42`（sync_user_and_group_by_login_module）、`tasks.py:251`（check_password_expiry_and_notify）。
- 其他：`server/apps/system_mgmt/{services/role_manage.py,utils/*}`。
