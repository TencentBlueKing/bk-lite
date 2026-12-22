import { rawMetric, rateMetric } from '../common/metric-config';
import { MongoMetricConfig, TrendLegendItem } from './types';

export const MONGODB_COLLECTION_STATUS_QUERY =
  "count({instance_type='mongodb', collect_type='database', __$labels__}) by (instance_id)";

export const DASHBOARD_METRICS: MongoMetricConfig[] = [
  rawMetric('mongodb_uptime_ns', '运行时长', {
    description: 'MongoDB 实例自上次启动后的持续运行时间。',
    unit: 'ns',
    color: '#5b8ff9'
  }),
  rawMetric('mongodb_connections_current', '当前连接数', {
    description: '当前活跃客户端连接数量。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('mongodb_connections_available', '可用连接数', {
    description: '当前仍可使用的连接槽位数量。',
    unit: 'counts',
    color: '#8a5cff'
  }),
  rawMetric('mongodb_open_connections', '打开连接数', {
    description: '当前打开连接总数，包括活跃和空闲连接。',
    unit: 'counts',
    color: '#13c2c2'
  }),
  rateMetric('mongodb_commands_rate', '命令吞吐', {
    description: 'MongoDB 每秒处理命令的速率。',
    unit: 'cps',
    color: '#2f6bff'
  }),
  rateMetric('mongodb_queries_rate', '查询吞吐', {
    description: 'MongoDB 每秒查询请求的速率。',
    unit: 'cps',
    color: '#13c2c2'
  }),
  {
    name: 'mongodb_write_ops_rate',
    display_name: '写入吞吐',
    description: 'MongoDB 每秒插入、更新、删除操作的总速率。',
    unit: 'cps',
    query:
      'rate(mongodb_inserts{__$labels__}[__$window__]) + rate(mongodb_updates{__$labels__}[__$window__]) + rate(mongodb_deletes{__$labels__}[__$window__])',
    color: '#ff9f43'
  },
  {
    name: 'mongodb_latency_reads_avg',
    display_name: '读延迟',
    description: 'MongoDB 读请求的平均响应延迟。',
    unit: 'ms',
    query: 'rate(mongodb_latency_reads{__$labels__}[__$window__])/clamp_min(rate(mongodb_latency_reads_count{__$labels__}[__$window__]), 1e-6) / 1e6',
    color: '#27c274'
  },
  {
    name: 'mongodb_latency_commands_avg',
    display_name: '命令延迟',
    description: 'MongoDB 命令请求的平均响应延迟。',
    unit: 'ms',
    query: 'rate(mongodb_latency_commands{__$labels__}[__$window__])/clamp_min(rate(mongodb_latency_commands_count{__$labels__}[__$window__]), 1e-6) / 1e6',
    color: '#8a5cff'
  },
  rateMetric('mongodb_page_faults_rate', '缺页频率', {
    description: '缺页中断的发生速率，通常反映内存压力或工作集不匹配。',
    unit: 'cps',
    color: '#ff4d4f'
  }),
  rawMetric('mongodb_active_reads', '活跃读操作', {
    description: '当前正在执行的读操作数量。',
    unit: 'counts',
    color: '#2f6bff'
  }),
  rawMetric('mongodb_active_writes', '活跃写操作', {
    description: '当前正在执行的写操作数量。',
    unit: 'counts',
    color: '#27c274'
  }),
  rawMetric('mongodb_queued_reads', '排队读操作', {
    description: '当前等待执行的读操作数量。',
    unit: 'counts',
    color: '#5b8ff9'
  }),
  rawMetric('mongodb_queued_writes', '排队写操作', {
    description: '当前等待执行的写操作数量。',
    unit: 'counts',
    color: '#ff9f43'
  }),
  rawMetric('mongodb_resident_megabytes', '常驻内存', {
    description: 'MongoDB 进程实际驻留在物理内存中的大小。',
    unit: 'mebibytes',
    color: '#2f6bff'
  }),
  rawMetric('mongodb_vsize_megabytes', '虚拟内存', {
    description: 'MongoDB 进程申请的虚拟内存空间大小。',
    unit: 'mebibytes',
    color: '#9aa9bf'
  }),
  rawMetric('mongodb_tcmalloc_current_allocated_bytes', '已分配内存', {
    description: '当前由 tcmalloc 分配并仍在使用的内存。',
    unit: 'bytes',
    color: '#13c2c2'
  }),
  rawMetric('mongodb_wtcache_current_bytes', '缓存已用', {
    description: 'WiredTiger 当前已占用的缓存大小。',
    unit: 'bytes',
    color: '#2f6bff'
  }),
  rawMetric('mongodb_wtcache_max_bytes_configured', '缓存上限', {
    description: 'WiredTiger 配置的缓存容量上限。',
    unit: 'bytes',
    color: '#9aa9bf'
  }),
  rawMetric('mongodb_wtcache_tracked_dirty_bytes', '脏数据', {
    description: 'WiredTiger 缓存中已修改但尚未落盘的数据量。',
    unit: 'bytes',
    color: '#ff9f43'
  }),
  {
    name: 'mongodb_wtcache_usage_ratio',
    display_name: '缓存使用率',
    description: 'WiredTiger 已用缓存占配置上限的比例。',
    unit: 'percent',
    query:
      'clamp_max(100 * max by (instance_id) (mongodb_wtcache_current_bytes{__$labels__}) / on(instance_id) clamp_min(max by (instance_id) (mongodb_wtcache_max_bytes_configured{__$labels__}), 1), 100)',
    color: '#2f6bff'
  },
  {
    name: 'mongodb_wtcache_dirty_ratio',
    display_name: '脏数据占比',
    description: 'WiredTiger 脏数据占当前缓存的比例。',
    unit: 'percent',
    query:
      'clamp_max(100 * max by (instance_id) (mongodb_wtcache_tracked_dirty_bytes{__$labels__}) / on(instance_id) clamp_min(max by (instance_id) (mongodb_wtcache_current_bytes{__$labels__}), 1), 100)',
    color: '#ff9f43'
  },
  rateMetric('mongodb_net_in_bytes_count_rate', '网络入流量', {
    description: 'MongoDB 接收网络数据的速率。',
    unit: 'byteps',
    color: '#2f6bff'
  }),
  rateMetric('mongodb_net_out_bytes_count_rate', '网络出流量', {
    description: 'MongoDB 返回网络数据的速率。',
    unit: 'byteps',
    color: '#27c274'
  }),
  rawMetric('mongodb_cursor_timed_out_count', '游标超时数', {
    description: '累计游标超时数量，用于观察长查询或游标管理问题。',
    unit: 'counts',
    color: '#faad14'
  }),
  rawMetric('mongodb_assert_user', '用户断言', {
    description: '累计用户断言数量，用于发现应用逻辑或数据异常信号。',
    unit: 'counts',
    color: '#ff4d4f'
  })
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
