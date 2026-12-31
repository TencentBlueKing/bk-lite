# 采集与执行端

采集端和主机执行端分别交付。服务清单见[构建入口](../code-index.md)。

| 单元 | 代码边界 |
|---|---|
| Stargazer | [Sanic 入口](../../../agents/stargazer/server.py) 注册采集、连接及资源池生命周期。[采集调度](../../../agents/stargazer/core/collection/) 和 [插件](../../../agents/stargazer/plugins/) 分别负责执行和资源适配。具体 I/O 行为见[插件执行矩阵](../../../agents/stargazer/docs/configuration-plugin-async-matrix.md)。 |
| Fusion Collector | [镜像](../../../agents/fusion-collector/agent/Dockerfile) 组合采集进程和依赖。[启动脚本](../../../agents/fusion-collector/agent/startup.sh) 配合 [服务配置](../../../agents/fusion-collector/agent/service.conf) 管理进程。 |
| NATS Executor | [Go 入口](../../../agents/nats-executor/main.go) 分别装配本机执行、日志、文件传输、健康检查与 SSH 订阅。消息到达订阅者不等于目标主机操作已完成。 |
| Ansible Executor | [入口](../../../agents/ansible-executor/main.py) 与 [执行服务](../../../agents/ansible-executor/service/) 负责自动化执行。 |
| Sidecar Installer | [安装程序](../../../agents/sidecar-installer/) 单独构建，版本和安装参数见[包说明](../../../agents/sidecar-installer/README.md)。 |
| Webhookd | [构建文件](../../../agents/webhookd/Dockerfile) 将 Compose、基础设施及 MLOps 等脚本装入服务。入口协议分别见 [Compose](../../../agents/webhookd/compose/API.md) 和 [Infra](../../../agents/webhookd/infra/API.md)。 |

变更主机操作前按[下发安全](../../engineering/platform-reliability.md)核对资源上限、幂等、清理与回退。采集链路另见[远程主机回调](stargazer-host-remote-callback.md)和 [JetStream 发布手册](../../operations/stargazer-jetstream.md)。
