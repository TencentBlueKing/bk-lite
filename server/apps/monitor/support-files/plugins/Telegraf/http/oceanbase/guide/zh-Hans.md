# OceanBase OCP 接入说明

通过 Stargazer 调用 OceanBase 云平台（OCP）监控 API，采集压缩后的官方推荐集：Excel 粉色 33 条必选告警，以及 Realtime 总览与压缩包现场有值的核心资源指标。

## 前置条件

- OCP 4.2+（已在 4.5.1 验证）
- 具备 `ALARM:READ` 及监控只读权限的账号
- 采集节点能访问 OCP 的 `https://<host>:8080`
- 采集节点运行 Stargazer（容器节点）

## 配置项

| 字段 | 说明 |
| --- | --- |
| OCP 地址 | 含协议和端口，例如 `https://ocp.example.com:8080` |
| 用户名 / 密码 | OCP Basic Auth |
| 采集周期 | 建议 60 秒 |

## 口径

- 一个监控实例对应一个 OCP 入口，其下集群、租户、主机作为衍生对象。
- 时序取最近窗口最后一个点；百分比、QPS、延迟单位与 OCP 目录一致。不采集 Binlog、Log Service、OBKV、Agent 流水线等低价值或现场无值项。
- 粉色 33 条：NTP 用主机 `ntp_offset_milliseconds >= 50ms`；其余 32 条把 OCP 活动告警挂到 Excel Scope 对应的 Host / Cluster / Tenant / Proxy / OCP 对象上，未触发上报 0。阈值数字仍由 OCP 判定（描述里的 `%` / 秒 / 复合 IO）。
- 与 SQL Exporter 版「OceanBase」插件互不影响，本插件走 Stargazer HTTP。
