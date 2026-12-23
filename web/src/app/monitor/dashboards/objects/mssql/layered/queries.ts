import type { SimpleMetricConfig } from '../../common/simple-dashboard-core';
import { display, formulaMetric } from '../../common/metric-config';
import { MSSQL_PALETTE, mssqlMetrics } from '../metrics';

export const MSSQL_PRO_PALETTE = { ...MSSQL_PALETTE } as const;

export const MSSQL_PRO_NAMES = {
  uptime: 'sqlserver_server_properties_uptime',
  connections: 'sqlserver_user_connections_rate',
  batch: 'sqlserver_performance_value_rate',
  hit: 'sqlserver_buffer_cache_hit_ratio',
  processCpu: 'mssql_pro_process_cpu',
  idleCpu: 'mssql_pro_idle_cpu',
  readLatency: 'mssql_pro_read_latency',
  writeLatency: 'mssql_pro_write_latency',
  reads: 'mssql_pro_reads_rate',
  writes: 'mssql_pro_writes_rate',
  pageLife: 'mssql_pro_page_life',
  blocked: 'sqlserver_processes_blocked',
  deadlocks: 'mssql_pro_deadlocks_count',
  totalMemory: 'sqlserver_memory_total_server_memory_kb',
  targetMemory: 'sqlserver_memory_target_server_memory_kb',
  checkpoint: 'sqlserver_checkpoint_pages_rate',
  lazyWrites: 'sqlserver_lazy_writes_rate',
  grantsOutstanding: 'sqlserver_memory_grants_outstanding',
  grantsPending: 'sqlserver_memory_grants_pending',
  compilations: 'sqlserver_sql_compilations_rate',
  recompilations: 'sqlserver_sql_recompilations_rate',
  clerks: 'mssql_pro_clerks',
  logFlushes: 'sqlserver_log_flushes_rate',
  tempdbFree: 'sqlserver_tempdb_free_space_kb',
  versionStore: 'sqlserver_tempdb_version_store_size_kb',
  volumeUsed: 'sqlserver_volume_space_used_space_bytes',
  volumeTotal: 'sqlserver_volume_space_total_space_bytes',
  waitTime: 'mssql_pro_wait_time',
  signalWait: 'mssql_pro_signal_wait',
  resourceWait: 'mssql_pro_resource_wait',
  lockWaits: 'mssql_pro_lock_waits',
  runnable: 'mssql_pro_runnable_tasks',
  workers: 'mssql_pro_active_workers',
  requestCpu: 'mssql_pro_request_cpu',
  requestElapsed: 'mssql_pro_request_elapsed',
  requestWait: 'mssql_pro_request_wait'
} as const;

/**
 * 专业盘查询。
 * 与传统盘相同的模板沿用原指标名；口径不同的用新名字，避免切盘时复用到错误序列。
 * 测量名不加 mssql_ 前缀，也不另造 *_value。性能计数器走 sqlserver_performance_value{counter=...}。
 */
export const MSSQL_PRO_METRICS: SimpleMetricConfig[] = [
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.uptime), description: '实例自上次启动以来的持续运行时间。' },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.connections), description: '当前连到本实例的用户会话个数。' },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.batch),
    display_name: '批处理请求速率',
    description: '每秒完成的批处理请求数。'
  },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.hit),
    display_name: '缓冲池命中率',
    description: '缓冲池满足的数据页读取占比。'
  },
  formulaMetric(MSSQL_PRO_NAMES.processCpu, '进程 CPU',
    display('percent', MSSQL_PRO_PALETTE.blue, 'SQL Server 进程自身占用的计算资源比例，按近 5 分钟平均。'),
    'avg_over_time(sqlserver_cpu_sqlserver_process_cpu{__$labels__}[5m])'
  ),
  formulaMetric(MSSQL_PRO_NAMES.idleCpu, '系统空闲 CPU',
    display('percent', MSSQL_PRO_PALETTE.neutral, '操作系统空闲 CPU，仅作进程 CPU 的对照。'),
    'avg_over_time(sqlserver_cpu_system_idle_cpu{__$labels__}[5m])'
  ),
  formulaMetric(MSSQL_PRO_NAMES.readLatency, '数据库读取延迟',
    display('ms', MSSQL_PRO_PALETTE.blue, '数据库文件完成一次读取平均所需的时间。'),
    'sum by (instance_id) (rate(sqlserver_database_io_read_latency_ms{__$labels__}[__$window__])) / (sum by (instance_id) (rate(sqlserver_database_io_reads{__$labels__}[__$window__])) > 0)'
  ),
  formulaMetric(MSSQL_PRO_NAMES.writeLatency, '数据库写入延迟',
    display('ms', MSSQL_PRO_PALETTE.orange, '数据库文件完成一次写入平均所需的时间。'),
    'sum by (instance_id) (rate(sqlserver_database_io_write_latency_ms{__$labels__}[__$window__])) / (sum by (instance_id) (rate(sqlserver_database_io_writes{__$labels__}[__$window__])) > 0)'
  ),
  formulaMetric(MSSQL_PRO_NAMES.reads, '数据库读取次数',
    display('cps', MSSQL_PRO_PALETTE.blue, '数据库文件每秒的读取次数。'),
    'sum by (instance_id) (rate(sqlserver_database_io_reads{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.writes, '数据库写入次数',
    display('cps', MSSQL_PRO_PALETTE.emerald, '数据库文件每秒的写入次数。'),
    'sum by (instance_id) (rate(sqlserver_database_io_writes{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.pageLife, '页生命周期期望',
    display('s', MSSQL_PRO_PALETTE.cyan, '数据页在缓冲池中预计可停留的时间。'),
    'avg by (instance_id) (sqlserver_performance_value{counter="Page life expectancy", object=~".*Buffer Manager", __$labels__})'
  ),
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.blocked), description: '当前被其他会话堵住、正在等待的进程个数。' },
  formulaMetric(MSSQL_PRO_NAMES.deadlocks, '死锁次数',
    display('counts', MSSQL_PRO_PALETTE.rose, '当前时间范围内发生的死锁次数。'),
    'sum by (instance_id) (increase(sqlserver_performance_value{counter="Number of Deadlocks/sec", __$labels__}[__$window__]))'
  ),
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.totalMemory),
    description: '当前已提交给 SQL Server 的内存。'
  },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.targetMemory), description: '实例希望使用的目标内存。' },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.checkpoint),
    display_name: '检查点写页',
    description: '检查点写回脏页的速率。'
  },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.lazyWrites),
    display_name: '惰性写入',
    description: '内存紧张时惰性写入腾出缓冲的速率。'
  },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.grantsOutstanding), description: '已获得工作区内存的请求数。' },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.grantsPending), description: '仍在排队等待授予的请求数。' },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.compilations),
    display_name: 'SQL 编译',
    description: '每秒新编译的语句计划数。'
  },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.recompilations),
    display_name: 'SQL 重编译',
    description: '每秒重新编译的语句计划数。'
  },
  {
    ...formulaMetric(MSSQL_PRO_NAMES.clerks, '内存用途构成',
      display('kibibytes', MSSQL_PRO_PALETTE.indigo, '按用途查看各类内存占用的大小，便于判断内存主要花在哪里。'),
      'topk(8, sum by (clerk_type) (sqlserver_memory_clerks_size_kb{__$labels__}))'
    ),
    dimensions: [{ name: 'clerk_type', description: '用途' }]
  },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.logFlushes),
    display_name: '事务日志刷写',
    description: '事务日志每秒刷到磁盘的次数。'
  },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.tempdbFree) },
  {
    ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.versionStore),
    display_name: 'TempDB 版本存储',
    description: '版本存储占用的大小。'
  },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.volumeUsed), description: '数据与日志所在卷已使用的空间。' },
  { ...mssqlMetrics.lookup(MSSQL_PRO_NAMES.volumeTotal), description: '数据与日志所在卷的总容量。' },
  formulaMetric(MSSQL_PRO_NAMES.waitTime, '总等待',
    display('msps', MSSQL_PRO_PALETTE.indigo, '各类等待消耗的时间。'),
    'sum by (instance_id) (rate(sqlserver_waitstats_wait_time_ms{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.signalWait, '信号等待',
    display('msps', MSSQL_PRO_PALETTE.orange, '等待 CPU 调度的时间。'),
    'sum by (instance_id) (rate(sqlserver_waitstats_signal_wait_time_ms{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.resourceWait, '资源等待',
    display('msps', MSSQL_PRO_PALETTE.cyan, '等待锁、I/O 等外部资源的时间。'),
    'sum by (instance_id) (rate(sqlserver_waitstats_resource_wait_ms{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.lockWaits, '锁等待',
    display('cps', MSSQL_PRO_PALETTE.orange, '锁等待发生的频繁程度。'),
    'sum by (instance_id) (rate(sqlserver_performance_value{counter="Lock Waits/sec", __$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.runnable, '可运行任务',
    display('counts', MSSQL_PRO_PALETTE.amber, '当前可运行但尚未获得 CPU 的任务数。'),
    'sum by (instance_id) (sqlserver_schedulers_runnable_tasks_count{__$labels__})'
  ),
  formulaMetric(MSSQL_PRO_NAMES.workers, '活动工作线程',
    display('counts', MSSQL_PRO_PALETTE.blue, '调度器上的活动工作线程数。'),
    'sum by (instance_id) (sqlserver_schedulers_active_workers_count{__$labels__})'
  ),
  formulaMetric(MSSQL_PRO_NAMES.requestCpu, '请求计算耗时',
    display('msps', MSSQL_PRO_PALETTE.blue, '正在执行的请求花在计算上的耗时。'),
    'sum by (instance_id) (rate(sqlserver_requests_cpu_time_ms{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.requestElapsed, '请求总耗时',
    display('msps', MSSQL_PRO_PALETTE.indigo, '正在执行的请求的总耗时。'),
    'sum by (instance_id) (rate(sqlserver_requests_total_elapsed_time_ms{__$labels__}[__$window__]))'
  ),
  formulaMetric(MSSQL_PRO_NAMES.requestWait, '请求等待耗时',
    display('msps', MSSQL_PRO_PALETTE.orange, '正在执行的请求花在等待上的耗时。'),
    'sum by (instance_id) (rate(sqlserver_requests_wait_time_ms{__$labels__}[__$window__]))'
  )
];

export const MSSQL_PRO_METRIC_NAMES = MSSQL_PRO_METRICS.map((item) => item.name);

/** 等待类别排行。按类别汇总等待时间，不把累计等待次数当成当前等待个数。 */
export const MSSQL_PRO_WAIT_CATEGORY_QUERY = 'topk(8, sum by (wait_category) (rate(sqlserver_waitstats_wait_time_ms{__$labels__}[__$window__])))';

const trendMetrics = new Map(MSSQL_PRO_METRICS.map((metric) => [metric.name, metric]));

export function mssqlTrendSeries(key: keyof typeof MSSQL_PRO_NAMES, label?: string) {
  const name = MSSQL_PRO_NAMES[key];
  const metric = trendMetrics.get(name);
  if (!metric) throw new Error(`Unknown MSSQL metric: ${name}`);
  return { name, label: label ?? metric.display_name, color: metric.color, unit: metric.unit };
}
