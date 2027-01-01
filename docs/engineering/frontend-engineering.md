# 前端工程规则

> 前端(web / mobile / webchat)工程约定。视觉规则与运行时 token 索引见 [Web Design](../../web/DESIGN.md)；本文不复制具体颜色值。

## 1. 技术栈

| 端 | 栈 | 包管理 | Node |
|----|----|--------|------|
| `web/` | Next.js 16 / React 19 / TS / Ant Design / Tailwind / App Router | **pnpm**(`only-allow` 强制) | 24(`web/.nvmrc`) |
| `mobile/` | Next.js 15 / Tauri 2(Rust) | pnpm | — |
| `webchat/` | npm monorepo(core/ui/demo) | **npm** | ≥18 |

## 2. 硬性约定

- **包管理器不可混用**:web/mobile 用 pnpm(npm/yarn 被 `preinstall` 拦截),webchat 用 npm。
- TypeScript:接口用 `interface`,**禁用 `any`**,不可信值用 `unknown`。
- i18n:web 用 `react-intl`;新增文案走 i18n,不硬编码中文字符串到组件。
- 鉴权:web 用 `next-auth`;API 经 `NEXTAPI_URL` / `/api/proxy/*` 转发到 server。

## 3. 视觉与组件(引用 web/DESIGN.md)

- 颜色、圆角、间距、排版、组件样式必须取自 `web/DESIGN.md` 的现行 token，禁止复制本文中的历史示例值。
- 布局与间距优先 Tailwind `className`；行内 `style` 仅用于动态值与 AntD 契约例外（见 `web/DESIGN.md` Layout & Styling）。治理迁移触及区块时同步收敛，见 `web/COMPONENT_GOVERNANCE.md`「样式与布局约束」。
- 卡片、按钮、链接等基础组件遵循 `web/DESIGN.md` 与 `web/COMPONENT_GOVERNANCE.md`。
- 页面与交互选择见 [Web 任务路由](../../web/DESIGN.md#任务路由)。

## 4. 按影响范围验证

普通功能检查变更文件，并运行能覆盖该行为的测试。跨模块调用、共享类型或组件还要验证受影响的调用方。没有自动化覆盖时，直接在对应页面验证交互并说明结果。

| 目录 | 日常命令示例（在该目录执行） | 何时扩大验证 |
|---|---|---|
| `web/` | 用 `rg '"test:alarm-' package.json` 查告警模块脚本，再选对应的 `pnpm test:alarm-close-action-prompt`。也可按文件运行 `pnpm exec vitest run src/app/alarm/utils/__tests__/closeActionPrompt.test.ts` | 共享接口、应用外壳、依赖或编译配置变更时执行 `pnpm type-check`。全局 lint 规则变化时执行 `pnpm lint` |
| `mobile/` | 用 `pnpm test:secure-storage` 验证凭据存储，构建配置和 H5 部署分别用 `pnpm test:build-config`、`pnpm test:h5-deploy` | 共享接口和编译配置同 Web。原生变更按影响范围执行对应 Rust 用例 |
| `webchat/` | 用 `node --test tests/stream-lifecycle.issue-3556.test.mjs` 等相关用例验证 | 跨包、打包或浏览器产物变更运行 `npm run build:check` 和相关测试。完整验证可再跑 `npm test`。需要同步正式产物时才用 `npm run build`，它还会写入 Web 项目 |

启用根 Husky 后，提交时按暂存路径运行 [前端检查脚本](../../web/scripts/check-frontend-changes.sh)。可在仓库根目录运行 `bash web/scripts/check-frontend-changes.sh web --cached`，移动端将 `web` 参数换为 `mobile`。

- 对仍存在且在 ESLint 范围内的变更 JS/TS 文件执行 ESLint。全局 ESLint 配置变更时检查整个项目。共享代码、公共类型、依赖清单、编译配置和业务源码删除触发项目类型检查。改名同时检查新旧路径。
- 运营分析源码、共享中英文语言包及其门禁脚本触发 `pnpm test:ops-analysis-i18n`。移动端源码、语言包或检查脚本触发 `pnpm test:i18n`。
- Web PR 通过 Vitest 依赖图查找关联测试，分别交给 Vitest 和 Node 执行。`chat-content` 变更还要运行包内测试。可在仓库根目录用 `bash web/scripts/check-frontend-changes.sh web --related "$BASE" HEAD` 复现。动态导入、按文件读取源码的测试可能无法从依赖图找到，须按业务选取相关脚本或做页面验证。
- 移动端 PR 按页面和功能选择 Node 测试，跨功能改动合并去重。共享代码或无法归类的变更运行移动端功能套件。涉及原生端、构建依赖或代理等接口时再跑 Rust 测试。合入 master 后和手动触发时保留完整移动端测试。

## 5. 常见坑

- `pnpm install` 被拒 → 你在 web/mobile 用了非 pnpm。
- `next build` 内存不足 → 参考 `web/Dockerfile` 的 `NODE_OPTIONS`,本地降并发。
- `mobile dev:tauri` 连不上后端 → 确认 `src-tauri/tauri.conf.json` 的 `devUrl=3001` 且后端可达。
- 组件归属通过 `pnpm check:component-ownership` 检查。组件行为在真实页面和回归测试中验证。

## 6. 前端验收清单(发版/重要页面前自检)

> 发版或重要页面前的前端验收维度,结合 `web/DESIGN.md` token 一起用。

| 维度 | 本项目关注点 |
|------|-------------|
| HTML / 语义 | 语义标签、表单 label、文档结构正确 |
| CSS / 响应式 | 取 `web/DESIGN.md` token,响应式断点,无硬编码色值 |
| JavaScript | 无 `any`(用 `unknown`)、异步错误有处理、无 console 残留 |
| 性能 | 首屏/Core Web Vitals、按需加载、图片优化、避免大包 |
| 可访问性(a11y) | 键盘可达、ARIA、对比度、焦点可见 —— 原清单此类最多(95 条) |
| SEO | title/meta、语义结构(管理后台权重低,门户/portal 高) |
| 安全 | 不可信输入转义、无敏感信息进前端、CSP/外链 `rel` |
| 图片 | 尺寸/格式/懒加载、alt 文本 |
| i18n | 文案走 `react-intl`,无硬编码中文,时区/本地化 |
| 测试 | 关键交互有覆盖,`pnpm lint && pnpm type-check` 通过 |
| 隐私 | 不超采集、第三方脚本可控 |

> 日常修改只检查受影响的维度。

---

> 完整工作流见 [Agent Guide](../../AGENTS.md)；质量红线见 [工程质量规格](engineering-quality.md)。
