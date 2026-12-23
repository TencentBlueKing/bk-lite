# Server 运行时轻量化

状态为验证中。以 `cc466eee283a` 为对照，目标是降低 Server 空闲内存，保留现有业务入口、任务名、消息协议与在途任务处理能力。

## 运行边界

- 飞书和企微共用可选长连接进程，SNMP Trap 桥接可单独启用。两项默认关闭，升级前按原使用情况显式开启。
- 通过队列映射合并执行池，保留队列名。每池使用 Celery 原生伸缩，所有池的最大并发受部署预算约束。延迟加载重依赖时保留任务发现和注册。
- 启用 Celery 时，由唯一 Beat 投递 Workflow 调度和清理。关闭时沿用本地命令。Conductor 执行器保留。调度可重叠，按业务记录互斥，不引入全局租约表与续租线程。
- NATS 保留现有订阅和队列组，默认两个 Listener。按实际排队和超时调整进程数。

## 验收

1. 在相同 Docker 限额与依赖下比较默认配置和相同开关的空闲 PSS、工作集及 RPC 延迟，核对原有注册项与消费者。
2. 使用 PostgreSQL 和 Redis 验证调度路由、任务过期与清理、重叠轮次的审批投递、迟到响应以及关闭 Celery 后的回退路径。
3. [报表渲染](../dashboard-report-subscription/spec.md#11-chromium-与-pdf)共用 background，同库并发最多 2。验证满额退让、普通后台任务可执行、名额回收和重复投递。核对基线失败、真实渠道和负载验证范围。

参见[验证记录](../../../docs/operations/server-runtime-validation.md)、[启动及回滚](../../../docs/operations/server-startup-dependencies.md)和[并发预算](../../../docs/operations/celery-runtime-runbook.md)。
