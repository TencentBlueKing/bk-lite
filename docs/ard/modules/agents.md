# 采集与执行端

代码基线 `0d906e18`。排查采集或执行结果时，先分清调用方拿到了哪种回执。Stargazer 和 Ansible Executor 可以在任务执行前回复，NATS Executor 的命令处理器会等待执行结果，Webhookd 则由各个脚本定义成功条件。各单元的交付方式见[构建入口](../code-index.md)。

```mermaid
flowchart TD
    N["节点管理"] --> I["Sidecar Installer 安装控制器"]
    I --> H["Sidecar 心跳"]
    F["Fusion Collector 容器启动"] --> H
    H --> C["节点管理核对连通性并返回配置与动作"]
    A["采集请求"] --> S["Stargazer 申请租约与执行额度"]
    S -->|获准| P["按目标运行采集插件"]
    P -->|指定回调主题| B["NATS 回调"]
    P -->|需要发布指标| M["默认发布到 metrics.*"]
    R["按实例寻址的 RPC"] --> X["NATS Executor"]
    X --> L["本机或 SSH 执行后回复"]
    R --> E["Ansible Executor 本地登记"]
    E -->|新任务| Q["JetStream 队列"]
    Q --> W["异步任务领取租约并执行"]
    W --> T["保存执行结果并按需回调"]
    U["运行环境或模型管理"] --> D["Webhookd 调用对应脚本"]
    D --> V["按脚本协议返回运行状态"]
```

## 控制器何时算安装成功

[安装程序](../../../agents/sidecar-installer/setup-worker.go#L369)取得安装会话，按会话设置检查时钟偏差。安装参数和包版本见[包说明](../../../agents/sidecar-installer/README.md)。更新已有节点时，[Linux](../../../agents/sidecar-installer/setup-worker.go#L1439)先停服务再解压，由包内安装脚本配置运行环境。[Windows](../../../agents/sidecar-installer/setup-worker.go#L1827)先在临时目录校验安装包，切换目录时保留旧版本供失败恢复。

安装器发出 `complete` 只说明本机安装流程结束。[节点管理](../../../server/apps/node_mgmt/tasks/installer.py#L1081)还要按安装明细核对连通性。心跳可能比引导结果先到，服务端在转入等待阶段复查已有记录。

Fusion Collector 的[镜像](../../../agents/fusion-collector/agent/Dockerfile#L25)包含 Sidecar、Telegraf、Vector、Beats 和两种执行器。[启动脚本](../../../agents/fusion-collector/agent/startup.sh#L11)填入区域、组织、架构与节点身份，清理残留的 SNMP 套接字后启动 Supervisor。[服务配置](../../../agents/fusion-collector/agent/service.conf#L1)只直接启动 `collector-sidecar`。判断具体采集器是否运行，还要查[心跳中的配置和动作](node-mgmt.md#心跳如何交付配置和动作)及节点上报状态。

## Stargazer 如何接收请求并交付结果

[Sanic 入口](../../../agents/stargazer/server.py#L16)注册 HTTP 路由、NATS 服务、Redis、SNMP 引擎池和采集运行环境。通过 NATS 提交的 [`access_check`](../../../agents/stargazer/service/nats_server.py#L101)按队列组消费，使用[独立并发额度](../../../agents/stargazer/core/collection/application.py#L563)。请求无效返回 `rejected`，周期采集占用或额度已满分别返回 `periodic_in_progress` 和 `busy`。返回 `accepted` 后，[检查结果](../../../agents/stargazer/core/collection/application.py#L654)另行回传。[CMDB](../../../server/apps/cmdb/nats/nats.py#L1491)把写入任务投给 Celery 后即应答。远程主机采集的后续状态见[远程主机回调](stargazer-host-remote-callback.md)。

1. [`GET /api/collect/collect_info`](../../../agents/stargazer/api/collect.py#L61)提交采集轮次时，新接纳的任务和仍在执行的重复任务都返回 202，用 `X-Task-Status` 区分。繁忙时返回 429 和 `Retry-After`。响应中的 `collection_request_accepted` 描述提交状态。
2. 采集应用在需要指标流且传输未就绪时返回繁忙。[运行时](../../../agents/stargazer/core/collection/runtime.py#L315)按任务 ID 和请求摘要申请租约，遇到活动副本跳过执行。额度不足时把已取得的租约标为放弃。
3. [采集调度](../../../agents/stargazer/core/collection/application.py#L736)解析插件，结合 [Apache 等插件的配置](../../../agents/stargazer/plugins/inputs/apache/plugin.yml)与任务超时生成执行计划。目标执行器根据插件能力探测凭据并采集，阻塞调用及并发限制见[插件执行矩阵](../../../agents/stargazer/docs/configuration-plugin-async-matrix.md)。
4. [发布器](../../../agents/stargazer/core/collection/result_publisher.py#L929)用任务、插件、目标、租约序号和尝试 ID 生成结果标识。指定 `callback_subject` 时只向[登记的回调主题](../../../agents/stargazer/core/infra/control_transport.py#L38)发布，等 [Core NATS 刷新发送缓冲](../../../agents/stargazer/core/infra/nats_utils.py#L393)后返回，不等待业务回执。走指标路径时，要求快照元数据的模型必须先保存轮次信息，保存失败会阻止指标投递。
5. [指标发布](../../../agents/stargazer/tasks/utils/nats_helper.py#L291)默认用 `metrics` 作前缀，按监控类型、插件名或模型 ID 选择主题后缀，将 Prometheus 指标转成 InfluxDB 行协议。运行环境[要求启用指标 JetStream](../../../agents/stargazer/core/collection/application.py#L141)。[发布窗口](../../../agents/stargazer/core/infra/jetstream_publish_window.py#L302)内重试沿用消息 ID。`PubAck` 确认消息已被流接收，最终数据仍要到 VictoriaMetrics 核对，见 [JetStream 发布手册](../../operations/stargazer-jetstream.md)。

## 两种执行器何时回复

[Server 的执行客户端](../../../server/apps/rpc/executor.py#L28)按执行器实例 ID 选择命令与文件操作主题。[NATS Executor 的 Go 入口](../../../agents/nats-executor/main.go#L202)校验实例和连接地址后注册命令、日志读取、文件传输、解压与健康检查订阅。[本机](../../../agents/nats-executor/local/executor.go#L67)和 [SSH](../../../agents/nats-executor/ssh/executor.go#L158)命令处理器拒绝无法解析的请求，执行后再封装结果。流式输出可以先到，最终应核对 `success` 和执行器错误。[本机流式调用](../../../server/apps/rpc/executor.py#L113)开启 `with_status` 后，客户端尝试补出退出码，失败时仍可能为 `None`。

[Ansible Executor 入口](../../../agents/ansible-executor/main.py#L60)启动[执行服务](../../../agents/ansible-executor/service/nats_service.py#L529)。`ansible.adhoc`、`ansible.playbook` 和 `ansible.task.query` 各自以实例 ID 为后缀，前两者提交任务，后者查询本地记录。

| 阶段 | 持久状态与故障边界 |
|---|---|
| [接单](../../../agents/ansible-executor/service/nats_service.py#L488) | 先按 `task_id` 写本地 SQLite，只有新记录才向 JetStream 发布，发布成功后回复受理。若首次发布失败，本地可能已留有记录，同 ID 重交只返回 `duplicate=true`，无法凭此确认已入队。 |
| [执行](../../../agents/ansible-executor/service/nats_service.py#L353) | [执行器内的异步任务](../../../agents/ansible-executor/service/nats_service.py#L558)领取任务租约，执行中续租并向消息系统报告进度。重复投递遇到终态时检查待发回调，避免再次执行已完成的命令。 |
| [回调](../../../agents/ansible-executor/service/callback_delivery_service.py#L155) | `execution_status` 和 `callback_status` 分开记录。回调失败后先发布重试消息，发布也失败时保留 `pending` 供重投恢复。重试耗尽进入死信处理。 |

## Webhookd 如何判断运行环境就绪

[构建文件](../../../agents/webhookd/Dockerfile#L37)把 Compose、Kubernetes、基础设施和 MLOps 脚本装入 `/apps/scripts`。[Compose](../../../agents/webhookd/compose/API.md) 与 [Infra](../../../agents/webhookd/infra/API.md) 各自约定参数和响应。[MLOps 客户端](../../../server/apps/mlops/utils/webhook_client.py#L94)按运行环境选择 Docker 或 Kubernetes 的训练、服务与状态接口。

以 [Docker 服务启动](../../../agents/webhookd/mlops/docker/serve.sh#L433)为例，脚本检查健康响应中的 `startup_instance_id` 是否匹配本次启动。仅在非 host 网络、旧镜像未返回身份且允许兼容时，才接受 `/readyz`。就绪后还需成功设置重启策略才返回 `Ready`，超时或策略更新失败会触发回滚。修改主机操作前核对[下发安全](../../engineering/platform-reliability.md)中的资源限制、清理与回退要求。

## 测试证据

- [执行计划](../../../agents/stargazer/tests/test_execution_plan.py)、[发布结果](../../../agents/stargazer/tests/test_result_publisher.py#L104)和[发布窗口](../../../agents/stargazer/tests/test_jetstream_publish_window.py)覆盖采集预算、快照元数据失败及模拟消息确认。
- [任务存储](../../../agents/ansible-executor/tests/test_task_store.py#L62)和[回调恢复](../../../agents/ansible-executor/tests/test_nats_service.py#L639)覆盖并发领取、租约接管和重试消息发布失败。
- [Linux 服务单元测试](../../../agents/fusion-collector/tests/test_service_units.py)检查新旧配置一致性。[算法镜像入口](../../../agents/webhookd/mlops/docker/tests/test_algorithm_entrypoints.py)检查实例标识和进程退出码传递。
