# RPC 与 NATS

代码基线 `0d906e18`。[`apps.rpc`](../../../server/apps/rpc/) 封装业务方法，选择本进程调用或跨进程请求。
[`nats_client`](../../../server/nats_client/) 负责连接、编解码、注册和分派。业务模块提供用户上下文、检查权限并读取业务数据。

## 运营分析如何查询 CMDB 模型

[OperationAnalysis 的 `ArchitectureModelViewSet.models`](../../../server/apps/operation_analysis/views/view.py#L579) 检查 `view-View` 权限后调用 [`ArchitectureResourceSearchService.list_models`](../../../server/apps/operation_analysis/services/architecture_resource_search.py#L18)。
服务用 [`build_nats_user_info`](../../../server/apps/operation_analysis/common/get_nats_source_data.py#L49) 从请求提取用户、团队和权限信息，再调用 `CMDB().search_models_for_llm(user_info=...)`。

```mermaid
flowchart TD
    A["架构图模型下拉"] --> C["CMDB.search_models_for_llm"]
    C -->|本进程| L["AppClient.run"]
    L --> H["CMDB 处理函数"]
    C -->|默认| R["RpcClient.run"]
    R -->|args 和 kwargs| N["NATS"]
    N --> Q["nats_listener 队列"]
    Q --> D["nats_handler"]
    D --> H
    H --> M["ModelManage.search_model"]
```

[`CMDB._run_params_handler`](../../../server/apps/rpc/cmdb.py#L11) 把业务字段放进 `params`，仅在远程调用时额外传递 `_timeout` 和 `_raw`。
两条路径都调用 [`search_models_for_llm`](../../../server/apps/cmdb/nats/nats.py#L3401)。CMDB 无法构建模型权限表时抛出 `ValueError`，否则查询非隐藏模型，按查看权限过滤后返回列表。
调用方的 [`_call`](../../../server/apps/operation_analysis/services/architecture_resource_search.py#L195) 将调用异常或业务层的 `result=False` 转为 `ValidationError`。传输成功仍可能有业务错误。

## 客户端与消息格式

[客户端入口](../../../server/apps/rpc/base.py) 决定了参数格式和返回值。[`SystemMgmt`](../../../server/apps/rpc/system_mgmt.py#L5) 固定使用 `AppClient`。
CMDB 默认使用 `RpcClient`，环境变量 `IS_LOCAL_RPC=1` 或构造参数 `is_local_client=True` 都会切换到 `AppClient`。

| 入口 | 调用与返回 |
|---|---|
| `AppClient.run` | 动态导入模块并调用同名 Python 函数，直接传递返回值和业务异常。方法缺失抛出 `RpcMethodNotFoundError`。 |
| `RpcClient.run` | [`request`](../../../server/nats_client/clients.py#L169) 发送 [`parse_arguments`](../../../server/nats_client/utils.py#L8) 编码的 JSON。模型查询示例发往默认主题 `bklite.search_models_for_llm`，`args` 为空数组，用户信息位于 `kwargs.params.user_info`。 |
| `RpcClient.request` | [`nat_request`](../../../server/nats_client/clients.py#L109) 直接编码业务关键字参数并返回完整 JSON 响应。[Stargazer 的 `list_regions`](../../../server/apps/rpc/stargazer.py#L17) 使用该格式。 |
| `OperationAnalysisRpc.run` | [调用方](../../../server/apps/rpc/base.py#L75)已用关键字传入 `server`，业务参数也要用关键字传入，避免重复绑定。`args` 编码为空数组，业务字段在 `kwargs` 中。[`request_v2`](../../../server/nats_client/clients.py#L221) 支持指定连接凭据，绕过 `RpcClient._request_with_timeout`，连接失败转为 `NatsClientException`。 |
| [`publish`](../../../server/nats_client/clients.py#L302) | 向主题发布 `args` 和 `kwargs`，不等待业务处理结果。 |

## 注册、启动和消费

1. [Django 应用配置](../../../server/config/components/app.py#L145) 按 `INSTALL_APPS` 装配业务模块。[`CmdbConfig.ready`](../../../server/apps/cmdb/apps.py#L8) 导入处理模块，触发 `@nats_client.register`。
   [`FunctionRegistry.register_function`](../../../server/nats_client/registry.py#L27) 在本进程按 `<namespace>.<name>` 登记函数，重名抛出 `ValueError`。默认命名空间取 `NATS_NAMESPACE`，缺省为 `bklite`。
2. [`startup.sh`](../../../server/support-files/release/startup.sh) 默认先完成 `batch_init`，再由 [Supervisor](../../../server/support-files/release/supervisor/nats.conf) 启动 `manage.py nats_listener`。每个副本的 `NATS_NUMPROCS` 默认是 2。
   `BK_SKIP_INIT=true` 时由独立初始化容器完成初始化。[启动期](../../operations/server-startup-dependencies.md) 不能等待同一 Supervisor 管理的响应进程。
3. [`Command.nats_coroutine`](../../../server/nats_client/management/commands/nats_listener.py#L351) 按 [`NATS_SERVERS` 和 `NATS_OPTIONS`](../../../server/config/components/nats.py) 连接 NATS，为每个 Core 主题创建同名队列组，组内分担消息。
   `nats_listener_connected` 只表示已连接。至少一个订阅生效才记录 `nats_listener_ready`。具体主题见 DEBUG 日志 `nats_listener_subscription_ready`。
4. 每个 [Core 订阅](../../../server/nats_client/management/commands/nats_listener.py#L437)单独限制待处理消息数和字节数。同一监听进程的主题共用[处理队列](../../../server/nats_client/management/commands/nats_listener.py#L131)，[默认](../../../server/config/components/nats.py#L26)最多排队 1,024 条消息，由 64 个协程消费。从 [Core 回调尝试入队](../../../server/nats_client/management/commands/nats_listener.py#L387)开始计时，等待超过 5 秒会拒绝该消息，有回复地址时返回 `_ListenerOverloadedError`。
5. [`nats_handler`](../../../server/nats_client/handlers.py) 按完整主题查表，直接等待异步函数。同步函数经 [`DatabaseSyncToAsync`](../../../server/nats_client/utils.py#L17) 执行，调用前后清理旧数据库连接。
   同步函数默认共用一条线程，处理函数可设置 `_nats_thread_sensitive=False` 使用普通线程池。

## 响应与超时

- 有回复地址且处理成功时，[监听器](../../../server/nats_client/management/commands/nats_listener.py#L468) 返回 `{"success": true, "result": ...}`。成功响应超过连接的 `max_payload` 时改为返回 `ReplyTooLarge`。取不到上限时按 [1 MiB](../../../server/apps/core/utils/nats_reply_budget.py) 判断。
- JSON 解析或处理函数抛错且存在回复地址时，[`_publish_failure`](../../../server/nats_client/management/commands/nats_listener.py#L332) 返回 `success=false`、`error`、`message` 和 `pickled_exc`。
- `nats_client.request` 默认在成功时取 `result`，缺失则返回完整响应，失败时抛出 `NatsClientException`。`_raw=True` 时去掉 `pickled_exc` 后返回响应。
- 每次远程请求用 [`get_nc_client`](../../../server/nats_client/clients.py#L134) 建连，连接超时默认 10 秒，请求结束后关闭连接。
- [`RpcClient.run` 和 `RpcClient.request`](../../../server/apps/rpc/base.py#L21) 优先取 `_timeout`，其次取 Django 设置 `NATS_REQUEST_TIMEOUT`，缺省为 60 秒。
  [`_request_with_timeout`](../../../server/apps/rpc/base.py#L31) 用 `asyncio.run` 执行请求。超时值为正时，`asyncio.wait_for` 覆盖整个请求协程。捕获的 `TimeoutError` 转为 [`RpcTimeoutError`](../../../server/apps/rpc/exceptions.py)。
- `_timeout=0` 会跳过外层计时，底层 `nc.request` 仍使用默认请求超时。调用方超时后没有发送远端取消指令，已入队的处理函数仍可能执行。

## JetStream 的两条路径

[监听器配置](../../../server/config/components/nats.py#L25) 将 `NATS_JETSTREAM_ENABLED` 设为 `False`，跳过注册为 `js=True` 的主题。启用该分支时，[监听器](../../../server/nats_client/management/commands/nats_listener.py#L210)拉取 `<namespace>.js.<name>` 的消息，等待入队和执行期间发送 `in_progress`，仅在处理函数正常返回后确认消息。

作业日志独立使用 JetStream。[脚本执行器](../../../server/apps/job_mgmt/services/script_execution_runner.py#L50) 在运行期调用 [`ensure_stream_sync`](../../../server/nats_client/clients.py#L397) 声明 `JOB_LOG_STREAM`，声明失败仍继续执行。[作业输出视图](../../../server/apps/job_mgmt/views/execution.py#L313)按执行状态选择 SSE 数据源。尚未结束时，[输出服务](../../../server/apps/job_mgmt/services/execution_stream_service.py#L76)订阅 `job.stream.<execution_id>.>`，只转发可见目标的事件。已结束时直接返回可见结果的快照。

## 测试证据

以下用例可在本地验证消息格式与处理分支。现场可用性还取决于目标主题有订阅者且消费者能完成业务处理。

- [架构图查询](../../../server/apps/operation_analysis/tests/test_architecture_resource_search.py)和[CMDB 处理函数](../../../server/apps/cmdb/tests/test_nats_llm_handlers.py)分别覆盖用户信息传递、权限不足和可见模型过滤。
- [CMDB 参数契约](../../../server/apps/rpc/tests/test_cmdb_rpc_params_contract_service.py)中的参数合并用例检查 `params` 与顶层字段的合并及冲突拒绝。
- [客户端超时](../../../server/apps/rpc/tests/test_base_extra.py)和[错误协议](../../../server/apps/rpc/tests/test_nats_error_protocol_service.py)覆盖错误码和旧异常消息解析。
- [启动注册](../../../server/apps/rpc/tests/test_listener_startup.py)、[入队拒绝](../../../server/apps/rpc/tests/test_nats_listener_queue_service.py)和[监听器背压](../../../server/apps/rpc/tests/test_nats_listener_backpressure_service.py)覆盖注册、订阅就绪、回复上限、确认顺序和退出时的队列处理。
- [流声明](../../../server/nats_client/tests/test_stream_primitives.py)和[作业输出](../../../server/apps/job_mgmt/tests/test_execution_stream_service_async.py)用模拟客户端或消息源验证流创建、更新和 SSE 输出。
