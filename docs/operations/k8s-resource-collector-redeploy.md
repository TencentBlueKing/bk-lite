# 重新下发 K8s 资源采集配置

`agents/webhookd/bk-lite-resource-collector.yaml` 已去掉 `prometheus_metric_version`。Telegraf 1.29.5 看到这个字段会在加载配置时退出，`telegraf-resource` 起不来。

按原来的发布方式做两步。

1. 把这次改动随生产配置推送出去。webhookd 渲染 resource 清单时读的是这份 YAML。
2. 配置推送完成后再跑一次环境部署脚本。脚本向 webhookd 要新的 YAML，并更新集群里的 `telegraf-resource-config`。

`telegraf-resource` 正在反复重启时，下一次启动会读到新配置。

只推送配置、不重新跑环境脚本时，集群里的 ConfigMap 还是旧的。
