# 运营分析大屏 AI 配置

Status: implemented

## Problem Statement

运营分析的 AI 配置只接在仪表盘上。打开一张仪表盘时，助手能读到当前组件、数据源、筛选和布局，并按对话把改动写回正在编辑的画布。大屏没有这套上下文，方案也只按仪表盘规则落盘。大屏才有的配置会被跳过，例如列表自动滚动会提示到大屏画布中使用。

## Solution

沿用「读取当前画布、按对话修改、写回编辑态」的方式，给大屏单独的上下文、方案和写回。仪表盘工具说明和落盘规则保持原样。大屏不使用仪表盘的 24 列网格、分组或 `applyDashboardProposal`。

## User Stories

1. As a 大屏搭建者, I want 打开大屏 A 后让助手新增或修改一个图表, so that 改动出现在 A 的编辑画布上，并可以随这张大屏保存。
2. As a 大屏搭建者, I want 切到大屏 B 后再提出修改, so that 改动落在 B 上。
3. As a 大屏搭建者, I want 要求列表自动滚动，或修改画布背景和设计尺寸, so that 结果出现在这张大屏上。
4. As a 大屏搭建者, I want 只点名一个组件, so that 其他组件和画布设置不变。
5. As a 查看者, I want 分享页和轮播播放不能通过 AI 改大屏, so that 只读场景不会被写入。
6. As a 仪表盘搭建者, I want 仪表盘上现有的 AI 配置保持不变, so that 仪表盘仍然丢掉自动滚动并提示去大屏。

## Implementation Decisions

- 新工具 `prepare_screen_proposal`，页面动作 `screen_config_apply`。它和仪表盘工具放在同一个 `ops_analysis_dashboard` 工具包里，这样已经选用该工具包的技能能看到它。不改 `prepare_dashboard_proposal` 的说明，也不改仪表盘落盘。
- 大屏页面上下文是 `screen-edit-state` 和 `screen-canvas-targets`，共同遵守 8000 字符文本预算。编辑态过长时使用组件短名单。上下文带当前 `screenId`。分享和轮播发布只读 mode。换一张大屏后，下一条消息用新上下文。
- 方案用 `items`，位置是像素 `x/y/w/h`，可写 `zIndex`。文本、时钟、标题、装饰和形状用各自的 `kind`。不写 `groups` 或 `groupId`。
- `viewport` 写设计宽高、背景、`screen-dark` / `screen-light` 和 `fill` / `fitWidth` / `fitHeight`。`decorations` 写标题和时钟开关。
- 列表自动滚动只留给 `table`、`topN`、`eventTable`、`cardList`、`multiValue`。其他图表跳过并说明。`room3D` 和 `application3D` 按大屏编辑器写入。`composedLineBar` 跳过。
- 设计尺寸变化沿用编辑器的 `updateScreenViewport`：未点名的组件按比例缩放，同一句里点名的坐标在缩放之后再写上。只改背景或主题不缩放。
- 写回走大屏的 `commitScreenEdit`。还没进入编辑时，先以当前画布为撤销起点再记这一笔，上限仍是 50。没有实际改动时不进入编辑。筛选当前值会写到查询状态，但不在大屏撤销文档里；取消编辑仍回到进入编辑前的查询快照。
- 写不进去的条目按原因处理：可修复的配置错误先暂存合法项并返回修复反馈，不提前投递；缺用户参数的项询问用户；非必要配置可以跳过。修复结束后再送出实际合法项。数据搭建只剩标题、背景或装饰时不投递。分享和轮播在页面、上下文和方案校验三处拒绝。
- 数据组件的参数、动态选项和已有参数与仪表盘同一套校验。用户点名的值覆盖漏填和错填。缺上游时先查不依赖未定参数的选项，仍不能确定才询问。没有坐标的新数据组件由页面排开。大屏仍用 `items` 和像素，不改仪表盘落盘。
- 检索之后，当前请求的 `screen_canvas` 是一张可写大屏时，规划改走 `prepare_screen_proposal`。规划原文里出现大屏快照栏目标题时同样改走。没有这张画布时仍走仪表盘方案。

## Out of Scope

- 拓扑、架构图、报表、网络拓扑不接入。
- 不修改仪表盘自动滚动被跳过的行为。
- 不补仪表盘轮播播放未拒绝写回的缺口。

## Validation

- 前端：大屏上下文、方案合并、只改点名内容、自动滚动和画布设置、不支持图表、分享和轮播拒绝、写回进入大屏撤销。
- 后端：大屏保留自动滚动且仪表盘仍丢掉；`composedLineBar` 跳过；3D 组件写入；分享和轮播整单拒绝；切换大屏后上下文换成新编号。
- 不做浏览器点击验收。
