import { dashboardMetrics, chart, instanceSum, instanceCountRate, instanceMax } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

/** InfluxDB 监控高对比鲜活科技色板 */
const INFLUX_PALETTE = {
  emerald: '#10B981',   // 写请求速率
  blue: '#2563EB',      // Series 数
  cyan: '#06B6D4',      // 查询请求速率
  indigo: '#6366F1',    // 堆内存、认证失败
  amber: '#F59E0B',     // HTTP 4XX 速率
  orange: '#F97316',    // 写点丢弃速率
  rose: '#EF4444'       // 写入持久化失败、HTTP 5XX
} as const;

const { metrics, card } = dashboardMetrics([
  instanceSum('influxdb_num_series', 'Series 数', {
    description: '所有数据库序列总数，是 InfluxDB 高基数风险的核心指标。',
    unit: 'counts',
    color: INFLUX_PALETTE.blue
  }, 'influxdb_database_numSeries'),
  instanceCountRate('influxdb_write_req_rate', '写请求速率', {
    source: 'influxdb_httpd_writeReq',
    description: 'HTTP 写入请求速率。',
    color: INFLUX_PALETTE.emerald
  }),
  instanceCountRate('influxdb_query_req_rate', '查询请求速率', {
    source: 'influxdb_httpd_queryReq',
    description: 'HTTP 查询请求速率。',
    color: INFLUX_PALETTE.cyan
  }),
  instanceCountRate('influxdb_points_fail_rate', '写入持久化失败速率', {
    source: 'influxdb_httpd_pointsWrittenFail',
    description: '已接收但持久化失败的数据点速率，直接关联数据丢失风险。',
    color: INFLUX_PALETTE.rose
  }),
  instanceCountRate('influxdb_points_dropped_rate', '写点丢弃速率', {
    source: 'influxdb_httpd_pointsWrittenDropped',
    description: '已接收但在持久化前被丢弃的数据点速率。',
    color: INFLUX_PALETTE.orange
  }),
  instanceCountRate('influxdb_server_error_rate', 'HTTP 5XX 速率', {
    source: 'influxdb_httpd_serverError',
    description: 'HTTP 5XX 错误速率。',
    color: INFLUX_PALETTE.rose
  }),
  instanceCountRate('influxdb_client_error_rate', 'HTTP 4XX 速率', {
    source: 'influxdb_httpd_clientError',
    description: 'HTTP 4XX 错误速率。',
    color: INFLUX_PALETTE.amber
  }),
  instanceCountRate('influxdb_auth_fail_rate', '认证失败速率', {
    source: 'influxdb_httpd_authFail',
    description: 'HTTP 认证失败速率。',
    color: INFLUX_PALETTE.indigo
  }),
  instanceMax('influxdb_heap_alloc', '运行时堆内存', {
    description: 'Go 运行时堆上已分配且正在使用的内存。',
    unit: 'bytes',
    color: INFLUX_PALETTE.indigo
  }, 'influxdb_runtime_HeapAlloc')
]);

/**
 * InfluxDB v1 专业盘：叙事中心是高基数 (series) + 写入持久化完整性，
 * 不是通用 RDBMS 会话/表空间模型。仅 9 个指标，刻意做瘦盘。
 */
export const INFLUXDB_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'influxdb',
  pageTitle: 'InfluxDB 监控仪表盘',
  objectFallbackName: 'InfluxDB',
  instanceType: 'influxdb',
  collectionStatusQuery:
    "count({instance_type='influxdb', collect_type='database', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'database', 'Cardinality'],
  metrics,
  summaryCards: [
    card('influxdb_num_series', {
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [
        {
          label: 'Series 基数',
          detail: '所有库序列总数。持续膨胀是 InfluxDB v1 最常见的容量/性能风险，需控制 tag 基数。'
        }
      ]
    }),
    card('influxdb_write_req_rate', {
      icon: 'publish',
      compare: true,
      guide: [
        {
          label: '写入负载',
          detail: 'HTTP 写入请求速率。需与下方「失败/丢弃」成对看，有请求不等于写成功。'
        }
      ],
      footer: [{ label: '查询速率', metric: 'influxdb_query_req_rate', unit: 'cps' }]
    }),
    card('influxdb_points_fail_rate', {
      title: '持久化失败',
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: [
        {
          label: '写入失败',
          detail: '已接收但持久化失败的点速率，非零即存在数据丢失风险。'
        }
      ],
      footer: [
        { label: '丢弃', metric: 'influxdb_points_dropped_rate', unit: 'cps' },
        { label: '堆内存', metric: 'influxdb_heap_alloc', unit: 'bytes' }
      ]
    })
  ],
  charts: [
    chart({
      title: '读写请求',
      subtitle: '写入 vs 查询',
      guide: [
        { label: '写入', detail: 'HTTP 写入请求速率。' },
        { label: '查询', detail: 'HTTP 查询请求速率。' }
      ],
      series: [
        { metric: 'influxdb_write_req_rate', label: '写入', color: INFLUX_PALETTE.emerald, unit: 'cps' },
        { metric: 'influxdb_query_req_rate', label: '查询', color: INFLUX_PALETTE.cyan, unit: 'cps' }
      ]
    }),
    chart({
      title: '写入完整性',
      subtitle: '持久化失败 vs 丢弃',
      guide: [
        {
          label: '写入路径',
          detail: '失败=已接收但落盘失败；丢弃=持久化前被丢。两者抬升都意味着 ingest 不完整。'
        }
      ],
      series: [
        { metric: 'influxdb_points_fail_rate', label: '持久化失败', color: INFLUX_PALETTE.rose, unit: 'cps' },
        { metric: 'influxdb_points_dropped_rate', label: '丢弃', color: INFLUX_PALETTE.orange, unit: 'cps' }
      ]
    }),
    chart({
      title: 'HTTP 错误',
      subtitle: '5XX / 4XX / 认证失败',
      guide: [
        { label: '5XX', detail: '服务端错误。' },
        { label: '4XX', detail: '客户端/协议错误。' },
        { label: '认证失败', detail: '鉴权失败，可能是配置错误或扫描噪声。' }
      ],
      series: [
        { metric: 'influxdb_server_error_rate', label: '5XX', color: INFLUX_PALETTE.rose, unit: 'cps' },
        { metric: 'influxdb_client_error_rate', label: '4XX', color: INFLUX_PALETTE.amber, unit: 'cps' },
        { metric: 'influxdb_auth_fail_rate', label: '认证失败', color: INFLUX_PALETTE.indigo, unit: 'cps' }
      ]
    }),
    chart({
      title: '堆内存趋势',
      subtitle: 'HeapAlloc',
      guide: [{ label: '堆内存', detail: 'Go 运行时堆分配大小随时间变化。' }],
      series: [
        { metric: 'influxdb_heap_alloc', label: 'HeapAlloc', color: INFLUX_PALETTE.indigo, unit: 'bytes' }
      ]
    })
  ],
  statusPanels: [],
  ringPanels: [],
  barPanels: [],
  details: []
};
