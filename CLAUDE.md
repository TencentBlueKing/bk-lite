# BK-Lite Agent Guide

`AGENTS.md` 软链接到本文件。本文件只记录仓库特有且会影响实现的约束。

## 事实入口

| 内容 | 位置 |
|---|---|
| 领域术语与产品取舍 | `CONTEXT.md`、`PRODUCT.md` |
| 当前架构与业务事实 | `docs/ard/README.md`、`docs/ard/overview.md`、`docs/ard/modules/` |
| 后端编码与高风险规则 | `docs/engineering/backend-engineering.md` |
| 安全、可靠性与质量红线 | `docs/engineering/{platform-security,platform-reliability,engineering-quality}.md` |
| 对外 API 暴露与网关规范 | `docs/openapi-gateway/openapi-gateway.md` |
| UI 与组件约定 | `docs/engineering/frontend-engineering.md`、`web/DESIGN.md`、`web/COMPONENT_GOVERNANCE.md` |
| 开发、验证与运行命令 | `DEVELOP.md` |
| Server 启动顺序与依赖边界 | `docs/operations/server-startup-dependencies.md` |
| 长期架构决定 | `docs/adr/` |
| Agent 工作流与技能清单 | `docs/agents/` |
| 发布记录 | `docs/changelog/` |
| 产品决策记忆 | `docs/design/product-decisions/` |
| 评审、审计与排查记录 | `docs/reviews/` |
| 现网验证 | `docs/validation/` |
| 对外 API 接入 | `docs/openapi-gateway/` |

按任务读取相关入口，并以当前代码、配置和测试为最终证据。修改 `server/` 或
`agents/` 前，按影响范围阅读后端工程、安全、可靠性和质量规则；只读取
本次任务相关章节。

## 文档落点

先判断是否需要长期保留。任务步骤、临时方案和日常评审默认留在对话，不自动创建 spec、计划或 ticket 文件。需要说明现状时，从代码、配置和测试反推 ARD，注明证据；未实现的想法不得写成现有能力。

| 要写的内容 | 落点 |
|---|---|
| 共享术语 | `CONTEXT.md` |
| 架构导航、全局结构 | `docs/ard/README.md`、`docs/ard/overview.md` |
| 模块职责、调用链、数据流、运行边界 | `docs/ard/modules/<slug>.md` |
| ARD 配图与源文件 | `docs/ard/diagrams/` |
| 工程、安全、可靠性、质量规则 | `docs/engineering/` |
| 难回滚取舍 | `docs/adr/` |
| 已确认的产品决策 | `docs/design/product-decisions/` |
| 部署、发布、排障、热更新 | `docs/operations/` |
| 必需且明确要求留存的评审、审计、排查 | `docs/reviews/<topic>/` |
| 现网或真机验证 | `docs/validation/` |
| 网关规则与接入说明 | `docs/openapi-gateway/` |
| 单个模块的接口清单 | `server/apps/<app>/docs/open_api.md` |
| 测试写法 | `server/docs/testing-guide.md` |
| 发布记录 | `docs/changelog/` |

- 不在仓库根目录、源码目录或 `server/apps/**/docs/notes/` 新建计划、评审、设计或说明。
- `specs/`、`openspec/`、`docs/superpowers/`、`docs/design-docs/` 已退出工作流，不再读写为事实源，也不创建替代性的 spec/ticket 目录。
- 插件 guide、部署单元说明、包 README、被包代码或 README 引用的包内文档，以及只解释紧邻源码的短说明，留在原目录。
- 仅更新本次实际变化的长期事实，不要求每次任务产出文档，不做 sync/archive 仪式。

## 工作风格：pstack / poteto-mode

软件开发任务默认使用已安装的 pstack `poteto-mode`。开始时读取其 `SKILL.md` 和插件根目录 `CODEX.md`，再按任务选择 playbook；`/poteto-mode` 等同显式调用 `$poteto-mode`。仓库内 `.claude/skills/poteto-mode/` 是 vendored 入口，技能清单与运行时适配见 `docs/agents/skills.md`。不另设快速路径或 Grill 交付链。

- **任务路由**：以当前加载的 `poteto-mode` playbook 为初始 todo；不做的步骤留一行 `skip: <原因>`。工具不可用时说明限制，不虚构工具或运行结果。
- **回复**：中文短句、结论先行；判断同句带证据，或标注「实测 / 推断 / 猜测」。不编造链接、文件、提交或未跑过的验证。
- **先定形状再实现**：先说明数据形状和承载结构，再写代码。先删后加，不为假想未来保留抽象、兼容层或重复防线。
- **验证真实产物**：多步工作拆成可独立验证的单元，逐个验证；编译通过不能代替行为验证。
- **子代理**：按任务授权、宿主能力和所选技能使用。并发写入用隔离工作树，传精确路径和范围；主线程复核结论后再对外表述。
- **授权边界**：可逆且在范围内的本地工作直接推进。提交、推送、创建或修改 Issue/PR 必须在用户授权范围内。force-push 共享分支、部署、删数据、对外发消息先确认；已有明确授权不重复询问。技能中的自动外发或收口步骤不扩张授权。

## Web UI 硬约束

修改 `web/src/**`、`web/src/stories/**` 的页面、组件或样式时遵守本段短清单；
**不要默认通读** `web/DESIGN.md` 全文。

- **布局**：优先 Tailwind `className`；禁止新增大段行内布局，也勿为普通布局新建 SCSS Module。
  行内 `style` 仅限动态值 / AntD 契约 / 画布瞬时尺寸。
- **统一尺寸常量勿拆**：若多处表单控件共用 `FORM_CONTROL_WIDTH`（或同类常量）以
  `style={{ width: CONST }}` 对齐，**保留该常量**；禁止为了「改成 Tailwind」拆成
  多处散落的 `w-[300px]` 等任意值，否则失去单点改宽能力。
- **颜色**：语义 token（`var(--color-*)` / `globals.css`）；禁止硬编码主题色。浅色控制台画布是纯色，运行时取 `surfacePage`，不得再铺全局装饰底图。业务插图、空态图形和品牌图形不按这条删除，见 `web/DESIGN.md`「背景、插图与页面类型」。
- **间距**：页面外部和独立工作区默认 12px，由控制台 `main.main-content` 负责。主内容内部 16px，树和目录内部 12px，同组控件 8px，不同功能组 16px，强关联 4px。独立标题区上下 12px、左右 16px，与下方内容 12px。树决定右侧列表时，树栏和内容区贴齐，中间用分割线，不留 12px 缝。不要在透明页面外壳上再叠一层外边距。改间距必须同时核对高度公式和滚动容器。
- **组件**：Ant Design → `src/components` → app-local；升 shared 须 ≥2 真实 app，
  并遵守 `web/COMPONENT_GOVERNANCE.md`。
- **按需阅读**：新增页面、改交互、调主题或评审 UI 时，查 `web/DESIGN.md` §0「任务路由」，
 只读命中章节和组件示例。纯文案、接 API 或改 props 不影响表现与行为时跳过。
 归属争议查 `web/COMPONENT_GOVERNANCE.md`。不要把历史页面或待评审方案当作全局标准。
- **状态**：新增页面或改交互时，按任务路由核对该页的加载、空态、失败、权限和操作反馈。

## Server 启动硬约束

修改启动脚本、初始化命令、服务依赖或部署配置前，必须阅读
`docs/operations/server-startup-dependencies.md`，并核对当前代码和配置。

- `batch_init` 完成前，所有由当前容器 Supervisor 管理的进程都视为不存在且
  未就绪；启动期不得依赖它们的 HTTP、RPC、消息响应或异步任务。
- Broker 或端口可连接不代表消费者、RPC responder 或 API 已就绪；相同
  Supervisor `priority` 也不代表存在就绪顺序。
- 非关键对账、同步和外部资源声明必须移到运行期，并提供幂等、重试和补偿；
  失败不得阻断服务启动。
- 禁止用 `sleep`、延长超时、无限重试或仅捕获异常来掩盖启动期与运行期之间的
  循环依赖。

## 仓库约束

- 只改任务范围，保留无关工作区状态，不做全仓格式化。
- **拒绝预防性过度设计**：默认不为未来重构或假想风险新增重复契约清单、兼容层、预留抽象或重复防线；只有明确具体事故并说明现有机制为何挡不住时才允许新增。已有安全措施不删，高风险环节仍按项目要求处理。
- 中文交流和提交；代码标识符遵循现有项目风格。
- 凭据只由环境注入，不提交或记录 `.env`、keystore、token。
- 数据库访问使用 Django ORM，禁止 raw SQL、`.raw()`、`RawSQL`、`cursor.execute`。
- `server/apps/<app>/` 引入日志统一用 `from apps.core.logger import {app_name}_logger as logger`（见 `server/apps/core/logger.py`），禁止 `loguru` 或就地 `logging.getLogger`。
- 生产日志遵守 `docs/engineering/backend-engineering.md` §8：使用稳定模板和惰性参数；INFO 只记录生命周期、终态或有界汇总，逐项/阶段信息放 DEBUG；一个失败只由一个边界持有 traceback ERROR，并带关联 ID、`failed_stage`、`error_type`。
- 生产日志和 stdout 不得包含凭据、payload、响应正文或其他无界对象；不可记录的值直接省略，不以截断凭据作为脱敏。常驻 Server/Agent 禁用 `print`，仅明确面向人的 CLI、诊断脚本和测试可使用 stdout。
- 修改日志须补行为回归测试：验证模板与独立参数、完整格式化输出、单一 traceback 所有权和敏感哨兵不泄露，并同时锁定原返回值、异常身份、状态与协议契约。
- 非关键、可重建的外部资源失败不得阻断服务启动。
- 新增对外 API 一律经 OpenAPI 网关暴露（内部函数用 `@openapi_expose`，外部服务写 KV 注册表），不得新增散落的 `open_api` 端点或对外端口；暴露端点必须附双租户测试并登记。见 `docs/openapi-gateway/openapi-gateway.md`。
- 向目标主机下发或执行操作必须有资源边界、幂等/回滚和相应测试。
- Web 改动优先复用 Ant Design、现有组件和真实页面用例；共享抽象必须已有多个真实使用方。
  视觉与布局细则见上文「Web UI 硬约束」，勿每次通读 `web/DESIGN.md`。

## Cursor Cloud specific instructions

云上默认没有本机 Postgres/Redis/NATS。开发依赖由 `.cursor/environment.json` 的 `install` 安装（`server`/`stargazer` 的 `uv sync --all-groups --all-extras`，`web` 的 `pnpm install`，`webchat` 的 `npm ci`）。验证时用 sqlite，不要为跑单测去起整套中间件。

- Server：`cd server && DB_ENGINE=sqlite DB_NAME=:memory: SECRET_KEY=cursor-cloud-dev ENABLE_CELERY=true uv run pytest <paths> --no-cov`
- Web：`cd web && pnpm lint` / 相关 `pnpm test:*`；改了类型或布局再跑 `pnpm type-check`
- 缺 `server/.env` 时按上面的 sqlite 变量补一份即可；不要写入真实密钥

## 交付

修改前核对相关事实，修改后运行与影响范围匹配的新鲜验证。无法运行或遇到基线失败时，保留原始证据并明确说明。

涉及模块增删或职责调整、跨模块依赖、核心调用链（含 RPC、消息和异步任务）、数据流与归属、权限边界、启动或部署依赖时，开发和评审都必须执行 [ARD 同步规则](docs/ard/README.md#开发与评审)。开发前读相关模块，交付前按实际变化在同一变更中更新受影响的 ARD。评审从代码反查漏更或失实之处，要求修正。架构事实未变时无需改文档。

## PR 提交规范

本节仅在用户已授权 Issue/PR 交付时执行。日常本地任务不自动创建 Issue、提交或推送。

- **禁止直推 `master`**：不要直接向 `master` 推送提交，`master` 只通过 PR 合入。
- **从 fork 提 PR**：在 fork 仓库的分支上开发，向主仓库（上游）的 `master` 提交 PR。
- **先同步最新 `master`**：提交 PR 前，建议先把上游最新 `master` 合入自己的分支，解决相关冲突。仍有冲突时，先解决再提交。
- **关联 Issue**：合入主仓库 `master` 的 PR 须关联对应的 Issue。不限定写法，只要 PR 能正常关联到对应 Issue 即可。没有关联时，先补上关联再提交。
- **没有 Issue 时补充并分类**：提 PR 时如果没有对应 Issue，先补充一张 Issue，再把 PR 关联到这张 Issue。补充的 Issue 要分类，只打一个 `type:*` 标签：
  - `type:bug`：已承诺行为坏了，例如回归、崩溃、算错、权限问题。
  - `type:feature`：新产品承诺，例如新模块、新对外 API、新采集。
  - `type:enhance`：旧能力还在，体验、性能或可观测性变好。
  - `type:chore`：用户不可见的工程维护，例如测试、文档、重构。
- **标题和描述**：标题简要说明改动；描述写清改了什么、为什么改，以及如何验证。一个 PR 只做一件事，不混入无关改动。
- **合并前确认评审状态**：合并 PR 前，确认该 PR 已进入 review 环节。PR 上没有 `review:agent`、`review:reconfirm`、`review:human` 中的任何一个时，不可手动合入。
  - `review:agent`：常规评审，按常规评审结论处理。
  - `review:reconfirm`：二次复核。做合入验证；修改已有单测后验证；小影响面改动后重验。仍不通过转 `review:human`。
  - `review:human`：回到开发，结合评审内容修正，修正后合入。涉及定档红线也进入 `review:human`，即使实现本身正确。定档红线包括数据（迁移、回填、删数据、租户隔离）、身份与权限、生产与发布、对主机的动作、架构、合同失效、治理自身。xlsx 和模型种子默认不算数据红线；涉及租户回填、删数据或不可逆种子时再转人工。质量红线被违反是退回开发修，不决定档位。
