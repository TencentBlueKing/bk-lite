import { metricDisplay } from '../../metricDisplay';

export const useInfluxDBConfig = () => {
  return {
    instance_type: 'influxdb',
    dashboardDisplay: metricDisplay([
      { indexId: 'influxdb_database_numSeries', displayType: 'single', width: '15%' },
      { indexId: 'influxdb_httpd_writeReq_rate', displayType: 'single', width: '15%' },
      { indexId: 'influxdb_httpd_pointsWrittenFail_rate', displayType: 'lineChart', width: '32%' },
      { indexId: 'influxdb_runtime_HeapAlloc', displayType: 'lineChart', width: '32%' }
    ]),
    groupIds: {},
    collectTypes: {
      InfluxDB: 'database',
    },
  };
};
