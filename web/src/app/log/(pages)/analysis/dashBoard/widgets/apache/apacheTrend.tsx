import { createCountTrend } from '../countTrend';

const ApacheTrend = createCountTrend({
  minInterval: 1,
  series: (colors) => [
    { name: '总请求数', field: 'total_count', type: 'bar', color: colors.primary },
    { name: '4xx 请求数', field: 'error4xx', type: 'line', color: colors.warning },
    { name: '5xx 请求数', field: 'error5xx', type: 'line', color: colors.danger }
  ]
});

export default ApacheTrend;
