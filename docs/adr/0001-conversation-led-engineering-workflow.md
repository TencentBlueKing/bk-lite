# ADR 0001：采用按风险分级的 Grill 工程工作流

Status: superseded by [ADR 0016](0016-code-derived-architecture.md)

## Context

仓库曾同时维护 OpenSpec、OPSX、Superpowers、ProjectMem 和 CodeGraph。多套强制入口重复加载指令、制造额外工具回合，并让清晰的小改承担与风险不匹配的流程成本。

## Decision

- 清晰小改直接实现并聚焦验证。
- 模糊、跨域、破坏性或难回滚问题由用户显式进入 Grill。
- 当时的能力文档集中管理长期事实。
- 当时的跨会话变更要求一份主规格，必要时再拆票。
- 共享术语存放在 `CONTEXT.md`；只有难以回滚的真实取舍写 ADR。
- 不保留 OpenSpec 的 proposal/design/delta/tasks/sync/archive 仪式，也不保留旧工作流兼容入口。

## Consequences

日常上下文和 Token 开销下降；Agent 需要主动判断风险等级，并保证 capability、change 和代码之间不长期漂移。
