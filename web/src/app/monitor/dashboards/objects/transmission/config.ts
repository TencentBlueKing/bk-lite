import { buildTrafficPanels } from '../common/snmp/traffic';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

// 传输设备仪表盘：覆盖 bk-lite Transmission 对象下 Ciena SAOS SNMP 插件（首品牌 Ciena）。
// 保守的接口-only 基线：仅 IF-MIB 64位 HC 接口流量 + 运行时长可干净采；
// 温度/光模块光功率/激光偏置电流为 per-row 索引表带行级过滤，telegraf 不能行级过滤 → N/A，不伪造健康面板。
export const TRANSMISSION_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'transmission',
  pageTitle: '传输设备监控仪表盘',
  objectFallbackName: 'Transmission',
  instanceType: 'transmission',
  collectionStatusQuery:
    "count({instance_type='transmission', __$labels__}) by (instance_id)",
  ...buildTrafficPanels({
    incoming: '设备所有接口入向流量速率之和（字节/秒），取自 64 位 IF-MIB ifHCInOctets。',
    outgoing: '设备所有接口出向流量速率之和（字节/秒），取自 64 位 IF-MIB ifHCOutOctets。'
  })
};
