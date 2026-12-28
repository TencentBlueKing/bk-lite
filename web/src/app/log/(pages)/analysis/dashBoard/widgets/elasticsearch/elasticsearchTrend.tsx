import { createCountTrend } from '../countTrend';

const ElasticsearchTrend = createCountTrend({
  minInterval: 1,
  series: (colors) => [
    { name: '总日志数', field: 'total_count', type: 'line', color: colors.primary, yAxisIndex: 0, width: 2.5 },
    { name: 'Error 日志数', field: 'error_count', type: 'line', color: colors.danger, yAxisIndex: 1 },
    { name: 'Warn 日志数', field: 'warn_count', type: 'line', color: colors.warning, yAxisIndex: 1 },
    { name: '慢日志数', field: 'slow_count', type: 'line', color: colors.series[5], yAxisIndex: 1 }
  ]
});

export default ElasticsearchTrend;
