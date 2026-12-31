# 部署和启动边界

[Server 启动脚本](../../../server/support-files/release/startup.sh)先完成 [batch_init](../../../server/apps/core/management/commands/batch_init.py)，再由 [Supervisor](../../../server/support-files/release/supervisor/) 管理服务进程。不能依赖同容器未启动的消费者完成初始化。启动阶段与就绪判断见[依赖说明](../../operations/server-startup-dependencies.md)。

[Celery](celery-runtime.md) 的队列归属由[任务清单](../../../server/apps/core/celery_runtime/manifest.py)和[路由实现](../../../server/apps/core/celery_runtime/routing.py)共同决定。变更发布采用[弹性运行手册](../../operations/celery-runtime-runbook.md)，先核实现场应用组合和容量。

[APM](../../../deploy/apm/README.md)、[RUM](../../../deploy/rum/README.md)、[工作流](../../../deploy/workflow/README.md)和[日志采集](../../../deploy/system-vector/README.md)各自提供部署说明。部署样例仅能证明配置接口，实际拓扑要结合现场配置验证。
