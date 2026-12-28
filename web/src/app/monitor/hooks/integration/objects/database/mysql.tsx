import { metricObject, metricTiles } from '../../metricDisplay';

export const useMysqlConfig = () => metricObject('mysql', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'mysql_connection_utilization',
    'mysql_queries_rate',
    'mysql_slow_queries_rate',
    'mysql_buffer_pool_hit_ratio'
  ),
  ...metricTiles(
    { displayType: 'lineChart', width: '48%', height: '260px' },
    'mysql_threads_connected',
    'mysql_threads_running',
    'mysql_queries_rate',
    'mysql_bytes_sent_rate'
  )
], { 'Mysql-Exporter': 'exporter', Mysql: 'database' });
