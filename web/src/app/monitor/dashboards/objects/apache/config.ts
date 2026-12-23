import { rawMetric, rateMetric, dashboardMetrics } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const { metrics, series, card, chart } = dashboardMetrics([
  rawMetric('apache_ServerUptimeSeconds', '运行时长', {
    description: 'Apache 实例自上次启动后的持续运行时间(秒)。',
    unit: 's',
    color: '#597ef7'
  }),
  rawMetric('apache_ReqPerSec', '请求处理速率', {
    description: 'Apache 每秒处理请求数量。',
    unit: 'cps',
    color: '#2f6bff'
  }),
  rawMetric('apache_BytesPerSec', '数据传输速率', {
    description: 'Apache 每秒传输数据量。',
    unit: 'kibyteps',
    color: '#13c2c2'
  }),
  rawMetric('apache_BusyWorkers', '忙碌 Worker', {
    description: '当前正在处理请求的 Apache Worker 数量。',
    unit: 'counts',
    color: '#ff8a1f'
  }),
  rawMetric('apache_IdleWorkers', '空闲 Worker', {
    description: '当前空闲可接收请求的 Apache Worker 数量。',
    unit: 'counts',
    color: '#27c274'
  }),
  {
    name: 'apache_worker_saturation_pct',
    display_name: 'Worker 饱和度',
    description: '忙碌 Worker 占总 Worker 的比例，反映请求处理容量的使用程度。',
    unit: 'percent',
    query: '100 * (apache_BusyWorkers{__$labels__} / clamp_min(apache_BusyWorkers{__$labels__} + apache_IdleWorkers{__$labels__}, 1))',
    color: '#ff8a1f'
  },
  rawMetric('apache_Load1', '1 分钟负载', {
    description: '系统 1 分钟平均负载。',
    unit: 'none',
    color: '#2f6bff'
  }),
  rawMetric('apache_Load5', '5 分钟负载', {
    description: '系统 5 分钟平均负载。',
    unit: 'none',
    color: '#13c2c2'
  }),
  rawMetric('apache_Load15', '15 分钟负载', {
    description: '系统 15 分钟平均负载。',
    unit: 'none',
    color: '#9aa9bf'
  }),
  rateMetric('apache_TotalAccesses_rate', '请求变化速率', {
    description: 'Apache 总访问次数变化速率。',
    unit: 'cps',
    color: '#27c274'
  }),
  rawMetric('apache_scboard_open', 'Open 连接', {
    description: 'Apache scoreboard 中 open 状态连接数量。',
    unit: 'counts',
    color: '#9aa9bf'
  }),
  rawMetric('apache_scboard_waiting', 'Waiting 连接', {
    description: 'Apache scoreboard 中 waiting 状态连接数量。',
    unit: 'counts',
    color: '#27c274'
  }),
  rawMetric('apache_scboard_reading', 'Reading 连接', {
    description: 'Apache scoreboard 中 reading 状态连接数量。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('apache_scboard_sending', 'Sending 连接', {
    description: 'Apache scoreboard 中 sending 状态连接数量。',
    unit: 'counts',
    color: '#d48806'
  }),
  rateMetric('apache_scboard_open_rate', 'Open 连接变化速率', {
    description: 'Apache scoreboard open 状态连接变化速率。',
    unit: 'cps',
    color: '#9aa9bf'
  }),
  rawMetric('apache_CacheCurrentEntries', '缓存当前条目', {
    description: 'Apache 当前缓存条目数量。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('apache_ParentServerConfigGeneration', '配置重载次数', {
    description: 'Apache 父进程配置重载次数，每次 reload 递增。突增通常对应变更事件或故障重启。',
    unit: 'counts',
    color: '#faad14'
  })
]);

export const APACHE_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'apache',
  pageTitle: 'Apache 监控仪表盘',
  objectFallbackName: 'Apache',
  instanceType: 'apache',
  collectionStatusQuery: "count({instance_type='apache', collect_type='middleware', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'middleware'],
  metrics,
  summaryCards: [
    {
      title: '运行时长',
      metric: 'apache_ServerUptimeSeconds',
      unit: 's',
      formatter: 'duration',
      isUptimeCard: true,
      icon: 'clock',
      color: '#597ef7',
      guide: [{ label: '运行时长', detail: '实例自上次启动后的持续运行时间；期间发生重启会重新计时。' }],
      footer: [{ label: '启动', metric: 'apache_ServerUptimeSeconds', formatter: 'startedAt' }]
    },
    card('apache_ReqPerSec', {
      unit: false,
      icon: 'thunder',
      guide: [{ label: '请求速率', detail: 'Apache 每秒处理请求数量，反映实时吞吐。' }],
      footer: [{ label: '访问变化', metric: 'apache_TotalAccesses_rate', unit: 'cps' }]
    }),
    card('apache_BytesPerSec', {
      unit: false,
      icon: 'api',
      guide: [{ label: '传输速率', detail: 'Apache 每秒传输数据量，反映网络输出压力。' }],
      footer: [{ label: '忙碌 Worker', metric: 'apache_BusyWorkers', unit: 'counts' }]
    }),
    card('apache_worker_saturation_pct', {
      icon: 'node',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '忙碌 Worker 占总 Worker 比例。逼近 100% 说明处理容量即将耗尽，新请求将排队等待。',
      footer: [{ label: '空闲 Worker', metric: 'apache_IdleWorkers', unit: 'counts' }]
    }),
    card('apache_TotalAccesses_rate', {
      icon: 'thunder',
      guide: 'Apache 总访问次数的每秒变化速率，反映请求增长趋势。'
    })
  ],
  charts: [
    chart({
      title: '请求速率趋势',
      subtitle: '请求处理速率',
      guide: [{ label: '请求速率', detail: '请求处理速率（req/s）。' }],
      series: [
        series('apache_ReqPerSec')
      ]
    }),
    chart({
      title: '传输速率趋势',
      subtitle: '数据传输速率',
      guide: [
        {
          label: '传输速率',
          detail: '字节传输速率；与请求速率分开展示。流量飙升而请求平稳可能有大文件传输。'
        }
      ],
      series: [
        series('apache_BytesPerSec')
      ]
    }),
    chart({
      title: 'Worker 状态趋势',
      subtitle: '忙碌、空闲',
      guide: [{ label: 'Worker 状态', detail: '对比忙碌和空闲 Worker 数量，识别处理容量是否紧张。' }],
      series: [
        series('apache_BusyWorkers'),
        series('apache_IdleWorkers')
      ]
    }),
    chart({
      title: 'Scoreboard 状态趋势',
      subtitle: '连接状态变化',
      guide: [{ label: '连接槽位', detail: '空闲槽位/等待/读取/发送状态变化；发送与读取持续升高表示处理压力增大。' }],
      series: [
        { metric: 'apache_scboard_open', label: '空闲槽位', color: '#8a5cff', unit: 'counts' },
        series('apache_scboard_waiting', '等待连接'),
        series('apache_scboard_reading', '读取请求'),
        { metric: 'apache_scboard_sending', label: '发送响应', color: '#ff8a1f', unit: 'counts' }
      ]
    }),
    chart({
      title: '系统负载趋势',
      subtitle: '1、5、15 分钟',
      guide: [
        { label: '系统负载', detail: '对比 1、5、15 分钟平均负载，判断压力是否持续。' },
        { label: '注意', detail: '系统负载含所有进程（非仅 Apache），不能直接等同于 Apache 的 CPU 压力。' }
      ],
      series: [
        series('apache_Load1', '1 分钟'),
        series('apache_Load5', '5 分钟'),
        { metric: 'apache_Load15', label: '15 分钟', color: '#8a5cff', unit: 'none' }
      ]
    })
  ],
  ringPanels: [
    {
      title: 'Worker 使用分布',
      subtitle: '忙碌、空闲',
      centerMetric: 'apache_worker_saturation_pct',
      centerCaption: 'Worker 饱和度',
      centerUnit: 'percent',
      guide: [{ label: 'Worker 分布', detail: '当前忙碌与空闲 Worker 数量分布，中心为饱和度百分比。' }],
      segments: [
        { label: '忙碌 Worker', metric: 'apache_BusyWorkers', color: '#ff8a1f', unit: 'counts' },
        { label: '空闲 Worker', metric: 'apache_IdleWorkers', color: '#27c274', unit: 'counts' }
      ]
    }
  ],
  details: [
    {
      title: '运行细节',
      subtitle: '连接速率 · 缓存 · 配置',
      rows: [
        { label: 'Open 连接变化速率', metric: 'apache_scboard_open_rate', unit: 'cps' },
        { label: '缓存当前条目', metric: 'apache_CacheCurrentEntries', unit: 'counts' },
        { label: '配置重载次数', metric: 'apache_ParentServerConfigGeneration', unit: 'counts' }
      ]
    }
  ]
};
