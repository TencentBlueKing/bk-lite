import { dashboardMetrics, chart } from '../common/metric-config';
import { HTTP_PROBE_ENUM, windowsCounter } from '../common/windows-counter';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const counter = windowsCounter('exchange', (field) =>
  `win_exchange_${field}{instance_type="exchange", __$labels__}`
);

const { metrics, series, card } = dashboardMetrics([
  counter('transport_queues_Active_Mailbox_Delivery_Queue_Length', '邮箱投递队列', {
    name: 'exchange_active_mailbox_delivery_queue_length',
    description: '活动邮箱投递队列长度。',
    unit: 'counts',
    color: '#2f6bff',
  }),
  counter('transport_queues_Retry_Mailbox_Delivery_Queue_Length', '重试投递队列', {
    name: 'exchange_retry_mailbox_delivery_queue_length',
    description: '重试邮箱投递队列长度。',
    unit: 'counts',
    color: '#ff8a1f',
  }),
  counter('transport_queues_Poison_Queue_Length', 'Poison 队列', {
    name: 'exchange_poison_queue_length',
    description: 'Poison 队列长度，非零需立即排查。',
    unit: 'counts',
    color: '#ff4d4f',
  }),
  counter('transport_queues_Unreachable_Queue_Length', '不可达队列', {
    name: 'exchange_unreachable_queue_length',
    description: '不可达队列长度。',
    unit: 'counts',
    color: '#faad14',
  }),
  counter('transport_queues_Submission_Queue_Length', '提交队列', {
    name: 'exchange_submission_queue_length',
    description: '邮件提交队列长度。',
    unit: 'counts',
    color: '#597ef7',
  }),
  counter('owa_Current_Unique_Users', 'OWA 在线用户', {
    description: 'OWA 当前唯一登录用户数。',
    unit: 'counts',
    color: '#27c274',
  }),
  counter('owa_Requests_persec', 'OWA 请求速率', {
    description: 'OWA 每秒请求数。',
    unit: 'cps',
    color: '#13c2c2',
  }),
  counter('mapihttp_Active_User_Count', 'MAPI 活跃用户', {
    description: 'MAPI HTTP 当前活跃用户数。',
    unit: 'counts',
    color: '#8a5cff',
  }),
  counter('activesync_Requests_persec', 'ActiveSync 请求', {
    description: 'ActiveSync 每秒请求数。',
    unit: 'cps',
    color: '#722ed1',
  }),
  counter('autodiscover_Requests_persec', 'Autodiscover 请求', {
    description: 'Autodiscover 每秒请求数。',
    unit: 'cps',
    color: '#597ef7',
  }),
  counter('availability_Availability_Requests_(sec)', 'Availability 请求', {
    name: 'exchange_availability_requests_sec',
    description: 'Availability Service 每秒请求数。',
    unit: 'cps',
    color: '#2f6bff',
  }),
  counter('http_proxy_Outstanding_Proxy_Requests', 'HttpProxy 排队', {
    description: 'HttpProxy 未完成代理请求数。',
    unit: 'counts',
    color: '#ff8a1f',
  }),
  counter('http_proxy_Average_Authentication_Latency', 'HttpProxy 认证延迟', {
    name: 'exchange_http_proxy_avg_auth_latency',
    description: 'HttpProxy 平均认证延迟（毫秒）。',
    unit: 'ms',
    color: '#faad14',
  }),
  counter('http_proxy_Proxy_Requests_persec', 'HttpProxy 请求', {
    name: 'exchange_http_proxy_requests_persec',
    description: 'HttpProxy 每秒代理请求数。',
    unit: 'cps',
    color: '#13c2c2',
  }),
  counter('adaccess_LDAP_Timeout_Errors_persec', 'AD LDAP 超时', {
    description: 'ADAccess 进程 LDAP 超时错误速率。',
    unit: 'cps',
    color: '#ff4d4f',
  }),
  counter('adaccess_LDAP_Read_Time', 'AD LDAP 读延迟', {
    description: 'ADAccess 进程 LDAP 读操作耗时（毫秒）。',
    unit: 'ms',
    color: '#ff8a1f',
  }),
  counter('workload_ActiveTasks', 'Workload 活跃任务', {
    name: 'exchange_workload_active_tasks',
    description: 'Workload Management 活跃任务数。',
    unit: 'counts',
    color: '#27c274',
  }),
  counter('workload_QueuedTasks', 'Workload 排队任务', {
    name: 'exchange_workload_queued_tasks',
    description: 'Workload Management 排队任务数。',
    unit: 'counts',
    color: '#faad14',
  }),
  {
    name: 'exchange_owa_probe_result_code',
    display_name: 'OWA 探测状态',
    description: '本地 OWA HTTP 探测结果，0 表示成功。',
    unit: 'none',
    query: 'http_response_result_code{instance_type="exchange", endpoint="owa", __$labels__}',
    color: '#27c274',
  },
  {
    name: 'exchange_ews_probe_result_code',
    display_name: 'EWS 探测状态',
    description: '本地 EWS HTTP 探测结果，0 表示成功。',
    unit: 'none',
    query: 'http_response_result_code{instance_type="exchange", endpoint="ews", __$labels__}',
    color: '#27c274',
  },
  {
    name: 'exchange_owa_probe_response_time',
    display_name: 'OWA 探测耗时',
    description: 'OWA HTTP 探测响应时间（秒）。',
    unit: 's',
    query: 'http_response_response_time{instance_type="exchange", endpoint="owa", __$labels__}',
    color: '#ff8a1f',
  },
  {
    name: 'exchange_ews_probe_response_time',
    display_name: 'EWS 探测耗时',
    description: 'EWS HTTP 探测响应时间（秒）。',
    unit: 's',
    query: 'http_response_response_time{instance_type="exchange", endpoint="ews", __$labels__}',
    color: '#8a5cff',
  },
]);

export const EXCHANGE_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'exchange',
  pageTitle: 'Exchange 监控仪表盘',
  objectFallbackName: 'Exchange',
  instanceType: 'exchange',
  collectionStatusQuery: "count({instance_type='exchange', collect_type='host', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'host', 'Transport', 'CAS'],
  metrics,
  summaryCards: [
    card('exchange_active_mailbox_delivery_queue_length', {
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [{ label: '邮件流', detail: 'Hub Transport 活动投递队列；Datadog Exchange 集成中的 Mail Flow 核心 KPI。' }],
      footer: [{ label: '提交队列', metric: 'exchange_submission_queue_length', unit: 'counts' }]
    }),
    card('exchange_poison_queue_length', {
      icon: 'api',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [{ label: 'Poison', detail: '不可投递异常邮件队列；Grafana Exchange 模板中需置顶的 Critical 信号，非零即告警。' }],
      footer: [{ label: '不可达', metric: 'exchange_unreachable_queue_length', unit: 'counts' }]
    }),
    card('exchange_owa_current_unique_users', {
      icon: 'node',
      compare: true,
      guide: [{ label: 'CAS 负载', detail: 'OWA 唯一在线用户，反映 Outlook Web 访问活跃度。' }],
      footer: [{ label: 'MAPI 用户', metric: 'exchange_mapihttp_active_user_count', unit: 'counts' }]
    }),
    card('exchange_adaccess_ldap_timeout_errors_persec', {
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [{ label: 'AD 依赖', detail: 'Exchange 对 Active Directory 的 LDAP 超时错误；升高说明邮件服务受域控影响。' }],
      footer: [{ label: 'LDAP 读延迟', metric: 'exchange_adaccess_ldap_read_time', unit: 'ms' }]
    }),
    card('exchange_owa_probe_result_code', {
      title: 'OWA 探测',
      unit: false,
      icon: 'api',
      enumMap: HTTP_PROBE_ENUM,
      guide: [{ label: 'Synthetic', detail: '本地 OWA HTTP 合成探测，类似 Datadog Synthetics / Grafana blackbox。' }],
      footer: [{ label: 'EWS', metric: 'exchange_ews_probe_result_code', enumMap: HTTP_PROBE_ENUM }]
    }),
  ],
  charts: [
    chart({
      title: '传输队列全景',
      subtitle: '投递 / 重试 / Poison / 不可达 / 提交',
      guide: [{ label: 'Mail Flow', detail: 'MSExchangeTransport 各队列长度；Poison/不可达非零需优先处理。' }],
      series: [
        series('exchange_active_mailbox_delivery_queue_length', '活动投递'),
        series('exchange_retry_mailbox_delivery_queue_length', '重试投递'),
        series('exchange_poison_queue_length', 'Poison'),
        series('exchange_unreachable_queue_length', '不可达'),
        { metric: 'exchange_submission_queue_length', label: '提交队列', color: '#13c2c2', unit: 'counts' },
      ],
    }),
    chart({
      title: '客户端访问',
      subtitle: 'OWA / MAPI / ActiveSync',
      guide: [{ label: 'CAS', detail: 'Outlook Web、MAPI HTTP 与 ActiveSync 并发，反映客户端接入压力。' }],
      series: [
        series('exchange_owa_current_unique_users', 'OWA 用户'),
        series('exchange_mapihttp_active_user_count', 'MAPI 用户'),
        series('exchange_activesync_requests_persec', 'ActiveSync/s'),
      ],
    }),
    chart({
      title: 'HttpProxy 性能',
      subtitle: '请求 / 排队 / 认证延迟',
      guide: [{ label: '反向代理', detail: 'Exchange HttpProxy 层请求速率、排队与认证延迟。' }],
      series: [
        series('exchange_http_proxy_requests_persec', '代理请求/s'),
        series('exchange_http_proxy_outstanding_proxy_requests', '排队请求'),
        series('exchange_http_proxy_avg_auth_latency', '认证延迟'),
      ],
    }),
    chart({
      title: '协议与服务发现',
      subtitle: 'OWA / Autodiscover / Availability',
      guide: [{ label: '协议请求', detail: 'OWA、Autodiscover 与 Availability Service 请求速率。' }],
      series: [
        series('exchange_owa_requests_persec', 'OWA 请求/s'),
        series('exchange_autodiscover_requests_persec', 'Autodiscover/s'),
        series('exchange_availability_requests_sec', 'Availability/s'),
      ],
    }),
    chart({
      title: 'AD 目录依赖',
      subtitle: 'LDAP 超时 / 读延迟',
      guide: [{ label: 'ADAccess', detail: 'Exchange 访问 AD 的超时错误与读延迟，是跨服务根因分析的关键链路。' }],
      series: [
        series('exchange_adaccess_ldap_timeout_errors_persec', 'LDAP 超时/s'),
        series('exchange_adaccess_ldap_read_time', 'LDAP 读延迟'),
      ],
    }),
    chart({
      title: 'Workload 任务',
      subtitle: '活跃 / 排队',
      guide: [{ label: '后台任务', detail: 'Exchange Workload Management 活跃与排队任务数，反映后台处理压力。' }],
      series: [
        series('exchange_workload_active_tasks', '活跃任务'),
        { metric: 'exchange_workload_queued_tasks', label: '排队任务', color: '#ff8a1f', unit: 'counts' },
      ],
    }),
    chart({
      title: 'Synthetic 端点延迟',
      subtitle: 'OWA / EWS 探测 RTT',
      guide: [{ label: 'Synthetic', detail: 'OWA 与 EWS HTTP 合成探测往返时延；同卡分序列展示，便于对比各端点 SLO。' }],
      series: [
        series('exchange_owa_probe_response_time', 'OWA RTT'),
        series('exchange_ews_probe_response_time', 'EWS RTT'),
      ],
    }),
  ],
  ringPanels: [
    {
      title: '传输队列构成',
      subtitle: '活动 / 重试 / Poison',
      centerMetric: 'exchange_active_mailbox_delivery_queue_length',
      centerCaption: '活动投递',
      centerUnit: 'counts',
      guide: [{ label: '队列占比', detail: '按当前队列深度拆分邮件传输各环节，快速识别积压点。' }],
      segments: [
        { label: '活动投递', metric: 'exchange_active_mailbox_delivery_queue_length', color: '#2f6bff', unit: 'counts' },
        { label: '重试投递', metric: 'exchange_retry_mailbox_delivery_queue_length', color: '#ff8a1f', unit: 'counts' },
        { label: 'Poison', metric: 'exchange_poison_queue_length', color: '#ff4d4f', unit: 'counts' },
      ],
    },
  ],
  barPanels: [],
  statusPanels: [],
  details: [],
};
