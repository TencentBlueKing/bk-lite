import { interfaceTable, metricTiles } from '../../metricDisplay';

export const deviceStatus = () => metricTiles(
  { displayType: 'single', width: '24%' },
  'device_cpu_usage',
  'device_memory_usage',
  'device_total_incoming_traffic',
  'device_total_outgoing_traffic'
);

export const statusWithInterfaces = (counters: 'detailed' | 'highCapacity') => [
  ...deviceStatus(),
  { indexId: 'snmp_uptime', displayType: 'lineChart', width: '100%' } as const,
  interfaceTable(counters)
];

export const trafficWithInterfaces = () => [
  { indexId: 'snmp_uptime', displayType: 'lineChart', width: '40%' } as const,
  ...metricTiles({ displayType: 'lineChart', width: '30%' }, 'device_total_incoming_traffic', 'device_total_outgoing_traffic'),
  interfaceTable('traffic')
];
