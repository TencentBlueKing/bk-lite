import { probePalette, probeResultRates } from '../common/probe-metrics';
import { dashboardMetrics, display, formulaMetric, higherIsBetter, lowerIsBetter, metricGuide, telegrafDashboard } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const resultRate = probeResultRates('net_response_result_code');

const { metrics, field, series, card, chart } = dashboardMetrics([
  formulaMetric('tcp_response_time_avg', '平均响应时间',
    display('ms', probePalette.blue, 'TCP 建连的平均往返耗时（毫秒）。'),
    'avg(net_response_response_time{__$labels__}) * 1000'
  ),
  formulaMetric('tcp_response_time_min', '最小响应时间',
    display('ms', probePalette.cyan, 'TCP 建连的最小往返耗时（毫秒）。'),
    'min(net_response_response_time{__$labels__}) * 1000'
  ),
  formulaMetric('tcp_response_time_max', '最大响应时间',
    display('ms', probePalette.indigo, 'TCP 建连的最大往返耗时（毫秒）。'),
    'max(net_response_response_time{__$labels__}) * 1000'
  ),
  resultRate(0, 'tcp_success_rate', '连通成功率', probePalette.emerald, '结果码为 0（成功）的探测占比。'),
  formulaMetric('tcp_failure_rate', '探测失败率',
    display('percent', probePalette.rose, '结果码非 0 的探测占比。'),
    'avg(net_response_result_code{__$labels__} != bool 0) * 100'
  ),
  resultRate(0, 'tcp_result_success_rate', '成功占比', probePalette.emerald, '结果码为成功的探测占比。'),
  resultRate(1, 'tcp_result_timeout_rate', '超时占比', probePalette.rose, '结果码为超时的探测占比。'),
  resultRate(2, 'tcp_result_conn_fail_rate', '连接失败占比', probePalette.crimson, '结果码为连接失败的探测占比。'),
  resultRate(3, 'tcp_result_read_fail_rate', '读取失败占比', probePalette.orange, '结果码为读取失败的探测占比。'),
  resultRate(4, 'tcp_result_mismatch_rate', '返回不匹配占比', probePalette.amber, '结果码为返回不匹配的探测占比。')
]);

export const TCP_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  ...telegrafDashboard('tcp', 'TCP', 'tcp'),
  metrics,
  // Layer0 + A 连通成功率 + B 平均响应；最大响应/结果码进副文案与环图，不另占主卡
  summaryCards: [
    card('tcp_success_rate', {
      icon: 'health',
      ...higherIsBetter,
      guide: '结果码为 0 的探测占比，反映 TCP 端口整体可达性。失败形态看「结果码分布」。',
      footer: [field('tcp_failure_rate', '失败占比')]
    }),
    card('tcp_response_time_avg', {
      icon: 'clock',
      ...lowerIsBetter,
      guide: 'TCP 建连平均耗时；峰值见副文案与趋势图，不再单独占主卡。',
      footer: [
        field('tcp_response_time_max'),
        field('tcp_response_time_min')
      ]
    })
  ],
  charts: [
    chart('连通成功率趋势', '端口可达性',
      '下跌时优先查端口监听、防火墙与对端进程；对照结果码分布。',
      series('tcp_success_rate')
    ),
    chart('响应时间趋势', '平均与最大',
      '对比平均与最大建连耗时，判断整体变慢还是尖刺。',
      series('tcp_response_time_avg'),
      series('tcp_response_time_max')
    )
  ],
  ringPanels: [
    {
      title: '结果码分布',
      subtitle: '失败形态归因',
      guide: metricGuide('结果码分布', '按 Telegraf net_response result_code：成功、超时、连接失败、读取失败、返回不匹配。用于定位失败形态。'),
      centerMetric: 'tcp_success_rate',
      centerCaption: '连通成功率',
      centerUnit: 'percent',
      emptyWhenAllZero: true,
      emptyDescription: '当前窗口无 TCP 探测结果码样本',
      segments: [
        { label: '成功', metric: 'tcp_result_success_rate', color: probePalette.emerald, unit: 'percent' },
        { label: '超时', metric: 'tcp_result_timeout_rate', color: probePalette.rose, unit: 'percent' },
        { label: '连接失败', metric: 'tcp_result_conn_fail_rate', color: probePalette.crimson, unit: 'percent' },
        { label: '读取失败', metric: 'tcp_result_read_fail_rate', color: probePalette.orange, unit: 'percent' },
        { label: '返回不匹配', metric: 'tcp_result_mismatch_rate', color: probePalette.amber, unit: 'percent' }
      ]
    }
  ],
  barPanels: [],
  details: []
};
