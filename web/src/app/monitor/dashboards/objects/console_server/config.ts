import { buildTrafficPanels } from '../common/snmp/traffic';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

// 共享控制台服务器仪表盘：覆盖 bk-lite ConsoleServer 对象下的 SNMP 插件（首品牌 Opengear）。
// 接口-only 基线：仅采集 IF-MIB 64 位 HC 接口流量（ifHCInOctets/ifHCOutOctets）+ 运行时长。
// 串口/告警/电源等私有健康指标为 per-row 索引表（需行级过滤），telegraf 无法采集 → 不展示。
// 取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const CONSOLE_SERVER_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'console_server',
  pageTitle: '控制台服务器监控仪表盘',
  objectFallbackName: 'ConsoleServer',
  instanceType: 'console_server',
  collectionStatusQuery:
    "count({instance_type='console_server', __$labels__}) by (instance_id)",
  ...buildTrafficPanels()
};
