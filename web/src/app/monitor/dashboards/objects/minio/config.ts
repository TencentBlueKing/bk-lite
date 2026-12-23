import { dashboardMetrics, display, formulaMetric, palette } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const minioFallback = (aggregation: 'max' | 'min' | 'sum', v3: string, v2: string) =>
  `${aggregation} by (instance_id) (${v3}{__$labels__}) or ${aggregation} by (instance_id) (${v2}{__$labels__})`;

const minioFallbackRate = (v3: string, v2: string) =>
  `sum by (instance_id) (rate(${v3}{__$labels__}[__$window__])) or sum by (instance_id) (rate(${v2}{__$labels__}[__$window__]))`;

const CLUSTER_HEALTH_ENUM = {
  1: { label: '可服务', color: '#27c274' },
  0: { label: '不可服务', color: '#ff4d4f' }
};

const ERASURE_STATUS_ENUM = {
  1: { label: '完整', color: '#27c274' },
  0: { label: '降级', color: '#ff4d4f' }
};

const { metrics, series, card, chart } = dashboardMetrics([
  formulaMetric('minio_cluster_health', '集群健康状态',
    display('none', palette.green, '集群整体健康：1 健康、0 不健康。'),
    minioFallback('max', 'minio_cluster_erasure_set_overall_health_gauge', 'minio_cluster_health_status_gauge')
  ),
  formulaMetric('minio_erasure_status', '纠删组状态',
    display('none', palette.blue, '纠删组（Erasure Set）健康状态。'),
    minioFallback('min', 'minio_cluster_erasure_set_overall_health_gauge',
      'minio_cluster_health_erasure_set_status_gauge')
  ),
  formulaMetric('minio_usable_free', '可用空闲容量',
    display('bytes', palette.teal, '集群可用逻辑空闲容量。'),
    minioFallback('max', 'minio_cluster_health_capacity_usable_free_bytes_gauge',
      'minio_cluster_capacity_usable_free_bytes_gauge')
  ),
  formulaMetric('minio_usable_total', '可用总容量',
    display('bytes', palette.blue, '纠删编码后的可用逻辑总容量。'),
    minioFallback('max', 'minio_cluster_health_capacity_usable_total_bytes_gauge',
      'minio_cluster_capacity_usable_total_bytes_gauge')
  ),
  formulaMetric('minio_usable_used_pct', '可用容量使用率',
    display('percent', palette.orange, '已用可用容量占总可用容量的比例。'),
    'clamp_min(100 * (1 - minio_cluster_health_capacity_usable_free_bytes_gauge{__$labels__} / clamp_min(minio_cluster_health_capacity_usable_total_bytes_gauge{__$labels__}, 1)), 0) or clamp_min(100 * (1 - minio_cluster_capacity_usable_free_bytes_gauge{__$labels__} / clamp_min(minio_cluster_capacity_usable_total_bytes_gauge{__$labels__}, 1)), 0)'
  ),
  formulaMetric('minio_drives_online', '在线驱动器数',
    display('counts', palette.green, '当前在线可用存储驱动器数量。'),
    minioFallback('max', 'minio_cluster_health_drives_online_count_gauge',
      'minio_cluster_drive_online_total_gauge')
  ),
  formulaMetric('minio_nodes_online', '在线节点数',
    display('counts', palette.indigo, '当前在线服务器节点数。'),
    minioFallback('max', 'minio_cluster_health_nodes_online_count_gauge',
      'minio_cluster_nodes_online_total_gauge')
  ),
  formulaMetric('minio_erasure_drives', '纠删组在线盘',
    display('counts', palette.violet, '纠删组内在线驱动器数。'),
    minioFallback('min', 'minio_cluster_erasure_set_online_drives_count_gauge',
      'minio_cluster_health_erasure_set_online_drives_gauge')
  ),
  formulaMetric('minio_s3_rx_rate', 'S3 接收流量',
    display('byteps', palette.blue, 'S3 接收字节速率。'),
    minioFallbackRate('minio_api_requests_traffic_received_bytes_counter',
      'minio_s3_traffic_received_bytes_counter')
  ),
  formulaMetric('minio_s3_tx_rate', 'S3 发送流量',
    display('byteps', palette.teal, 'S3 发送字节速率。'),
    minioFallbackRate('minio_api_requests_traffic_sent_bytes_counter', 'minio_s3_traffic_sent_bytes_counter')
  ),
  formulaMetric('minio_s3_incoming', '进行中的 S3 请求',
    display('counts', palette.green, '当前正在处理的入向 S3 请求数。'),
    minioFallback('sum', 'minio_api_requests_incoming_total_gauge', 'minio_s3_requests_incoming_total_gauge')
  ),
  formulaMetric('minio_s3_waiting', '等待中的 S3 请求',
    display('counts', palette.orange, '当前等待处理的 S3 请求数。'),
    minioFallback('sum', 'minio_api_requests_waiting_total_gauge', 'minio_s3_requests_waiting_total_gauge')
  ),
  formulaMetric('minio_s3_auth_reject_rate', '鉴权拒绝速率',
    display('cps', palette.red, '因认证失败被拒绝的 S3 请求速率。'),
    minioFallbackRate('minio_api_requests_rejected_auth_total_counter',
      'minio_s3_requests_rejected_auth_total_counter')
  ),
  formulaMetric('minio_5xx_error_rate', '5xx 错误速率',
    display('cps', palette.red, '服务端错误请求速率，v3 优先并回退到 v2。'),
    minioFallbackRate('minio_api_requests_5xx_errors_total_counter',
      'minio_s3_requests_5xx_errors_total_counter')
  ),
  formulaMetric('minio_mem_used_pct', '节点内存使用率',
    display('percent', palette.violet, '节点内存使用率（取最大值以覆盖压力最高节点）。'),
    minioFallback('max', 'minio_system_memory_used_perc_gauge', 'minio_node_mem_used_perc_gauge')
  ),
  formulaMetric('minio_drive_util_max', '驱动器使用率峰值',
    display('percent', palette.orange, '单盘使用率峰值。'),
    minioFallback('max', 'minio_system_drive_perc_util_gauge', 'minio_node_drive_perc_util_gauge')
  )
]);

/**
 * MinIO 专业盘：对象存储集群健康 + 可用容量 + 纠删组冗余 + S3 服务。
 * Metrics v3 查询在前，Metrics v2 通过 PromQL `or` 回退；两侧均使用真实指标名。
 */
export const MINIO_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'minio',
  pageTitle: 'MinIO 监控仪表盘',
  objectFallbackName: 'Minio',
  instanceType: 'minio',
  collectionStatusQuery:
    "count({instance_type='minio', collect_type='bkpull', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'bkpull', 'Object Storage'],
  metrics,
  summaryCards: [
    card('minio_cluster_health', {
      title: '集群状态',
      unit: false,
      icon: 'health',
      enumMap: CLUSTER_HEALTH_ENUM,
      guide: [
        {
          label: '可服务 / 不可服务',
          detail: '集群整体能否对外提供对象读写。不可服务时先查节点、驱动器是否掉线。'
        },
        {
          label: '纠删冗余',
          detail: '纠删组数据冗余是否完整：完整=容错能力正常；降级=有盘离线或冗余不足，仍可能可读但风险升高。'
        }
      ],
      footer: [{ label: '纠删冗余', metric: 'minio_erasure_status', enumMap: ERASURE_STATUS_ENUM }]
    }),
    card('minio_usable_free', {
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'up',
      guide: [
        {
          label: '空闲容量',
          detail: '纠删编码后的可用逻辑空闲容量。持续下降需扩容或清理对象。'
        }
      ],
      footer: [{ label: '使用率', metric: 'minio_usable_used_pct', unit: 'percent' }]
    }),
    card('minio_drives_online', {
      title: '在线驱动器',
      icon: 'node',
      compare: true,
      compareFavorableDirection: 'up',
      guide: [
        {
          label: '在线盘',
          detail: '在线驱动器数。下跌会削弱纠删冗余与吞吐。'
        }
      ],
      footer: [{ label: '在线节点', metric: 'minio_nodes_online', unit: 'counts' }]
    }),
    card('minio_s3_rx_rate', {
      icon: 'publish',
      compare: true,
      guide: [
        {
          label: 'S3 入向',
          detail: 'S3 接收流量速率，反映上传负载。'
        }
      ],
      footer: [
        { label: '发送', metric: 'minio_s3_tx_rate', unit: 'byteps' },
        { label: '等待', metric: 'minio_s3_waiting', unit: 'counts' }
      ]
    })
  ],
  charts: [
    chart({
      title: '空闲容量',
      subtitle: '可用逻辑空闲空间',
      guide: [{ label: '空闲', detail: '纠删编码后的可用逻辑空闲容量。' }],
      series: [series('minio_usable_free', '空闲容量')]
    }),
    chart({
      title: '容量使用率',
      subtitle: '已用占可用总容量比例',
      guide: [{ label: '使用率', detail: '已用占可用总容量比例，接近 100% 需扩容。' }],
      series: [series('minio_usable_used_pct', '使用率')]
    }),
    chart({
      title: '冗余与成员',
      subtitle: '在线盘 / 节点 / 纠删组在线盘',
      guide: [
        {
          label: '冗余',
          detail: '用在线盘、节点与纠删组在线盘观察集群冗余和成员健康。'
        }
      ],
      series: [
        series('minio_drives_online', '在线驱动器'),
        series('minio_nodes_online', '在线节点'),
        series('minio_erasure_drives')
      ]
    }),
    chart({
      title: 'S3 流量',
      subtitle: '接收 / 发送',
      guide: [
        { label: '流量', detail: 'S3 收发字节速率。' }
      ],
      series: [
        series('minio_s3_rx_rate', '接收'),
        series('minio_s3_tx_rate', '发送')
      ]
    }),
    chart({
      title: 'S3 请求队列',
      subtitle: '进行中 / 等待',
      guide: [{ label: '请求', detail: '进行中与等待中的 S3 请求数。' }],
      series: [
        series('minio_s3_incoming', '进行中'),
        series('minio_s3_waiting', '等待')
      ]
    }),
    chart({
      title: '鉴权拒绝',
      subtitle: '认证失败拒绝速率',
      guide: '因认证失败被拒绝的 S3 请求速率。',
      series: [
        series('minio_s3_auth_reject_rate', '鉴权拒绝')
      ]
    }),
    chart({
      title: '服务端错误',
      subtitle: 'S3/API 5xx 错误速率',
      guide: [{ label: '5xx 错误', detail: '服务端内部错误速率，持续大于零需检查 MinIO 日志与节点健康。' }],
      series: [series('minio_5xx_error_rate', '5xx 错误')]
    })
  ],
  statusPanels: [],
  ringPanels: [],
  barPanels: [],
  details: []
};
