import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import {
  buildDeviceResources,
  buildHardwareState,
  buildTemperaturePanel
} from '../common/snmp/device-panels';
import { memoryUsage } from '../common/snmp/memory-usage';
import { buildDeviceTraffic } from '../common/snmp/traffic';

const traffic = buildDeviceTraffic();
const resources = buildDeviceResources({
  cpu: {
    description: '路由器 CPU 使用率。品牌自适应：直报利用率或各运行实体（路由引擎/FPC）负载均值（Juniper jnxOperatingCPU）。持续偏高说明控制平面过载或路由震荡。',
    query: 'avg(device_cpu_usage{__$labels__}) by (instance_id) or avg(snmp_device_cpu_usage{__$labels__}) by (instance_id)',
    guide: '控制平面 CPU 使用率，逼近 100% 说明处理能力将耗尽。'
  },
  memory: {
    description: '路由器内存使用率（百分比）。品牌自适应：①设备直报利用率（Juniper jnxOperatingBuffer）；②已用/(已用+空闲)（思科内存池）；③(总量-空闲)/总量。',
    query: [
      memoryUsage.deviceAverage,
      memoryUsage.usedOverUsedAndFree,
      memoryUsage.totalMinusFree,
      memoryUsage.snmpAverage,
      memoryUsage.snmpTotalMinusFree
    ].join(' or '),
    guide: '整体内存使用率，持续偏高可能影响转发与路由处理性能。'
  },
  guide: '对比 CPU 与内存使用率，两者持续高位说明路由器负载吃紧。'
});

const temperature = buildTemperaturePanel({
  description: '路由器机箱最高温度（摄氏度）。品牌自适应：仅暴露温度 OID 的型号有值；哨兵语义由 collect_type 契约注入。软件路由（Vyatta）等无硬件传感器显示「--」。异常升高多为风扇故障或散热不良。',
  query: 'max(device_temperature_celsius{__$labels__}) by (instance_id)'
});
const fan = buildHardwareState('device_fan_state', {
  description: '路由器风扇状态（1=正常 / 2=异常）。品牌自适应：仅有风扇状态 OID 的型号有值（华为 AR hwEntityFanState）。折线偏离 1 即散热异常。',
  guide: '风扇状态值随时间变化，1 为正常；折线偏离 1（2 异常）即散热异常。无风扇状态 OID 的型号显示空。'
});
const psu = buildHardwareState('device_psu_state', {
  description: '路由器电源模块状态（1=正常 / 2=异常）。品牌自适应：仅有电源状态 OID 的型号有值（华为 AR hwEntityPwrState，供电/冗余待机归一为正常）。折线偏离 1 即电源冗余缺失或硬件故障。',
  guide: '电源模块状态值随时间变化，1 为正常；折线偏离 1 即电源冗余缺失或硬件故障。无电源状态 OID 的型号显示空。'
});

// 共享路由器仪表盘：覆盖 bk-lite Router 对象下所有品牌 SNMP 插件（首品牌 Juniper MX）。
// 品牌间 CPU/内存指标名一致（device_cpu_usage/device_memory_usage，品牌私有 OID 已在各插件归一），
// 取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const ROUTER_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'router',
  pageTitle: '路由器监控仪表盘',
  objectFallbackName: 'Router',
  instanceType: 'router',
  collectionStatusQuery:
    "count({instance_type='router', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'snmp'],
  metrics: [
    traffic.uptime,
    ...resources.metrics,
    temperature.metric,
    fan.metric,
    psu.metric,
    ...traffic.rates
  ],
  summaryCards: [
    traffic.uptimeCard,
    ...resources.cards,
    temperature.card,
    traffic.incomingCard,
    traffic.outgoingCard
  ],
  charts: [
    resources.chart,
    traffic.chart,
    temperature.chart,
    fan.chart,
    psu.chart
  ],
  ringPanels: [],
  statusPanels: [],
  details: []
};
