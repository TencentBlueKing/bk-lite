import { createCountTrend } from '../countTrend';

const KafkaTrend = createCountTrend({
  minInterval: 1,
  series: (colors) => [
    { name: '总日志数', field: 'total_count', type: 'bar', color: colors.primary, yAxisIndex: 0 },
    { name: 'Error / Fatal', field: 'error_count', type: 'line', color: colors.danger, yAxisIndex: 1 },
    { name: 'Warning', field: 'warning_count', type: 'line', color: colors.warning, yAxisIndex: 1 },
    { name: '异常堆栈日志数', field: 'stack_count', type: 'line', color: colors.series[5], yAxisIndex: 1 }
  ]
});

export default KafkaTrend;
