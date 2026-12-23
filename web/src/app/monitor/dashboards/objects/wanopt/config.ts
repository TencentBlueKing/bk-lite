import { display, formulaMetric, palette } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { buildDeviceResources, buildTemperaturePanel } from '../common/snmp/device-panels';
import { memoryUsage } from '../common/snmp/memory-usage';
import { buildDeviceTraffic } from '../common/snmp/traffic';

const traffic = buildDeviceTraffic();
const resources = buildDeviceResources({
  cpu: {
    description: 'WAN 优化设备整机 CPU 使用率（0-100%）。持续偏高说明加速、整形或深度检测负载吃紧。',
    query: 'avg(snmp_device_cpu_usage{__$labels__}) by (instance_id) or avg(device_cpu_usage{__$labels__}) by (instance_id)',
    guide: '整机 CPU 使用率，逼近 100% 说明优化处理能力将耗尽。'
  },
  memory: {
    description: 'WAN 优化设备物理内存使用率（已用/总量）。持续偏高可能影响加速会话处理。',
    query: [
      memoryUsage.snmpUsedOverTotal,
      memoryUsage.deviceAverage,
      memoryUsage.usedOverTotal
    ].join(' or '),
    guide: '物理内存使用率，持续偏高可能影响加速会话处理。',
    footer: [{ label: '已用', metric: 'device_memory_used', unit: 'bytes' }]
  },
  guide: '对比 CPU 与内存使用率，两者持续高位说明 WAN 优化负载吃紧。'
});

const temperature = buildTemperaturePanel({
  description: 'WAN 优化设备 CPU 温度（摄氏度）。异常升高多为散热不良或环境过热。',
  query: 'max(snmp_device_temperature_celsius{__$labels__}) by (instance_id) or max(device_temperature_celsius{__$labels__}) by (instance_id)'
});

// 共享 WAN 优化仪表盘：覆盖 bk-lite Wanopt 对象下的 SNMP 插件（首品牌 Exinda / GFI ExOS）。
// CPU/内存/温度走企业树标量；接口吞吐走内置 IF-MIB。取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const WANOPT_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'wanopt',
  pageTitle: 'WAN优化监控仪表盘',
  objectFallbackName: 'Wanopt',
  instanceType: 'wanopt',
  collectionStatusQuery:
    "count({instance_type='wanopt', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'snmp'],
  metrics: [
    traffic.uptime,
    ...resources.metrics,
    formulaMetric('device_memory_used', '内存已用',
      display('bytes', palette.orange, 'WAN 优化设备当前已使用的物理内存。'),
      '(sum(snmp_device_memory_used{__$labels__}) by (instance_id) * 1024) or sum(device_memory_used{__$labels__}) by (instance_id)'
    ),
    temperature.metric,
    ...traffic.rates
  ],
  summaryCards: [
    traffic.uptimeCard,
    ...resources.cards,
    temperature.card,
    traffic.incomingCard
  ],
  charts: [
    resources.chart,
    traffic.chart,
    temperature.chart
  ],
  ringPanels: [],
  statusPanels: [],
  details: []
};
