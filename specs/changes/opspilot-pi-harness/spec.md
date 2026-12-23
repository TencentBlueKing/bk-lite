# OpsPilot 使用 Pi CLI 执行智能体

## 变更边界

同一套运行时服务同步 ChatService、OpenAI SSE、AG-UI 和 ChatFlow Agent 节点。平台继续持有对话历史、知识和记忆、租户及组织、模型和工具凭据、审批和作业回执。业务工具、检索和记忆可以在适配边界内部使用原有依赖。移除图编排、固定步骤规划、全量回退和 DeepAgents 文件协议。

## 运行契约

每轮独立启动锁定版本的官方 Pi CLI。stdio 使用官方 RPC，私有管道仅在父子进程之间传递模型请求和工具调用。宿主选择出站目标、认证、TLS、预算和实际工具权限。禁用 Pi 的外部发现、持久会话、内建工具和自动重试。按需加载已授权工具。明确拒绝、等待用户选择和操作结果不明时不自动再次执行。以 agent_settled 和宿主业务结果收尾，取消及断流清理本轮进程组和工作区。

## 验证依据

- 旧行为参见作业确认与续接、文件交付、审批、会话窗口和工具身份测试。旧计划历史继续回放，新步骤仅在发生工具调用时生成。
- 使用本地受控模型及真实 CLI 检验工具发现、工具调用、第二轮正文、取消、非流式兼容、异常退出和环境隔离。
- 运行 Server OpsPilot 测试及 Web 步骤回放与确认卡测试。镜像包含同版本 Node 和 CLI。升级前排空在途请求，回滚使用原镜像，无数据迁移。

## 接入与回滚

`harness.runner.run` 是唯一入口。请求沿用既有聊天字段，宿主通过 `ToolSession` 适配业务工具。历史、图片、回执和本轮消息在 Python 组装，超出窗口时优先移除最早历史与完整工具交互。保留当前问题和最近工具结果，无法容纳时终止。工作流节点流转和作业安全审查由业务服务负责。审核只检查当前脚本的授权范围和执行安全，明确的预检单独核对授权动作和必要前提。普通采集成功后，原始需求和本次回执交给 Pi，不由宿主再次分类或起草后续作业。回执与可压缩的历史分开处理，超出模型窗口时停止。生成采集报告时，Pi 通过 evidence_id 引用本次作业成功目标的输出片段。无效编号不能发布，允许 Pi 使用已有回执修正。用户明确要求的报告必须有实际附件回执，确认不能复用来发起第二次作业。

- 运行时固定为 Node.js 24 和 `@earendil-works/pi-coding-agent@1.10.0`。使用官方 CLI 的 TypeScript 扩展加载器直接加载 `extension/index.ts`。镜像不需要应用启动后下载依赖。
- `run_model_call_limit` 保留在已有配置和导入导出中，执行时忽略。单轮模型调用限制使用 `max_model_calls`。若曾通过环境配置累计预算，发布时把原值迁移到 `OPSPILOT_MAX_TOKENS_BUDGET`，请求显式正值优先。关闭 CLI 的自动重试和自动压缩。
- 现有 IM 与平台会话数据无需迁移。部署前排空在途请求。回滚时恢复上一版本 Server、Web 镜像和对应环境配置。没有新增服务、数据库字段或 HTTP 路由。

## 可重复验证

在 server 下运行 `npm --prefix apps/opspilot/pi ci --ignore-scripts` 和 `npm --prefix apps/opspilot/pi run type-check`。下列用例使用项目的 pytest 环境。

| 契约 | 用例 |
| --- | --- |
| 真实进程、OpenAI SSE、Anthropic JSON、图片、工具、超限、异常和回收 | `test_pi_harness.py` |
| 同步调用、语言与超时 | `test_run_locale.py`、`test_chat_service_llm_timeout.py` |
| SSE、AG-UI、ChatFlow、断流 | `test_stream_protocol_contracts.py`、`test_agui_stream.py`、`test_workflow_agent_node_wiki_citations_dispatch.py` |
| 授权、审批、确认、只读回执与文件 | `test_pi_business_tools.py`、`test_job_confirmation_resume.py`、`test_native_result_files_service.py`、`test_attachment_delivery_receipt.py` |

Web 使用 `pnpm test:opspilot-planned-execution-step`、`pnpm test:opspilot-user-choice-select`、`pnpm test:opspilot-execution-preview-order`、custom-chat-sse 行为测试和 `pnpm type-check`。

## 2026-12-16 实测

### 本地验证

- PostgreSQL 18 临时实例中运行 70 个相关 Server 测试文件，1,631 项通过，2 项预期失败。组织权限文件的 26 项全部通过。SQLite 下该文件有 23 项失败，其中包含不支持 JSON contains 查询及依赖该查询的回复断言。
- 扩大到 OpsPilot 全量时未获得全绿结果。迁移期间筛出 349 个未改动测试做基线对照，复测仍失败的 337 项在旧版也有失败或初始化错误，未逐项证明根因相同。模板检查在两版均将技能文档 `kubernetes-configuration/references/configuration.md` 中的 Helm 示例作为 Jinja 解析并失败。
- Web 的 11 个行为测试文件共 62 项通过。执行过程、用户选择、预览顺序脚本以及 Web、扩展的类型检查通过。
- Linux amd64 Server 发布镜像构建成功。构建期间源码有变动，镜像回归使用追加最终 OpsPilot 源码层的本地验证镜像。关闭容器外网，核对 Node.js 24.24.0、Pi 1.10.0 和 Python 环境中无 DeepAgents。`test_pi_harness.py` 全部 17 项通过，包含回环模型的 OpenAI、Anthropic 工具往返及两种交付协议测试。

### 联调与性能

首次联调在测试环境的已有 Server 容器内临时装载分支代码与 Linux Pi 依赖。同步聊天和 ChatFlow 的 SSE、AG-UI 流均收到真实模型的正确答案。ChatFlow 使用合成输入并替换历史与统计写入回调。真实模型自主加载只读测试工具，取得 1387 的回执并正确回答。Chromium 在生产执行过程组件回放三次调用的事件，核对完成数量和展开收起。没有向目标主机提交作业。清理临时部署时受管子进程为零，原应用进程保持运行。

后续通过平台聊天复测容器配置报告。确认后只提交一次只读作业，实际脚本与确认稿一致，退出码为 0。首次下载和刷新后从历史会话再次下载的 HTML 逐字节一致。报告仍有未经证据支持的负载和换页判断。引用校验仅验证引文来自本次成功回执，分析质量验收尚未通过。

同一模型、同一算术问题和 100 个合成只读工具，首次请求只启用搜索与加载时，服务端报告 1,065 个输入 Token。显式启用 100 个工具时报告 8,564 个。两次输出均为 3 个 Token，答案均正确。全量工具仅用于测量。

本机以 a660b02630 为对照。两个独立 Python 进程交替请求同一个回环 OpenAI SSE 测试端点，禁用两侧的外部中断订阅。问题为 11 加 26，只输出数字。首轮预热后各取 5 次中位数。每次都收到 37 和 RUN_FINISHED。每次新版请求均新建 CLI，未复用进程。

| 指标 | 旧版 | Pi |
| --- | ---: | ---: |
| 首次正文，毫秒 | 65 | 851 |
| 完整事件流，毫秒 | 184 | 871 |
| 从创建子进程到 RPC 配置完成，毫秒 | 不适用 | 627 |
| 模型调用次数 | 1 | 1 |
| 消息文本输入 Token，cl100k_base 估算 | 1,176 | 1,143 |
| 事件采样时父子进程 RSS 合计峰值，MiB | 138 | 322 |

首次正文范围为旧版 55–113 毫秒、新版 782–967 毫秒。冷启动耗时包括扩展初始化。RSS 按事件采样，可能遗漏瞬时峰值，且包含共享内存。测量只覆盖本机的短对话，不能推算生产并发容量。
