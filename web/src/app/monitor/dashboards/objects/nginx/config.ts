import { rawMetric, rateMetric, dashboardMetrics } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const { metrics, series, card, chart } = dashboardMetrics([
  rawMetric('nginx_active', '活跃连接数', {
    description: '当前活跃的客户端连接数。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('nginx_reading', '读取连接数', {
    description: '正在读取请求头的连接数。',
    unit: 'counts',
    color: '#27c274'
  }),
  rawMetric('nginx_writing', '写入连接数', {
    description: '正在写入响应的连接数。',
    unit: 'counts',
    color: '#ff8a1f'
  }),
  rawMetric('nginx_waiting', '等待连接数', {
    description: '空闲等待请求的连接数。',
    unit: 'counts',
    color: '#8a5cff'
  }),
  rateMetric('nginx_requests_rate', '请求速率', {
    description: 'Nginx 处理请求的速率。',
    unit: 'cps',
    color: '#27c274'
  }),
  rateMetric('nginx_accepts_rate', '连接接受速率', {
    description: 'Nginx 接受新连接的速率。',
    unit: 'cps',
    color: '#13c2c2'
  }),
  rateMetric('nginx_handled_rate', '连接处理速率', {
    description: 'Nginx 处理连接的速率。',
    unit: 'cps',
    color: '#597ef7'
  }),
  {
    name: 'nginx_busy_connection_ratio',
    display_name: '繁忙连接占比',
    description: '读取和写入中的连接占活跃连接的比例。',
    unit: 'percent',
    query: 'clamp_max(100 * (nginx_reading{__$labels__} + nginx_writing{__$labels__}) / clamp_min(nginx_active{__$labels__}, 1), 100)',
    color: '#ff8a1f'
  },
  {
    name: 'nginx_waiting_connection_ratio',
    display_name: '等待连接占比',
    description: '等待连接占活跃连接的比例。',
    unit: 'percent',
    query: 'clamp_max(100 * nginx_waiting{__$labels__} / clamp_min(nginx_active{__$labels__}, 1), 100)',
    color: '#8a5cff'
  },
  {
    name: 'nginx_handled_accept_ratio',
    display_name: '连接处理完成率',
    description: '连接处理速率相对接受速率的比例。',
    unit: 'percent',
    query: '100 * rate(nginx_handled{__$labels__}[__$window__]) / clamp_min(rate(nginx_accepts{__$labels__}[__$window__]), 1e-6)',
    color: '#27c274'
  }
]);

export const NGINX_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'nginx',
  pageTitle: 'Nginx 监控仪表盘',
  objectFallbackName: 'Nginx',
  instanceType: 'nginx',
  collectionStatusQuery: "count({instance_type='nginx', collect_type='middleware', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'middleware'],
  metrics,
  summaryCards: [
    card('nginx_active', {
      unit: false,
      icon: 'node',
      guide: [{ label: '活跃连接', detail: '当前活跃客户端连接数；持续升高时结合繁忙占比判断是否接近处理上限。' }],
      footer: [{ label: '等待连接', metric: 'nginx_waiting', unit: 'counts' }]
    }),
    card('nginx_requests_rate', {
      unit: false,
      icon: 'thunder',
      guide: '每秒处理请求数；骤降常伴随上游故障或入口限流，需对照错误日志与上游健康。',
      footer: [{ label: '处理连接', metric: 'nginx_handled_rate', unit: 'cps' }]
    }),
    card('nginx_busy_connection_ratio', {
      unit: false,
      icon: 'api',
      guide: [{ label: '繁忙连接', detail: '读/写连接占活跃连接比例；持续偏高说明处理能力吃紧，应扩 worker 或限流。' }],
      footer: [{ label: '等待占比', metric: 'nginx_waiting_connection_ratio', unit: 'percent' }]
    }),
    card('nginx_handled_accept_ratio', {
      unit: false,
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'up',
      guide: [{ label: '处理完成率', detail: '处理速率/接受速率；明显低于 100% 表示连接被丢弃，优先查 worker 饱和与 backlog。' }],
      footer: [{ label: '接受速率', metric: 'nginx_accepts_rate', unit: 'cps' }]
    }),
  ],
  charts: [
    chart({
      title: '连接状态趋势',
      subtitle: '连接状态变化',
      guide: [{ label: '连接状态', detail: '活跃/读取/写入/等待连接的时间变化；等待长期高于读写属 keepalive 常态，读写持续抬升才代表处理压力。' }],
      series: [
        series('nginx_active', '活跃连接'),
        series('nginx_reading', '读取连接'),
        series('nginx_writing', '写入连接'),
        series('nginx_waiting', '等待连接')
      ]
    }),
    chart({
      title: '连接接受/处理速率',
      subtitle: '接受 vs 处理（差值即被丢弃的连接）',
      guide: [{ label: '吞吐速率', detail: '连接接受速率与连接处理速率的对比，两线分叉（处理 < 接受）即有连接被丢弃。请求速率见上方 KPI 卡。' }],
      series: [
        series('nginx_accepts_rate', '接受速率'),
        { metric: 'nginx_handled_rate', label: '处理速率', color: '#8a5cff', unit: 'cps' }
      ]
    }),
    chart({
      title: '连接占比趋势',
      subtitle: '繁忙与等待占比',
      guide: [{ label: '连接占比', detail: '对比繁忙连接与等待连接的占比变化，识别负载结构是否出现偏移。' }],
      series: [
        series('nginx_busy_connection_ratio', '繁忙占比'),
        series('nginx_waiting_connection_ratio', '等待占比')
      ]
    })
  ],
  ringPanels: [
    {
      title: '连接状态分布',
      subtitle: '读取、写入与等待',
      centerMetric: 'nginx_active',
      centerCaption: '活跃连接',
      centerUnit: 'counts',
      guide: [{ label: '连接状态', detail: '按读取、写入、等待状态拆分当前连接结构。' }],
      segments: [
        { label: '读取连接', metric: 'nginx_reading', color: '#27c274', unit: 'counts' },
        { label: '写入连接', metric: 'nginx_writing', color: '#ff8a1f', unit: 'counts' },
        { label: '等待连接', metric: 'nginx_waiting', color: '#8a5cff', unit: 'counts' }
      ]
    }
  ],
  barPanels: [],
  details: []
};
