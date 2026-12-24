# 告警屏蔽策略多生效时间测试报告

日期：2026-12-22。对应 [spec.md](./spec.md)。规格状态改为 `done`。页面主路径已按规格配出「每周六日 + 国庆 + 元旦」，并用保存后的载荷做了冻结时钟命中。场景 10 补了旧屏蔽任务兼容。现网仍不能把系统时钟固定到规格时刻，这些时刻以 sqlite 链路测试为准。

## 结论

- 后端 sqlite 套件：**186 passed**，0 failed。接到最新 `upstream/master`（`8fc3ccc786`）后复跑为 `186 passed in 94.19s`。新增的旧屏蔽任务兼容用例均 PASSED。
- 前端 vitest：**2 files / 14 tests passed**。接到最新 master 后复跑 Duration 12.59s。新增「旧的单段策略列表不出现等 N 段」。
- `pnpm type-check`：退出码 0。
- 屏蔽相关文件定向 eslint：退出码 0。页面 flow 测试文件再次定向 eslint，退出码 0。
- 现网页（仅 `127.0.0.1:3001` + `127.0.0.1:8012`）：新建场景 1 三段混合策略、列表「等 3 段」与展开、编辑旧单段策略、场景 8 删掉元旦段后改为「等 2 段」，均已看到。场景 10 现网列表里，每天、每周、每月、单次旧策略仍显示单段文案，没有「等 N 段」。
- 用页面保存下来的三段载荷，冻结到 2026-10-05 10:00:00 后事件屏蔽、当前结果 shielding；冻结到 2026-10-12 10:00:00 后事件未屏蔽、当前结果 outside。删掉元旦段后的两段载荷，冻结到 2026-01-02 10:00:00 后事件未屏蔽。这 3 条一次性核对 **3 passed**，核对文件已删除，不进入变更。

## 命令与原始计数

后端（`server/`）：

```sh
cd /Users/windyzhao/.cursor/worktrees/bk-lite/f4cj/server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/alerts/tests/test_suppression_windows.py apps/alerts/tests/test_shield.py apps/alerts/tests/test_shield_runtime.py apps/alerts/tests/test_shield_runtime_flow.py apps/alerts/tests/test_shield_replay.py apps/alerts/tests/test_shield_multi_windows.py apps/alerts/tests/test_open_api_config_service.py apps/alerts/tests/test_openapi_gateway.py apps/alerts/tests/test_assignment_shield_views.py apps/alerts/tests/test_time_range_checker.py apps/alerts/tests/test_monitor_sources_chain.py --no-cov
```

原始结果：`collected 186 items`，`186 passed in 82.79s`。接到最新 `upstream/master` 后复跑：`186 passed in 94.19s`。场景用例 `test_scenario_*` 均 PASSED，含场景 10 的 `test_scenario_legacy_*`。

页面保存载荷核对（跑完已删临时用例）：

```sh
cd /Users/windyzhao/.cursor/worktrees/bk-lite/f4cj/server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest apps/alerts/tests/test_saved_page_payload_once.py --no-cov -q --reuse-db
```

原始结果：`3 passed in 66.84s`。

前端：

```sh
cd /Users/windyzhao/.cursor/worktrees/bk-lite/f4cj/web && pnpm exec vitest run src/app/alarm/utils/__tests__/shieldDisplay.test.ts 'src/app/alarm/(pages)/settings/shieldStrategy/__tests__/page.flow.test.tsx'
```

原始结果：`Test Files  2 passed (2)`，`Tests  14 passed (14)`。`shieldDisplay.test.ts` 5 条，`page.flow.test.tsx` 9 条。

```sh
cd /Users/windyzhao/.cursor/worktrees/bk-lite/f4cj/web && pnpm type-check
```

退出码 0。有 Node 引擎提示 `wanted >=24.22.1`、当前 `v24.15.0`，以及 isoflow webpack 体积警告；`tsc --noEmit` 未报类型错误。

```sh
cd /Users/windyzhao/.cursor/worktrees/bk-lite/f4cj/web && pnpm exec eslint \
  'src/app/alarm/(pages)/settings/components/effectiveTime.tsx' \
  'src/app/alarm/(pages)/settings/shieldStrategy/__tests__/page.flow.test.tsx' \
  'src/app/alarm/(pages)/settings/shieldStrategy/components/operateModal.tsx' \
  'src/app/alarm/(pages)/settings/shieldStrategy/components/shieldEffectiveTimes.tsx' \
  'src/app/alarm/(pages)/settings/shieldStrategy/components/suppressionTimeCell.tsx' \
  'src/app/alarm/(pages)/settings/shieldStrategy/page.tsx' \
  'src/app/alarm/types/settings.ts' \
  'src/app/alarm/utils/__tests__/shieldDisplay.test.ts' \
  'src/app/alarm/utils/shieldDisplay.ts'
```

退出码 0，stdout/stderr 为空。

## 页面主路径

环境核对（实测）：

- `127.0.0.1:3001` 对应当前 worktree 的 web，API 指向 `127.0.0.1:8012`。
- `127.0.0.1:8012` 对应当前 worktree 的 server。
- 未使用 `:3000` / `:8011`。

操作与结果（实测，2026-12-22 Asia/Shanghai）：

1. 打开 `/alarm/settings/shieldStrategy`，admin 已登录。
2. 新建策略「非证券交易日」：匹配全部；每周星期六、星期天 00:00:00–23:59:59；单次 2026-10-01 00:00:00–2026-10-07 23:59:59；单次 2026-01-01 00:00:00–2026-01-03 23:59:59。保存成功，提示「添加成功」。列表显示 `每周 星期六,星期天 00:00:00 - 23:59:59 等 3 段`。展开后三段全文可见。当前时刻为周二，当前结果为「时段外」，启用。接口 id=18，`suppression_time.windows` 为上述三段，`week_month` 为 `[7, 6]`。
3. 编辑该策略，抽屉按三行回填。删掉元旦那一段并保存后，列表改为 `等 2 段`，展开只剩每周和国庆。接口回读 `windows` 只剩这两段。策略仍留在两段状态。
4. 编辑旧策略「测试11」：抽屉只有一行，时间为 `每天 00:00:00 - 23:57:59`，只剩一段时无删除按钮。不改时间保存后，列表仍显示单段，无「等 N 段」。接口仍是单对象，无 `windows`。该存量策略当前未启用。
5. 此前已保存「非证券交易日页面验收」id=17，三段每天全天，当前「屏蔽中」。当时唯一启用且覆盖当前时刻的策略是它。写入匹配事件后事件为 shield；临时停用后再写入，事件为 received；恢复启用后再写入，事件为 shield。
6. 保存和启停时出现 Next.js overlay：`[antd: message] Static function can not consume context`。保存和列表刷新仍然成功。

现网页不能冻结时钟。规格里 2026-10-03 / 10-05 / 01-02 / 10-12 等时刻，用页面保存载荷在 sqlite 中冻结后核对。

## 场景 1：非证券交易日写在一条策略里

结果：已通过。

证据：

- 后端 `test_scenario_non_trading_days_in_one_strategy` 五个时刻均 PASSED：周六 10:00、10-05 周一 10:00、01-02 周五 10:00 事件屏蔽且当前结果 shielding；10-12 周一 10:00、10-08 周四 10:00 事件未屏蔽且 outside。
- 前端 flow：`多段策略在列表显示第一段和等 N 段，展开后能看到全部` 通过。
- 现网页保存了规格三段混合策略。列表为 `每周 星期六,星期天 00:00:00 - 23:59:59 等 3 段`，展开可见三段。当前周二为时段外，与窗口不符当前时刻一致。
- 用该页保存的三段载荷冻结到 2026-10-05 10:00:00，事件屏蔽，当前结果 shielding；冻结到 2026-10-12 10:00:00，事件未屏蔽，当前结果 outside。

## 场景 2：过滤规则仍然要同时命中

结果：已通过。

证据：`test_scenario_filter_still_requires_rule_match` PASSED。冻结到 2026-10-03 周六 10:00 时，`CPU高` 屏蔽、`内存正常` 未屏蔽、当前结果 shielding；改到 2026-10-12 周一 10:00 后，`CPU高` 也未屏蔽、当前结果 outside。现网页未再单独配过滤策略。

## 场景 3：两段单次之间的空档

结果：已通过。

证据：`test_scenario_gap_between_one_time_windows` 五个时刻均 PASSED：未开始 / 屏蔽中 / 时段外 / 屏蔽中 / 已结束，并分别断言事件是否屏蔽。现网页未冻结这些时刻。

## 场景 4：旧的单段策略保持原样

结果：已通过。

证据：

- 后端 `test_scenario_legacy_daily_window_still_shields` PASSED：单对象每天窗口在冻结时刻屏蔽事件，当前结果 shielding。
- 前端 flow：`编辑旧单段策略时回填成一行，保存后仍是单段语义` 通过，提交仍是 `{type: day, start_time: 00:00:00, end_time: 23:57:59}`，无 `windows`。
- 现网页编辑「测试11」并保存，列表保持单段文案，接口仍是单对象。该策略当前未启用，现网未对它写入匹配事件。冻结时刻的旧单段命中由链路测试覆盖。

## 场景 5：停用后窗口内也不屏蔽

结果：已通过。

证据：

- 后端 `test_scenario_disabled_does_not_shield_inside_window` PASSED：先确认周六窗口内会屏蔽，停用后新事件保持 received，当前结果 disabled。
- 现网：id=17 启用且窗口覆盖当前时刻时，匹配事件为 shield；临时停用后新事件为 received；恢复启用后新事件为 shield。列表回到「屏蔽中 / 已启用」。

## 场景 6：监控源在窗口空隙补准入

结果：已通过。

证据：

- `test_scenario_monitor_replay_waits_in_window_and_resumes_in_gap` PASSED：窗口结束边界仍等待；空隙 2026-10-04 12:00 补准入；非 lite-monitor 事件保持屏蔽。
- `test_scenario_monitor_replay_waits_when_next_window_already_started` PASSED：时钟到 2026-10-06 00:00 时不补准入。
- 现网未跑 lite-monitor 补准入任务。

## 场景 7：另一条策略仍可挡住同一事件

结果：已通过。

证据：`test_scenario_other_strategy_still_shields_when_first_is_outside` PASSED。冻结到 2026-10-12 周一 10:00 时，策略 A 为 outside，策略 B 为 shielding，事件被策略 B 屏蔽。现网页未同时启用这两条策略。

## 场景 8：页面保存后的真实命中

结果：已通过。

证据：

- 现网页新建并保存「非证券交易日」，列表「等 3 段」，展开三段。接口 id=18 的 `windows` 与规格三段一致。
- 用该保存载荷冻结到 2026-10-05 周一 10:00:00，事件变为屏蔽，当前结果 shielding。
- 页面编辑删掉元旦那一段并保存，列表改为「等 2 段」，接口只剩每周和国庆。
- 用删段后的保存载荷冻结到 2026-01-02 周五 10:00:00，事件保持 received，当前结果 outside。
- 后端 `test_scenario_page_payload_create_then_delete_new_year_window` 同样 PASSED。
- 现网未把系统时钟改到 2026-10-05 或 2026-01-02。命中核对走的是页面保存下来的真实载荷，加上冻结时钟的屏蔽检查。

## 场景 9：OpenAPI 旧调用方和新写法

结果：已通过。

证据：

- `test_create_shield_keeps_legacy_object_and_accepts_windows` PASSED：旧单对象回包保持单对象；`windows` 写入后读回完整；更新为两段后库内同步。
- `test_create_shield_rejects_array_suppression_time` PASSED。
- `test_api_tenant_can_create_multi_window_shield_and_legacy_object_stays_object` PASSED：旧对象创建成功且回包仍是单对象；`windows` 创建场景 1 三段窗口成功；数组请求 400 `SCHEMA_INVALID`；按名称 PUT 后回包三段窗口仍在。
- `test_api_tenant_cannot_update_other_org_shield` PASSED：租户 B 改租户 A 策略返回 400 `BUSINESS_REJECTED`。
- 现有 OpenAPI 没有按名称 GET 屏蔽策略的接口。「按名称读回」由创建/修改回包和数据库断言覆盖。
- 规格还要求旧 OpenAPI 创建的策略按单窗口屏蔽。OpenAPI 用例断言了创建回包形状；单窗口命中由内部链路 `test_scenario_legacy_daily_window_still_shields` 覆盖。

## 场景 10：新方案兼容旧的屏蔽任务

结果：已通过。

证据：

- `test_scenario_legacy_shield_task_keeps_old_windows` 九个时刻均 PASSED。入口是原来的 `sync_shield` 任务。覆盖空对象、每天、每周、每月、单次；窗口内屏蔽且当前结果 shielding，窗口外不屏蔽；单次过期为 expired。详情回包仍是原来的单对象或空对象，没有 `windows`。
- `test_scenario_legacy_filter_shield_task_still_requires_rule_match` PASSED：旧过滤每天策略在窗口内只屏蔽标题含 `CPU` 的事件。
- `test_scenario_legacy_daily_still_shields_when_multi_window_is_outside` PASSED：2026-10-12 周一 10:00，场景 1 多窗口策略为 outside，旧每天 09:00–18:00 仍屏蔽事件。
- `test_scenario_legacy_once_window_end_replays_monitor_event` PASSED：旧单次国庆窗口内 lite-monitor 事件被屏蔽，窗口结束后补准入。
- `test_scenario_legacy_update_keeps_single_object` PASSED：不改时间保存后，库内仍是单对象。
- 前端 flow：`旧的单段策略列表不出现等 N 段` 通过。
- 现网页 2026-12-22 17:12 看到 12 条旧策略仍显示单段文案，例如「测试11」每天、「assa」每周、「fdsda」每月、「ces2」单次。接口回读这些策略的 `suppression_time` 仍是单对象，没有 `windows`。这些旧策略当前未启用，现网未再对它们写入匹配事件。命中由 sqlite 里的 `sync_shield` 链路覆盖。

## 遗留缺口

- 现网不能冻结到规格时刻；这些时刻在 sqlite 链路测试和页面保存载荷核对中验证。
- 场景 4 和场景 10 的现网旧策略当前未启用，未在现网对旧策略写入匹配事件。
- 场景 6 未在现网跑监控源补准入。
- OpenAPI 无按名称 GET；读回依赖创建/修改回包。
- 保存和启停时仍有 antd `message` 静态方法 overlay，不影响本次保存结果，但不在本变更修复范围。
- 现网验收策略仍留在共享库：id=17「非证券交易日页面验收」启用且屏蔽中；id=18「非证券交易日」启用、当前两段、时段外。
