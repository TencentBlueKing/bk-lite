import { dashboardMetrics, display, formulaMetric, palette } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

const { metrics, series, card, chart } = dashboardMetrics([
  formulaMetric('heapUsageRatio', '堆使用率',
    display('percent', palette.blue, 'JVM 已用堆内存占最大堆内存的比例，不含非堆内存。'),
    '100 * jvm_memory_usage_used_value{type="Heap",__$labels__} / clamp_min(jvm_memory_usage_max_value{type="Heap",__$labels__}, 1)'
  ),
  formulaMetric('heapUsed', '堆已用内存',
    display('bytes', palette.blue, 'JVM 当前实际使用的堆内存，不含非堆内存。'),
    'jvm_memory_usage_used_value{type="Heap",__$labels__}'
  ),
  formulaMetric('heapCommitted', '堆已提交内存',
    display('bytes', palette.teal, 'JVM 已向操作系统申请的堆内存，不含非堆内存。'),
    'jvm_memory_usage_committed_value{type="Heap",__$labels__}'
  ),
  formulaMetric('heapMax', '最大堆内存',
    display('bytes', palette.violet, 'JVM 配置允许使用的最大堆内存，不含非堆内存。'),
    'jvm_memory_usage_max_value{type="Heap",__$labels__}'
  ),
  formulaMetric('threads', '当前线程数',
    display('counts', palette.orange, 'JVM 当前正在运行的线程数。'),
    'jvm_threads_count_value{__$labels__}'
  ),
  formulaMetric('daemonThreads', '守护线程数',
    display('counts', palette.teal, 'JVM 当前活跃的守护线程数。'),
    'jvm_threads_daemon_count_value{__$labels__}'
  ),
  formulaMetric('peakThreads', '峰值线程数',
    display('counts', palette.violet, 'JVM 运行期间达到的线程数峰值。'),
    'jvm_threads_peak_count_value{__$labels__}'
  ),
  formulaMetric('totalStartedThreads', '累计启动线程数',
    display('counts', palette.indigo, 'JVM 启动以来创建并启动的线程总数。'),
    'jvm_threads_total_started_count_value{__$labels__}'
  ),
  formulaMetric('gcTimeRatio', 'GC 时间占比',
    display('percent', palette.red, '所选时间窗口内 GC 占用运行时间的比例。'),
    '100 * sum(rate(jvm_gc_collectiontime_seconds_value{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('gcCountRate', 'GC 频率',
    display('cps', palette.orange, '所选时间窗口内每秒执行的 GC 次数。'),
    'sum(rate(jvm_gc_collectioncount_value{__$labels__}[__$window__])) by (instance_id)'
  ),
  formulaMetric('memoryPoolUsed', '内存池累计已用',
    display('bytes', palette.violet, '所有 JVM 内存池当前已用内存的合计。'),
    'sum(jvm_memorypool_usage_used_value{__$labels__}) by (instance_id)'
  ),
  formulaMetric('memoryPoolCommitted', '内存池累计已提交',
    display('bytes', palette.blue, '所有 JVM 内存池当前已提交内存的合计。'),
    'sum(jvm_memorypool_usage_committed_value{__$labels__}) by (instance_id)'
  ),
  formulaMetric('bufferUsed', 'NIO 缓冲总已用',
    display('bytes', palette.teal, '所有 Java NIO 缓冲池当前已用内存的合计。'),
    'sum(jvm_bufferpool_memoryused_value{__$labels__}) by (instance_id)'
  ),
  formulaMetric('bufferCapacity', 'NIO 缓冲总容量',
    display('bytes', palette.indigo, '所有 Java NIO 缓冲池总容量的合计。'),
    'sum(jvm_bufferpool_totalcapacity_value{__$labels__}) by (instance_id)'
  ),
  formulaMetric('physicalFree', '宿主可用内存',
    display('bytes', palette.green, 'JVM 所在宿主机当前可用物理内存。'),
    'jvm_os_memory_physical_free_value{__$labels__}'
  ),
  formulaMetric('physicalTotal', '宿主总内存',
    display('bytes', palette.violet, 'JVM 所在宿主机物理内存总量。'),
    'jvm_os_memory_physical_total_value{__$labels__}'
  ),
  formulaMetric('swapFree', '可用交换空间',
    display('bytes', palette.teal, 'JVM 所在宿主机当前可用交换空间。'),
    'jvm_os_memory_swap_free_value{__$labels__}'
  )
]);

export const JVM_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'jvm',
  pageTitle: 'JVM 监控仪表盘',
  objectFallbackName: 'JVM',
  instanceType: 'jvm',
  collectionStatusQuery: "max(1 - jmx_scrape_error_gauge{instance_type='jvm', __$labels__}) by (instance_id)",
  metaItems: ['JVM-JMX', 'jmx'],
  metrics,
  summaryCards: [
    card('heapUsageRatio', { unit: false, icon: 'memory', compare: true, compareFavorableDirection: 'down', guide: [{ label: '堆容量风险', detail: '持续逼近 100% 时，优先排查内存泄漏、堆配置和 GC 压力。' }], footer: [{ label: '已用', metric: 'heapUsed', unit: 'bytes' }, { label: '已提交', metric: 'heapCommitted', unit: 'bytes' }, { label: '上限', metric: 'heapMax', unit: 'bytes' }] }),
    card('gcTimeRatio', { unit: false, icon: 'clock', compare: true, compareFavorableDirection: 'down', guide: [{ label: 'GC 开销', detail: '所选时间窗口内 GC 实际占用的时间比例；升高表示应用有效执行时间被回收挤占。' }], footer: [{ label: 'GC 频率', metric: 'gcCountRate', unit: 'cps' }] }),
    card('threads', { unit: false, icon: 'node', compare: true, compareFavorableDirection: 'down', guide: [{ label: '线程异常', detail: '持续高于历史水平时，结合守护线程和峰值线程判断请求堆积或线程泄漏。' }], footer: [{ label: '守护线程', metric: 'daemonThreads', unit: 'counts' }, { label: '历史峰值', metric: 'peakThreads', unit: 'counts' }] })
  ],
  charts: [
    chart({ title: '堆容量趋势', subtitle: '已用、已提交与最大堆内存', guide: [{ label: '堆容量', detail: '已用内存接近已提交或最大堆内存时，GC 压力与 OOM 风险上升；虚线为最大堆上限。' }], series: [series('heapUsed', '已用'), series('heapCommitted', '已提交'), { metric: 'heapMax', label: '最大堆', color: '#9aa9bf', unit: 'bytes', style: 'limit' }] }),
    chart({ title: '线程趋势', subtitle: '当前、守护与历史峰值线程数', guide: '当前线程接近历史峰值或持续抬升时，排查线程池饱和、阻塞调用与线程泄漏。', series: [series('threads', '当前线程'), series('daemonThreads', '守护线程'), { metric: 'peakThreads', label: '历史峰值', color: '#9aa9bf', unit: 'counts', style: 'limit' }] }),
    chart({ title: 'GC 开销趋势', subtitle: 'GC 时间占比', guide: [{ label: 'GC 开销', detail: '这是速率换算后的时间占比，不展示不可直接比较的累计 GC 时长。' }], series: [series('gcTimeRatio')] }),
    chart({ title: 'GC 频率趋势', subtitle: '每秒 GC 次数', guide: [{ label: 'GC 频率', detail: '频率与 GC 时间占比分开呈现；两者同时升高时，优先排查堆压力和对象分配。' }], series: [series('gcCountRate')] })
  ],
  details: [
    { title: '内存池与缓冲', subtitle: '汇总观察内存池与 NIO 缓冲的总量压力。', rows: [{ label: '内存池累计已用', metric: 'memoryPoolUsed', unit: 'bytes', tone: 'warning' }, { label: '内存池累计已提交', metric: 'memoryPoolCommitted', unit: 'bytes' }, { label: 'NIO 缓冲总已用', metric: 'bufferUsed', unit: 'bytes', tone: 'warning' }, { label: 'NIO 缓冲总容量', metric: 'bufferCapacity', unit: 'bytes' }] },
    { title: '宿主资源与线程生命周期', subtitle: '用于判断 JVM 压力是否受到宿主机资源约束。', rows: [{ label: '宿主可用内存', metric: 'physicalFree', unit: 'bytes', tone: 'warning' }, { label: '宿主总内存', metric: 'physicalTotal', unit: 'bytes' }, { label: '可用交换空间', metric: 'swapFree', unit: 'bytes', tone: 'warning' }, { label: '累计启动线程', metric: 'totalStartedThreads', unit: 'counts' }] }
  ]
};
