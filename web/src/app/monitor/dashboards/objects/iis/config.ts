import { HTTP_PROBE_ENUM, windowsCounter } from '../common/windows-counter';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const site = windowsCounter('iis', (field) =>
  `win_iis_web_service_${field}{instance_type="iis", instance="_Total", __$labels__}`
);
const sumPool = (field: string) =>
  `sum(win_iis_app_pool_was_${field}{instance_type="iis", instance!="_Total", __$labels__})`;
const sumWorker = (field: string) =>
  `sum(win_iis_w3wp_${field}{instance_type="iis", instance!="_Total", __$labels__})`;
const maxWorker = (field: string) =>
  `max(win_iis_w3wp_${field}{instance_type="iis", instance!="_Total", __$labels__})`;
const sumQueue = (field: string) =>
  `sum(win_iis_http_queue_${field}{instance_type="iis", instance!="_Total", __$labels__})`;

export const IIS_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'iis',
  pageTitle: 'IIS 监控仪表盘',
  objectFallbackName: 'IIS',
  instanceType: 'iis',
  collectionStatusQuery: "count({instance_type='iis', collect_type='host', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'host', 'Web Service', 'APP_POOL_WAS'],
  metrics: [
    site('Current_Connections', '当前连接', {
      description: '全部站点当前连接数。',
      unit: 'counts',
      color: '#2f6bff',
    }),
    site('Maximum_Connections', '最大连接', {
      description: '全部站点观察到的最大并发连接数。',
      unit: 'counts',
      color: '#597ef7',
    }),
    site('Service_Uptime', '服务运行时间', {
      description: 'Web Service 运行时间。',
      unit: 's',
      color: '#27c274',
    }),
    site('Bytes_Received_persec', '接收吞吐', {
      description: '全部站点每秒接收字节数。',
      unit: 'byteps',
      color: '#13c2c2',
    }),
    site('Bytes_Sent_persec', '发送吞吐', {
      description: '全部站点每秒发送字节数。',
      unit: 'byteps',
      color: '#8a5cff',
    }),
    site('Get_Requests_persec', 'GET 请求', {
      description: '全部站点每秒 GET 请求数。',
      unit: 'cps',
      color: '#2f6bff',
    }),
    site('Post_Requests_persec', 'POST 请求', {
      description: '全部站点每秒 POST 请求数。',
      unit: 'cps',
      color: '#ff8a1f',
    }),
    site('Total_Method_Requests_persec', '请求速率', {
      description: '全部站点每秒 HTTP 请求数。',
      unit: 'cps',
      color: '#13c2c2',
    }),
    site('Not_Found_Errors_persec', '404 错误', {
      description: '全部站点每秒 HTTP 404 响应数。',
      unit: 'cps',
      color: '#faad14',
    }),
    site('Locked_Errors_persec', '锁定错误', {
      description: '全部站点每秒锁定错误响应数。',
      unit: 'cps',
      color: '#ff4d4f',
    }),
    site('Current_Anonymous_Users', '匿名用户', {
      description: '全部站点当前匿名用户数。',
      unit: 'counts',
      color: '#597ef7',
    }),
    site('Current_NonAnonymous_Users', '认证用户', {
      description: '全部站点当前已认证用户数。',
      unit: 'counts',
      color: '#27c274',
    }),
    {
      name: 'iis_unhealthy_app_pools',
      display_name: '非运行应用池',
      description: '状态不是运行中的应用程序池数量。',
      unit: 'counts',
      query:
        'count(win_iis_app_pool_was_Current_Application_Pool_State{instance_type="iis", instance!="_Total", __$labels__} != 3)',
      color: '#ff4d4f',
    },
    {
      name: 'iis_recent_worker_process_failures',
      display_name: '近期进程故障',
      description: '快速失败保护窗口内的工作进程故障次数。',
      unit: 'counts',
      query: sumPool('Recent_Worker_Process_Failures'),
      color: '#ff8a1f',
    },
    {
      name: 'iis_current_worker_processes',
      display_name: '工作进程',
      description: '应用程序池当前工作进程数。',
      unit: 'counts',
      query: sumPool('Current_Worker_Processes'),
      color: '#2f6bff',
    },
    {
      name: 'iis_app_pool_recycles',
      display_name: '池回收',
      description: '应用程序池累计回收次数。',
      unit: 'counts',
      query: sumPool('Total_Application_Pool_Recycles'),
      color: '#722ed1',
    },
    {
      name: 'iis_active_requests',
      display_name: '活动请求',
      description: '工作进程中正在执行的请求数。',
      unit: 'counts',
      query: sumWorker('Active_Requests'),
      color: '#13c2c2',
    },
    {
      name: 'iis_active_threads',
      display_name: '活动线程',
      description: '工作进程活动线程数。',
      unit: 'counts',
      query: sumWorker('Active_Threads_Count'),
      color: '#597ef7',
    },
    {
      name: 'iis_http_500_percent',
      display_name: 'HTTP 500 占比',
      description: '工作进程 HTTP 500 响应占比的最大值。',
      unit: 'percent',
      query: maxWorker('Percent_500_HTTP_Response_Sent'),
      color: '#ff4d4f',
    },
    {
      name: 'iis_http_404_percent',
      display_name: 'HTTP 404 占比',
      description: '工作进程 HTTP 404 响应占比的最大值。',
      unit: 'percent',
      query: maxWorker('Percent_404_HTTP_Response_Sent'),
      color: '#faad14',
    },
    {
      name: 'iis_queue_current_size',
      display_name: '请求队列',
      description: 'HTTP.sys 请求队列当前长度。',
      unit: 'counts',
      query: sumQueue('CurrentQueueSize'),
      color: '#ff8a1f',
    },
    {
      name: 'iis_queue_rejected_requests',
      display_name: '拒绝请求',
      description: 'HTTP.sys 请求队列拒绝的请求数。',
      unit: 'counts',
      query: sumQueue('RejectedRequests'),
      color: '#ff4d4f',
    },
    {
      name: 'iis_queue_max_item_age',
      display_name: '最老排队请求',
      description: '队列中最老请求的年龄。',
      unit: 'ms',
      query: `max(win_iis_http_queue_MaxQueueItemAge{instance_type="iis", instance!="_Total", __$labels__})`,
      color: '#722ed1',
    },
    {
      name: 'iis_queue_arrival_rate',
      display_name: '队列到达速率',
      description: 'HTTP.sys 请求到达速率。',
      unit: 'cps',
      query: sumQueue('ArrivalRate'),
      color: '#13c2c2',
    },
    {
      name: 'iis_site_probe_result_code',
      display_name: '站点探测',
      description: '本机站点 URL 探测结果。',
      unit: 'none',
      query: 'http_response_result_code{instance_type="iis", endpoint="site", __$labels__}',
      color: '#27c274',
    },
    {
      name: 'iis_site_probe_response_time',
      display_name: '站点探测耗时',
      description: '站点 HTTP 探测响应时间（秒）。',
      unit: 's',
      query: 'http_response_response_time{instance_type="iis", endpoint="site", __$labels__}',
      color: '#ff8a1f',
    },
  ],
  summaryCards: [
    {
      title: '当前连接',
      metric: 'iis_current_connections',
      unit: 'counts',
      color: '#2f6bff',
      icon: 'node',
      compare: true,
      guide: [{ label: 'Web Service', detail: '全部站点当前连接数。连接持续抬升而请求速率不升时，优先看慢请求和应用程序池。' }],
      footer: [{ label: '最大连接', metric: 'iis_maximum_connections', unit: 'counts' }],
    },
    {
      title: '请求速率',
      metric: 'iis_total_method_requests_persec',
      unit: 'cps',
      color: '#13c2c2',
      icon: 'api',
      compare: true,
      guide: [{ label: '吞吐', detail: '全部 HTTP 方法的每秒请求数，反映站点整体流量。' }],
      footer: [{ label: 'GET/s', metric: 'iis_get_requests_persec', unit: 'cps' }],
    },
    {
      title: '请求队列',
      metric: 'iis_queue_current_size',
      unit: 'counts',
      color: '#ff8a1f',
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [{ label: 'HTTP.sys', detail: '请求进入工作进程前的队列长度。持续非零说明应用程序池处理跟不上到达速率。' }],
      footer: [{ label: '最老请求', metric: 'iis_queue_max_item_age', unit: 'ms' }],
    },
    {
      title: '非运行应用池',
      metric: 'iis_unhealthy_app_pools',
      unit: 'counts',
      color: '#ff4d4f',
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [{ label: 'APP_POOL_WAS', detail: '状态不是运行中的应用程序池数量。非零时检查禁用、关闭或删除中的池。' }],
      footer: [{ label: '近期故障', metric: 'iis_recent_worker_process_failures', unit: 'counts' }],
    },
    {
      title: '站点探测',
      metric: 'iis_site_probe_result_code',
      color: '#27c274',
      icon: 'api',
      enumMap: HTTP_PROBE_ENUM,
      guide: [{ label: '可用性', detail: 'IIS 本机对站点 URL 的 HTTP 探测。失败表示页面入口不可达。' }],
      footer: [{ label: '探测耗时', metric: 'iis_site_probe_response_time', unit: 's' }],
    },
  ],
  charts: [
    {
      title: '连接与吞吐',
      subtitle: '连接 / 接收 / 发送',
      metric: 'iis_current_connections',
      guide: [{ label: 'Web Service', detail: '站点连接数与收发吞吐。吞吐下降同时连接升高，通常是响应变慢。' }],
      series: [
        { metric: 'iis_current_connections', label: '当前连接', color: '#2f6bff', unit: 'counts' },
        { metric: 'iis_bytes_received_persec', label: '接收', color: '#13c2c2', unit: 'byteps' },
        { metric: 'iis_bytes_sent_persec', label: '发送', color: '#8a5cff', unit: 'byteps' },
      ],
    },
    {
      title: '请求方法',
      subtitle: '总量 / GET / POST',
      metric: 'iis_total_method_requests_persec',
      guide: [{ label: '方法分布', detail: '全部方法、GET 与 POST 的请求速率，用来区分读流量和写流量。' }],
      series: [
        { metric: 'iis_total_method_requests_persec', label: '全部方法', color: '#13c2c2', unit: 'cps' },
        { metric: 'iis_get_requests_persec', label: 'GET', color: '#2f6bff', unit: 'cps' },
        { metric: 'iis_post_requests_persec', label: 'POST', color: '#ff8a1f', unit: 'cps' },
      ],
    },
    {
      title: 'HTTP 错误',
      subtitle: '404/s / 锁定 / 5xx 占比',
      metric: 'iis_not_found_errors_persec',
      guide: [{ label: '错误', detail: '404 与锁定错误是站点计数器速率；500/404 占比取工作进程中的最大值。' }],
      series: [
        { metric: 'iis_not_found_errors_persec', label: '404/s', color: '#faad14', unit: 'cps' },
        { metric: 'iis_locked_errors_persec', label: '锁定/s', color: '#ff4d4f', unit: 'cps' },
        { metric: 'iis_http_500_percent', label: '500 占比', color: '#722ed1', unit: 'percent' },
      ],
    },
    {
      title: '应用程序池',
      subtitle: '进程 / 近期故障 / 回收',
      metric: 'iis_current_worker_processes',
      guide: [{ label: 'APP_POOL_WAS', detail: '工作进程数、快速失败窗口内的故障，以及累计回收次数。' }],
      series: [
        { metric: 'iis_current_worker_processes', label: '工作进程', color: '#2f6bff', unit: 'counts' },
        { metric: 'iis_recent_worker_process_failures', label: '近期故障', color: '#ff4d4f', unit: 'counts' },
        { metric: 'iis_app_pool_recycles', label: '回收', color: '#722ed1', unit: 'counts' },
      ],
    },
    {
      title: '工作进程',
      subtitle: '活动请求 / 活动线程',
      metric: 'iis_active_requests',
      guide: [{ label: 'W3SVC_W3WP', detail: '正在执行的请求和活动线程。请求不降、线程持续升高时，应用可能阻塞。' }],
      series: [
        { metric: 'iis_active_requests', label: '活动请求', color: '#13c2c2', unit: 'counts' },
        { metric: 'iis_active_threads', label: '活动线程', color: '#597ef7', unit: 'counts' },
      ],
    },
    {
      title: 'HTTP.sys 队列',
      subtitle: '长度 / 到达 / 拒绝',
      metric: 'iis_queue_current_size',
      guide: [{ label: '排队', detail: '请求进入 w3wp 之前的队列。拒绝数上升说明队列已满或应用池不可用。' }],
      series: [
        { metric: 'iis_queue_current_size', label: '队列长度', color: '#ff8a1f', unit: 'counts' },
        { metric: 'iis_queue_arrival_rate', label: '到达速率', color: '#13c2c2', unit: 'cps' },
        { metric: 'iis_queue_rejected_requests', label: '拒绝请求', color: '#ff4d4f', unit: 'counts' },
      ],
    },
    {
      title: '站点探测延迟',
      subtitle: 'HTTP 往返时间',
      metric: 'iis_site_probe_response_time',
      guide: [{ label: '探测', detail: '本机对站点 URL 的 HTTP 往返时延，用来确认入口是否变慢。' }],
      series: [{ metric: 'iis_site_probe_response_time', label: '站点 RTT', color: '#ff8a1f', unit: 's' }],
    },
  ],
  ringPanels: [
    {
      title: '在线用户构成',
      subtitle: '匿名 / 认证',
      centerMetric: 'iis_current_connections',
      centerCaption: '当前连接',
      centerUnit: 'counts',
      guide: [{ label: '用户', detail: '按当前匿名用户和已认证用户拆分访问构成。' }],
      segments: [
        { label: '匿名用户', metric: 'iis_current_anonymous_users', color: '#597ef7', unit: 'counts' },
        { label: '认证用户', metric: 'iis_current_nonanonymous_users', color: '#27c274', unit: 'counts' },
      ],
    },
  ],
  barPanels: [],
  statusPanels: [],
  details: [],
};
