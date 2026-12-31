# 日志分组规则的升级与回退

未知组合方式过去可能按宽松的 `OR` 执行。分组负责人需要确认原始意图。修正规则前，只有逐个核定过的历史 ID 可以临时沿用旧模式，不能由系统推测管理员想使用哪种组合。

## 首次兼容升级

先冻结分组写入。用新镜像运行[只读盘点命令](../../server/apps/log/management/commands/audit_log_group_rule_modes.py)，目标选择 `legacy` 并传入 `--fail-on-uncovered`。旧语法无法安全表达的字段、正则和通配条件须先修正。特别注意旧版无法解析的 `endswith`。新旧写入进程全部切到兼容版本后再次盘点，未通过不能恢复写入。

## 切换查询语义

1. 先对目标语义盘点。切换到 `strict` 前修正结构异常，对未知模式逐项修正或明确登记临时兼容 ID。严格模式下未知模式默认不返回匹配数据，防止拼写错误扩大可见范围。
2. 冻结分组写入并停止搜索流量，等待在途搜索排空。执行 `python manage.py audit_log_group_rule_modes --target-enforcement strict --fail-on-uncovered`。失败时停止切换。
3. 全部实例统一切换后再恢复流量。新旧语义对相同字面量的解释不同，禁止滚动混用。逐项修正后再移除对应兼容 ID。
4. 切回 `legacy` 也须冻结、停流并排空。改用 `--target-enforcement legacy` 重做同一预检。旧模式无法安全表示的规则必须先修正。全部实例切回兼容模式后才可回退旧镜像。

[升级与回退依据](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/issue-4086/spec.md#L9-L16) · [兼容期的限制](https://github.com/TencentBlueKing/bk-lite/blob/517f0dbc2c40616253f1152fa07d2be418746aaa/specs/changes/issue-4086/spec.md#L25-L27)
