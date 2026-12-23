import { higherIsBetter, metricGuide } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { MSSQL_PALETTE, mssqlMetrics } from './metrics';

const { metrics, field, card, chart } = mssqlMetrics;

export const MSSQL_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'mssql',
  pageTitle: 'MSSQL 监控仪表盘',
  objectFallbackName: 'MSSQL',
  instanceType: 'mssql',
  collectionStatusQuery: "count({instance_type='mssql', collect_type='database', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'database'],
  metrics,
  summaryCards: [
    {
      title: '运行时长',
      metric: 'sqlserver_server_properties_uptime',
      formatter: 'duration',
      color: MSSQL_PALETTE.indigo,
      icon: 'clock',
      isUptimeCard: true,
      hideTrend: true,
      guide: metricGuide('运行时长', '实例自上次启动以来的持续运行时间。'),
      footer: [{ label: '启动', metric: 'sqlserver_server_properties_uptime', formatter: 'startedAt' }]
    },
    card('sqlserver_performance_value_rate', {
      unit: false,
      icon: 'thunder',
      guide: metricGuide('批量请求', '每秒处理的 SQL 批量请求数(次/秒),无固定阈值,按业务基线看突增突降。'),
      footer: [field('sqlserver_user_connections_rate', '当前连接')]
    }),
    card('sqlserver_buffer_cache_hit_ratio', {
      title: '缓存命中率',
      unit: false,
      icon: 'database',
      ...higherIsBetter,
      guide: '缓冲池满足数据页读取的比例，低值说明内存或缓存压力偏高。'
    }),
    card('sqlserver_database_io_read_latency_ms', {
      title: '读延迟',
      unit: false,
      icon: 'api',
      compare: true,
      guide: '数据库文件读操作平均延迟，持续升高需排查存储性能；写延迟见下方「读写延迟」趋势。'
    }),
    card('sqlserver_volume_space_available_space_bytes', {
      unit: false,
      icon: 'database',
      guide: '数据库所在卷剩余空间，空间不足会影响写入和维护任务。',
      footer: [field('sqlserver_volume_space_total_space_bytes', '总空间')]
    })
  ],
  charts: [
    chart({
      title: '读写延迟',
      subtitle: '读写延迟变化',
      lines: [
        { metric: 'sqlserver_database_io_read_latency_ms', label: '读延迟', detail: '数据库文件读操作平均延迟。' },
        { metric: 'sqlserver_database_io_write_latency_ms', label: '写延迟', detail: '数据库文件写操作平均延迟。' }
      ]
    }),
    chart({
      title: '读写吞吐',
      subtitle: '文件读写速率',
      lines: [
        { metric: 'sqlserver_database_io_reads_rate', label: '读取速率', detail: '数据库文件读操作速率。' },
        { metric: 'sqlserver_database_io_writes_rate', label: '写入速率', detail: '数据库文件写操作速率。' }
      ]
    }),
    chart({
      title: 'CPU 使用情况',
      subtitle: '进程与系统空闲',
      lines: [
        { metric: 'sqlserver_cpu_sqlserver_process_cpu_avg', label: '进程 CPU', detail: 'SQL Server 进程 CPU 使用率。' },
        { metric: 'sqlserver_cpu_system_idle_cpu_avg', label: '系统空闲', detail: '操作系统空闲 CPU 百分比。' }
      ]
    }),
    chart({
      title: '存储空间',
      subtitle: '已用与总容量',
      lines: [
        { metric: 'sqlserver_volume_space_used_space_bytes', label: '已用空间', detail: '存储卷已用空间。' },
        { metric: 'sqlserver_volume_space_total_space_bytes', label: '总空间', detail: '存储卷总容量。' }
      ]
    }),
    chart({
      title: '等待时间趋势',
      subtitle: '总等待与信号等待',
      lines: [
        { metric: 'sqlserver_waitstats_wait_time_ms_rate', label: '总等待', detail: '各类等待累计耗时速率（ms/s）。' },
        { metric: 'sqlserver_waitstats_signal_wait_time_ms_rate', label: '信号等待', detail: '等待 CPU 调度器的时间速率（ms/s）。' },
        { metric: 'sqlserver_waitstats_resource_wait_ms', label: '资源等待', detail: '等待外部资源的时间速率（ms/s）。' }
      ]
    }),
    chart({
      title: '缓冲池写回压力',
      subtitle: '检查点与惰性写入',
      lines: [
        { metric: 'sqlserver_checkpoint_pages_rate', label: '检查点写页', detail: '检查点进程将脏页写入磁盘的速率；应结合写延迟观察。' },
        { metric: 'sqlserver_lazy_writes_rate', label: '惰性写入', detail: '惰性写入器为缓冲池腾出空间的速率；持续升高且页生命周期下降时表示内存压力。' }
      ]
    }),
    chart({
      title: '并发与内存压力',
      subtitle: '阻塞进程与内存授予等待',
      lines: [
        { metric: 'sqlserver_processes_blocked', label: '阻塞进程', detail: '当前被锁或资源争用阻塞的进程数。' },
        { metric: 'sqlserver_memory_grants_pending', label: '内存授予等待', detail: '等待查询工作区内存的请求数，持续非零应排查大排序、哈希和并发。' }
      ]
    }),
    chart({
      title: 'Server Memory',
      subtitle: '当前内存与目标内存',
      lines: [
        { metric: 'sqlserver_memory_total_server_memory_kb', label: '当前内存', detail: 'SQL Server 当前已提交的内存大小。' },
        { metric: 'sqlserver_memory_target_server_memory_kb', label: '目标内存', detail: 'SQL Server 配置的目标内存大小；长期差距需结合内存授予等待排查。' }
      ]
    }),
    chart({
      title: 'TempDB 健康度',
      subtitle: '可用空间与版本存储',
      lines: [
        { metric: 'sqlserver_tempdb_free_space_kb', label: '可用空间', detail: 'TempDB 当前剩余空间，过低会影响排序、哈希与临时对象。' },
        { metric: 'sqlserver_tempdb_version_store_size_kb', label: '版本存储', detail: '长事务或快照读会推动版本存储增长。' }
      ]
    }),
    chart({
      title: '事务日志刷写',
      subtitle: '事务日志 I/O 负载',
      lines: [
        { metric: 'sqlserver_log_flushes_rate', label: '日志刷写', detail: '事务日志刷写速率；应结合数据库写延迟判断日志 I/O 压力。' }
      ]
    }),
    chart({
      title: '计划缓存与死锁',
      subtitle: '编译、重编译与死锁',
      lines: [
        { metric: 'sqlserver_sql_compilations_rate', label: 'SQL 编译', detail: 'SQL 语句编译速率，需结合批量请求速率判断计划缓存效率。' },
        { metric: 'sqlserver_sql_recompilations_rate', label: 'SQL 重编译', detail: 'SQL 语句重编译速率，相对编译速率持续偏高会增加 CPU 成本。' },
        { metric: 'sqlserver_deadlocks_rate', label: '死锁', detail: '死锁发生速率，持续非零应检查事务访问顺序和隔离级别。' }
      ]
    }),
    chart({
      title: '请求耗时趋势',
      subtitle: 'CPU、等待与总耗时',
      lines: [
        { metric: 'sqlserver_requests_total_elapsed_time_ms_rate', label: '总耗时', detail: '请求总执行时间速率（ms/s）。' },
        { metric: 'sqlserver_requests_cpu_time_ms_rate', label: 'CPU 时间', detail: '请求消耗 CPU 时间速率（ms/s）。' },
        { metric: 'sqlserver_requests_wait_time_ms_rate', label: '等待时间', detail: '请求等待资源时间速率（ms/s）。' }
      ]
    })
  ],
  ringPanels: [
    {
      title: '存储空间分布',
      subtitle: '已用与可用',
      centerMetric: 'sqlserver_volume_space_used_ratio',
      centerCaption: '使用率',
      centerUnit: 'percent',
      guide: metricGuide('存储空间', '数据库所在卷已用空间与可用空间占比。'),
      segments: [
        { label: '已用空间', metric: 'sqlserver_volume_space_used_ratio', color: MSSQL_PALETTE.blue, unit: 'percent' },
        { label: '可用空间', metric: 'sqlserver_volume_space_used_ratio', color: MSSQL_PALETTE.neutral, unit: 'percent', transform: 'percentRemaining' }
      ]
    }
  ],
  barPanels: [
    {
      title: '调度器压力',
      subtitle: '工作线程与等待',
      showTrend: true,
      guide: metricGuide('调度器压力', '活跃工作线程、可运行任务的当前个数，以及等待任务每秒发生的次数。'),
      items: [
        { label: '活跃工作线程', metric: 'sqlserver_schedulers_active_workers_count', color: MSSQL_PALETTE.blue, unit: 'counts' },
        { label: '可运行任务', metric: 'sqlserver_schedulers_runnable_tasks_count', color: MSSQL_PALETTE.amber, unit: 'counts' },
        { label: '等待任务发生率', metric: 'sqlserver_waitstats_waiting_tasks_count', color: MSSQL_PALETTE.rose, unit: 'cps' }
      ]
    },
  ],
  details: []
};
