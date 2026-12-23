import { rawMetric, dashboardMetrics, chart } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const { metrics, series, card } = dashboardMetrics([
  rawMetric('activemq_topics_consumer_count', 'Topic 消费者数', {
    description: '当前 Topic 消费者连接数量，反映消息消费能力。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('activemq_topics_dequeue_count', 'Topic 出队总量', {
    description: 'Topic 累计出队消息数量。',
    unit: 'counts',
    color: '#27c274'
  }),
  rawMetric('activemq_topics_enqueue_count', 'Topic 入队总量', {
    description: 'Topic 累计入队消息数量。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('activemq_topics_size', 'Topic 当前积压', {
    description: 'Topic 当前存储消息数量，反映积压状态。',
    unit: 'counts',
    color: '#ff8a1f'
  }),
  {
    name: 'activemq_topics_dequeue_rate',
    display_name: 'Topic 出队速率',
    description: 'Topic 消息出队速率。',
    unit: 'cps',
    query: 'rate(activemq_topics_dequeue_count{__$labels__}[__$window__])',
    color: '#27c274'
  },
  {
    name: 'activemq_topics_enqueue_rate',
    display_name: 'Topic 入队速率',
    description: 'Topic 消息入队速率。',
    unit: 'cps',
    query: 'rate(activemq_topics_enqueue_count{__$labels__}[__$window__])',
    color: '#2f6bff'
  },
  {
    name: 'activemq_topics_net_enqueue_rate',
    display_name: '净流入速率',
    description: '入队速率 − 出队速率；持续 >0 说明生产快于消费、积压扩大，<0 说明积压在缩小。',
    unit: 'cps',
    query: 'rate(activemq_topics_enqueue_count{__$labels__}[__$window__]) - rate(activemq_topics_dequeue_count{__$labels__}[__$window__])',
    color: '#8a5cff'
  }
]);

export const ACTIVEMQ_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'activemq',
  pageTitle: 'ActiveMQ 监控仪表盘',
  objectFallbackName: 'ActiveMQ',
  instanceType: 'activemq',
  collectionStatusQuery: "count({instance_type='activemq', collect_type='middleware', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'middleware', 'Topic'],
  metrics,
  summaryCards: [
    card('activemq_topics_size', {
      title: '当前积压',
      unit: false,
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'down',
      guide: 'Topic 当前存储消息数量，持续升高时说明消费落后于生产。'
    }),
    card('activemq_topics_net_enqueue_rate', {
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '入队速率 − 出队速率；持续 >0 积压扩大，<0 积压在缩小。'
    }),
    card('activemq_topics_consumer_count', {
      title: '消费者数',
      unit: false,
      icon: 'node',
      guide: [{ label: '消费者', detail: '当前 Topic 消费者数量。消费者 = 0 即积压无人处理，需立即关注。' }]
    }),
    card('activemq_topics_enqueue_rate', {
      title: '入队速率',
      unit: false,
      icon: 'thunder',
      guide: 'Topic 每秒入队消息数量，反映生产侧写入压力。'
    }),
    card('activemq_topics_dequeue_rate', {
      title: '出队速率',
      icon: 'thunder',
      guide: 'Topic 每秒出队消息数量，反映消费侧处理能力。'
    })
  ],
  charts: [
    chart({
      title: '消息吞吐趋势',
      subtitle: '入队、出队速率对比',
      guide: [{ label: '消息吞吐', detail: '对比 Topic 入队和出队速率，判断生产与消费是否平衡。剪刀差持续扩大说明消费滞后。' }],
      series: [
        series('activemq_topics_enqueue_rate', '入队速率'),
        series('activemq_topics_dequeue_rate', '出队速率')
      ]
    }),
    chart({
      title: '当前积压趋势',
      subtitle: '主题未消费消息数',
      guide: [{ label: '当前积压', detail: 'Topic 当前存储消息数量，持续升高说明消费落后于生产。' }],
      series: [
        series('activemq_topics_size', '当前积压')
      ]
    }),
    chart({
      title: '消费者数趋势',
      subtitle: '主题消费者连接数',
      guide: [{ label: '消费者数', detail: '当前 Topic 消费者连接数，降为 0 即积压无人处理。' }],
      series: [
        series('activemq_topics_consumer_count', '消费者数')
      ]
    })
  ],
  // 入出队总量/积压/消费者均已改为「积压与消费」分区下的独立折线图,不再用 detail 卡片。
  details: [],
  ringPanels: [],
  barPanels: []
};
