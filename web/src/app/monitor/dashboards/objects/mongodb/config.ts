import { display, formulaMetric, palette, rateMetric, rawMetric } from '../common/metric-config';
import { MongoMetricConfig, TrendLegendItem } from './types';

export const MONGODB_COLLECTION_STATUS_QUERY =
  "count({instance_type='mongodb', collect_type='database', __$labels__}) by (instance_id)";

export const DASHBOARD_METRICS: MongoMetricConfig[] = [
  rawMetric('mongodb_uptime_ns', '运行时长', display('ns', palette.cornflower, 'MongoDB 实例自上次启动后的持续运行时间。')),
  rawMetric('mongodb_connections_current', '当前连接数', display('counts', palette.blue, '当前活跃客户端连接数量。')),
  rawMetric('mongodb_connections_available', '可用连接数', display('counts', palette.violet, '当前仍可使用的连接槽位数量。')),
  rawMetric('mongodb_open_connections', '打开连接数', display('counts', palette.teal, '当前打开连接总数，包括活跃和空闲连接。')),
  rateMetric('mongodb_commands_rate', '命令吞吐', display('cps', palette.blue, 'MongoDB 每秒处理命令的速率。')),
  rateMetric('mongodb_queries_rate', '查询吞吐', display('cps', palette.teal, 'MongoDB 每秒查询请求的速率。')),
  formulaMetric('mongodb_write_ops_rate', '写入吞吐',
    display('cps', palette.apricot, 'MongoDB 每秒插入、更新、删除操作的总速率。'),
    'rate(mongodb_inserts{__$labels__}[__$window__]) + rate(mongodb_updates{__$labels__}[__$window__]) + rate(mongodb_deletes{__$labels__}[__$window__])'
  ),
  formulaMetric('mongodb_latency_reads_avg', '读延迟',
    display('ms', palette.green, 'MongoDB 读请求的平均响应延迟。'),
    'rate(mongodb_latency_reads{__$labels__}[__$window__])/clamp_min(rate(mongodb_latency_reads_count{__$labels__}[__$window__]), 1e-6) / 1e6'
  ),
  formulaMetric('mongodb_latency_commands_avg', '命令延迟',
    display('ms', palette.violet, 'MongoDB 命令请求的平均响应延迟。'),
    'rate(mongodb_latency_commands{__$labels__}[__$window__])/clamp_min(rate(mongodb_latency_commands_count{__$labels__}[__$window__]), 1e-6) / 1e6'
  ),
  rateMetric('mongodb_page_faults_rate', '缺页频率', display('cps', palette.red, '缺页中断的发生速率，通常反映内存压力或工作集不匹配。')),
  rawMetric('mongodb_active_reads', '活跃读操作', display('counts', palette.blue, '当前正在执行的读操作数量。')),
  rawMetric('mongodb_active_writes', '活跃写操作', display('counts', palette.green, '当前正在执行的写操作数量。')),
  rawMetric('mongodb_queued_reads', '排队读操作', display('counts', palette.cornflower, '当前等待执行的读操作数量。')),
  rawMetric('mongodb_queued_writes', '排队写操作', display('counts', palette.apricot, '当前等待执行的写操作数量。')),
  rawMetric('mongodb_resident_megabytes', '常驻内存', display('mebibytes', palette.blue, 'MongoDB 进程实际驻留在物理内存中的大小。')),
  rawMetric('mongodb_vsize_megabytes', '虚拟内存', display('mebibytes', palette.gray, 'MongoDB 进程申请的虚拟内存空间大小。')),
  rawMetric('mongodb_tcmalloc_current_allocated_bytes', '已分配内存',
    display('bytes', palette.teal, '当前由 tcmalloc 分配并仍在使用的内存。')
  ),
  rawMetric('mongodb_wtcache_current_bytes', '缓存已用', display('bytes', palette.blue, 'WiredTiger 当前已占用的缓存大小。')),
  rawMetric('mongodb_wtcache_max_bytes_configured', '缓存上限', display('bytes', palette.gray, 'WiredTiger 配置的缓存容量上限。')),
  rawMetric('mongodb_wtcache_tracked_dirty_bytes', '脏数据', display('bytes', palette.apricot, 'WiredTiger 缓存中已修改但尚未落盘的数据量。')),
  formulaMetric('mongodb_wtcache_usage_ratio', '缓存使用率',
    display('percent', palette.blue, 'WiredTiger 已用缓存占配置上限的比例。'),
    'clamp_max(100 * max by (instance_id) (mongodb_wtcache_current_bytes{__$labels__}) / on(instance_id) clamp_min(max by (instance_id) (mongodb_wtcache_max_bytes_configured{__$labels__}), 1), 100)'
  ),
  formulaMetric('mongodb_wtcache_dirty_ratio', '脏数据占比',
    display('percent', palette.apricot, 'WiredTiger 脏数据占当前缓存的比例。'),
    'clamp_max(100 * max by (instance_id) (mongodb_wtcache_tracked_dirty_bytes{__$labels__}) / on(instance_id) clamp_min(max by (instance_id) (mongodb_wtcache_current_bytes{__$labels__}), 1), 100)'
  ),
  rateMetric('mongodb_net_in_bytes_count_rate', '网络入流量', display('byteps', palette.blue, 'MongoDB 接收网络数据的速率。')),
  rateMetric('mongodb_net_out_bytes_count_rate', '网络出流量', display('byteps', palette.green, 'MongoDB 返回网络数据的速率。')),
  rawMetric('mongodb_cursor_timed_out_count', '游标超时数', display('counts', palette.gold, '累计游标超时数量，用于观察长查询或游标管理问题。')),
  rawMetric('mongodb_assert_user', '用户断言', display('counts', palette.red, '累计用户断言数量，用于发现应用逻辑或数据异常信号。'))
];

export const DEFAULT_METRIC_COLORS = [
  '#2563EB',
  '#10B981',
  '#F97316',
  '#EF4444',
  '#06B6D4',
  '#6366F1',
  '#94A3B8',
  '#F59E0B'
];

export const TREND_LEGENDS: Record<string, TrendLegendItem[]> = {
  throughput: [
    { label: '命令吞吐', color: '#2563EB', primary: true },
    { label: '查询吞吐', color: '#06B6D4' },
    { label: '写入吞吐', color: '#F97316' }
  ],
  latency: [
    { label: '读延迟', color: '#10B981', primary: true },
    { label: '命令延迟', color: '#6366F1' }
  ],
  queue: [
    { label: '活跃读', color: '#2563EB', primary: true },
    { label: '活跃写', color: '#10B981' },
    { label: '排队读', color: '#6366F1' },
    { label: '排队写', color: '#F97316' }
  ],
  cache: [
    { label: '缓存已用', color: '#2563EB', primary: true },
    { label: '缓存上限', color: '#94A3B8', dashed: true }
  ],
  memory: [
    { label: '常驻内存', color: '#10B981', primary: true },
    { label: '虚拟内存', color: '#94A3B8' }
  ],
  network: [
    { label: '入流量', color: '#2563EB', primary: true },
    { label: '出流量', color: '#10B981' }
  ]
};
