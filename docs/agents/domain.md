# 领域文档约定

- `CONTEXT.md` 维护共享语言和术语，不复制实现细节。
- `docs/ard/` 维护由当前代码、配置和测试证实的架构、模块职责与运行边界。
- `docs/engineering/` 维护跨模块工程规则。
- `docs/design/product-decisions/` 维护已确认的产品取舍。
- `docs/adr/` 只记录难回滚且存在真实取舍的架构决定。

文档落点以根 [AGENTS.md](../../AGENTS.md) 为准。代码符号、字段和测试断言由代码维护，不另建重复清单。
