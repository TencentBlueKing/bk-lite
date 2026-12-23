import { metricObject, groupByFields, metricTiles, loadGauge } from '../../metricDisplay';

export const useHostConfig = () => metricObject('os', groupByFields('instance_id'), [
  { indexId: 'env.procs', displayType: 'single', width: '15%' },
  loadGauge('load1', '1m'),
  { indexId: 'disk_used_percent', displayType: 'lineChart', width: '15%', displayDimension: ['device'], sortIndex: 6 },
  { indexId: 'disk.used', displayType: 'table', width: '48%', displayDimension: ['Device', 'Value'] },
  { indexId: 'cpu_usage_total', displayType: 'lineChart', width: '32%', displayDimension: ['cpu'] },
  ...metricTiles(
    { displayType: 'lineChart', width: '32%', displayDimension: ['device'] },
    'disk.is_use',
    'mem_used_percent',
    'io.util',
    'net.speed_sent',
    'net.speed_recv'
  )
], {
  Host: 'host',
  'Host Remote': 'http',
  'Host AIX Remote': 'http',
  'Host FreeBSD Remote': 'http',
  'Host HP-UX Remote': 'http',
  'Host Solaris Remote': 'http'
});
