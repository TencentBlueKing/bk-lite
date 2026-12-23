import { dashboardMetrics, display, formulaMetric, palette, rateMetric, rawMetric } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

function queueMetric(...args: Parameters<typeof rawMetric>) {
  const metric = rawMetric(...args);
  return {
    ...metric,
    query: `sum by (queue, vhost) (${metric.query})`,
    dimensions: [{ name: 'queue', description: '队列' }, { name: 'vhost', description: 'vhost' }]
  };
}

const RABBITMQ_RUNNING_ENUM = {
  0: { label: '静止', color: '#ff4d4f' },
  1: { label: '运行中', color: '#27c274' }
};

const { metrics, series, card, chart } = dashboardMetrics([
  // ── KPI (phase 1) ──
  rawMetric('rabbitmq_node_running', '节点运行状态', display('none', palette.green, 'RabbitMQ 节点是否处于运行中状态。')),
  formulaMetric('rabbitmq_node_mem_used_pct', '内存使用率',
    display('percent', palette.orange, '由内存已用量与上限推导的内存使用率（已用 / 上限）。'),
    '100 * (rabbitmq_node_mem_used{__$labels__} / clamp_min(rabbitmq_node_mem_limit{__$labels__}, 1))'
  ),
  formulaMetric('rabbitmq_messages_unacked_pct', '未确认占比',
    display('percent', palette.gold, '由未确认消息数与总消息数推导的未确认占比（未确认 / 总消息）。'),
    '100 * (rabbitmq_overview_messages_unacked{__$labels__} / clamp_min(rabbitmq_overview_messages{__$labels__}, 1))'
  ),
  rawMetric('rabbitmq_overview_messages_ready', 'Ready 消息',
    display('counts', palette.orange, '等待消费的 ready 消息数量，持续升高表示消费压力。')
  ),
  rateMetric('rabbitmq_overview_messages_published_rate', '消息发布速率',
    display('cps', palette.green, 'RabbitMQ 消息发布速率，反映生产侧写入压力。')
  ),
  rateMetric('rabbitmq_overview_messages_delivered_rate', '消息投递速率', display('cps', palette.teal, '消息投递速率。')),
  rateMetric('rabbitmq_overview_messages_acked_rate', '消息确认速率', display('cps', palette.violet, '消息确认速率。')),
  // ── Diagnostics (phase 2) ──
  formulaMetric('rabbitmq_node_uptime', '节点运行时长',
    display('s', palette.green, 'RabbitMQ 节点自启动以来的运行时长。'),
    'rabbitmq_node_uptime{__$labels__} / 1000'
  ),
  rawMetric('rabbitmq_node_mem_used', '节点内存已用', display('bytes', palette.violet, 'RabbitMQ 节点当前内存使用量。')),
  rawMetric('rabbitmq_node_mem_limit', '节点内存上限', display('bytes', palette.gray, 'RabbitMQ 节点内存限制。')),
  formulaMetric('rabbitmq_node_mem_free', '节点内存剩余',
    display('bytes', '#e8f0fe', '由内存上限与已用量推导出的剩余内存。'),
    'clamp_min(rabbitmq_node_mem_limit{__$labels__} - rabbitmq_node_mem_used{__$labels__}, 0)'
  ),
  rawMetric('rabbitmq_node_disk_free', '磁盘剩余空间', display('bytes', palette.green, 'RabbitMQ 节点磁盘剩余空间。')),
  rawMetric('rabbitmq_overview_messages', '总消息数', display('counts', palette.blue, 'RabbitMQ 当前总消息数量。')),
  rawMetric('rabbitmq_overview_messages_unacked', '未确认消息', display('counts', palette.gold, '已投递但尚未确认的消息数量。')),
  rawMetric('rabbitmq_overview_connections', '连接数', display('counts', palette.blue, 'RabbitMQ 当前活跃客户端连接数。')),
  rawMetric('rabbitmq_overview_channels', '通道数', display('counts', palette.teal, 'RabbitMQ 当前打开通道数。')),
  rawMetric('rabbitmq_overview_consumers', '消费者数', display('counts', palette.green, 'RabbitMQ 当前活跃消费者数量。')),
  rawMetric('rabbitmq_overview_queues', '队列数', display('counts', palette.violet, 'RabbitMQ 当前定义队列数量。')),
  rawMetric('rabbitmq_node_run_queue', '运行队列', display('counts', palette.orange, 'Erlang 运行队列长度，反映节点 CPU 处理压力。')),
  rateMetric('rabbitmq_node_mnesia_disk_tx_count_rate', 'Mnesia 磁盘事务速率',
    display('cps', palette.teal, 'RabbitMQ Mnesia 数据库磁盘事务速率。')
  ),
  rawMetric('rabbitmq_node_fd_used', '文件描述符使用数', display('counts', palette.blue, 'RabbitMQ 节点当前使用文件描述符数量。')),
  rawMetric('rabbitmq_node_sockets_used', 'Socket 使用数', display('counts', palette.teal, 'RabbitMQ 节点当前使用 Socket 数量。')),
  rawMetric('rabbitmq_node_proc_used', '进程使用数', display('counts', palette.violet, 'RabbitMQ 节点当前 Erlang 进程使用数量。')),
  queueMetric('rabbitmq_queue_messages', '队列深度', {
    description: '按队列统计的消息总数。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  queueMetric('rabbitmq_queue_messages_ready', '队列就绪', {
    description: '按队列统计的就绪消息。',
    unit: 'counts',
    color: '#ff8a1f'
  }),
  queueMetric('rabbitmq_queue_messages_unack', '队列未确认', {
    description: '按队列统计的未确认消息。',
    unit: 'counts',
    color: '#faad14'
  }),
  queueMetric('rabbitmq_queue_consumers', '队列消费者', {
    description: '按队列统计的消费者数。',
    unit: 'counts',
    color: '#27c274'
  })
]);

export const RABBITMQ_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'rabbitmq',
  pageTitle: 'RabbitMQ 监控仪表盘',
  objectFallbackName: 'RabbitMQ',
  instanceType: 'rabbitmq',
  collectionStatusQuery: "count({instance_type='rabbitmq', collect_type='middleware', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'middleware'],
  metrics,
  summaryCards: [
    {
      title: '运行时长',
      metric: 'rabbitmq_node_uptime',
      unit: 's',
      formatter: 'duration',
      isUptimeCard: true,
      icon: 'clock',
      color: '#597ef7',
      guide: [{ label: '运行时长', detail: '实例自上次启动后的持续运行时间;期间发生重启会重新计时。' }],
      footer: [{ label: '启动', metric: 'rabbitmq_node_uptime', formatter: 'startedAt' }]
    },
    card('rabbitmq_node_running', {
      title: '节点健康',
      unit: false,
      icon: 'health',
      enumMap: RABBITMQ_RUNNING_ENUM,
      guide: 'RabbitMQ 节点是否运行中。先确认节点存活，再看下游容量与积压指标。',
      footer: [
        { label: '内存使用率', metric: 'rabbitmq_node_mem_used_pct', unit: 'percent' },
        { label: '磁盘剩余', metric: 'rabbitmq_node_disk_free', unit: 'bytes' }
      ]
    }),
    card('rabbitmq_node_mem_used_pct', {
      icon: 'memory',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '内存已用占上限比例。逼近 100% 会触发 mem_alarm 并阻塞生产者，应在此前扩容或降载。',
      footer: [
        { label: '已用', metric: 'rabbitmq_node_mem_used', unit: 'bytes' },
        { label: '上限', metric: 'rabbitmq_node_mem_limit', unit: 'bytes' }
      ]
    }),
    card('rabbitmq_messages_unacked_pct', {
      icon: 'unacked',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '未确认消息占总消息比例升高，说明消费者确认变慢或消费能力不足。',
      footer: [
        { label: '未确认', metric: 'rabbitmq_overview_messages_unacked', unit: 'counts' },
        { label: '总消息', metric: 'rabbitmq_overview_messages', unit: 'counts' }
      ]
    }),
    card('rabbitmq_overview_messages_ready', {
      title: '消息积压',
      color: '#2f6bff',
      icon: 'backlog',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '等待消费的 ready 消息。持续上升说明生产快于消费，需扩消费者或排查消费阻塞。',
      footer: [
        { label: '发布速率', metric: 'rabbitmq_overview_messages_published_rate', unit: 'cps' },
        { label: '消费者', metric: 'rabbitmq_overview_consumers', unit: 'counts' }
      ]
    })
  ],
  charts: [
    chart({
      title: '内存压力趋势',
      subtitle: '已用 vs 上限',
      guide: [{ label: '内存压力', detail: '虚线为内存上限，实线为已用量。两线收敛即内存告警风险。' }],
      series: [
        series('rabbitmq_node_mem_used', '已用内存'),
        { metric: 'rabbitmq_node_mem_limit', label: '内存上限', color: '#9aa9bf', unit: 'bytes', style: 'limit' }
      ]
    }),
    chart({
      title: '消息存量趋势',
      subtitle: '总量、Ready、未确认',
      guide: [{ label: '消息存量', detail: '对比总消息、ready、未确认，识别积压结构是堆积未消费还是确认滞后。' }],
      series: [
        series('rabbitmq_overview_messages', '总消息'),
        series('rabbitmq_overview_messages_ready', '待消费'),
        { metric: 'rabbitmq_overview_messages_unacked', label: '未确认', color: '#8a5cff', unit: 'counts' }
      ]
    }),
    chart({
      title: '投递速率',
      subtitle: '发布 / 投递 / 确认',
      guide: '发布、投递与确认速率。',
      series: [
        series('rabbitmq_overview_messages_published_rate', '发布'),
        series('rabbitmq_overview_messages_delivered_rate', '投递'),
        series('rabbitmq_overview_messages_acked_rate', '确认')
      ]
    }),
    chart({
      title: '句柄资源趋势',
      subtitle: 'FD、Socket、进程',
      guide: [{ label: '句柄资源', detail: '对比文件描述符、Socket 与 Erlang 进程使用量，识别资源耗尽风险。' }],
      series: [
        series('rabbitmq_node_fd_used', 'FD'),
        series('rabbitmq_node_sockets_used', 'Socket'),
        series('rabbitmq_node_proc_used', '进程')
      ]
    }),
    chart({
      title: '运行队列趋势',
      subtitle: 'Erlang 调度运行队列',
      lines: [
        { metric: 'rabbitmq_node_run_queue', detail: '运行队列反映 CPU 排队压力。' }
      ]
    }),
    chart({
      title: 'Mnesia 事务趋势',
      subtitle: '元数据写盘事务速率',
      lines: [
        { metric: 'rabbitmq_node_mnesia_disk_tx_count_rate', label: 'Mnesia 事务', detail: 'Mnesia 事务速率反映元数据写盘压力。' }
      ]
    }),
    {
      title: '队列深度',
      subtitle: '按队列 / vhost',
      metric: 'rabbitmq_queue_messages',
      keepDimensionSeries: true,
      guide: [{ label: '队列深度', detail: '开启采集队列后按 queue、vhost 展示。' }],
      series: [
        series('rabbitmq_queue_messages', '深度')
      ]
    },
    {
      title: '队列就绪',
      subtitle: '按队列 / vhost',
      metric: 'rabbitmq_queue_messages_ready',
      keepDimensionSeries: true,
      guide: [{ label: '队列就绪', detail: '各队列就绪消息。' }],
      series: [
        series('rabbitmq_queue_messages_ready', '就绪')
      ]
    },
    {
      title: '队列未确认',
      subtitle: '按队列 / vhost',
      metric: 'rabbitmq_queue_messages_unack',
      keepDimensionSeries: true,
      guide: [{ label: '队列未确认', detail: '各队列未确认消息。' }],
      series: [
        series('rabbitmq_queue_messages_unack', '未确认')
      ]
    },
    {
      title: '队列消费者',
      subtitle: '按队列 / vhost',
      metric: 'rabbitmq_queue_consumers',
      keepDimensionSeries: true,
      guide: [{ label: '队列消费者', detail: '各队列消费者数。' }],
      series: [
        series('rabbitmq_queue_consumers', '消费者')
      ]
    }
  ],
  ringPanels: [
    {
      title: '节点内存分布',
      subtitle: '已用 vs 剩余',
      centerMetric: 'rabbitmq_node_mem_used_pct',
      centerCaption: '内存使用率',
      centerUnit: 'percent',
      guide: [{ label: '内存分布', detail: '按已用与剩余拆分节点内存，中心为使用率。' }],
      segments: [
        { label: '已用内存', metric: 'rabbitmq_node_mem_used', color: '#8a5cff', unit: 'bytes' },
        { label: '剩余内存', metric: 'rabbitmq_node_mem_free', color: '#e8f0fe', unit: 'bytes' }
      ]
    }
  ],
  statusPanels: [],
  details: [
    {
      title: '队列与资源详情',
      subtitle: '队列与连接',
      rows: [
        { label: '队列数', metric: 'rabbitmq_overview_queues', unit: 'counts' },
        { label: '连接数', metric: 'rabbitmq_overview_connections', unit: 'counts' }
      ]
    }
  ]
};
