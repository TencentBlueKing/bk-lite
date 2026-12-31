# 编排中心的流程发布、执行与交付

代码基线 `0d906e18`。编排中心管理非对话型运维流程。Django 保存草稿、发布版本、触发器和执行记录。Conductor 按发布的定义调度任务，Workflow Worker 领取任务并执行运维原子。后台同步把引擎状态、人工审批和执行结果带回编排中心。

## 一次正式执行经过哪些环节

下图以手工运行已发布流程为例。Web 用本地执行 ID 查看进度。Conductor 实例、原子尝试和报告附件各有自己的标识。

```mermaid
flowchart TD
    A["Web 获取启动计划并提交输入"] --> B["核对操作者、组织、版本和目标"]
    B --> C["创建 WorkflowExecution，保存执行快照"]
    C --> D["以本地执行 ID 为 correlationId 启动 Conductor"]
    D --> E["Conductor 调度任务"]
    E --> F["Worker 领取原子任务并续租"]
    F --> G["保存原子结果，向引擎回报"]
    G --> E
    F -->|文档原子| H["对象存储保存文件，数据库保存附件记录"]
    E -->|同步任务状态| I["编排中心更新执行记录"]
    I -->|等待人工处理| J["保存审批决定，完成引擎人工任务"]
    J --> E
    I -->|进入终态| K["保存执行结果"]
```

## 草稿如何成为生效版本

`Workflow` 用 `draft_revision` 标记草稿修订，用 `current_version` 指向生效版本。[`WorkflowVersion`](../../../server/apps/workflow/models.py#L82)按流程和版本号唯一，保存编译后的定义、画布元数据和资源快照。恢复历史版本只更新草稿。

1. [Web 设计器](../../../web/src/app/workflow/components/workflow-console.tsx#L1195)提交发布请求。[发布视图](../../../server/apps/workflow/views.py#L804)要求 `workflow-Publish` 和流程实例操作权，拒绝直接发布内置流程。视图在短事务内锁定流程，记录草稿修订和候选版本号。
2. 编译入口处理画布连线和停用节点，按当前组织可用的原子目录校验数据契约。[连线模式](../../../server/apps/workflow/services/graph_compiler.py#L297)按有向无环图生成任务结构，并为并行路径生成分叉与汇合任务。服务写入引擎名和版本号，冻结文档模板，移除节点测试数据。
3. 视图释放流程行锁，再向引擎注册任务和流程定义。同名同版本冲突时，[Conductor 客户端](../../../server/apps/workflow/services/conductor.py#L156)读取已有定义并核对摘要。内容不同则拒绝覆盖。
4. [本地提交](../../../server/apps/workflow/views.py#L894)重新加锁，复查删除状态、草稿修订、版本号和原子键。通过后写入版本，更新生效指针和触发器，提交后再同步托管 NATS 渠道。复查失败时，引擎中可能已有候选定义，本次发布不会切换本地生效版本。

## 谁能启动流程

[流程数据权限](../../../server/apps/workflow/permissions.py#L105)先限制组织范围，再合并组织授权和点名实例授权。只读角色不能操作。超级用户的列表仍按当前组织筛选。执行、触发器和附件继承所属流程的权限。[删除流程](../../../server/apps/workflow/services/workflows.py#L21)要求没有未结束的执行，随后停用触发器并记录删除人和时间。[历史执行仍按原流程授权可见](../../../server/apps/workflow/tests/test_data_permissions.py#L177)。

| 入口 | 执行身份与重复请求 |
|---|---|
| 手工执行与重跑 | [运行入口](../../../server/apps/workflow/views.py#L1156)要求 `workflow-Execute` ，[重跑](../../../server/apps/workflow/views.py#L1934)要求 `workflow_execution-Execute`。两者均需实例操作权，只有已结束的正式执行可以重跑。[启动凭证](../../../server/apps/workflow/views.py#L388)绑定流程、操作者、组织和版本。从流程列表运行时要求版本仍生效，重跑校验原执行 ID 并使用原版本。两者都用本次请求权限向[节点管理或作业管理](../../../server/apps/workflow/services/target_resolver.py#L45)重新解析主机目标。 |
| Webhook | [网关函数](../../../server/apps/workflow/openapi_api.py#L88)用可信组织和用户身份检查触发器及实例操作权。[跨组织请求被拒绝](../../../server/apps/workflow/tests/test_trigger_entrypoints.py#L13)。默认返回 `ACCEPTED`，[`WAIT` 模式](../../../server/apps/workflow/services/webhook_contracts.py#L149)最多等 60 秒，整个流程成功后才取指定节点的返回值。等待超时返回错误，流程继续在后台运行。 |
| NATS | [内部触发服务](../../../server/apps/workflow/services/nats_triggers.py#L60)校验调用身份、授权组织、消息主题与内部签名。普通调用还要有实例操作权，托管渠道使用专用身份，不传委托用户。事件的 `event_id` 作为幂等键。 |
| 定时触发 | 含 `execution_team_id` 的版本[发布时绑定](../../design/product-decisions/agent-workflow-and-report-boundaries.md#L13)发布人和执行组织。[到期时](../../../server/apps/workflow/services/triggers.py#L41)重新核对已绑定账号、组织和操作权限。[未绑定的旧版本](../../../server/apps/workflow/services/triggers.py#L32)仍以 `workflow-scheduler` 启动，不传调用人快照。幂等键来自计划时刻。[本轮失败时](../../../server/apps/workflow/services/triggers.py#L332)仍尝试推进下一次时间，条件更新避免覆盖重新发布后的计划。 |

[`invoke_trigger`](../../../server/apps/workflow/services/triggers.py#L170)要求 Webhook 和 NATS 提供幂等键。它锁定流程和触发器，按触发器与幂等键登记 `TriggerInvocation`，退出事务后才启动新执行。有效期内同一身份可取回已绑定的执行。同一个幂等键已由其他身份使用或尚未绑定执行时返回冲突。

## 启动回执丢失后如何找到原执行

[本地执行事务](../../../server/apps/workflow/services/runtime.py#L161)确认流程已发布、已启用且未删除，保存版本号、定义、资源、目标和调用身份。敏感输入先封装，持久化输入只保留脱敏值。手工启动按凭证摘要复用执行记录。`WorkflowExecution` 初始状态为 `QUEUED`。

[启动服务](../../../server/apps/workflow/services/runtime.py#L307)先检查引擎定义，缺失时从发布版本补注册。调用 `start_workflow` 时把本地执行 UUID 作为 `correlationId`。成功后绑定 `conductor_workflow_id` 并进入 `RUNNING`。引擎明确拒绝时记为 `FAILED`，启动请求超时等结果不明的情况记为 `UNKNOWN`。

[启动对账](../../../server/apps/workflow/services/runtime.py#L85)只查未绑定的 `QUEUED` 和 `UNKNOWN` 记录。按关联 ID 查到唯一引擎实例才绑定，否则退避后再查。后台不补发启动请求。对 `UNKNOWN` 执行[重复提交同一启动凭证](../../../server/apps/workflow/tests/test_data_contracts.py#L587)也不会再次启动。

## 原子任务、审批与终止

1. [Worker](../../../server/apps/workflow/management/commands/run_workflow_worker.py#L220)向 Conductor 注册任务类型后逐类轮询。注册请求遇到引擎不可用时进程退出，由 Supervisor 重启。原子包按任务类型选择已注册处理函数或 HTTP 驱动。
2. Worker 按引擎实例 ID 定位本地执行。存在本地记录时，输入中携带的执行 ID 必须匹配。需要[可信上下文](../../../server/apps/workflow/management/commands/run_workflow_worker.py#L45)的原子缺少本地执行或组织时拒绝运行。智能体和记忆原子使用执行记录中的实际执行组织。
3. [原子领取](../../../server/apps/workflow/management/commands/run_workflow_worker.py#L275)按执行、节点引用和尝试次数定位 `AtomExecution`。租约有效时重复领取只回报进行中，已完成或跳过时[复用已有输出](../../../server/apps/workflow/tests/test_worker.py#L550)。运行期间 Worker 续租并回报心跳，只有持有当前领取令牌的 Worker 能写回结果。
4. [同步服务](../../../server/apps/workflow/services/executions.py#L116)把含候选人的待处理 `HUMAN` 任务登记为 `WorkflowInteraction`。运行中的流程进入 `WAITING_APPROVAL`。[候选人提交决定](../../../server/apps/workflow/services/interactions.py#L133)时先在事务内记录待投递内容，退出事务后调用 Conductor 完成人工任务。
5. [终止请求](../../../server/apps/workflow/views.py#L1883)要求引擎实例 ID 和原因。服务向 Conductor 请求终止，尝试取消关联作业，取消待审批项并记为 `TERMINATING`。后续同步确认终态。

## 结果、回调和附件如何交付

[发布脚本](../../../server/support-files/release/startup.sh#L107)检测到 `celery_state` 进程配置时关闭本地周期进程，由 [Beat](../../../server/apps/workflow/config.py#L1)每 15 秒安排一轮调度，每小时安排一次附件清理。否则 [Supervisor](../../../server/support-files/release/supervisor/workflow_worker.conf#L1)启动两个本地调度进程。两种模式都单独运行 Workflow Worker。

[每轮调度](../../../server/apps/workflow/management/commands/run_workflow_trigger_scheduler.py#L18)依次处理到期触发器、审批超时、待投递审批、执行同步和完成回调。

- [同步写回](../../../server/apps/workflow/services/executions.py#L292)前复核更新时间、状态和引擎实例 ID，丢弃迟到的旧响应。引擎返回 `COMPLETED` 时，[结果判定](../../../server/apps/workflow/services/executions.py#L218)还检查非控制节点最后一次任务状态。仍有失败或超时则记为 `FAILED`，否则记为 `SUCCEEDED`。只有成功分支将节点摘要中的失败目标数累加到 `warning_count`，失败分支清零。
- [网关异步执行](../../../server/apps/workflow/openapi_api.py#L192)要求单一授权组织和回调信息，不支持运行时主机目标字段。进入终态后，[完成投递箱](../../../server/apps/workflow/services/completion_outbox.py#L60)按投递 ID 登记回调。调度器尝试补登记再投递。[HTTP 失败不改变执行终态](../../../server/apps/workflow/tests/test_completion_outbox.py#L44)。明确拒绝、超过截止时间或投递失败用尽次数时停止。
- [文档原子](../../../server/apps/workflow/atom_packages/bklite_document_render/runtime/handler.py#L40)把 DOCX 或 XLSX 写入对象存储，`ExecutionArtifact` 保存对象键、摘要和过期时间。调试报告保留 24 小时，正式报告保留 30 天。[共享下载](../../../server/apps/workflow/views.py#L2192)验证签名和附件所属执行、组织。附件过期后返回 410。[清理任务](../../../server/apps/workflow/services/artifacts.py#L11)删除文件后标记记录，保留审计摘要。删除失败的记录留待下轮重试。
