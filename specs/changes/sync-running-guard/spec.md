# 同步运行 running_guard 整数槽位

Status: done

Issue: https://github.com/TencentBlueKing/bk-lite/issues/7609
CTeam: p398_1305

## Problem

达梦在联合唯一约束里把 `NULL` 当作相等（另一列非空时）。`UserSyncRun` 与 `IMNotificationSyncRun` 终态把 `running_guard` 写成 `NULL`。同一同步源或同一账号关联第二次结束时更新 `RUNNING_GUARD = NULL`，触发达梦 `-6602`。Worker 退出，记录停在 `running`，后续同步起不来。

sqlite 允许多个 `NULL`，不能复现 `-6602`。

## Slot values

`running_guard` 改为非空 `BigIntegerField`，默认 `0`。

- running: `0`
- 终态: 该行 `id`
- 无主键的终态插入: 先写非零占位 `-1`，插入后再写成 `id`。这两步在同一事务里提交。不写 `NULL`。
- 心跳 `QuerySet.update(updated_at=...)` 不改 `status`，槽位保持 `0`

同一所有者仍禁止两条 running。同一所有者可以连续完成两次运行，然后再开下一次。

## Tables

只改这两张表。不改 `DashboardShareLink`、`WindowsPatchDetail`、`DashboardReportExecution`、`ConditionalUniqueGuardQuerySet`。

- `UserSyncRun`: 保留 `unique (source, running_guard)` 与 `status=running` 的部分唯一
- `IMNotificationSyncRun`: 保留 `unique (account_association, running_guard)` 与 `status=running` 的部分唯一

写路径都维护槽位：

- `UserSyncRun.save` 与 `IMNotificationSyncRun.save`
- `_release_stale_user_sync_runs` 与 `_release_stale_im_notification_sync_runs` 的 `QuerySet.update`
- 现有测试用的 running `bulk_create`
- create-as-terminal，例如 `_create_failed_user_sync_run` 与 `objects.create(..., status="success")`
- 把状态更新为非 running 的 `QuerySet.update` 必须写成 `F("id")`，不能写成同一个常数

这两张表的 QuerySet 不再使用 True/NULL 规则。整数槽位逻辑放在只给这两张表用的小 helper 里。

不改 `execute_user_sync` 与 IM 同步业务流程，只改槽位写入。达梦 DDL 自动提交重跑不在范围内。

## Migration backfill

在 `0063_channel_teams_bot_type` 之后加 `0064`。0064 用列替换回填，不用 `AlterField` 把布尔改成 bigint。默认 Postgres 不能执行 `USING "running_guard"::bigint`。

1. 删除 `uniq_user_sync_run_guard_per_source` 与 `uniq_im_sync_run_guard_per_account_association`
2. 在两张表上增加可空整数列 `running_guard_int`
3. `RunPython` 按状态回填：`status=running` 写 `0`，其余写该行 `id`
4. 删除旧的布尔 `running_guard`
5. 把 `running_guard_int` 重命名为 `running_guard`
6. 改成非空 `BigIntegerField(default=0, editable=False)`
7. 加回上述唯一约束

槽位只由 `status` 与 `id` 决定。旧布尔 `True` 或 `NULL` 不得进入新列。

不改 `0045_cross_database_running_guards` 与 `0056_im_account_association`。0045 测试仍断言历史 True/None。

已删除两条会通过当前模型写 `running_guard=None`、再调用 0045 `ensure_running_runs_unique`、并断言 True/None 的 MySQL 遗留用例：

- `test_mysql_guard_migration_rejects_duplicate_running_run_without_changing_status`
- `test_mysql_guard_migration_rejects_duplicate_im_run_without_changing_status`

验收库是 Postgres。本环境没有达梦。未在达梦上复现 `-6602`。未添加 `migrate_patch/patches/dameng/system_mgmt`。达梦未再测。

## Acceptance

- 同一同步源连续两次失败都能记下失败原因和结束时间，并释放运行标记
- 之后可以再启动，同时仍禁止并发 running
- 成功、失败、超时回收三种终态之后，同一所有者都可以再发起同步
- 账号关联同步同样满足以上行为
