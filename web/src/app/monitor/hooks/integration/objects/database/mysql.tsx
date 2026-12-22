import { metricDisplay } from '../../metricDisplay';

export const useMysqlConfig = () => {
  return {
    instance_type: 'mysql',
    dashboardDisplay: metricDisplay([
      { indexId: 'mysql_connection_utilization', displayType: 'single', width: '15%' },
      { indexId: 'mysql_queries_rate', displayType: 'single', width: '15%' },
      { indexId: 'mysql_slow_queries_rate', displayType: 'single', width: '15%' },
      { indexId: 'mysql_buffer_pool_hit_ratio', displayType: 'single', width: '15%' },
      { indexId: 'mysql_threads_connected', displayType: 'lineChart', width: '48%', height: '260px' },
      { indexId: 'mysql_threads_running', displayType: 'lineChart', width: '48%', height: '260px' },
      { indexId: 'mysql_queries_rate', displayType: 'lineChart', width: '48%', height: '260px' },
      { indexId: 'mysql_bytes_sent_rate', displayType: 'lineChart', width: '48%', height: '260px' }
    ]),
    groupIds: {},
    collectTypes: {
      'Mysql-Exporter': 'exporter',
      Mysql: 'database'
    }
  };
};
