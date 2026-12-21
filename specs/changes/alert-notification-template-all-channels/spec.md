# 告警通知模板覆盖全部通知渠道

Status: ready

## Problem Statement

告警中心通知模板只保存一份写死的渠道类型名单。邮件、群机器人、Webhook、IM 应用通知和托管 NATS 各有一份正文。短信、语音，以及后上传的通知渠道包，没有对应正文。

自定义包的 `key` 就是渠道类型。正文类包接收标题和正文，模板类包只接收变量，不接收告警正文。短信和语音也是模板类：云厂商模板 ID 在渠道配置上，告警发送目前不传 `template_params`，标题和正文会被丢掉。

模板类的变量名或槽位写在每条渠道实例的 `parameters` 上，不写在渠道类型上。同一类型的两条短信渠道可以声明不同的变量。

## Solution

单告警模板继续按渠道类型存内容。已有专属格式不变。没有专属格式的正文渠道共用一份纯文本。模板类渠道不写正文，改为按该类型存一张变量表。发送时先分类，再取对应内容。

告警操作模板仍只绑定一条渠道。这条渠道是正文类自定义包时，内容按该包的渠道类型存纯文本；是模板类时，内容存这张变量表。不使用下面的共用纯文本键。

未分派汇总模板走同一套内容模型和变量校验。它的可用变量仍由该 scope 的目录决定。

## User Stories

1. As a 告警管理员, I want 一份纯文本套到所有没有专属格式的正文渠道, so that 新上传的正文类渠道包不用改模板代码。
2. As a 告警管理员, I want 短信、语音和模板类渠道包在告警模板里填写变量, so that 告警字段能进对方已经审核的模板。
3. As a 告警管理员, I want 渠道实例的变量声明和模板不一致时这次不发出去, so that 不会把默认告警正文塞进短信。
4. As a 告警管理员, I want 已有邮件和机器人模板保持原样, so that 不写新内容的模板行为不变。
5. As a 平台运维, I want 普通 NATS 仍不能绑告警模板, so that 内部直推不被当成通知正文。

## Implementation Decisions

### 渠道分类

分类只看渠道类型和已加载包，不看渠道名称。

| 分类 | 类型 | 模板内容 |
|---|---|---|
| 专属正文 | `email`、`enterprise_wechat`、`enterprise_wechat_bot`、`dingtalk_bot`、`feishu_bot`、`teams_bot`、`custom_webhook`、`im_notification`、托管 `nats` | 现有格式，键就是该 `channel_type` |
| 通用正文 | 已加载且 `delivery=body` 的渠道包 | 优先该包的 `channel_type`；没有则用 `generic_text` |
| 模板变量 | `sms`、`voice`，以及已加载且 `delivery=template` 的渠道包 | 该 `channel_type` 的变量表 |
| 排除 | 普通 `nats` | 不能绑定，不能试发 |

托管 NATS 仍是 `config.source` 为 `opspilot` 或 `workflow`。专属正文不回退到 `generic_text`。包未加载时，该类型不能新保存，已有内容保留；绑定和发送报渠道包未加载。

`generic_text` 加入通知渠道包保留键，包不能使用这个 key。

### 内容存储

`NotificationTemplateContent` 增加 `parameter_templates`，JSON，默认空对象。

通用正文行：

- `channel_type` 为 `generic_text` 或该包自己的 key。
- `body_template` 必填。
- `subject_template` 可空。空标题发送时传空字符串。
- `parameter_templates` 必须是空对象。
- 渲染走纯文本，不走 HTML 或 Markdown 转义。

模板变量行：

- `channel_type` 为 `sms`、`voice` 或模板类包的 key。
- `subject_template` 和 `body_template` 必须为空。
- `parameter_templates` 形如 `{"mode": "named", "values": {"title": "{{ alert.title }}"}}` 或 `{"mode": "ordered", "values": ["{{ alert.title }}", "{{ alert.level }}"]}`。
- `named` 的值是对象，键为参数名。`ordered` 的值是字符串数组，下标即槽位。
- 每个值都是模板字符串，用该 scope 的变量目录按纯文本校验。值渲染后沿用现有变量展平规则：必须是非空字符串，换行折成空格。
- 一条模板里同一 `channel_type` 仍只有一行。

短信和语音的 `mode` 由所选参考渠道的厂商决定：阿里云是 `named`，腾讯云是 `ordered`。自定义包的 `mode` 必须等于包的 `parameter_mode`。

编辑器选择同组织的一条渠道作为变量来源，不把渠道 ID 存进模板。保存时，变量表必须和这条参考渠道当前的 `parameters` 一致：具名模式键集合相同，顺序模式长度相同。参考渠道没有声明变量时，变量表的 `values` 是空对象或空数组。

### 绑定

分派和升级绑定仍把模板 ID 挂在渠道上。校验改为：

- 专属正文：模板有该 `channel_type` 的正文。
- 通用正文：模板有该包 key 的正文，或有 `generic_text`。
- 模板变量：模板有该 `channel_type` 的变量表，`mode` 与渠道一致，且参数名或槽位数与该渠道实例的 `parameters` 一致。
- 普通 NATS：拒绝。
- 组织范围、场景和引用锁定保持现状。

模板选项接口按渠道类型筛选时，通用正文渠道同时返回含有该包 key 或 `generic_text` 的单告警模板。

告警操作模板的唯一内容必须等于所绑渠道的类型。正文类自定义包保存纯文本正文。模板类保存变量表，并与该渠道实例的声明一致。

### 发送

`build_channel_params` 在已绑定模板且只有一条告警时：

- 正文类渲染标题和正文，行为与现在相同。通用正文没有专属行时渲染 `generic_text`。
- 模板类渲染 `parameter_templates`，得到 `template_params`。具名模式是对象，顺序模式是字符串数组。不生成给对方使用的标题和正文。

告警通知调用 `send_msg_with_channel` 时带上 `template_params`。系统管理现有短信、语音和渠道包入口已经接收这个参数。

模板类渲染失败、变量不匹配或包未加载时，不回退默认告警标题和正文，也不投递这条渠道。日志记下渠道 ID、模板 ID 和错误类型。正文类渲染失败仍回退默认标题和正文，与现在一致。

没有绑定模板时，短信和语音保持今天的行为：不传 `template_params`。

试发走同一条渲染和投递规则。预览在正文类仍返回 `subject` 和 `body`。模板类返回 `template_params`，不返回给对方使用的正文；缺变量时 `missing_fields` 仍列出路径。

### 编辑器

保留现有专属页签。增加「其他正文渠道」，对应 `generic_text`，纯文本，标题可空。

短信、语音和已加载的模板类包按当前组织里实际存在的渠道动态出现。每一页选择一条参考渠道，按它的变量声明生成输入行。没有这类渠道时不出现该页。

已保存的未知或已卸载类型仍能打开和保留，不能新加。

## Testing Decisions

- 保存：`generic_text` 和与参考渠道一致的短信变量表可以保存。未知类型、模板类带正文、变量名不一致、包 key 使用 `generic_text`，都拒绝。
- 渲染：正文类包没有专属行时使用 `generic_text`。邮件没有邮件行时不使用 `generic_text`。具名和顺序变量表渲染成对应的 `template_params`。
- 绑定：变量槽位数不同的第二条短信渠道不能绑定同一模板。普通 NATS 仍拒绝。
- 投递：模板类成功时 `send_msg_with_channel` 收到 `template_params`，且不回退默认正文。变量不匹配时该渠道不入队。正文类失败仍回退。
- 前端：专属页签仍在；有短信渠道时出现变量表；没有自定义包时不出现该包页签。

验证命令在 `server/` 目录执行：

```bash
DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/alerts/tests/test_notification_template_views.py apps/alerts/tests/test_notification_template_binding_service.py apps/alerts/tests/test_notify_dispatcher.py apps/system_mgmt/tests/test_notification_channel_packs.py --no-cov
```

前端验证：

```bash
pnpm exec vitest run src/app/alarm/utils/__tests__/notificationTemplateChannels.test.ts src/app/alarm/(pages)/settings/notificationTemplates
```

## Out of Scope

- 流程中心通知模板。
- 把云厂商模板 ID 挪到告警模板。
- 为同一渠道类型保存多套变量表。
- 普通 NATS 直推。
- 未绑定模板的短信自动改成必填模板。
