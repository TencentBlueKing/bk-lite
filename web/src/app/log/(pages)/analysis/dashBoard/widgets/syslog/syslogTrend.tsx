import { createCountTrend } from '../countTrend';

const SyslogTrend = createCountTrend({
  minInterval: 1,
  series: (colors) => [
    { name: '总日志数（条）', field: 'total_count', type: 'bar', color: colors.primary, yAxisIndex: 0 },
    { name: '高危日志数（条）', field: 'high_count', type: 'line', color: colors.danger, yAxisIndex: 1 }
  ]
});

export default SyslogTrend;
