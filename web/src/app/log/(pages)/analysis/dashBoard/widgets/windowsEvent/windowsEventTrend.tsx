import { createCountTrend } from '../countTrend';

const WindowsEventTrend = createCountTrend({
  series: (colors) => [
    { name: '总事件数', field: 'total_count', type: 'line', color: colors.primary },
    { name: '安全事件数', field: 'security_count', type: 'line', color: colors.danger },
    { name: '错误/警告事件数', field: 'warning_count', type: 'line', color: colors.warning },
    { name: '登录失败数', field: 'login_fail', type: 'line', color: colors.series[5] }
  ]
});

export default WindowsEventTrend;
