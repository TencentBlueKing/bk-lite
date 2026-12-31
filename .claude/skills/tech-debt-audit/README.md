# tech-debt-audit

显式调用 `/tech-debt-audit`，或附要审查的模块路径。按 [SKILL.md](SKILL.md) 先核对代码、依赖和历史，再给出带文件与行号的技术债结论。

默认在对话交付。只有必需且明确要求留存时，才写入 `docs/reviews/<topic>/tech-debt-audit.md`。复查时可读取已有记录，不自动创建根目录报告、Issue 或 PR。

上游来源为 `ksimback/tech-debt-skill`，原技能按 MIT 许可发布。本地版本保留代码证据驱动的审计步骤，并适配 BK-Lite 文档落点。
