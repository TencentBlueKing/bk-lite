import { dashboardMetrics, display, formulaMetric, palette, rateMetric, rawMetric } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const { metrics, series, card, chart } = dashboardMetrics([
  // ── Raw metrics ──
  rawMetric('tomcat_connector_request_count', '请求处理总量', display('counts', palette.blue, 'Tomcat Connector 累计处理请求数量。')),
  rawMetric('tomcat_connector_error_count', '错误请求总量', display('counts', palette.red, 'Tomcat Connector 累计错误请求数量。')),
  rawMetric('tomcat_connector_bytes_received', '接收字节总量', display('bytes', palette.teal, 'Tomcat Connector 累计接收字节数。')),
  rawMetric('tomcat_connector_bytes_sent', '发送字节总量', display('bytes', palette.green, 'Tomcat Connector 累计发送字节数。')),
  rawMetric('tomcat_connector_processing_time', '累计处理耗时', display('ms', palette.violet, 'Tomcat Connector 累计请求处理耗时。')),
  rawMetric('tomcat_connector_max_time', '最大处理耗时', display('ms', palette.purple, 'Tomcat Connector 单次请求最大处理耗时。')),
  rawMetric('tomcat_connector_current_thread_count', '当前线程数', display('counts', palette.blue, 'Tomcat Connector 当前线程数量。')),
  rawMetric('tomcat_connector_current_threads_busy', '忙碌线程数',
    display('counts', palette.orange, 'Tomcat Connector 当前忙碌线程数量。')
  ),
  rawMetric('tomcat_connector_max_threads', '最大线程数', display('counts', palette.gray, 'Tomcat Connector 最大线程数量。')),
  rawMetric('tomcat_jvm_memory_free', 'JVM 空闲内存', display('bytes', palette.green, 'Tomcat JVM 当前空闲内存大小。')),
  rawMetric('tomcat_jvm_memory_total', 'JVM 已分配内存', display('bytes', palette.blue, 'Tomcat JVM 当前已分配内存大小。')),
  rawMetric('tomcat_jvm_memory_max', 'JVM 最大内存', display('bytes', palette.gray, 'Tomcat JVM 最大可用内存。')),
  rawMetric('tomcat_jvm_memorypool_used', 'MemoryPool 已用', display('bytes', palette.violet, 'Tomcat JVM MemoryPool 已用内存。')),
  rawMetric('tomcat_jvm_memorypool_committed', 'MemoryPool 已提交',
    display('bytes', palette.blue, 'Tomcat JVM MemoryPool 已提交内存。')
  ),
  rawMetric('tomcat_jvm_memorypool_max', 'MemoryPool 最大', display('bytes', palette.gray, 'Tomcat JVM MemoryPool 最大内存。')),
  rateMetric('tomcat_connector_request_count_rate', '请求处理速率', display('cps', palette.blue, 'Tomcat Connector 请求处理速率。')),
  rateMetric('tomcat_connector_error_count_rate', '错误请求速率', display('cps', palette.red, 'Tomcat Connector 错误请求速率。')),
  rateMetric('tomcat_connector_bytes_sent_rate', '数据发送速率', display('byteps', palette.green, 'Tomcat Connector 数据发送速率。')),
  formulaMetric('tomcat_connector_current_thread_utilization', '线程池利用率',
    display('percent', palette.orange, 'Tomcat Connector 线程池利用率（忙碌线程 / 最大线程 × 100）。'),
    'tomcat_connector_current_threads_busy{__$labels__} / clamp_min(tomcat_connector_max_threads{__$labels__}, 1) * 100'
  ),
  // ── Derived metrics ──
  formulaMetric('tomcat_connector_current_threads_free', '空闲线程数',
    display('counts', palette.green, '由最大线程数和忙碌线程数推导出的可用线程数量。'),
    'clamp_min(tomcat_connector_max_threads{__$labels__} - tomcat_connector_current_threads_busy{__$labels__}, 0)'
  ),
  formulaMetric('tomcat_jvm_heap_used_pct', 'JVM 堆使用率',
    display('percent', palette.violet, '由已分配内存、空闲内存和最大内存推导出的 JVM 堆使用率（(total - free) / max × 100）。'),
    'clamp_max(100 * ((tomcat_jvm_memory_total{__$labels__} - tomcat_jvm_memory_free{__$labels__}) / clamp_min(tomcat_jvm_memory_max{__$labels__}, 1)), 100)'
  ),
  formulaMetric('tomcat_connector_error_rate_pct', '错误请求占比',
    display('percent', palette.violet, '由错误请求速率与总请求速率推导出的错误占比（error_rate / request_rate × 100）。'),
    '100 * (rate(tomcat_connector_error_count{__$labels__}[__$window__]) / clamp_min(rate(tomcat_connector_request_count{__$labels__}[__$window__]), 1e-6))'
  )
]);

export const TOMCAT_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'tomcat',
  pageTitle: 'Tomcat 监控仪表盘',
  objectFallbackName: 'Tomcat',
  instanceType: 'tomcat',
  collectionStatusQuery: "count({instance_type='tomcat', collect_type='middleware', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'middleware'],
  metrics,
  summaryCards: [
    card('tomcat_connector_current_thread_utilization', {
      icon: 'node',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '忙碌线程相对线程池容量的比例，持续逼近 100% 说明线程池面临饱和风险，需扩容或限流。',
      footer: [
        { label: '忙碌线程', metric: 'tomcat_connector_current_threads_busy', unit: 'counts' },
        { label: '最大线程', metric: 'tomcat_connector_max_threads', unit: 'counts' }
      ]
    }),
    card('tomcat_connector_error_rate_pct', {
      title: '错误占比',
      color: '#ff4d4f',
      icon: 'api',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '错误请求数占总请求数的百分比;持续偏高需排查接口报错与下游依赖。',
      footer: [
        { label: '错误速率', metric: 'tomcat_connector_error_count_rate', unit: 'cps' }
      ]
    }),
    card('tomcat_connector_request_count_rate', {
      icon: 'thunder',
      guide: 'Tomcat 每秒处理请求数量，反映实时业务吞吐，结合错误速率判断服务健康度。',
      footer: [{ label: '错误速率', metric: 'tomcat_connector_error_count_rate', unit: 'cps' }]
    }),
    card('tomcat_jvm_heap_used_pct', {
      icon: 'memory',
      compare: true,
      compareFavorableDirection: 'down',
      guide: 'JVM 堆已用内存占最大堆大小的比例，逼近 100% 时触发 GC 频繁或 OOM，需扩容堆或排查内存泄漏。',
      footer: [
        { label: '空闲内存', metric: 'tomcat_jvm_memory_free', unit: 'bytes' }
      ]
    }),
    card('tomcat_connector_max_time', {
      icon: 'clock',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '单次请求最大处理耗时，反映极端慢请求表现，持续偏高需排查慢接口或下游依赖。',
      footer: [
        { label: '请求速率', metric: 'tomcat_connector_request_count_rate', unit: 'cps' }
      ]
    })
  ],
  charts: [
    chart({
      title: '请求错误趋势',
      subtitle: '请求速率、错误速率',
      guide: [{ label: '请求错误', detail: '对比请求处理速率与错误请求速率（均为每秒次数），识别可靠性波动。' }],
      series: [
        series('tomcat_connector_request_count_rate', '请求速率'),
        series('tomcat_connector_error_count_rate', '错误速率')
      ]
    }),
    chart({
      title: '线程池趋势',
      subtitle: '当前、忙碌、最大',
      guide: [{ label: '线程池', detail: '对比当前线程、忙碌线程和最大线程数，判断线程池容量压力。忙碌线程持续逼近最大线程数说明线程池趋于饱和。' }],
      series: [
        series('tomcat_connector_current_thread_count', '当前线程'),
        series('tomcat_connector_current_threads_busy', '忙碌线程'),
        { metric: 'tomcat_connector_max_threads', label: '最大线程', color: '#8a5cff', unit: 'counts', style: 'limit' }
      ]
    }),
    {
      title: 'JVM 内存趋势',
      subtitle: '空闲、已分配、最大',
      metric: 'tomcat_jvm_memory_total',
      guide: [{ label: 'JVM 内存', detail: '对比 JVM 空闲、已分配和最大内存，判断 JVM 堆容量状态。虚线为最大堆上限，实线收敛说明内存压力增大。' }],
      series: [
        series('tomcat_jvm_memory_free', '空闲内存'),
        series('tomcat_jvm_memory_total', '已分配内存'),
        { metric: 'tomcat_jvm_memory_max', label: '最大内存', color: '#9aa9bf', unit: 'bytes', style: 'limit' }
      ]
    },
    chart({
      title: '发送流量趋势',
      subtitle: '发送速率（接收速率为采集缺口，暂不展示）',
      lines: [
        { metric: 'tomcat_connector_bytes_sent_rate', label: '发送流量', detail: 'Tomcat Connector 数据发送速率变化。注：接收速率当前为采集缺口，若需监控接收侧流量请扩展 Telegraf 采集配置。' }
      ]
    }),
    chart({
      title: 'MemoryPool 趋势',
      subtitle: '已用、提交、最大',
      guide: [{ label: 'MemoryPool', detail: '对比 MemoryPool 已用、已提交和最大内存，识别内存池压力。虚线为内存池上限。' }],
      series: [
        series('tomcat_jvm_memorypool_used', '已用'),
        series('tomcat_jvm_memorypool_committed', '已提交'),
        { metric: 'tomcat_jvm_memorypool_max', label: '最大', color: '#9aa9bf', unit: 'bytes', style: 'limit' }
      ]
    })
  ],
  ringPanels: [
    {
      title: '线程池占用分布',
      subtitle: '忙碌、空闲',
      centerMetric: 'tomcat_connector_current_thread_utilization',
      centerCaption: '线程池利用率',
      centerUnit: 'percent',
      guide: [{ label: '线程池分布', detail: '按忙碌和空闲线程拆分当前线程池使用状态，中心为利用率百分比。' }],
      segments: [
        { label: '忙碌线程', metric: 'tomcat_connector_current_threads_busy', color: '#ff8a1f', unit: 'counts' },
        { label: '空闲线程', metric: 'tomcat_connector_current_threads_free', color: '#27c274', unit: 'counts' }
      ]
    }
  ],
  details: [],
  barPanels: []
};
