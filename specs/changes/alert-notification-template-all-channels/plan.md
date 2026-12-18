# 告警通知模板覆盖全部通知渠道 Implementation Plan

> Spec: 同目录 `spec.md`。按任务顺序做。每步先写失败测试，再改实现。不要把 `generic_text` 回退用到邮件、机器人、Webhook、IM 或托管 NATS。不要提交，除非另行要求。

**Goal:** 单告警模板用一份纯文本覆盖没有专属格式的正文渠道，并用变量表覆盖短信、语音和模板类自定义包。

**Architecture:** 新增 `channel_format.py` 做唯一分类。内容仍在 `NotificationTemplateContent`，模板类多存 `parameter_templates`。绑定、渲染、`build_channel_params` 和试发都调用这个分类。告警投递把 `template_params` 传到现有的 `send_msg_with_channel`。

**Tech Stack:** Django、现有通知模板渲染器、系统管理渠道包与云短信、Next.js 模板编辑器。

**Pytest 前缀（在 `bk-lite/server`）：**

```bash
DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest --no-cov
```

---

## File map

| File | Responsibility |
|---|---|
| `server/apps/alerts/notification_templates/channel_format.py` | 分类、保留键、变量声明读取 |
| `server/apps/alerts/models/notification_template.py` | `parameter_templates` 字段 |
| `server/apps/alerts/migrations/` | 该字段的迁移 |
| `server/apps/alerts/serializers/notification_template.py` | 按分类校验正文或变量表 |
| `server/apps/alerts/notification_templates/binding.py` | 绑定校验与渲染变量表 |
| `server/apps/alerts/notification_templates/operation.py` | 操作模板接受正文包和模板类渠道 |
| `server/apps/alerts/common/notify/dispatcher.py` | 模板类产出 `template_params`，失败不回退 |
| `server/apps/alerts/common/notify/notify.py` | 把 `template_params` 传给系统管理 |
| `server/apps/alerts/utils/system_mgmt_util.py` | 转发 `template_params` |
| `server/apps/alerts/views/notification_template.py` | 预览返回变量；选项含 `generic_text` |
| `server/apps/system_mgmt/services/notification_channel_pack.py` | 保留 `generic_text` |
| `server/apps/system_mgmt/providers/notification-channel-packs.md` | 改掉「告警模板不会列出新包」那一句 |
| `web/src/app/alarm/utils/notificationTemplateChannels.ts` | 增加 `generic_text` |
| `web/src/app/alarm/(pages)/settings/notificationTemplates/components/templateEditor.tsx` | 纯文本页和变量表页 |
| `web/src/app/alarm/locales/zh.json` 与 `en.json` | 页签和错误文案 |

分类返回值只用这四个字符串：`dedicated_body`、`generic_body`、`template_params`、`excluded`。

`parameter_templates` 只有两种合法形状：`{"mode": "named", "values": {}}` 和 `{"mode": "ordered", "values": []}`。空对象表示这行不是变量表。

---

### Task 1: 渠道分类

**Files:**

- Create: `server/apps/alerts/notification_templates/channel_format.py`
- Test: `server/apps/alerts/tests/test_notification_template_channel_format.py`
- Modify: `server/apps/system_mgmt/services/notification_channel_pack.py` (`_reserved_channel_pack_keys`)
- Test: `server/apps/system_mgmt/tests/test_notification_channel_packs.py`

- [ ] **Step 1: 写失败测试**

覆盖：邮件是 `dedicated_body`；普通 NATS 是 `excluded`；`source=opspilot` 的 NATS 是 `dedicated_body`；`sms` 是 `template_params`；已加载 `delivery=body` 的包是 `generic_body`；已加载 `delivery=template` 的包是 `template_params`；未加载的未知 key 不能当通用正文。`generic_text` 出现在包保留键里，上传该 key 失败。

阿里云短信渠道的声明是 `named` 加参数名列表。腾讯云短信是 `ordered` 加槽位数量。模板类包的 `mode` 取 manifest 的 `parameter_mode`，参数名或槽位数取该渠道 `config.parameters`。

- [ ] **Step 2: 跑测试确认失败**

```bash
DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/alerts/tests/test_notification_template_channel_format.py apps/system_mgmt/tests/test_notification_channel_packs.py --no-cov
```

- [ ] **Step 3: 实现分类**

`classify_channel(channel)` 读 `channel.channel_type` 和 `channel.config`。专属集合与 spec 的表一致。`sms` 和 `voice` 固定为 `template_params`。其他类型只在 `notification_manifest` 有 `notification_channel` 时按 `delivery` 分类。没有 manifest 的未知类型返回 `excluded`。

`parameter_declaration(channel)` 返回 `{"mode": "named"|"ordered", "names": [...]}` 或 `{"mode": "ordered", "count": n}`。渠道没有 `parameters` 时，具名模式 `names` 为空，顺序模式 `count` 为 0。

`_reserved_channel_pack_keys` 增加 `generic_text`。

- [ ] **Step 4: 再跑 Step 2 的测试，期望通过**

---

### Task 2: 保存内容

**Files:**

- Modify: `server/apps/alerts/models/notification_template.py`
- Create: 迁移
- Modify: `server/apps/alerts/serializers/notification_template.py`
- Test: `server/apps/alerts/tests/test_notification_template_views.py`

- [ ] **Step 1: 写失败测试**

单告警模板可以只增加一行 `generic_text`，正文非空，标题可空，`parameter_templates` 省略时存空对象。短信行在参考渠道声明 `title`、`level` 时可以保存 `parameter_templates={"mode":"named","values":{"title":"{{ alert.title }}","level":"{{ alert.level }}"}}`，正文必须为空。变量少一个键、模板类带正文、未知 `channel_type`，接口返回 400。

操作模板绑定一条正文类包渠道时，唯一内容的 `channel_type` 等于该包 key，正文为纯文本。绑定短信渠道时，唯一内容是与该渠道声明一致的变量表。

- [ ] **Step 2: 跑新增用例，确认失败**

- [ ] **Step 3: 实现**

模型增加：

```python
parameter_templates = models.JSONField(default=dict, blank=True)
```

序列化器用 `classify_channel` 决定该行要正文还是变量表。`generic_text` 按通用正文校验，不要求系统里已有这个类型的渠道。模板类行的 `mode` 和键或长度必须等于请求里的 `reference_channel_id` 所指向渠道的 `parameter_declaration`。该字段只用于校验，不入库。参考渠道必须属于模板的组织。

`is_supported_operation_channel` 接受 `generic_body` 和 `template_params`，仍拒绝 `excluded`。

- [ ] **Step 4: 跑模板视图测试，期望通过**

---

### Task 3: 绑定和渲染

**Files:**

- Modify: `server/apps/alerts/notification_templates/binding.py`
- Modify: `server/apps/alerts/views/notification_template.py`
- Test: `server/apps/alerts/tests/test_notification_template_binding_service.py`
- Test: `server/apps/alerts/tests/test_notification_template_views.py`

- [ ] **Step 1: 写失败测试**

`render_bound_template` 对正文类包在没有该 key 的行时渲染 `generic_text`。邮件模板没有邮件行时抛 `TemplateBindingError`，即使存在 `generic_text`。短信变量表渲染返回 `template_params`，不要求正文。声明槽位数与模板不一致时抛 `TemplateBindingError`。

`validate_assignment_template_bindings` 接受带 `generic_text` 的模板绑到正文类包，拒绝把它绑到普通 NATS，拒绝变量不一致的短信渠道。

`options` 在查询正文类包的 `channel_type` 时返回只有 `generic_text` 的模板。预览模板类时响应含 `template_params`，不含当作短信正文的 `body`。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 实现**

`render_bound_template` 增加返回字段 `template_params`。正文类该字段为 `None`。模板类把每个值交给现有 `render_source`，`channel_type` 使用 `generic_text`，使转义走纯文本。标题和正文返回空字符串。

绑定查找内容时：`dedicated_body` 只查该类型；`generic_body` 先查该类型，再查 `generic_text`；`template_params` 只查该类型并调用 `parameter_declaration` 比对。

- [ ] **Step 4: 跑绑定和视图测试，期望通过**

---

### Task 4: 发送

**Files:**

- Modify: `server/apps/alerts/common/notify/dispatcher.py`
- Modify: `server/apps/alerts/common/notify/notify.py`
- Modify: `server/apps/alerts/utils/system_mgmt_util.py`
- Modify: `server/apps/alerts/views/notification_template.py` 的试发动作
- Test: `server/apps/alerts/tests/test_notify_dispatcher.py`
- Test: `server/apps/alerts/tests/test_system_mgmt_util.py`

- [ ] **Step 1: 写失败测试**

已绑定短信模板且变量匹配时，`build_channel_params` 的该项含 `template_params`，且 `content` 不是默认告警正文。变量不匹配时结果里没有该渠道。正文类渲染失败时该项仍使用默认标题和正文。

`Notify.notify` 调用 `send_msg_with_channel` 时关键字包含 `template_params`。`SystemMgmtUtils.send_msg_with_channel` 把该关键字原样转发。没有绑定模板的短信项不带 `template_params`。

- [ ] **Step 2: 跑测试确认失败**

- [ ] **Step 3: 实现**

`build_channel_params` 在模板类成功时写入 `template_params`，`title` 和 `content` 置空字符串。模板类失败只记现有 warning 日志，不调用 `get_default_values`，不追加该项。正文类路径保持现在的回退。

`Notify` 和 `SystemMgmtUtils.send_msg_with_channel` 增加可选参数 `template_params=None`，仅在非 `None` 时放进 NATS 调用参数。

试发在 `_render_test_content` 之后区分分类。模板类把渲染出的 `template_params` 交给 `Notify`，不把默认标题正文当作短信内容。正文类试发仍只传标题和正文。草稿试发同样处理。

- [ ] **Step 4: 跑 dispatcher 和 system_mgmt_util 测试，期望通过**

---

### Task 5: 编辑器

**Files:**

- Modify: `web/src/app/alarm/utils/notificationTemplateChannels.ts`
- Modify: `web/src/app/alarm/(pages)/settings/notificationTemplates/components/templateEditor.tsx`
- Modify: `web/src/app/alarm/(pages)/settings/alertAssign/components/operateModal.tsx`
- Modify: `web/src/app/alarm/locales/zh.json`
- Modify: `web/src/app/alarm/locales/en.json`
- Test: `web/src/app/alarm/utils/__tests__/notificationTemplateChannels.test.ts`

- [ ] **Step 1: 写失败测试**

`getNotificationTemplateChannel("generic_text")` 返回纯文本、标题可空。现有专属类型的编辑模式不变。

- [ ] **Step 2: 跑 vitest 确认失败**

```bash
cd web && pnpm exec vitest run src/app/alarm/utils/__tests__/notificationTemplateChannels.test.ts
```

- [ ] **Step 3: 实现页面**

`generic_text` 加入 `NOTIFICATION_TEMPLATE_CHANNELS`，标签为「其他正文渠道」。模板类页不进这个静态数组。编辑器从渠道列表里筛 `sms`、`voice` 和接口能识别的模板类包；每个类型用一条参考渠道的 `parameters` 画输入行。保存时提交 `reference_channel_id` 和 `parameter_templates`，正文为空。

分派策略的模板下拉：通用正文渠道使用该包 key 请求 options 时，后端已包含 `generic_text` 模板，前端不要再按专属格式把这类渠道的模板选择藏掉。

中英文文案写在 alarm 的 locale 文件。`web/public/locales` 若由生成脚本更新，只改源 locale，不手改生成物，除非当前仓库的页面直接读 public 文件。

- [ ] **Step 4: 跑 Step 2 的 vitest，期望通过**

---

### Task 6: 文档和总验证

**Files:**

- Modify: `server/apps/system_mgmt/providers/notification-channel-packs.md`

- [ ] **Step 1: 改开发指南**

把「告警模板和流程通知的渠道类别仍是各自写死的列表，上传新包不会自动出现在那些列表里」改成：正文类包使用告警模板的「其他正文渠道」，也可为该包 key 单独写正文；模板类包在告警模板里配置变量表。流程通知仍是自己的名单。

- [ ] **Step 2: 跑 spec 里的后端和前端命令**

后端期望相关测试通过。前端期望 `notificationTemplateChannels` 测试通过。编辑器没有单独组件测试时，不新增整页截图测试。

---

## Spec coverage

| Spec 要求 | 任务 |
|---|---|
| 分类表和普通 NATS 排除 | Task 1 |
| `generic_text` 保留键 | Task 1 |
| 内容字段和保存校验 | Task 2 |
| 操作模板一条渠道 | Task 2 |
| 绑定、渲染、选项、预览 | Task 3 |
| 发送与失败不回退 | Task 4 |
| 编辑器页签和变量表 | Task 5 |
| 渠道包文档 | Task 6 |
| 未分派汇总沿用同一内容和 scope 校验 | Task 2、Task 3 的 `validate_source(..., scope=)` |
