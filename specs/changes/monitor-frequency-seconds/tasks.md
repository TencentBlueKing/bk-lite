# 监控频率秒级：落地任务

规格：`specs/changes/monitor-frequency-seconds/spec.md`

已确认：秒级最小值是 10。告警侧秒的范围是 10–59。采集间隔产品下限是 10 秒。新建默认仍是告警 5 分钟、采集 60 秒。不迁移已保存数据。Kubernetes 上报间隔不改。

存储类型用 `sec`，与现有 `min` / `hour` / `day` 并列。不要用 `second` 或 `seconds`。Kubernetes 表单里的 `seconds` 是另一套字段，不要去改它，也不要复用它的单位名。

## 不要改

- `server/apps/log/**`、`web/src/app/log/**`、`web/src/app/apm/**`。日志模块有自己的 `period_to_seconds` 和 crontab，这次不跟。
- Kubernetes 上报间隔：`web/src/app/monitor/(pages)/integration/list/detail/configure/k8s/accessConfig.tsx`。
- 插件 `UI.json` 的 `default_value`。回归测试锁着必须是 60。
- 采集器 yaml 里的 `interval = "60s"`。
- `CHILD_DISCOVERY_MIN_INTERVAL_SECONDS`。那是子实例发现节流，不是采集间隔。
- 触发次数、恢复次数、同比对照跨度、对象清理超时。
- 内置策略模板和插件的推荐默认频率。
- 不写迁移，不把已存的「分钟 5」改成秒。

## 1. 周期对象

文件：`server/apps/monitor/tasks/utils/policy_methods.py`

用户周期是 `{"type": "sec"|"min"|"hour"|"day", "value": int}`。

- `period_to_seconds`：`sec` 且 value 在 10–59 时返回 value 本身。0、1–9、60、未知单位、空周期继续拒绝。分钟、小时、天的换算保持原样。
- `format_period`：`sec` 格式化成 `Ns`，例如 10 秒是 `10s`。同样拒绝 10–59 以外的秒。
- `PERIOD_PATTERN` 加上 `s`，让 `period_step` 能解析 `10s`。10 秒窗口的子查询步长是 `max(1, 秒数 // 30)`，所以 10–29 秒的步长是 `1s`。`period_step` 必须接受 `1s` 这种内部步长字符串。不要在 `period_step` 里再卡 10 秒，否则内部步长会被自己拒绝。
- 预览 `server/apps/monitor/services/policy_preview.py` 的 `_format_period` 有一份重复单位表。给它加上 `sec`，并走同一套 10–59 拒绝。保留它现在对缺 value 的异常，不要为了复用把现有测试的异常文案改掉。`metric_query.PolicyScanMetricQueryService.format_period` 已经转调 `format_period`，改公共函数即可。

## 2. 保存校验

秒的 10–59 必须在服务端拒绝，不能只靠输入框。

- `server/apps/monitor/services/policy_group.py` 的 `_SCHEDULE_LIMITS` 增加 `sec: 59`。`sec` 无论 `limit` 真假，value 都必须在 10–59。检测频率继续用 `limit=True`。无数据窗口今天不套分钟/小时/天的上限，分钟 120 这类已有数据要能继续保存；只有 `sec` 额外限制 10–59。
- `server/apps/monitor/serializers/monitor_policy.py` 今天不校验周期范围。单条策略保存时，对 `schedule`、`period`、`no_data_period`、`no_data_recovery_period` 中出现的 `sec` 做同样的 10–59 拒绝。不要给单条策略的分钟、小时、天新加上限。
- 无数据检测窗不能小于恢复窗。比较已经走 `period_to_seconds`，换算认 `sec` 之后这条自然成立。
- 批量应用如果最终写成策略，必须经过上述校验。批量界面不补「天」。

## 3. 调度

分钟、小时、天继续用现在的 crontab。`sec` 用 `django_celery_beat.models.IntervalSchedule`，`every=value`，`period=SECONDS`。

`PeriodicTask` 只能有一种调度。`update_or_create_task` 现在会先删再造，秒级任务只填 `interval`，不要同时填 `crontab`。从秒改回分钟时，新任务只填 crontab。

`IntervalSchedule` 没有唯一约束。按 `format_crontab` 的方式：`filter(...).order_by("id").first()`，没有再 `create`。不要用会在重复行上抛 `MultipleObjectsReturned` 的 `get_or_create`。

两条创建路径都要分流：

- `server/apps/monitor/views/monitor_policy.py` 的 `update_or_create_task`。`nats` 和 `ensure_scan_task` 都走这里。
- `server/apps/monitor/services/policy_group.py` 的 `_create_scan_tasks`。这里是 `bulk_create`，现在只写 crontab。

`enabled` 保持今天的规则：停用策略不派发；`_apply_group_schedule` 和 `ensure_scan_task` 里「没有派发目标就关掉」的后续更新保持原样。不要在这次顺手改派发条件。

## 4. 采集间隔

产品下限从「小于 60 拒绝」改成「小于 10 拒绝」。默认值仍是 60。已保存的 60 秒及以上原样读回。

- `web/src/app/monitor/hooks/integration/useConfigRenderer.tsx`：字段名是 `interval` 时，校验改为小于 10 拒绝。输入框下限用 `max(模板里的 min 或 1, 10)`。模板写了 30 的仍然是 30。模板写了 1 或没写的，输入框是 10。不要去改几百份 `UI.json`。
- 文案 `monitor.integrations.intervalMin60` 的中英文改成不能小于 10 秒。键名可以留着，避免漏改调用点。
- 脚本：`server/apps/monitor/services/custom_script_plugin.py` 的 `SCRIPT_MIN_INTERVAL_SECONDS` 改为 10，错误文案和字段说明改成最低 10 秒，`widget_props.min` 改为 10。`default_value` 保持 60。
- 前端脚本表单 `scriptCollectForm.tsx` 的最小值改为 10。`initialValue` 在模板没有 `default_value` 时仍回落 60，不能回落到新的最小值。
- `scriptCollectTimeout.ts` 里 `scriptTimeoutFromInterval` 在间隔缺失时用 60 做回落，再按 `max(1, 间隔 - 1)` 算超时。把最小值和这个 60 秒回落拆成两个常量。只改最小值会让「没填间隔」的超时从 59 秒变成 9 秒。间隔本身是 10 秒时，超时按现有公式是 9 秒，这是对的。

## 5. 前端频率控件

告警侧增加秒，范围 10–59。新建初始值保持分钟 5。

- `web/src/app/monitor/constants/event.ts` 的 `SCHEDULE_UNIT_MAP` 增加 `secMin: 10`、`secMax: 59`。
- `web/src/app/monitor/hooks/event.tsx` 的 `useScheduleList` 在分钟之前加上秒。文案用 `monitor.events.seconds`。`zh.json` / `en.json` 的 `events` 段现在有 minutes、hours、days，没有 seconds。integrations 段里另有一个 seconds，不要拿错命名空间。
- 策略组 `policyGroupDetection.ts` 的 `DURATION_UNIT_OPTIONS` 和秒数表加上 `sec`。组内频率不一致时仍不填成 5 分钟。
- 策略详情无数据窗口 `alertDurationFields.tsx` 今天把后缀写死成分钟。改成和检测频率一样的单位选择，选项含秒、分钟、小时、天。`page.tsx` 里已经有 `nodataUnit` 和 `noDataRecoveryUnit`。已存的小时、天按原单位显示。新建默认仍是 5 分钟。
- 批量应用 `bulkApplyModal.tsx` 的单位今天只有分钟和小时。加上秒，不补天。默认仍是 5 分钟。秒的数字限制 10–59；分钟和小时保持现在只有最小 1、没有策略详情那套上限。
- `strategyDetailUtils.ts` 的 `policyPeriodToSeconds` 认 `sec`，让同比冲突判断能算出秒。不要改同比跨度本身的范围。
- 用户把单位从分钟改成秒时，数字落到 10–59 以外就清空，不要自动改成 10。策略组评估周期已经是超界清空，其他秒级控件照这个做。避免把原来的 5 分钟在换单位时存成 10 秒。

## 6. 测试

沿用现有测试文件补用例，不新起一套框架。

Server，在 `server/` 下：

`DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest <paths> --no-cov`

至少覆盖：

- `apps/monitor/tests/test_policy_methods_service.py`：10–59 秒换成对应秒数并格式化成 `Ns`；0、1–9、60、未知单位拒绝。分钟、小时、天用例保持通过。`period_step("10s")` 得到 `1s`。原来把 `"5s"` 当成非法步长的用例要改，因为 `s` 现在是合法步长单位；用户对象里的 5 秒仍由换算函数拒绝。
- `apps/monitor/tests/test_policy_preview_service.py`：预览能格式化 `sec`。
- `apps/monitor/tests/test_policy_group_service.py`：秒级检测频率能保存；1–9 和 60 拒绝；已有分钟 5 读回不变；组内不一致仍不填成 5 分钟。无数据的分钟值超过 59 的现有用例保持通过。
- `apps/monitor/tests/test_monitor_policy_view_helpers.py`：`sec` 生成 IntervalSchedule，任务上只有 interval、没有 crontab。分钟任务仍是 crontab。停用策略不派发。
- 单条策略序列化：`sec` 的检测频率、汇聚周期、无数据窗口超出 10–59 拒绝。
- 脚本采集：10 秒可以通过，9 秒拒绝，默认仍是 60。缺间隔时的超时回落仍按 60 秒计算。

Web：改动文件对应的现有单测。新建策略和批量应用的初始值仍是 5 分钟；单位列表含秒；采集间隔初始值仍是 60，小于 10 被拒绝。

## 审核时已经钉死的易错点

1. 用户能填的最小秒数是 10。查询内部步长可以是 `1s`。这两件事不要写成同一个判断。
2. 脚本超时的「缺失间隔回落 60」和「最小间隔 10」是两个数。
3. 采集下限抬到 10 做在渲染器和脚本校验里，不批量改 `UI.json`。模板自己的更大下限保留。
4. 日志、APM、Kubernetes 上报间隔不在改动范围内。
5. 不提交 git。改完跑上面的测试，把命令和结果留在回复里。
