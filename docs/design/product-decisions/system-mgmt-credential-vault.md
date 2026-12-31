# 系统管理 · 凭据仓库产品决策记忆

- 最近更新：2026-11-20
- 当前规格：本文件；实现边界见 [历史记录 legacy-ard-modules-system-mgmt · legacy-ard-modules-system-mgmt](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/capabilities/legacy-ard-modules-system-mgmt.md) §4.2

## 产品定位

系统管理提供凭据**实例仓库**和给其它模块用的选用组件 / NATS。口令存一次，消费方按 `credential_id` 引用。监控与作业目标均可引用仓库凭据。扫描接线与 CMDB 改密联动仍不在本文件范围。

## 已确认范围

- 仓库：类型目录 + 实例 CRUD、停用、轮换。
- 公共组件：下拉选用 + 快捷新建；权限收在组件内。
- HTTP（页面/组件）+ NATS（`list_credentials` / `create_credential` / `resolve_credential` / `describe_credential` / `get_credential_versions`）。
- `resolve_credential` 由本团队提供，仅服务端调用，明文不回页面。其失败 message 保持原样，包含归档组织的既有本地化文案。`describe_credential` 在归档当前组织时返回 `team_archived`，二者不要混用。

## 已确认设计决策

- 对外身份是 `credential_id`，形态 `crd-{type_key}-{uuid4 去横线 32 位}`，系统生成、不可改；不用数据库自增 ID。
- 两表：`CredentialType`、`Credential`。不建 Category 表、不建引用账本。
- `categories` 为字符串列表，不定死枚举。
- 消费查询：`category` + `type` 双重过滤。
- **组织**：分台账和消费两套。消费（`selectable` / NATS `list_credentials` / `resolve_credential` / 公共组件选项）：**归属向下共享**，`group_id ∈ {current_team} ∪ 活动祖先`，且当前组织在授权内；父组织选不到子组织名下的凭据。台账（系统管理列表、创建/编辑所属组织、停用/删除）：**编辑者授权组织**（登录 `group_list` 的活动组织；超管为全部活动组织），不再按当前节点裁子孙。公共组件快捷新建只挂**当前组织**。归档组织不参与祖先链。角色点：管台账 View/Add/Edit/Delete。选用列表（HTTP `selectable`、NATS `list_credentials`）与执行态 `resolve_credential` 都不占 View，也不新增「使用」权限；`resolve` 由调用方先做业务鉴权，仓库只做已登录、当前组织在授权内、消费范围、未停用、服务端解密；页面与 picker 不调 resolve，明文不回浏览器；快捷新建仍要 Add。
- 下拉再加未停用。
- 引用列按真实引用展示。计数问询与拦截规则见「跨模块契约」：确认无引用显示 0；无数据源显示「—」；删除、改组织只在确认存在引用时拦截。
- 公共组件：`+ 新增凭据` 看 Add（无权限置灰 + API 403）；`系统管理 ↗` 看 View（无权限不渲染）。`permissionPath` 指向凭据菜单路由。
- 仓库新建/编辑/查看用 `ContentFormDrawer`；快捷新建和类型元数据用 `OperateModal`；类型字段设计用宽抽屉，左侧字段列保持原型，右侧预览共用动态表单。
- **新建类型**：点「保存并设计字段」立即 create（字段可空、英文标识当场占用）。关掉设计抽屉不删类型，列表可见、未被引用时可删。抽屉「保存类型」只 update 同一条。空字段是未设计完，不是脏数据。
- **内置字段展示名**：`name` 用中文（原型 `label`）；`id` 仍为英文 token。类型抽屉标题为「编辑/查看凭据类型-{name}」，不在标题旁展示英文标识；创建凭据表单和预览用 `name`。分类仍双语。英文界面字段名后置。SNMP「用户名 (Security Name)」、云 AK/SK 等无通行中文的术语按原型保留括注。
- **枚举选项**：契约仍是 `values` 为不重复字符串数组。添加字段弹窗按**英文逗号**拆输入串；已存数组原样给预览、条件和 Picker，不再二次分词。中文逗号、顿号不当分隔符。不引入中文名称/英文 token 两列。
- 列表只展示名称，不常驻 `credential_id`、不提供行内复制。查看/编辑抽屉标题也不展示 ID。业务表单用 `CredentialPicker` 按名称选用，页面不手填 ID。分类栏不展示分类个数，分类项和「全部类型」不展示数量。「全部类型」右侧类型胶囊展示该类型全库 `credential_count`（含停用、不按组织，与类型页「凭据数」同一字段）；组织/搜索只裁表格。列表类型列展示类型名称纯文字，不用 Tag；编辑/查看抽屉里锁定的类型用浅灰 Tag。分类列（类型 Tab）用彩色 Tag 展示分类中文名，英文 id 放 Tooltip，不做成双行中英。名称旁无装饰图标。停用凭据用二次确认，不预检引用。

## 跨模块契约

系统管理负责仓库本身，以及给其它模块用的无密文列表和按 `credential_id` 解析明文（NATS `list_credentials` / `create_credential` / `resolve_credential`）。

**引用计数 RPC（系统管理定契约，消费方实现）：** 不建引用账本。仓库列表、删除、改组织时，系统管理把本页/当前条的一批 `credential_id` 拿去问消费方。载荷形状统一；方法名按模块前缀，避免共用 NATS namespace 撞名。系统管理向 CMDB、监控、作业和 OpsPilot 查询。

系统管理用通用 `RpcClient().run` **直接请求**下列方法名，不经 `apps/rpc/cmdb.py`、`apps/rpc/monitor.py`，也不经 `apps/rpc/system_mgmt.py`（后者只封装别人问仓库的 `list`/`create`/`resolve`）。

方法：

- CMDB：`cmdb_count_credential_refs`
- 监控：`monitor_count_credential_refs`
- 作业：`job_count_credential_refs`，计直接绑定的 Job 目标数。
- OpsPilot：`opspilot_count_credential_refs`，计技能工具配置和工具参数上非空的账号槽与证书槽。不注册改密通知。

入参：

```json
{ "credential_ids": ["crd-ssh-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"] }
```

- `credential_ids` 为去重后的字符串数组，单次不超过仓库列表页上限（100）。空数组返回空 `counts`。
- 不要求 `actor_context`：计数的是该 ID 在消费方任务/实例上的引用条数，不是当前组织可见条数。

出参：

```json
{ "result": true, "data": { "counts": { "crd-ssh-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa": 2 } } }
```

- `counts` 的 key 必须是入参里的 ID；未引用的 ID 显式为 `0`，不得省略后让调用方猜。
- `result: false` 与超时、无订阅者一样视为询问失败。

展示与拦截：

- 列表芯片：成功返回且 `count > 0` 的模块按模块加总（如「CMDB 2」「监控 1」）。至少一家成功且合计为 0 → 显示「0」。所有模块都失败或都未接线 → 无数据源，显示「—」。
- 一家成功一家失败：只展示成功那家的正数芯片；成功那家为 0 则显示「0」。失败那家不参与拦截。
- 删除、改组织：只在任一家**确认** `count > 0` 时拦截。问询失败、超时、无订阅者、`result: false` 或合计 0 → 放行。
- 列表询问建议短超时（数秒），避免拖垮仓库页；删除/改组织同样短超时，超时不当成仍有引用。

系统管理不负责消费方如何写入节点。监控引用计数与改密通知已接线。CMDB 与 OpsPilot 只实现引用计数。未实现的 handler 可以定向尝试调用，失败按上款处理。

**监控接线（已完成）：**

- 监控采集配置可手填，也可选用仓库凭据。选用时监控只存 `credential_id` 与绑定元数据，口令不进监控业务表、浏览器响应或日志。
- 新建、另选、检测、拉地域都以当前用户解析。编辑回显要求当前用户对已绑凭据 `describe` 可用；不可用时必须另选，或改回手填并重新填写受管字段，不能沿用旧值保存。
- 改密联动：`fields` 密文、归属、停用、启用使 `secret_version` 加 1，事务提交后通知 `monitor_refresh_credential_refs`。只改名称不加版本、不通知。停用和启用与改字段一样加版本。通知失败不回滚凭据保存。监控按版本差与周期对账补下发。
- `resolve_credential` 既有 message 不改。手填采集配置的 env 读写不因仓库接线而改变。

消费查询必须 `category` + `type`。明文不回页面。

**页面引用：** 业务任务/实例原表单要选仓库凭据时，在现有 `Form` 里加 `Form.Item`，子组件用 `web/src/components/credential-picker` 的 `CredentialPicker`。`name` 存 `credential_id`；用 `category` + `type` 锁范围。列表由组件自己请求系统管理，业务页不要再拉一遍、不要自绘下拉。编辑回填把已有 `credential_id` 放进表单 `initialValues` / `setFieldsValue` 即可。口令不进业务表；执行侧明文走服务端 `resolve_credential`。不要用 Storybook 里的 `CredentialPickerChrome`（那是纯 UI 预览）。

## 明确后置

- 扫描 / 作业改任务表、落 ID、执行调用、字段映射。
- CMDB 改密联动（不注册进当前通知方法表）。作业引用计数已接线，按执行解析最新值。CMDB 引用计数 handler 已接线。监控引用计数与监控改密通知已接线。
- 仓库侧连通测试、条级授权、另存为、外部 Vault、从 UI.json 发明类型。
- 枚举选项改成监控那种一行一项加减，以及「显示名称 ≠ 存库 token」的值/名称分离；待自定义类型确实需要再改 schema 与 picker。

## 仍待确认

- 无。

## 已替代决策

- 曾考虑类型内序号生成 `credential_id`；2026-09-03 改为 UUID 后缀。
- 曾写「消费方不要传 category」；已纠正为类型过滤必须 `category` + `type`。
- 曾写「一期引用列固定显示 0」；2026-09-03 改为：不做对接则无数据源、列为空，不是假的 0。
- 曾写可见性 =（当前 ∪ 子孙）∩ 授权（父列表扫子孙名下凭据）；2026-09-03 改为：归属向下共享。
- `凭据.md` 的「同组织」不按字面实现；2026-09-03 改为归属向下共享，避免外部不可变组织树导致子组织选不到上级凭据。不把「改回严格同组织」记为后置。
- 曾写创建可选归属 = 授权 ∩（当前 ∪ 活动子孙）；2026-09-07 改为：台账列表/创建/编辑用编辑者授权组织；消费选项与 resolve 仍为当前 ∪ 祖先；快捷新建只挂当前组织。
- 曾写「列表：名称/ID 双行」并在名称旁提供复制；2026-09-08 改为列表只展示名称。消费路径是选用组件，不是抄 ID。同日确认查看/编辑抽屉标题也不展示 ID。
- 曾写「类型只 Tag」和「分类列（类型 Tab）双行中文+英文」；2026-09-09 改为：列表类型列纯文字；抽屉锁定类型用浅灰 Tag；类型页分类列为彩色 Tag + Tooltip 英文 id。
- 曾写选用列表需 `credential-View`；2026-09-15 改为 HTTP `selectable` 与 NATS `list_credentials` 不占 View，也不新增「使用」权限。
- 曾写 `resolve_credential` 仍要 View；2026-09-15 改为与选用同一把钥匙：不占 View、不新增「使用」；调用方先做业务鉴权，仓库只做登录、组织授权、消费范围、未停用、解密；页面与 picker 仍不调 resolve。
- 曾写引用列禁止写死 0，询问失败、超时在删除/改组织时按仍有引用处理；2026-09-20 改为：确认无引用显示 0；无数据源仍为「—」；只在确认存在引用时拦截，问询失败放行。

## 决策来源

- 2026-09-03：凭据.md + 凭据仓库.html 原型，及本会话对齐。组织口径以本文件「已确认设计决策」为准。
- 2026-09-04：添加字段弹窗枚举选项：保持逗号输入与 `values: string[]`；不上中文选项+英文 token，不抄监控指标颜色；行编辑与值/名称分离后置。
- 2026-09-07：台账组织范围改为编辑者授权组织；消费侧保持向下共享。
- 2026-09-08：列表去掉分类个数、行首装饰图标、常驻 ID 与行内复制。枚举只按英文逗号拆输入；类型胶囊展示全库凭据数；停用二次确认。
- 2026-09-08：新建类型在「保存并设计字段」时立即落库；设计抽屉保存为更新，关抽屉不删。
- 2026-09-09：列表类型列改为纯文字；类型页分类列保持彩色 Tag + Tooltip，不再要求双行中英。
- 2026-09-15：选用与台账拆权限，不新增「使用」；同日执行态 `resolve_credential` 也不占 View。
- 2026-09-20：引用列确认 0 显示 0；删除/改组织只在确认存在引用时拦截，问询失败放行。
- 2026-10-09：监控接入选用仓库凭据；编辑须当前用户可用，改回手填须重填；秘密版本在字段密文、归属、停用、启用时前进并通知监控。`resolve_credential` 既有 message 不改。CMDB 改密联动仍后置。
