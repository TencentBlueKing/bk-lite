import { buildTrafficPanels } from '../common/snmp/traffic';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

// 共享接入设备仪表盘：覆盖 bk-lite Access 对象下的 BDCOM SNMP 插件。
// 接入设备(OLT/交换机)仅采 IF-MIB 64 位 HC 接口流量 + 运行时长；
// 光功率/PON 口/温度等健康指标因 MIB per-row 索引带行级过滤而 N/A，故无 CPU/内存/温度卡片。
// 取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const ACCESS_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'access',
  pageTitle: '接入设备监控仪表盘',
  objectFallbackName: 'Access',
  instanceType: 'access',
  collectionStatusQuery:
    "count({instance_type='access', __$labels__}) by (instance_id)",
  ...buildTrafficPanels({
    uptime: '接入设备自上次重启以来的持续运行时间，反映设备稳定性。',
    incoming: '设备所有接口入向流量速率之和（字节/秒），来自 IF-MIB 64 位 HC 计数器（ifHCInOctets），高速口不易翻转。',
    outgoing: '设备所有接口出向流量速率之和（字节/秒），来自 IF-MIB 64 位 HC 计数器（ifHCOutOctets），高速口不易翻转。'
  })
};
