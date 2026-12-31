# 仓库技能

`poteto-mode` 是唯一工作流路由。默认先读取已安装 pstack 的 `SKILL.md` 和插件根目录 `CODEX.md`，再按任务使用 playbook。仓库指令和本次用户授权决定文档落点与外部写入边界。

## Vendored pstack

跟踪源在 `.claude/skills/`。pstack 基线为 `cursor/plugins` 的 `0.15.36`，缓存提交 `3dbd22ff12742fb28c9700b9760baa29ed41dc13`。保持技能目录和父级结构，使 `playbooks/`、`references/` 与 `../<name>/SKILL.md` 可解析。

升级仓库副本时保留日常步骤、验证范围、授权和文档落点的本地适配。不要为了统一措辞重写 vendored 包。宿主工具、模型和持久化方式按已安装 pstack 的运行时契约解析，不假定 Cursor 工具在其他宿主可用。`poteto-help` 未导入，因为此处没有其依赖的插件文档树。

## 专项技能

- `bklite-ops-product-design` 用于运维产品范围、权限、审计和执行安全设计。
- `tech-debt-audit` 用于明确请求的技术债审计，默认在对话输出。
- `grill-me`、`grilling`、`grill-with-docs` 仅在明确调用时辅助澄清，不构成另一条交付链。
- `domain-modeling`、`implement`、`code-review`、`tdd`、`diagnosing-bugs`、`codebase-design`、`improve-codebase-architecture` 保留为专项工具，由任务和 poteto-mode 路由使用。

上述 Grill 来源技能固定自 `mattpocock/skills@9603c1cc8118d08bc1b3bf34cf714f62178dea3b`，复制基线为 `saas-mono@97d8ab2868a61b6d7d844341ae59595f224cc858`。`tdd` 保留本地版本。

仓库自有技能保留 `SKILL.md` 和既有 `agents/openai.yaml`。Vendored 包保持原结构，不批量补元数据。技能目录以实际文件为准，不维护重复的全量清单。
