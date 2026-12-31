---
applyTo: '**'
---
# Server 指令入口

先读取根 `AGENTS.md`。按改动范围读取 `docs/engineering/backend-engineering.md`、`platform-security.md`、`platform-reliability.md`、`engineering-quality.md` 的相关章节。启动、初始化或部署变更还须读取 `docs/operations/server-startup-dependencies.md`。

依赖以 `server/pyproject.toml` 和锁文件为准；优先复用已有实现和标准库，新依赖须说明必要性。测试遵守 `server/docs/testing-guide.md`，行为变更补充必要回归测试，不限制为临时一行脚本。

Python 国际化沿用现有机制，不引入 gettext。CMDB 图查询使用 FalkorDB 语法，不使用 Neo4j 专有语法。其余日志、ORM、权限与稳定性规则以根指令和工程文档为准。
