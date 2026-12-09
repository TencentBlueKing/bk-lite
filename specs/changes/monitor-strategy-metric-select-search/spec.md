# 新建策略指标下拉展示指标 ID 并支持中英文搜索

Status: implemented

对应需求 p398_1164。

## Problem Statement

新建或编辑监控策略时，指标下拉只显示中文名（有单位时带单位），过滤也只匹配这段文案。英文指标名 `cpu_usage` 搜 `cpu` 找不到。搜索页的指标下拉已经同时展示中文名和英文 ID，并按两个字段过滤。策略表单没有沿用。

## Solution

策略指标下拉的选项展示中文名和英文指标 ID，输入中文名或英文 ID 的一部分都能命中。选中后输入框仍显示中文名。提交值仍是指标 `name`，不改成数字 id。

## User Stories

1. As a 策略配置人员, I want 下拉里看到「处理器使用率」和 `cpu_usage`, so that 我能确认选中的是哪个指标。
2. As a 策略配置人员, I want 搜 `cpu` 或「处理器」都能命中, so that 中英文习惯都能找到指标。
3. As a 已有策略的维护者, I want 已保存的指标名仍能回显, so that 这次展示变化不改策略数据。

## Implementation Decisions

- 改动点是策略详情的指标下拉：`buildMetricSelectOption` 与 `metricOperandRow` 的过滤。搜索页 `metricSelectOptions.tsx` 只作行为参照，不要改搜索页，也不要把策略选项的 value 从 `metric.name` 改成数字 `metric.id`。
- 下拉叶子展示两行：第一行是现有展示名（有单位时仍是 `中文名（单位）`），第二行是 `metric.name`，用次要文本颜色。分组标题保持现状。
- 选中后的输入框用展示名，不把英文 ID 重复进已选值。用 `optionLabelProp` 或等价字段，避免把两行节点直接塞进已选标签。
- 搜索同时匹配展示名和 `metric.name`，忽略大小写，子串即可。`cpu` 命中 `cpu_usage`，「处理器」命中「处理器使用率」。
- Ant Design 分组 Select 不能靠对分组返回 true 来过滤，否则会留下全部子项。过滤在生成 options 时完成，或只对叶子做匹配；分组本身不因为分组名命中而展开全部子项。
- 单指标和多指标行共用这一套选项。

## Testing Decisions

- 更新 `web/scripts/monitor-strategy-detail-logic-test.ts` 里对 `buildMetricSelectOption` 的断言。纯函数要能表达：展示名、英文 ID、以及 `cpu` / 「处理器」的命中与不命中。
- 如果过滤逻辑留在组件里，把匹配抽成纯函数再测，不断言 DOM 结构细节。
- 只跑这次改到的前端测试或该脚本。

## Out of Scope

- 搜索页、视图页、指标目录页的下拉。
- 指标数字主键的展示。
- 修改已保存策略的指标字段。

验证：
`cd web && pnpm test:monitor-strategy-detail-logic` 先通过本次断言。
叶子是 `{ displayLabel, name, value }`，`value` 仍是 `metric.name`（`cpu_usage`，不是 `3`）。
`cpu` / `CPU` / 「处理器」命中；`内存`、`disk` 和带 `options` 的分组不命中。
脚本随后停在改动前已失败的 `resolveEditFormCollectType('452', plugins)`（`'' !== 452`）。
