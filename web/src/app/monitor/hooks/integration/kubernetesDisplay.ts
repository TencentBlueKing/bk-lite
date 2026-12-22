import { loadGauge, metricDisplay } from './metricDisplay';

export const clusterDisplay = (clusterMetric: string) => metricDisplay([
  { indexId: 'cluster_pod_count', displayType: 'single', width: '15%' },
  { indexId: 'cluster_node_count', displayType: 'single', width: '15%' },
  { indexId: clusterMetric, displayType: 'lineChart', width: '32%' }
]);

export const nodeDisplay = () => metricDisplay([
  { indexId: 'node_status_condition', displayType: 'single', width: '15%' },
  loadGauge('node_cpu_load1', '1m'),
  loadGauge('node_cpu_load5', '5m'),
  { indexId: 'node_cpu_utilization', displayType: 'lineChart', width: '32%' },
  { indexId: 'node_app_memory_utilization', displayType: 'lineChart', width: '32%' },
  { indexId: 'node_io_current', displayType: 'lineChart', width: '32%' },
  { indexId: 'node_network_receive', displayType: 'lineChart', width: '32%' },
  { indexId: 'node_network_transmit', displayType: 'lineChart', width: '32%' }
]);

export const podDisplay = () => metricDisplay([
  { indexId: 'pod_status', displayType: 'single', width: '15%' },
  { indexId: 'pod_cpu_utilization', displayType: 'lineChart', width: '32%' },
  { indexId: 'pod_memory_utilization', displayType: 'lineChart', width: '32%' },
  { indexId: 'pod_io_writes', displayType: 'lineChart', width: '32%' },
  { indexId: 'pod_io_read', displayType: 'lineChart', width: '32%' }
]);
