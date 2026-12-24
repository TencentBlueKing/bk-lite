# 告警通知模板覆盖全部通知渠道测试报告

> 执行日期：2026-12-23
>
> 规格：`specs/changes/alert-notification-template-all-channels/spec.md`
>
> 分支：`feat/alert-notification-template-all-channels`
>
> 页面证据：`docs/validation/alert-notification-template-all-channels-2026-12-23/`

本文记录按规格实施后的单元测试、真实场景和页面核对。凭据未写入本文。

## 1. 结论

规格要求的后端单元测试命令退出码为 0：`83 passed, 18 skipped`。规格要求的前端单元测试命令退出码为 0：补上对不上提示和重新生成后为 `29 passed`。草稿短信试发在变量表与渠道声明不一致时返回 400，由新增单元测试锁住。

13 条真实场景里，11 条通过，2 条失败。失败的是场景 4 试发和场景 6 正式发送。渠道 A 的正文试发和正式投递成功。首轮短信甲、语音甲使用占位凭据，厂商返回 `InvalidAccessKeyId.NotFound`。随后用真实阿里云账号对短信甲补做了一次试发，厂商回执 `DELIVERED`，接收人确认已收到。语音甲仍无真实账号，场景 6 也未再触发正式发送，因此这两条仍记失败。

页面核对在 `127.0.0.1:3002` 完成，接口指向当前代码 `127.0.0.1:8014`。编辑器按渠道名称出页，没有「其他正文渠道」和「参考渠道」。分派按渠道实例绑定模板。

规格写明：真实场景全部通过，并且单元测试命令退出码为 0，这份变更才可以进入验收。场景 4 和场景 6 未通过，规格状态保持 `in-progress`。

## 2. 环境

| 项 | 实测 |
|---|---|
| 当前代码 API | `127.0.0.1:8014`，uvicorn，无 reload |
| 页面核对 | `127.0.0.1:3002`，`web-iso-alarm`，`NEXTAPI_URL=http://127.0.0.1:8014` |
| 数据库 | 本机 Django 使用的 PostgreSQL |
| 迁移 | `0045_notification_template_content_channel_id` 已应用到该库 |
| 正文包接收 | 本机 `127.0.0.1:8766` |
| 短信 / 语音 | `[TDD]` 渠道使用占位厂商凭据 |

`127.0.0.1:3000` 仍指向 `8011`。本次核对没有改 3000、3013。核对结束时 `8011` 未在监听。

页面服务从 `web-iso-alarm` 启动。该目录最初漏拷了 `src/app/*/node_modules`，告警页无法解析 `react-activation`。补上各应用自己的 `node_modules` 后，登录、模板编辑和分派页可以打开。

跑 sqlite 单元测试前，已把企业 overlay 恢复成社区 stub。当前代码 API 进程在 overlay 加载后启动，测试期间未重启该进程。复核时 `8014` 仍返回渠道 A，实例 ID 13。草稿试发声明校验在该进程启动之后补上；`8014` 无 reload，本次没有重启它，以免丢掉进程内已加载的企业包。这条校验以单元测试为证据。

## 3. 单元测试

后端：

```bash
cd server
DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/alerts/tests/test_notification_template_channel_format.py apps/alerts/tests/test_notification_template_views.py apps/alerts/tests/test_notification_template_binding_service.py apps/alerts/tests/test_notification_template_delivery_service.py apps/alerts/tests/test_notify_dispatcher.py apps/alerts/tests/test_get_channel_list_views.py apps/system_mgmt/tests/test_notification_channel_packs.py --no-cov
```

结果：`83 passed, 18 skipped in 46.94s`，退出码 0。`test_notification_channel_packs.py` 中依赖企业包路径的用例按原标记跳过。新增用例 `test_draft_sms_test_send_rejects_mismatched_parameter_table`：草稿短信试发只带 `title`、渠道声明 `title` 和 `level` 时返回 400。

前端：

```bash
cd web
pnpm exec vitest run src/app/alarm/utils/__tests__/notificationTemplateChannels.test.ts src/app/alarm/(pages)/settings/notificationTemplates src/app/alarm/(pages)/settings/alertAssign/components/__tests__/notificationTemplateBinding.test.ts
```

结果：补上对不上提示和重新生成后，`Test Files 7 passed (7)`，`Tests 29 passed (29)`，退出码 0。同一命令在机器负载高时曾出现 5000ms 超时；补测第一次重跑时 `eventBlockInsert` 超时，随后按规格原文命令重跑通过。

## 4. 真实场景

场景在 `8014` 上用真实渠道、模板、分派和告警执行。摘要见同目录 `scenarios.json`。

准备与规格不完全相同：当前组织在加渠道 A/B 前已经有邮件、短信、语音和 IM，场景 1 不能回到只剩邮件。加 A 后列表出现渠道 A，再加 B 后出现渠道 B。

| 场景 | 结果 | 证据 |
|---|---|---|
| 1. 加渠道就出页 | 通过 | 加 A、加 B 后列表出现对应名称。模板分别保存正文甲、正文乙，重开后仍分开。准备阶段组织里已有其他渠道。 |
| 2. 两条短信分开配 | 通过 | 短信甲保存阿里云具名变量，短信乙保存腾讯云 3 个槽位。改甲的 `title` 后，乙的槽位不变。 |
| 3. 两条语音分开配 | 通过 | 语音甲具名，语音乙 2 个槽位。改甲不影响乙。 |
| 4. 试发 | 失败 | 渠道 A 试发 200，接收端收到 `正文甲 disk_used_percent（10.0.0.8） 检测到异常 警告 10.0.0.8`。首轮短信甲、语音甲试发 400，原文 `tdd_tpl_recv：厂商拒绝（InvalidAccessKeyId.NotFound）`。16:20 用真实阿里云账号对短信甲补发一次：模板变量为 `scene/level/target`，发送入口返回 accepted，厂商回执 `DELIVERED`，正文为 `【嘉为蓝鲸】运维平台完整性验证事件：级别警告，对象tdd-notify-tpl-20261223-e，请登录平台处理。`。接收人确认已收到。语音甲未重跑。 |
| 5. 分派必填 | 通过 | 短信甲不选模板，保存 400。只有短信甲变量表的模板绑到短信乙，保存 400。甲乙都有变量表后，两条都可以绑。 |
| 6. 正式发送 | 失败 | 分派 12 绑定模板 13，渠道为邮件、渠道 A、短信甲、语音甲。告警 402，标题 `完整性验证事件`。通知结果 `partial_success`：邮件成功；渠道 A 成功，接收端收到 `正文甲 完整性验证事件 警告 tdd-notify-tpl-20261223-e`；短信甲、语音甲失败，原文同场景 4。为生成告警，曾暂停屏蔽 17、18，核对后已恢复为启用。 |
| 7. 换渠道不串内容 | 通过 | 模板没有短信乙变量表时，策略改绑乙保存 400。补上乙的变量表后保存 200。甲的变量表未被改写。 |
| 8. 后加渠道 | 通过 | 模板保存后新增短信丙。未保存丙的变量表前，分派不能把该模板绑到丙，保存 400。本次复核：`options?channel_id=11` 返回空列表。 |
| 9. 旧模板 | 通过 | 只有 `generic_text` 或按类型保存的短信行时，绑定渠道 A 或短信甲失败，原因可见。 |
| 10. 邮件保持原样 | 通过 | 只改短信甲变量表后，邮件预览和发送内容不变。模板里仍只有一页邮件 HTML。 |
| 11. 删除和卸载 | 通过 | 删除渠道 B 后，旧模板仍能打开已保存的 B 内容，新分派不能再选 B。卸载正文包前必须先删光该包实例，因此核对后又删除了验收渠道 A。卸载后该类型不能新保存，已有内容保留。之后环境里重新出现了渠道 A，实例 ID 为 13。 |
| 12. 权限和组织 | 通过 | 组织乙账号打开组织甲模板返回 404/403。组织乙渠道列表看不到组织甲专属渠道。用组织乙渠道保存组织甲模板被拒绝。 |
| 13. 普通 NATS | 通过 | 渠道列表不出现普通 NATS。分派不能给普通 NATS 绑告警模板，保存 400。 |

## 5. 页面核对

登录账号 `admin`，组织 Default。页面请求打到 `8014`。

新建模板的渠道下拉列出：邮件 HTML、群机器人、IM、Webhook、OpsPilot，以及 `[TDD] 短信甲`、`[TDD] 短信乙`、`[TDD] 语音甲`、`[TDD] 语音乙`、`[TDD] 短信丙`、`渠道 A`。勾选后页签使用渠道名称。页面文本不含「其他正文渠道」「参考渠道」。

模板 13 `[TDD] 正式发送模板` 的页签是：邮件 HTML、渠道 A、`[TDD] 短信甲`、`[TDD] 语音甲`。渠道 A 正文为 `正文甲 {{ alert.title }} {{ alert.level }} {{ alert.resource_name }}`，预览为 `正文甲 CPU 使用率过高 警告 生产主机 01`。短信甲按具名参数显示 `level`、`title`，预览为 JSON 变量表。

模板 11 仍保留已删除正文渠道 9、10 的内容。这两页签显示类型名 `tdd_body_pack`，因为渠道已不在当前列表。正文甲仍可打开。短信乙显示 3 个槽位。

分派 12 的通知方式按实例列出渠道名称。邮件、渠道 A、短信甲、语音甲的首次分派模板都是 `[TDD] 正式发送模板`。

![模板 13 渠道 A](alert-notification-template-all-channels-2026-12-23/editor-template13-channel-a.png)

![模板 13 短信甲](alert-notification-template-all-channels-2026-12-23/editor-template13-sms-a.png)

![模板 11 已删除正文渠道仍可打开](alert-notification-template-all-channels-2026-12-23/editor-template11-deleted-body.png)

![新建模板按渠道名称出页](alert-notification-template-all-channels-2026-12-23/editor-new-instance-tabs.png)

![分派按渠道实例绑定模板](alert-notification-template-all-channels-2026-12-23/assignment-template-binding.png)

本次复核的渠道列表：实例渠道返回原名，例如 `[TDD] 短信甲`、`渠道 A`。邮件和 IM 仍带类型后缀。普通 NATS 未出现。`options?channel_id=abc` 返回 400。`options?channel_type=sms` 返回空列表。

渠道参数变更后的编辑器核对：新建渠道 14 `[TDD] 参数对不上短信`，先声明 `scene/level/target` 并保存模板 14。随后把渠道声明改成 `scene/level/host`。打开模板 14 时仍显示旧表 `level/scene/target`，并提示「渠道字段已经改变，需要重新修改这份模板。」未重新生成时点保存，页面提示同一句话，接口保存返回 400，库中仍是旧表。点「按当前渠道参数重新生成」后，输入行变成 `scene/level/host`；`scene` 和 `level` 保留旧值，新增 `host` 为 `{{ alert.title }}`。再保存后接口返回 revision 2，变量表与当前声明一致。模板 13 的短信甲声明未改，打开时没有这条提示。

![模板 14 对不上时显示旧表并提示](alert-notification-template-all-channels-2026-12-23/editor-mismatch-old-table.png)

![未重新生成时保存被拒绝](alert-notification-template-all-channels-2026-12-23/editor-mismatch-save-rejected.png)

![重新生成后按当前渠道参数出输入行](alert-notification-template-all-channels-2026-12-23/editor-mismatch-regenerated.png)

## 6. 未通过项

场景 4 的语音甲仍无真实厂商账号。场景 6 的正式发送未重跑：本次真实短信只允许发送一次，已用于短信甲试发。短信甲真实试发已送达，但这不能代替场景 4 的语音试发和场景 6 的正式发送。

## 7. 遗留对象

库中仍保留带 `[TDD]` 标记的渠道、模板、分派、用户和告警 402，便于复查。屏蔽 17、18 已恢复启用。分派 12 仍为启用。未删除原有组织渠道。短信甲保留真实模板 CODE、签名和 `scene/level/target` 声明；真实 AccessKey 已换成占位值。接收人手机号已恢复。渠道 14 和模板 14 留给对不上提示复查；核对结束时模板 14 已按重新生成后的 `scene/level/host` 保存。
