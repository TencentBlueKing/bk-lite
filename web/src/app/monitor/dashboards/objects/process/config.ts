import { dashboardMetrics, display, formulaMetric, metricGuide, vividPalette } from '../common/metric-config';
import { procstatReading, type ProcstatMetric } from '../common/procstat';
import type { SimpleDashboardConfig, SimpleMetricConfig } from '../common/simple-dashboard-core';
import type { MetricEnumMap } from '../../shared/types';

const PROCESS_ALIVE_ENUM: MetricEnumMap = {
  0: { label: '失活', color: vividPalette.rose },
  1: { label: '存活', color: vividPalette.emerald }
};

const PROCESS_PORT_ALIVE_ENUM: MetricEnumMap = {
  0: { label: '失活', color: vividPalette.rose },
  0.5: { label: '部分失活', color: vividPalette.amber },
  1: { label: '存活', color: vividPalette.emerald }
};

function processMetric(
  name: ProcstatMetric,
  display_name: string,
  { description, color }: Pick<SimpleMetricConfig, 'description' | 'color'>
): SimpleMetricConfig {
  return { name, display_name, description, ...procstatReading(name, 'process'), color };
}

function portAvailability() {
  const successRatio = (selector: string) =>
    `(avg(clamp_max(${selector}, 1) == bool 0) by (instance_id, process_name))`;
  const sources = [
    ...['process', 'windows_wmi', 'net_response'].map((config) =>
      successRatio(`net_response_result_code_value{instance_type="process", collect_type="http", config_type="${config}", __$labels__}`)
    ),
    successRatio('net_response_result_code{instance_type="process", collect_type="host", __$labels__}')
  ];
  const ratio = `((${sources.join(' or ')}) or process_port_alive{instance_type="process", __$labels__})`;
  // 端口部分存活统一显示为 0.5。
  return `((floor(${ratio}) + ceil(${ratio})) / 2)`;
}

const { metrics, field, series, card, chart } = dashboardMetrics([
  processMetric('process_alive', '进程存活', {
    description: '是否至少有一个匹配进程正在上报指标。',
    color: vividPalette.emerald
  }),
  formulaMetric('process_port_alive', '端口存活',
    display('none', vividPalette.amber, '已配置端口的存活状态：1=全部存活，0=全部失活，0.5=部分失活；无系列表示未采集端口。'),
    portAvailability()
  ),
  processMetric('process_cpu_usage', '进程 CPU 使用率', {
    description: '匹配进程的 CPU 使用率合计（按 process_name 聚合）。',
    color: vividPalette.blue
  }),
  processMetric('process_mem_usage', '应用内存使用率', {
    description: '匹配进程相对系统内存的使用率合计（按 process_name 聚合）。',
    color: vividPalette.emerald
  }),
  processMetric('process_memory_rss', '内存 RSS', {
    description: '匹配进程常驻集大小合计（字节）。',
    color: vividPalette.cyan
  }),
  processMetric('process_num_threads', '线程数', {
    description: '匹配进程的线程数合计。',
    color: vividPalette.indigo
  }),
  processMetric('process_num_fds', '打开文件数', {
    description: '匹配进程打开的文件描述符数量合计；可能需要提升权限才能采集。',
    color: vividPalette.orange
  })
]);

export const PROCESS_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'process',
  pageTitle: '进程监控仪表盘',
  objectFallbackName: '进程',
  instanceType: 'process',
  collectionStatusQuery:
    "count({instance_type='process', collect_type=~'host|http', __$labels__}) by (instance_id, process_name)",
  metaItems: ['OS', 'process'],
  metrics,
  summaryCards: [
    card('process_alive', {
      icon: 'health',
      enumMap: PROCESS_ALIVE_ENUM,
      hideTrend: true,
      guide: '至少有一个匹配进程正在上报 procstat 指标时为存活；无数据表示当前窗口未采到该进程。'
    }),
    {
      title: '端口存活',
      metric: 'process_port_alive',
      unit: 'none',
      color: vividPalette.amber,
      icon: 'api',
      enumMap: PROCESS_PORT_ALIVE_ENUM,
      // 端口探测为可选：未配置 ports 时无系列，隐藏卡片，避免误读为「存活」。
      hideWhenNoData: true,
      emptyValue: '未配置',
      hideTrend: true,
      guide: metricGuide('端口存活', '仅在采集配置了 ports 时展示。全部存活 / 部分失活 / 全部失活；未配置端口时不展示本卡片。')
    },
    card('process_cpu_usage', {
      title: 'CPU 使用率',
      icon: 'thunder',
      compare: true,
      guide: metricGuide('进程 CPU', '匹配进程 CPU 使用率合计。持续偏高时对照线程数与主机 CPU，区分单进程打满与主机整体争用。')
    }),
    card('process_mem_usage', {
      icon: 'memory',
      compare: true,
      guide: metricGuide('应用内存', '相对系统内存的进程内存占比合计。可与下方 RSS 趋势对照判断绝对占用与相对压力。'),
      footer: [field('process_memory_rss')]
    }),
    card('process_num_threads', {
      icon: 'node',
      compare: true,
      guide: '匹配进程线程数合计。异常飙升可能伴随 CPU 争用或线程泄漏。',
      footer: [field('process_num_fds')]
    })
  ],
  charts: [
    chart({
      title: '资源使用趋势',
      subtitle: 'CPU 与应用内存',
      guide: metricGuide('资源使用', '对比进程 CPU 使用率与应用内存使用率随时间的变化。'),
      series: [
        series('process_cpu_usage', 'CPU 使用率'),
        series('process_mem_usage')
      ]
    }),
    chart({
      title: '内存 RSS 趋势',
      subtitle: '常驻物理内存',
      lines: [
        { metric: 'process_memory_rss', detail: '进程常驻物理内存合计。持续抬升需关注泄漏或缓存膨胀。' }
      ]
    }),
    chart({
      title: '线程数趋势',
      subtitle: '并发线程规模',
      lines: [
        { metric: 'process_num_threads', detail: '匹配进程线程数合计。异常飙升可能伴随 CPU 争用或线程泄漏。' }
      ]
    }),
    chart({
      title: '打开文件数趋势',
      subtitle: '文件句柄 (FDs)',
      lines: [
        { metric: 'process_num_fds', detail: '打开的文件描述符数量合计。持续逼近 ulimit 时优先排查泄漏；无数据时检查采集权限。' }
      ]
    })
  ],
  ringPanels: [],
  barPanels: [],
  details: []
};
