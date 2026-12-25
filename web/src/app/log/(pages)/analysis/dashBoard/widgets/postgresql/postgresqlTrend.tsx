import { createCountTrend } from '../countTrend';

const PostgresqlTrend = createCountTrend({
  minInterval: 1,
  series: (colors) => [
    { name: '总日志数', field: 'total_count', type: 'bar', color: colors.primary, yAxisIndex: 0 },
    { name: 'Error / Fatal', field: 'error_count', type: 'line', color: colors.danger, yAxisIndex: 1 },
    { name: '慢 SQL', field: 'slow_count', type: 'line', color: colors.warning, yAxisIndex: 1 },
    { name: '客户端活跃数', field: 'client_count', type: 'line', color: colors.series[1], yAxisIndex: 1 }
  ]
});

export default PostgresqlTrend;
