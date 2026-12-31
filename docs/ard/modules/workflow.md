# 编排中心

[工作流路由](../../../server/apps/workflow/urls.py)连接控制面。[定义服务](../../../server/apps/workflow/services/definitions.py)与[图编译器](../../../server/apps/workflow/services/graph_compiler.py)处理定义和编译，[原子注册表](../../../server/apps/workflow/services/atom_registry.py)管理可用的执行单元。服务端入口另有 [NATS](../../../server/apps/workflow/nats_api.py) 与[网关函数](../../../server/apps/workflow/openapi_api.py)。

核查执行链时，从[执行服务](../../../server/apps/workflow/services/executions.py)追踪到 [Conductor 适配](../../../server/apps/workflow/services/conductor.py)，分别检查[执行产物](../../../server/apps/workflow/services/artifacts.py)和[完成通知](../../../server/apps/workflow/services/completion_outbox.py)。创建执行记录不能证明下游任务或通知已经完成。
