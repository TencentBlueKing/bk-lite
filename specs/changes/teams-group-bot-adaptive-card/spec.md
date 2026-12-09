# 群聊小助手内置 Teams 类型（Adaptive Card）

Status: implemented（2026-12-09。范围收到系统管理：`send_by_teams_bot` 单测、test_send 不走钉钉均已通过。编排/告警/监控等闭合名单本轮不改。未提交。）

对应 CTeam 需求 `p398_1200`。最小做法：发出全宽 Adaptive Card，正文仍是现有通知字符串。不把 Markdown 表格解析成卡片列。宽表是否还要横滑，留到看到具体表现后再加一轮。

## Problem Statement

客户在编排中心用「对外通知」把告警汇总发到 Teams。今天只能把群聊小助手设成「其他」（自定义 Webhook），自己写请求体。正文里的多列表格按普通聊天宽度排，右侧明细要横滑。系统管理没有 Teams 子类型，渠道也不会生成 Adaptive Card，更不会带上全宽标记。

## Solution

群聊小助手增加 Teams 子类型。管理员只填 Webhook 地址。本轮只打通系统管理：能建、能测、能按 `channel_id` 发出 Adaptive Card。编排、告警模板和其他模块的下拉登记另开切片。卡片默认全宽。成功判定与今天的自定义 Webhook 一样：HTTP 2xx 即可，空正文也算成功。不迁移已有「其他」渠道，也不改企业版 Teams 一对一 IM。

## User Stories

1. As a 系统管理员, I want 在群聊小助手里新建 Teams 类型并只填写 Webhook 地址, so that 不必再手写自定义请求体就能把群消息发到 Teams。
2. As a 编排中心使用者, I want 对外通知节点选出 Teams 渠道, so that 定期告警汇总走内置类型，而不是「其他」。（本轮不做，调用方仍可按渠道 ID 走系统管理发送器。）
3. As a 告警或其他通知调用方, I want 把已保存的 Teams 渠道当普通群渠道使用, so that 模板渲染后的正文能发出去。（本轮不做模块侧名单。）
4. As a Teams 群成员, I want 收到的是全宽 Adaptive Card, so that 客户端按卡片而不是普通窄消息排版。正文仍是原来的通知文字，表格先不拆成卡片列。
5. As a 系统管理员, I want 未保存渠道也能测试发送, so that 能确认 Webhook 可达。测试正文仍是固定英文，不要求在弹窗里复现宽表。
6. As a 已有自定义 Webhook 渠道的管理员, I want 原「其他」渠道行为不变, so that 手写模板的 Teams 投递继续工作。
7. As a 已有 Teams 账号关联的管理员, I want 群聊小助手 Teams 类型也能选这条关联, so that 和企微、飞书、钉钉一样能绑任务。卡片带上 `msteams.entities`（Entra object id）和匹配的 `<at>显示名</at>`。对端若原样转发 Adaptive Card，成员可以被提及。

## Implementation Decisions

- 群聊小助手仍是通知渠道首页上那一张卡。Teams 是卡下的新子类型，写入渠道类型取值 `teams_bot`。不做成首页独立卡，也不做成通知渠道包。
- 配置只要加密存储的 Webhook 地址。没有签名密钥、没有请求方法、没有请求头、没有 body 模板。出站前做与其他群机器人相同的 SSRF 校验。
- 发送器固定组装 Adaptive Card 信封。卡片带 `msteams.width` 为 `Full`。正文放进可折行的 TextBlock。有标题时再加一块标题 TextBlock。不解析 Markdown 表格，不生成 MessageCard，不调用 Graph 一对一 HTML 发送。
- 接收人可空。不把 Teams 放进富文本转义集合。群聊小助手可以把 `teams_bot` 对到账号关联提供方 `teams`。有可用映射时把 Entra object id 写入同一个 `msteams` 对象的 `entities`（与 `width=Full` 合并），正文用匹配的 `<at>显示名</at>`。测试发送选了关联且当前用户没有可用映射时仍失败。
- HTTP 成功判定对齐自定义 Webhook：2xx 且空正文或非 JSON 视为成功。禁止用三个内置机器人那种「必须解析出 errcode/code」去读 Teams 的 202。测试发送和正式投递都要有独立分支，测试发送不得落到钉钉，正式投递不得落到通知渠道包。
- 本轮闭合登记只覆盖系统管理：渠道类型枚举与迁移、加密字段、发送与测试发送、可选接收人集合、系统管理子类型与文案、对外通知目录。编排对外通知类别、告警模板允许列表、监控/APM/日志图标表本轮不改。
- 账号关联任务本身仍是企业版 Teams IM（Graph 一对一）。群渠道选用同一条任务后，用映射的 object id 填 Adaptive Card mention entity。
- 日志与错误回传不得包含 Webhook 查询串、令牌或响应正文。

建议的出站 JSON 形状（实现时锁定行为，不是运行时配置）：

```json
{
  "type": "message",
  "attachments": [
    {
      "contentType": "application/vnd.microsoft.card.adaptive",
      "content": {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.2",
        "msteams": { "width": "Full" },
        "body": [
          { "type": "TextBlock", "text": "<title>", "weight": "Bolder", "wrap": true },
          { "type": "TextBlock", "text": "<content>", "wrap": true }
        ]
      }
    }
  ]
}
```

无标题时省略标题块。超时按自定义 Webhook 的 10 秒，不按三个机器人的 5 秒。

## Testing Decisions

测调用方能观察到的行为，不断言发送函数的私有拆分。优先用现有最高缝：渠道工具函数单测（与企微、飞书、钉钉、自定义 Webhook 并列）、渠道测试发送接口、对外目录列出并允许该类型。

好测试包括：

- POST 体是 Adaptive Card 信封，卡片内 `msteams.width` 为 `Full`，通知正文出现在 TextBlock 里。
- 标题为空时没有空标题块。
- HTTP 202 且空正文视为成功。非 2xx 失败，且返回值不含响应正文里的密钥片段。
- 非法或内网 Webhook 被 SSRF 挡住，不发请求。
- 测试发送走 Teams 发送器，不会按钉钉 Markdown 发出。
- 自定义 Webhook 的 202 空正文和 `{{content}}` 替换行为保持原样。

不测 Graph IM 适配器。不测真实 Teams 租户排版。宽表是否还要横滑不作为本轮通过条件。

## Out of Scope

- 把 Markdown 表格解析成 Adaptive Card Table 或其他列布局。
- MessageCard，以及已退市的 Office 365 Incoming Webhook 连接器 URL。
- 企业版 Teams IM 应用通知（Graph 一对一 HTML）。
- Graph 发群消息。Incoming Webhook 的 mention entity 依赖对端原样转发卡片；Workflows 拆包重组时无法保证响铃。
- 把已有自定义 Webhook 实例自动改成 `teams_bot`。
- 编排对外通知 `TEAMS_BOT` 类别、告警模板渠道名单、监控/日志/APM/RUM/补丁的图标与文案。
- 通知渠道包、OpsPilot Chatflow 同名「对外通知」节点、LLM 优化正文。
- 自定义 Workflows 机器人头像和显示名。

## Further Notes

Office 365 连接器已于 2026 年 5 月退市。内置类型只对接 Workflows / Power Automate 的 webhook URL。MessageCard 在 Workflows 上仍可作为兼容载荷显示内容，但没有全宽标记，本需求不使用。

`msteams.width` 为 `Full` 只加宽卡片。Markdown 管道表若仍在 TextBlock 里，客户端仍可能横滑。看到具体表现后再开后续变更。
