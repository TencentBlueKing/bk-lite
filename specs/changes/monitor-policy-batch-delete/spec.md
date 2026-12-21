# 监控策略批量删除

Status: implemented

对应需求 p398_1165。单策略列表目前只能逐条删除。

## Problem Statement

监控策略页没有批量删除。每条策略的删除会清基线、关闭仍为 new 的告警、发关闭通知、删定时任务和组织关系。批量必须走同一套副作用，不能只删策略行。

## Solution

策略列表支持勾选后批量删除。后端一个接口先校验全部目标都在当前用户可删范围内，再按单条删除的事务逐条删除。任一目标不可见、无权限或超出上限时，整批不删。

## User Stories

1. As a 策略管理员, I want 勾选多条策略后一次删除, so that 不用逐条确认。
2. As a 看不到某条策略的人, I want 这批请求整批失败且一条都不删, so that 不能借批量删掉范围外的策略。
3. As a 告警接收人, I want 被删策略上仍为 new 的告警按单条删除同样关闭并通知, so that 批量删除不留下活跃告警。

## Implementation Decisions

- 页面是 `web/src/app/monitor/(pages)/event/strategy/page.tsx`，不是策略组，也不是策略模板。模板已有 `template/bulk_delete`，不要复用那条接口。
- 列表增加勾选。没有该行删除权限的行不可勾选。未勾选时批量删除不可用。确认框写明条数。沿用单条删除的 `strategy_list-Delete` 权限。
- 新接口 `POST /monitor/api/monitor_policy/batch_delete/`，body 是策略 id 列表。不登记为对外 OpenAPI。
- 上限 100。空列表、超过 100、含非正整数，请求失败且不删除。
- 先用与 `destroy` 相同的范围解析全部 id：`get_queryset` 在 destroy 下的 operate 收窄，并继续排除策略组规则。有任何一个 id 不在这个范围内，整批失败，已存在的策略保持原样。错误说明是无权限或不存在，不区分二者。
- 校验通过后，把现有 `destroy` 的事务体抽成一个方法，单条删除和批量删除都调用它。每条策略一个事务：清基线、关闭仍为 new 的告警、入队关闭通知、提交后发通知、删除定时任务、删除组织关系、删除策略。不要另写一套关闭逻辑。
- 批量中某一条的删除事务失败时，该条回滚，已经成功的条保留，响应写明成功 id 和失败 id 及原因。权限和范围问题必须在任何删除之前失败，不适用这条部分成功。

## Testing Decisions

- 后端补在 `server/apps/monitor/tests/test_monitor_policy_destroy_transaction_4040.py` 旁边。覆盖：两条都删除且 new 告警关闭；范围外 id 使整批不删、范围内那条仍在；空列表和超过 100 失败；策略组规则 id 不会被删掉。
- 前端补策略列表勾选、无删除权限不可勾选、确认后调用批量接口。不要求浏览器点击。
- 验证用 sqlite：`cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest <新增或直接相关的测试> --no-cov`。前端只跑本次测试。

## Out of Scope

- 策略模板批量删除。
- 策略组及其组内规则。
- 跨页「选中全部筛选结果」。只删除用户勾选的 id。

## 验证

- 本地 `.env` 的 `INSTALL_APPS` 不含 cmdb，原命令在 Django 启动期失败：`AutoRelationPending isn't in an application in INSTALLED_APPS`。
- 补上 cmdb 后，`DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/monitor/tests/test_monitor_policy_batch_delete.py apps/monitor/tests/test_monitor_policy_destroy_transaction_4040.py --no-cov`：10 passed。
- `pnpm exec vitest run src/app/monitor/(pages)/event/strategy/__tests__/batchDelete.test.tsx`：2 passed。
