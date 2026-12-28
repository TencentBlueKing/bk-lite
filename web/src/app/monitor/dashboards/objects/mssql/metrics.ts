import { dashboardMetrics, display, formulaMetric, rateMetric, rawMetric, vividPalette } from '../common/metric-config';
import type { SimpleMetricConfig } from '../common/simple-dashboard-core';

const sqlCounterMetric = (
  name: string,
  display_name: string,
  counter: string,
  { description, unit, color }: Pick<SimpleMetricConfig, 'description' | 'unit' | 'color'>,
  mode: 'value' | 'rate' = 'value'
): SimpleMetricConfig => {
  const source = `sqlserver_performance_value{counter="${counter}", __$labels__}`;
  const query = mode === 'rate' ? `rate(${source}[__$window__])` : source;
  return { name, display_name, description, unit, query, color };
};

export const MSSQL_PALETTE = { ...vividPalette, neutral: '#94A3B8' } as const;

export const mssqlMetrics = dashboardMetrics([
  rawMetric('sqlserver_server_properties_uptime', '运行时长',
    display('s', MSSQL_PALETTE.indigo, 'SQL Server 实例自上次启动以来的持续运行时间。')
  ),
  formulaMetric('sqlserver_cpu_sqlserver_process_cpu_avg', '进程 CPU 使用率',
    display('percent', MSSQL_PALETTE.blue, 'SQL Server 数据库进程的 CPU 使用率。'),
    'avg_over_time(sqlserver_cpu_sqlserver_process_cpu{__$labels__}[__$window__])'
  ),
  formulaMetric('sqlserver_cpu_system_idle_cpu_avg', '系统空闲 CPU',
    display('percent', MSSQL_PALETTE.neutral, '操作系统整体空闲 CPU 百分比。'),
    'avg_over_time(sqlserver_cpu_system_idle_cpu{__$labels__}[__$window__])'
  ),
  formulaMetric('sqlserver_database_io_read_latency_ms', '数据库读延迟',
    display('ms', MSSQL_PALETTE.blue, '数据库文件完成一次读取平均花费的时间。'),
    'avg without (database) (rate(sqlserver_database_io_read_latency_ms{__$labels__}[__$window__]) / (rate(sqlserver_database_io_reads{__$labels__}[__$window__]) > 0))'
  ),
  formulaMetric('sqlserver_database_io_write_latency_ms', '数据库写延迟',
    display('ms', MSSQL_PALETTE.orange, '数据库文件完成一次写入平均花费的时间。'),
    'avg without (database) (rate(sqlserver_database_io_write_latency_ms{__$labels__}[__$window__]) / (rate(sqlserver_database_io_writes{__$labels__}[__$window__]) > 0))'
  ),
  formulaMetric('sqlserver_database_io_reads_rate', '数据库读取速率',
    display('cps', MSSQL_PALETTE.blue, '数据库文件读操作速率。'),
    'sum without (database) (rate(sqlserver_database_io_reads{__$labels__}[__$window__]))'
  ),
  formulaMetric('sqlserver_database_io_writes_rate', '数据库写入速率',
    display('cps', MSSQL_PALETTE.emerald, '数据库文件写操作速率。'),
    'sum without (database) (rate(sqlserver_database_io_writes{__$labels__}[__$window__]))'
  ),
  rawMetric('sqlserver_memory_clerks_size_kb', '内存 Clerk 大小',
    display('kibibytes', MSSQL_PALETTE.indigo, 'SQL Server 内部内存 Clerk 分配大小。')
  ),
  formulaMetric('sqlserver_performance_value_rate', '批量请求速率',
    display('cps', MSSQL_PALETTE.emerald, 'SQL Server 处理批量请求的速率。'),
    'rate(sqlserver_performance_value{counter=~"Batch Requests/sec", __$labels__}[__$window__])'
  ),
  sqlCounterMetric('sqlserver_checkpoint_pages_rate', '检查点写页速率', 'Checkpoint pages/sec', display('cps', MSSQL_PALETTE.blue, '检查点进程将脏页刷写到磁盘的速率。'), 'rate'),
  sqlCounterMetric('sqlserver_lazy_writes_rate', '惰性写入速率', 'Lazy writes/sec', display('cps', MSSQL_PALETTE.indigo, '惰性写入器为腾出缓冲池空间而刷写页面的速率。'), 'rate'),
  sqlCounterMetric('sqlserver_memory_grants_pending', '等待内存授予的请求数', 'Memory Grants Pending',
    display('counts', MSSQL_PALETTE.orange, '当前等待执行内存授予的查询数量。')
  ),
  sqlCounterMetric('sqlserver_memory_grants_outstanding', '已授予内存的请求数', 'Memory Grants Outstanding',
    display('counts', MSSQL_PALETTE.blue, '当前已获得查询工作区内存但尚未完成的请求数。')
  ),
  sqlCounterMetric('sqlserver_memory_target_server_memory_kb', '目标 Server Memory', 'Target Server Memory (KB)',
    display('kibibytes', MSSQL_PALETTE.neutral, 'SQL Server 目标内存大小。')
  ),
  sqlCounterMetric('sqlserver_memory_total_server_memory_kb', '当前 Server Memory', 'Total Server Memory (KB)',
    display('kibibytes', MSSQL_PALETTE.indigo, 'SQL Server 当前已提交的内存大小。')
  ),
  sqlCounterMetric('sqlserver_tempdb_free_space_kb', 'TempDB 可用空间', 'Free Space in tempdb (KB)',
    display('kibibytes', MSSQL_PALETTE.emerald, 'TempDB 当前可用空间。')
  ),
  sqlCounterMetric('sqlserver_tempdb_version_store_size_kb', 'TempDB 版本存储大小', 'Version Store Size (KB)',
    display('kibibytes', MSSQL_PALETTE.amber, 'TempDB 当前版本存储大小。')
  ),
  sqlCounterMetric('sqlserver_log_flushes_rate', '事务日志刷写速率', 'Log Flushes/sec', display('cps', MSSQL_PALETTE.cyan, '事务日志刷写速率。'), 'rate'),
  sqlCounterMetric('sqlserver_processes_blocked', '阻塞进程数', 'Processes blocked',
    display('counts', MSSQL_PALETTE.rose, '当前被阻塞的 SQL Server 进程数量。')
  ),
  sqlCounterMetric('sqlserver_deadlocks_rate', '死锁速率', 'Number of Deadlocks/sec', display('cps', MSSQL_PALETTE.rose, 'SQL Server 死锁发生速率。'), 'rate'),
  sqlCounterMetric('sqlserver_sql_compilations_rate', 'SQL 编译速率', 'SQL Compilations/sec', display('cps', MSSQL_PALETTE.cyan, 'SQL 语句编译速率。'), 'rate'),
  sqlCounterMetric('sqlserver_sql_recompilations_rate', 'SQL 重编译速率', 'SQL Re-Compilations/sec', display('cps', MSSQL_PALETTE.amber, 'SQL 语句重编译速率。'), 'rate'),
  formulaMetric('sqlserver_page_life_expectancy', '页面生命周期',
    display('s', MSSQL_PALETTE.cyan, '数据页在缓冲池中平均停留时间。'),
    'sqlserver_performance_value{counter="Page life expectancy", object=~".*Buffer Manager", __$labels__}'
  ),
  sqlCounterMetric('sqlserver_buffer_cache_hit_ratio', '缓冲区命中率', 'Buffer cache hit ratio',
    display('percent', MSSQL_PALETTE.emerald, '从缓冲池满足数据页读取的百分比。')
  ),
  sqlCounterMetric('sqlserver_user_connections_rate', '用户连接数', 'User Connections',
    display('counts', MSSQL_PALETTE.indigo, '当前连接到 SQL Server 实例的用户数量。')
  ),
  sqlCounterMetric('sqlserver_lock_wait_time_rate', '锁等待速率', 'Lock Waits/sec', display('cps', MSSQL_PALETTE.orange, '锁等待发生速率。'), 'rate'),
  rawMetric('sqlserver_schedulers_active_workers_count', '活跃工作线程数',
    display('counts', MSSQL_PALETTE.blue, '调度器上当前执行任务的活跃工作线程数。')
  ),
  rawMetric('sqlserver_schedulers_runnable_tasks_count', '可运行任务数',
    display('counts', MSSQL_PALETTE.amber, '就绪等待 CPU 执行的任务数。')
  ),
  formulaMetric('sqlserver_waitstats_waiting_tasks_count', '等待任务发生率',
    display('cps', MSSQL_PALETTE.rose, '每秒新进入等待的任务次数。'),
    'rate(sqlserver_waitstats_waiting_tasks_count{__$labels__}[__$window__])'
  ),
  rateMetric('sqlserver_requests_cpu_time_ms_rate', '请求 CPU 时间速率',
    display('msps', MSSQL_PALETTE.blue, '请求消耗 CPU 时间的速率（ms/s）。')
  ),
  rateMetric('sqlserver_requests_logical_reads_rate', '请求逻辑读速率', display('cps', MSSQL_PALETTE.cyan, '请求逻辑读操作速率。')),
  rateMetric('sqlserver_requests_total_elapsed_time_ms_rate', '请求总耗时速率',
    display('msps', MSSQL_PALETTE.indigo, '请求总执行时间速率（ms/s）。')
  ),
  rateMetric('sqlserver_requests_wait_time_ms_rate', '请求等待时间速率',
    display('msps', MSSQL_PALETTE.orange, '请求等待资源时间速率（ms/s）。')
  ),
  formulaMetric('sqlserver_waitstats_resource_wait_ms', '资源等待速率',
    display('msps', MSSQL_PALETTE.cyan, '等待外部资源的时间速率（ms/s）。'),
    'rate(sqlserver_waitstats_resource_wait_ms{__$labels__}[__$window__])'
  ),
  rateMetric('sqlserver_waitstats_wait_time_ms_rate', '等待时间速率',
    display('msps', MSSQL_PALETTE.indigo, 'SQL Server 各类等待类型累计等待时间速率（ms/s）。')
  ),
  rateMetric('sqlserver_waitstats_signal_wait_time_ms_rate', '信号等待速率',
    display('msps', MSSQL_PALETTE.orange, '等待 CPU 调度器的时间速率（ms/s）。')
  ),
  formulaMetric('sqlserver_volume_space_available_space_bytes', '卷可用空间',
    display('bytes', MSSQL_PALETTE.cyan, '存储卷的可用空间。'),
    'sum by (instance_id) (sqlserver_volume_space_available_space_bytes{__$labels__})'
  ),
  formulaMetric('sqlserver_volume_space_total_space_bytes', '卷总空间',
    display('bytes', MSSQL_PALETTE.neutral, '存储卷的总容量（多卷按实例求和）。'),
    'sum by (instance_id) (sqlserver_volume_space_total_space_bytes{__$labels__})'
  ),
  formulaMetric('sqlserver_volume_space_used_space_bytes', '卷已用空间',
    display('bytes', MSSQL_PALETTE.blue, '存储卷的已用空间（多卷按实例求和）。'),
    'sum by (instance_id) (sqlserver_volume_space_used_space_bytes{__$labels__})'
  ),
  formulaMetric('sqlserver_volume_space_used_ratio', '卷空间使用率',
    display('percent', MSSQL_PALETTE.blue, '实例各卷合计已用空间占总容量的比例。'),
    '100 * sum by (instance_id) (sqlserver_volume_space_used_space_bytes{__$labels__}) / clamp_min(sum by (instance_id) (sqlserver_volume_space_total_space_bytes{__$labels__}), 1)'
  )
]);
