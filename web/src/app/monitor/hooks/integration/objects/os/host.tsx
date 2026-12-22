import { metricDisplay, loadGauge } from '../../metricDisplay';

export const useHostConfig = () => {
  return {
    instance_type: 'os',
    dashboardDisplay: metricDisplay([
      { indexId: 'env.procs', displayType: 'single', width: '15%' },
      loadGauge('load1', '1m'),
      { indexId: 'disk_used_percent', displayType: 'lineChart', width: '15%', displayDimension: ['device'], sortIndex: 6 },
      { indexId: 'disk.used', displayType: 'table', width: '48%', displayDimension: ['Device', 'Value'] },
      { indexId: 'cpu_usage_total', displayType: 'lineChart', width: '32%', displayDimension: ['cpu'] },
      { indexId: 'disk.is_use', displayType: 'lineChart', width: '32%', displayDimension: ['device'] },
      { indexId: 'mem_used_percent', displayType: 'lineChart', width: '32%', displayDimension: ['device'] },
      { indexId: 'io.util', displayType: 'lineChart', width: '32%', displayDimension: ['device'] },
      { indexId: 'net.speed_sent', displayType: 'lineChart', width: '32%', displayDimension: ['device'] },
      { indexId: 'net.speed_recv', displayType: 'lineChart', width: '32%', displayDimension: ['device'] }
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id'],
    },
    collectTypes: {
      Host: 'host',
      'Host Remote': 'http',
      'Host AIX Remote': 'http',
      'Host FreeBSD Remote': 'http',
      'Host HP-UX Remote': 'http',
      'Host Solaris Remote': 'http',
    },
  };
};
