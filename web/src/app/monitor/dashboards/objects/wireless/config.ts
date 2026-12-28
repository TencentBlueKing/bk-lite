import { buildTrafficPanels } from '../common/snmp/traffic';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

// 共享无线设备仪表盘：覆盖 bk-lite Wireless 对象下的 SNMP 插件（首品牌 Cambium）。
// 接口-only 基线：仅采集 IF-MIB 64 位 HC 接口流量（ifHCInOctets/ifHCOutOctets）+ 运行时长。
// 无线信号/SNR/客户端数等健康指标为 per-row 索引表（需行级过滤），telegraf 无法采集 → 不展示。
// 取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const WIRELESS_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'wireless',
  pageTitle: '无线设备监控仪表盘',
  objectFallbackName: 'Wireless',
  instanceType: 'wireless',
  collectionStatusQuery:
    "count({instance_type='wireless', __$labels__}) by (instance_id)",
  ...buildTrafficPanels()
};
