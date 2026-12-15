# OpenAPI 邮件渠道支持附件

Status: implemented

## Problem Statement

外部调用方通过 OpenAPI 使用通知渠道发邮件时，只能提交标题、正文和收件人。报表、截图或文档无法随这封邮件一起发出。调用方需要在现有邮件发送上携带附件。

## Solution

`POST /openapi/v1/system-mgmt/notification-channels/send` 接受可选的 `attachments`。发送渠道是邮件时，接口检查附件的格式和大小，通过后把文件作为邮件附件发出。不传附件时，发送行为与现在一致。其他渠道不使用该参数。

## User Stories

1. As an 外部调用方, I want to attach one report file when I send through an email notification channel, so that the recipient receives the report with the message.
2. As an 外部调用方, I want a send without `attachments` to behave as it does today, so that existing mail calls keep working.
3. As an 外部调用方, I want an email send to be rejected when an attachment breaks the format or size rules, so that a bad file is not delivered as a partial message.
4. As an 外部调用方, I want a non-email channel to ignore `attachments`, so that a webhook or IM send is unchanged when the field is present.
5. As an 外部调用方, I want the email channel's send parameters to list `attachments` as optional, so that I can see the field and its limits from the channel directory.

## Implementation Decisions

- 改动只在对外发送请求的边界。请求先按现有规则确认渠道、组织和收件人。渠道类型是 `email` 时，才检查 `attachments`，通过后交给现有发信函数。内部 NATS 发信、其他模块的直接发信，以及 `dispatch_notification`，都不增加这套检查。
- `attachments` 可省略。省略或空数组表示没有附件。邮件渠道下，它最多 1 项。这一项只有 `filename` 和 `content`。`content` 是文件字节的标准 base64，不能是 `data:` URL，也不能是原始字节或远程地址。第 2 个文件拒绝整次请求。
- 1 MiB 是 1024 × 1024 字节。附件大小按 base64 文本的字节数计算，不按解码后的文件字节。这段文本不超过 2.5 MiB（2,621,440 字节）。0 字节允许。标题、正文、收件人继续用现有字段上限，不另设合计容量。
- 这条发送请求自行读入正文，只为让 2.5 MiB 的 base64 附件能进入解析。对外不设整段请求大小限制。其它接口仍使用 Django 默认的 2.5 MiB 正文上限。
- `filename` 去掉首尾空格后为 1 到 200 个字符。它只能是文件名，出现 `/`、`\` 或控制字符就拒绝，不替调用方截成文件名。扩展名取最后一个点之后的部分，不区分大小写，必须是 `pdf`、`doc`、`docx`、`xls`、`xlsx`、`ppt`、`pptx`、`csv`、`txt`、`png`、`jpg`、`jpeg`、`gif`、`zip` 之一。没有扩展名也拒绝。
- 校验时用 base64 文本的长度判断大小，交给现有发信函数时仍传 `filename` 和原来的 base64 `content`。发信函数继续把部件写成 `application/octet-stream`。对外请求不接收 MIME。文件类型只由扩展名决定。
- 邮件渠道下附件不合法，整次请求失败，发信函数不被调用。失败沿用现有发送拒绝，不新增错误码。非邮件渠道不检查 `attachments` 的形状、个数、大小和扩展名，发信函数收到的调用不含附件。
- 渠道目录里，邮件渠道的 `send_parameters` 增加可选的 `attachments`。说明写出仅邮件渠道使用、最多 1 个对象的数组、每项只有 `filename` 和 `content`、base64 不超过 2.5 MiB。中英文都提供。发送接口的请求文档把该字段投影成这个数组，不因此收紧非邮件渠道的请求校验。其他渠道的发送参数列表不变。

## Testing Decisions

测试观察对外目录和发送接口的请求与响应，不断言 SMTP 报文或发信函数内部的 MIME 对象。发信用现有测试的替身挡住，成功时断言替身收到的 `filename` 与 base64 `content`，失败时断言替身没有被调用。

- 邮件渠道携带一个合法的小附件时，响应为已投递，替身收到该附件。省略 `attachments` 或传空数组时，替身收到的调用没有附件。
- 邮件渠道下，第 2 个文件、base64 文本超过 2.5 MiB、路径文件名、无扩展名、扩展名不在名单内、非法 base64，都拒绝，且替身没有被调用。
- 非邮件渠道的请求可以带上形状不合法的 `attachments`。响应仍按该渠道原有结果返回，替身收到的调用没有附件。
- 目录中邮件渠道的 `send_parameters` 包含可选 `attachments`，其他渠道的参数名列表与现在一致。
- 双租户下，一个组织不能用另一个组织的邮件渠道发送附件。
- 先验是现有对外通知渠道目录与发送测试。目录测试已经锁住邮件渠道的参数名列表，本次要改的是这份列表。

## Out of Scope

- 不给 NATS `send_msg_with_channel`、OpsPilot 通知节点、运营分析报表、流程通知或渠道测试发送增加同样的个数和大小限制。
- 不把流程通知的下载链接改成邮件附件。
- 不新增上传接口，不接受 URL 拉文件。
- 不改现有发信函数的 `application/octet-stream`。
- 不在系统管理页面上增加附件编辑。

## Further Notes

需求单是 `p398_1126`。内部 NATS 发信已经能把 base64 附件交给同一发信函数，并用邮件渠道 `邮件服务器` 送到 `2411620171@qq.com`，收件人确认看到了 `probe.txt`。这次只把同一能力开放到对外发送，并在这个边界加上格式和大小限制。

## 完成证据

- 发送接口在确认渠道是邮件之后检查附件，通过后把去掉首尾空格的文件名和原来的 base64 交给现有发信函数。非邮件渠道不检查、也不转发该字段。
- 这条发送请求自行读入正文，读入保护是 5 MiB，不是对外公布的整段请求配额。其它接口仍走 Django 默认 2.5 MiB。
- sqlite 下发送与目录单测通过：一个合法附件会转发，省略或空数组不转发，空内容允许，第 2 个文件、超长 base64、路径文件名、缺扩展名、非法扩展名、非法 base64 和 `data:` URL 都拒绝且不调用发信，非邮件畸形附件仍成功且不转发，跨组织邮件渠道返回 403。正文上限测试通过：发送接口在 2,621,440 字节能进入解析，超过 5 MiB 返回 400，其它接口超过 2.5 MiB 仍是 500。
- 同一文件里依赖 JSON `contains` 的目录列表用例在 sqlite 上仍是既有失败，与本次附件改动无关。
