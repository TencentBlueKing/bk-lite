# Web 指令入口

先读取根 `AGENTS.md`，使用唯一的 poteto-mode 路由。工程约定见 `docs/engineering/frontend-engineering.md`。页面、组件、主题与交互变更按 `web/DESIGN.md` §0 选择章节，组件归属见 `web/COMPONENT_GOVERNANCE.md`。

代码和依赖版本以 `web/package.json`、锁文件和当前实现为准。修改类型或布局后执行 `cd web && pnpm type-check`；其他验证按工程质量规则和影响范围执行。涉及主题表现时检查 light 与 dark，不凭编译结果宣称视觉验收通过。

新增文案沿用 `web/src/locales/` 和 `useTranslation` 的现行机制。权限沿用当前模块的权限组件与 Hook。不要把通用组件固定行数阈值、额外 API 分层或未验证的组件名当作硬性规则。
