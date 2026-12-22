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
    description: '负载均衡主机 CPU 使用率。品牌自适应：直报利用率（F5 sysGlobalHostCpuUsageRatio5s）或各核负载均值。持续偏高说明流量处理负载吃紧。',
    query: 'avg(device_cpu_usage{__$labels__}) by (instance_id) or avg(snmp_device_cpu_usage{__$labels__}) by (instance_id)',
    guide: '主机 CPU 使用率，逼近 100% 说明处理能力将耗尽。'
  },
  memory: {
    description: '负载均衡主机内存使用率（百分比）。品牌自适应：①设备直报利用率；②已用/总量（F5）。',
    query: [
      memoryUsage.deviceAverage,
      memoryUsage.usedOverTotal,
      memoryUsage.snmpUsedOverTotal,
      memoryUsage.totalMinusFree
    ].join(' or '),
    guide: '主机内存使用率，持续偏高可能影响连接处理性能。',
    footer: [{ label: '已用', metric: 'device_memory_used', unit: 'bytes' }]
  },
  guide: '对比 CPU 与内存使用率，两者持续高位说明负载均衡负载吃紧。'
});

const temperature = buildTemperaturePanel({
  description: '负载均衡机箱最高温度（摄氏度）。品牌自适应：物理设备有值（F5 走 F5-BIGIP-SYSTEM sysChassisTempTemperature 专用温度表）；哨兵语义由 collect_type 契约注入；虚拟版（F5 VE，无物理机箱）显示「--」。异常升高多为风扇故障或散热不良。',
  query: 'max(device_temperature_celsius{__$labels__}) by (instance_id)'
});
const fan = buildHardwareState('device_fan_state', {
  description: '负载均衡风扇状态（1=正常 / 2=异常）。品牌自适应：物理设备有值（F5 sysChassisFanStatus；good→1，其余→2）。折线偏离 1 即散热异常。虚拟版显示「--」。',
  guide: '风扇状态值随时间变化，1 为正常；折线偏离 1（2 异常）即散热异常。虚拟版/无风扇 OID 显示空。'
});
const psu = buildHardwareState('device_psu_state', {
  description: '负载均衡电源模块状态（1=正常 / 2=异常）。品牌自适应：物理设备有值（F5 sysChassisPowerSupplyStatus）。折线偏离 1 即电源冗余缺失或硬件故障。虚拟版显示「--」。',
  guide: '电源模块状态值随时间变化，1 为正常；折线偏离 1 即电源冗余缺失或硬件故障。虚拟版显示空。'
});

// 共享负载均衡仪表盘：覆盖 bk-lite Loadbalance 对象下所有品牌 SNMP 插件（首品牌 F5 BIG-IP）。
// 品牌间连接/内存指标名可能不同，用 PromQL `or` 回退链做品牌自适应；取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const LOADBALANCE_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'loadbalance',
  pageTitle: '负载均衡监控仪表盘',
  objectFallbackName: 'Loadbalance',
  instanceType: 'loadbalance',
  collectionStatusQuery:
    "count({instance_type='loadbalance', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'snmp'],
  metrics: [
    traffic.uptime,
    ...resources.metrics,
    {
      name: 'device_memory_used',
      display_name: '内存已用',
      description: '负载均衡设备各内存池当前已使用的字节数之和（F5 走 sysStatMemoryUsed）。物理/虚拟版均有值。',
      unit: 'bytes',
      query:
        'sum(device_memory_used{__$labels__}) by (instance_id) or sum(snmp_device_memory_used{__$labels__}) by (instance_id)',
      color: '#ff8a1f'
    },
    {
      name: 'lb_connections',
      display_name: '当前连接',
      description:
        '负载均衡当前客户端连接数。品牌自适应回退：当前客户端连接（F5 sysStatClientCurConns）。反映负载与连接表压力。',
      unit: 'counts',
      query:
        'lb_current_connections{__$labels__} or snmp_lb_current_connections{__$labels__}',
      color: '#13c2c2'
    },
    temperature.metric,
    fan.metric,
    psu.metric,
    ...traffic.rates
  ],
  summaryCards: [
    traffic.uptimeCard,
    ...resources.cards,
    {
      title: '当前连接',
      metric: 'lb_connections',
      unit: 'counts',
      color: '#13c2c2',
      icon: 'api',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [{ label: '当前连接', detail: '当前客户端连接数，快速攀升可能是连接突增或容量逼近上限。' }]
    },
    temperature.card,
    traffic.incomingCard
  ],
  charts: [
    resources.chart,
    traffic.chart,
    {
      title: '当前连接趋势',
      subtitle: '客户端连接数',
      metric: 'lb_connections',
      guide: [{ label: '当前连接', detail: '当前客户端连接数随时间变化，突增提示连接洪泛或异常流量。' }],
      series: [
        { metric: 'lb_connections', label: '当前连接', color: '#13c2c2', unit: 'counts' }
      ]
    },
    temperature.chart,
    fan.chart,
    psu.chart
  ],
  ringPanels: [],
  statusPanels: [],
  details: []
};
