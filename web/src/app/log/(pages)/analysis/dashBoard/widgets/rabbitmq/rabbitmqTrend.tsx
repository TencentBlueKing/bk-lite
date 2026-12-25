import { createCountTrend, formatCountTick } from '../countTrend';

const RabbitmqTrend = createCountTrend({
  formatTick: (value) => formatCountTick(value).replace('k', 'K'),
  series: (colors) => [
    { name: '总日志数', field: 'total_count', type: 'bar', color: colors.primary, yAxisIndex: 0 },
    { name: 'Error 日志数', field: 'error_count', type: 'line', color: colors.danger, yAxisIndex: 1 },
    { name: 'Warning 日志数', field: 'warning_count', type: 'line', color: colors.warning, yAxisIndex: 1 },
    { name: '关键事件数', field: 'event_count', type: 'line', color: colors.series[5], yAxisIndex: 1 }
  ]
});

export default RabbitmqTrend;
