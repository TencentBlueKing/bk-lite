import { metricObject, metricTiles } from '../../metricDisplay';

export const useInfluxDBConfig = () => metricObject('influxdb', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'influxdb_database_numSeries',
    'influxdb_httpd_writeReq_rate'
  ),
  ...metricTiles(
    { displayType: 'lineChart', width: '32%' },
    'influxdb_httpd_pointsWrittenFail_rate',
    'influxdb_runtime_HeapAlloc'
  )
], { InfluxDB: 'database' });
