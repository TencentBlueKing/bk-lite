# 真实用户监控

[控制台](../../../web/src/app/rum/)使用 [RUM 接口](../../../server/apps/rum/urls.py) 管理应用、查询会话和事件。浏览器端使用 [SDK](../../../packages/bklite-rum-sdk/) 上报。公开接收边界见 [ADR 0014](../../adr/0014-rum-public-gateway.md)，采集侧配置见 [Collector](../../../deploy/rum/collector/)。

[查询服务](../../../server/apps/rum/services/query.py)、[聚合读路径](../../../server/apps/rum/services/aggregate_reads.py)和[会话回放](../../../server/apps/rum/services/replay.py)分别处理不同数据。告警执行与存储见[告警运行时](../../../server/apps/rum/services/alert_runtime.py)和[告警存储](../../../server/apps/rum/services/alert_store.py)。验证时区分采集可达、明细可查和聚合窗口有数据。
