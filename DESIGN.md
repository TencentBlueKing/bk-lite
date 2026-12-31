# DESIGN.md

> 设计入口。已确认的产品取舍见 [产品决策](docs/design/product-decisions/)，实现结构见 [ARD](docs/ard/README.md)。

## 设计真相源在哪

| 你要找的 | 去这里 |
|----------|--------|
| 颜色 / 圆角 / 间距 / 排版 / 基础组件 token / 布局样式写法 | [web/DESIGN.md](web/DESIGN.md)（Web 全模块唯一真相源）。气质：克制的企业控制台，见该文 Overview。控制台画布为纯色，不铺全局装饰底图；业务插图、空态图形和品牌图形按该文「背景、插图与页面类型」判断。暗色按该文「暗色主题」独立适配。页面外间距、滚动验收、搜索占位词、搜索触发时机、微交互，以及加载、空态、异常、权限、反馈和状态保留，也以该文任务路由为准。模块文档只保留本模块特例。新页面先按该文判断核心任务和适用场景，再套默认规则 |
| Web 组件所有权与治理执行 | [web/COMPONENT_GOVERNANCE.md](web/COMPONENT_GOVERNANCE.md) |
| 前端工程约定(栈/包管理/i18n/门禁) | [前端工程规则](docs/engineering/frontend-engineering.md) |
| Web 任务路由、组件选择、交互决策 | [Web 设计规范 §0](web/DESIGN.md#任务路由) |
| 算法服务设计原则 | [algorithms/DESIGN_GUIDE.md](algorithms/DESIGN_GUIDE.md) |
| 产品与工程原则 | [PRODUCT.md](PRODUCT.md) · [工程规则](docs/engineering/README.md) |
| 设计决策 / ADR 归档 | [docs/adr/](docs/adr/) |
| 系统结构与模块边界 | [系统架构](docs/ard/overview.md) |
| OpsPilot 页面内容对话（其它 app 把当前页接到悬浮机器人） | 按 [对接规范](docs/engineering/webchat-page-context.md) 开发，不要改业务页展示、不要改 GlobalWebchat / 后端注入。参考实现：[监控仪表盘 pilot](web/src/app/monitor/(pages)/view/dashboard/dashboard.pilot.ts) |

## OpsPilot 页面内容对话（给 Agent）

开发或评审「悬浮机器人能看见当前页」时，**只读并对齐** [对接规范](docs/engineering/webchat-page-context.md)。不要通读 `web/DESIGN.md`，也不要改监控仪表盘等业务组件。

- 规范：[docs/engineering/webchat-page-context.md](docs/engineering/webchat-page-context.md)
- 参考实现（Pilot 旁路、图表截图与按问题收窄）：[web/src/app/monitor/(pages)/view/dashboard/dashboard.pilot.ts](web/src/app/monitor/(pages)/view/dashboard/dashboard.pilot.ts)
- 登记路由：[web/src/components/ai-page-context/pilots.ts](web/src/components/ai-page-context/pilots.ts)

## 改设计前的三条规矩

1. **token 不硬编码**:前端任何颜色取自语义 token（来源见 `web/DESIGN.md` §0）；布局与间距优先 Tailwind `className`，不以大段行内 `style` 表达。
2. **决策要留痕**:已确认的产品取舍写入 `docs/design/product-decisions/`。长期且难回滚的架构决定写 ADR。
3. **一致性优先**:复用既有组件与规范，新范式需符合 [产品原则](PRODUCT.md)；Web 组件放置与治理见 [COMPONENT_GOVERNANCE.md](web/COMPONENT_GOVERNANCE.md)。
