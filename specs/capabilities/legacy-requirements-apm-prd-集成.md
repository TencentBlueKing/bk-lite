# APM · 集成（历史文档）

> Migrated from `spec/requirements/APM/PRD/集成.md` as legacy capability evidence.

> **Status: superseded（2026-08-10）**

本文件不再定义 APM 接入的产品、实现或验收契约。旧内容中的“接入源、一次性 Bearer
Token、APM Gateway、浏览器提交 endpoint、持久化接入配置、APM VictoriaMetrics
Span Metrics”已经被正式撤销；原始版本仍可通过 Git 历史查阅，禁止从中恢复接口或模型。

当前事实入口：

- 术语与产品边界：[`CONTEXT.md`](../../CONTEXT.md)
- 已接受的端到端变更契约：
  [`specs/changes/apm-nats-vt-pipeline/spec.md`](../changes/apm-nats-vt-pipeline/spec.md)
- 数据面决定：
  [`ADR 0006`](../../docs/adr/0006-apm-regional-nats-victoriatraces-pipeline.md)
- 网络与认证决定：
  [`ADR 0008`](../../docs/adr/0008-apm-trusted-regional-ingress.md)

当前接入概要：Server 根据有权访问的云区域生成无状态 OTLP/HTTP 4318 配置；Node.js、Java
和 Python 提供自动探针入口，Go 明确为手动 SDK 接入；Host、Docker 与 Kubernetes 均提供
运行时身份配置，其中 Kubernetes 使用 Downward API Pod UID。区域入口只向受信区域内网
开放，当前不提供应用级 Token。Collector、自建 OTel Collector、OBI 和 Operator 等独立接入
流程不属于当前 P0，不能只凭本历史文件宣称已支持。
