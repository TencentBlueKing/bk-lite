# 告警关闭和恢复通知加上前缀

Status: implemented

对应需求 p398_1160。

## Problem Statement

监控策略通知的关闭和恢复看不出种类。关闭标题是「告警关闭：策略名」，正文从「告警内容」开始，原因原样带上 `manual` 这类内部值。部分渠道没有标题，只看正文时更分不清关闭和恢复。

## Solution

只给关闭和恢复两类通知的标题和正文加上 `【告警关闭】` 或 `【告警恢复】`。产生、升级、分派、转派不变。原因字段仍原样输出。

## User Stories

1. As a 通知接收人, I want 关闭通知的标题和正文都以【告警关闭】开头, so that 没有标题的渠道也能看出是关闭。
2. As a 通知接收人, I want 恢复通知的标题和正文都以【告警恢复】开头, so that 能和关闭区分开。
3. As a 通知接收人, I want 产生和分派通知保持原样, so that 只有关闭和恢复改变文案。

## Implementation Decisions

- 改 `AlertLifecycleNotifier._build_title` 和 `_build_content`。这是策略渠道通知的出口，关闭和恢复都走这里。
- 有策略名时，关闭标题是 `【告警关闭】策略名`，恢复标题是 `【告警恢复】策略名`。没有策略名时标题就是 `【告警关闭】` 或 `【告警恢复】`。不要写成 `【告警关闭】告警关闭：策略名`。
- 正文在现有内容前加一行同一个前缀。操作人、原因、告警内容、资源、级别、时间都保留。原因仍是调用方传入的原文，不翻译 `manual`。
- `created`、`upgraded`、`assigned`、`reassigned` 以及未知动作的标题和正文不改。
- 不改告警中心模板的 `scene_name`，不新增通知场景。

## Testing Decisions

- 改 `server/apps/monitor/tests/test_alert_lifecycle_notify_service.py` 的标题和正文断言。
- 必须覆盖：关闭和恢复在有策略名、无策略名时的标题；正文以对应前缀开头且仍含原因；产生、分派标题与现在一致，且正文不含这两个前缀。
- 验证：`cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest server/apps/monitor/tests/test_alert_lifecycle_notify_service.py --no-cov`。路径相对 `server/` 目录时去掉前缀 `server/`。

## Out of Scope

- 把 `manual`、`policy_deleted` 等原因翻译成中文。后续记在 `specs/changes/monitor-probe-list-sparkline-close-reason/spec.md`。
- 告警中心分派、恢复模板。
- 通知渠道、接收人、幂等键。

验证证据：
- 改 `_build_title`、`_build_content`：仅 closed/recovered 的标题和正文加【告警关闭】/【告警恢复】。
- 规定命令失败：`.env` 的 INSTALL_APPS 不含 cmdb，django.setup 报 AutoRelationPending isn't in INSTALLED_APPS。
- 补 INSTALL_APPS 含 cmdb 后同一 pytest：56 passed。
