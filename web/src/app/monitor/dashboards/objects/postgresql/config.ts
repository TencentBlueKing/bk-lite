import { rateMetric } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import {
  POSTGRES_FLUSH_LAG_QUERY,
  POSTGRES_RECOVERY_QUERY,
  POSTGRES_REPLAY_LAG_QUERY,
  POSTGRES_REPLICATION_SLOTS_QUERY,
  POSTGRES_SLOT_RESTART_LAG_QUERY,
  POSTGRES_STREAMING_REPLICAS_QUERY,
  POSTGRES_WRITE_LAG_QUERY
} from './queries';

function databaseRate(...args: Parameters<typeof rateMetric>) {
  const metric = rateMetric(...args);
  return { ...metric, query: `sum without (db) (${metric.query})` };
}

/** PostgreSQL 监控高对比鲜活科技色板 */
export const PG_PALETTE = {
  emerald: '#10B981',   // 事务提交速率、缓存命中率
  blue: '#2563EB',      // 活跃连接数、查询返回行、检查点写入
  cyan: '#06B6D4',      // 查询提取行、缓冲区分配
  indigo: '#6366F1',    // 检查点定时、后台清理
  amber: '#F59E0B',     // 临时文件、并发冲突
  orange: '#F97316',    // 磁盘读取、后端写入、行更新
  rose: '#EF4444'       // 事务回滚、死锁、行删除
} as const;

export const POSTGRESQL_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'postgres',
  pageTitle: 'PostgreSQL 监控仪表盘',
  objectFallbackName: 'PostgreSQL',
  instanceType: 'postgres',
  collectionStatusQuery: "count({instance_type='postgres', collect_type='database', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'database'],
  metrics: [
    {
      name: 'postgresql_numbackends',
      display_name: '活跃连接数',
      description: '活跃数据库会话数量。',
      unit: 'counts',
      query: 'sum without (db) (postgresql_numbackends{__$labels__})',
      color: PG_PALETTE.blue
    },
    databaseRate('postgresql_xact_commit_rate', '事务提交速率', {
      description: '已提交事务的速率。',
      unit: 'cps',
      color: PG_PALETTE.emerald
    }),
    databaseRate('postgresql_xact_rollback_rate', '事务回滚速率', {
      description: '回滚事务的速率。',
      unit: 'cps',
      color: PG_PALETTE.rose
    }),
    databaseRate('postgresql_tup_returned_rate', '查询返回行速率', {
      description: '查询结果集中返回行的速率。',
      unit: 'cps',
      color: PG_PALETTE.blue
    }),
    databaseRate('postgresql_tup_fetched_rate', '查询提取行速率', {
      description: '查询期间从存储中提取行的速率。',
      unit: 'cps',
      color: PG_PALETTE.cyan
    }),
    databaseRate('postgresql_tup_inserted_rate', '行插入速率', {
      description: '行插入操作速率。',
      unit: 'cps',
      color: PG_PALETTE.blue
    }),
    databaseRate('postgresql_tup_updated_rate', '行更新速率', {
      description: '行更新操作速率。',
      unit: 'cps',
      color: PG_PALETTE.orange
    }),
    databaseRate('postgresql_tup_deleted_rate', '行删除速率', {
      description: '行删除操作速率。',
      unit: 'cps',
      color: PG_PALETTE.rose
    }),
    databaseRate('postgresql_blks_hit_rate', '缓存命中速率', {
      description: '共享缓冲区命中块速率。',
      unit: 'cps',
      color: PG_PALETTE.emerald
    }),
    databaseRate('postgresql_blks_read_rate', '磁盘块读取速率', {
      description: '需从磁盘读取块的速率。',
      unit: 'cps',
      color: PG_PALETTE.orange
    }),
    {
      name: 'postgresql_cache_hit_ratio',
      display_name: '缓存命中率',
      description: '共享缓冲区缓存命中比例。',
      unit: 'percent',
      query: '100 * sum without (db) (rate(postgresql_blks_hit{__$labels__}[__$window__])) / clamp_min(sum without (db) (rate(postgresql_blks_hit{__$labels__}[__$window__])) + sum without (db) (rate(postgresql_blks_read{__$labels__}[__$window__])), 1e-6)',
      color: PG_PALETTE.emerald
    },
    databaseRate('postgresql_deadlocks_rate', '死锁速率', {
      description: '事务死锁发生速率。',
      unit: 'cps',
      color: PG_PALETTE.rose
    }),
    databaseRate('postgresql_conflicts_rate', '并发冲突速率', {
      description: '并发操作冲突速率。',
      unit: 'cps',
      color: PG_PALETTE.amber
    }),
    {
      name: 'postgresql_deadlocks_count',
      display_name: '死锁次数',
      description: '当前统计窗口内发生的事务死锁次数。',
      unit: 'counts',
      query: 'sum without (db) (increase(postgresql_deadlocks{__$labels__}[__$window__]))',
      color: PG_PALETTE.rose
    },
    {
      name: 'postgresql_conflicts_count',
      display_name: '冲突次数',
      description: '当前统计窗口内发生的并发冲突次数。',
      unit: 'counts',
      query: 'sum without (db) (increase(postgresql_conflicts{__$labels__}[__$window__]))',
      color: PG_PALETTE.amber
    },
    databaseRate('postgresql_temp_files_rate', '临时文件创建速率', {
      description: '复杂查询创建临时文件的速率。',
      unit: 'cps',
      color: PG_PALETTE.amber
    }),
    databaseRate('postgresql_temp_bytes_rate', '临时文件写入吞吐', {
      description: '临时文件写入数据速率。',
      unit: 'byteps',
      color: PG_PALETTE.indigo
    }),
    databaseRate('postgresql_checkpoints_timed_rate', '定时检查点速率', {
      description: '系统触发检查点速率。',
      unit: 'cps',
      color: PG_PALETTE.blue
    }),
    databaseRate('postgresql_checkpoints_req_rate', '请求检查点速率', {
      description: '请求触发检查点速率。',
      unit: 'cps',
      color: PG_PALETTE.orange
    }),
    databaseRate('postgresql_buffers_alloc_rate', '缓冲区分配速率', {
      description: '共享缓冲区分配速率。',
      unit: 'cps',
      color: PG_PALETTE.cyan
    }),
    databaseRate('postgresql_buffers_backend_rate', '后端缓冲区写入速率', {
      description: '后端进程直接写出缓冲区的速率。',
      unit: 'cps',
      color: PG_PALETTE.orange
    }),
    databaseRate('postgresql_buffers_checkpoint_rate', '检查点写入速率', {
      description: '检查点期间写出缓冲区的速率。',
      unit: 'cps',
      color: PG_PALETTE.blue
    }),
    databaseRate('postgresql_maxwritten_clean_rate', '后台清理写入速率', {
      description: '后台清理进程写出页的速率。',
      unit: 'cps',
      color: PG_PALETTE.indigo
    }),
    {
      name: 'postgresql_blk_write_time',
      display_name: '块写入耗时',
      description: '块写入累计耗时的变化速率。',
      unit: 'msps',
      query: 'sum without (db) (rate(postgresql_blk_write_time{__$labels__}[__$window__]))',
      color: PG_PALETTE.indigo
    },
    {
      name: 'postgresql_recovery_in_recovery',
      display_name: '是否处于恢复',
      description: '0 表示正在接受写入，1 表示备库仍在回放。没有采样时看不出角色。',
      unit: 'none',
      query: POSTGRES_RECOVERY_QUERY,
      color: PG_PALETTE.indigo
    },
    {
      name: 'postgresql_replication_streaming_replicas',
      display_name: '流复制连接数',
      description: '当前连着本实例做流复制的对端个数。0 是采到的个数，不是缺失，也不表示延迟。',
      unit: 'counts',
      query: POSTGRES_STREAMING_REPLICAS_QUERY,
      color: PG_PALETTE.blue
    },
    {
      name: 'postgresql_replication_replication_slots',
      display_name: '复制槽个数',
      description: '本实例上的复制槽个数，包含暂时没连上的槽。0 是采到的个数，不表示槽积压。',
      unit: 'counts',
      query: POSTGRES_REPLICATION_SLOTS_QUERY,
      color: PG_PALETTE.cyan
    },
    {
      name: 'postgresql_replication_write_lag_seconds',
      display_name: '写入延迟',
      description: '副本收到变更后写到本地所花的最长时间。0 是采到的延迟，不是缺失。',
      unit: 's',
      query: POSTGRES_WRITE_LAG_QUERY,
      color: PG_PALETTE.blue
    },
    {
      name: 'postgresql_replication_flush_lag_seconds',
      display_name: '刷盘延迟',
      description: '副本把收到的变更落到磁盘所花的最长时间。0 是采到的延迟，不是缺失。',
      unit: 's',
      query: POSTGRES_FLUSH_LAG_QUERY,
      color: PG_PALETTE.cyan
    },
    {
      name: 'postgresql_replication_replay_lag_seconds',
      display_name: '回放延迟',
      description: '副本把收到的变更应用到数据上所花的最长时间。0 是采到的延迟，不是缺失。',
      unit: 's',
      query: POSTGRES_REPLAY_LAG_QUERY,
      color: PG_PALETTE.indigo
    },
    {
      name: 'postgresql_replication_slot_restart_lag_bytes',
      display_name: '复制槽积压',
      description: '复制槽为了让暂时断开的副本还能接上而留着的数据量。0 是采到的积压，不是缺失。',
      unit: 'bytes',
      query: POSTGRES_SLOT_RESTART_LAG_QUERY,
      color: PG_PALETTE.amber
    }
  ],
  summaryCards: [
    {
      title: '活跃连接数',
      metric: 'postgresql_numbackends',
      color: PG_PALETTE.blue,
      icon: 'node',
      guide: [{ label: '活跃连接', detail: '当前活跃数据库会话数量，用于评估并发负载。' }],
      footer: [{ label: '冲突速率', metric: 'postgresql_conflicts_rate', unit: 'cps' }]
    },
    {
      title: '事务提交速率',
      metric: 'postgresql_xact_commit_rate',
      color: PG_PALETTE.emerald,
      icon: 'thunder',
      guide: [{ label: '事务提交', detail: '每秒成功提交的事务数(次/秒);越高代表写入业务越繁忙。' }],
      footer: [{ label: '回滚速率', metric: 'postgresql_xact_rollback_rate', unit: 'cps' }]
    },
    {
      title: '事务回滚速率',
      metric: 'postgresql_xact_rollback_rate',
      color: PG_PALETTE.rose,
      icon: 'thunder',
      compare: true,
      guide: [{ label: '事务回滚', detail: '回滚事务速率，持续升高需检查失败或冲突原因。' }],
      footer: [{ label: '死锁速率', metric: 'postgresql_deadlocks_rate', unit: 'cps' }]
    },
    {
      title: '磁盘块读取',
      metric: 'postgresql_blks_read_rate',
      color: PG_PALETTE.orange,
      icon: 'database',
      guide: [{ label: '磁盘块读取', detail: '需从磁盘读取块的速率，高值通常表示缓存未命中较多。' }],
      footer: [
        { label: '缓存命中', metric: 'postgresql_blks_hit_rate', unit: 'cps' },
        { label: '命中率', metric: 'postgresql_cache_hit_ratio', unit: 'percent' }
      ]
    },
    {
      title: '缓存命中率',
      metric: 'postgresql_cache_hit_ratio',
      color: PG_PALETTE.emerald,
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'up',
      guide: [{ label: '缓存命中率', detail: '共享缓冲区缓存命中比例，偏低时要关注内存配置和热点数据是否频繁落盘。' }],
      footer: [{ label: '磁盘读取', metric: 'postgresql_blks_read_rate', unit: 'cps' }]
    },
    {
      title: '死锁速率',
      metric: 'postgresql_deadlocks_rate',
      color: PG_PALETTE.rose,
      icon: 'api',
      compare: true,
      guide: [{ label: '死锁速率', detail: '事务死锁发生速率，非零时需要关注事务设计。' }],
      footer: [{ label: '并发冲突', metric: 'postgresql_conflicts_rate', unit: 'cps' }]
    },
    {
      title: '临时文件速率',
      metric: 'postgresql_temp_files_rate',
      color: PG_PALETTE.amber,
      icon: 'thunder',
      compare: true,
      guide: [{ label: '临时文件', detail: '临时文件创建速率，高值通常与复杂查询和 work_mem 配置相关。' }],
      footer: [{ label: '写入吞吐', metric: 'postgresql_temp_bytes_rate', unit: 'byteps' }]
    }
  ],
  charts: [
    {
      title: '事务提交与回滚',
      subtitle: '提交与回滚速率',
      metric: 'postgresql_xact_commit_rate',
      guide: [
        { label: '提交', detail: '成功提交的事务速率。' },
        { label: '回滚', detail: '失败或冲突回滚的事务速率。' }
      ],
      series: [
        { metric: 'postgresql_xact_commit_rate', label: '提交速率', color: PG_PALETTE.emerald, unit: 'cps' },
        { metric: 'postgresql_xact_rollback_rate', label: '回滚速率', color: PG_PALETTE.rose, unit: 'cps' }
      ]
    },
    {
      title: '数据操作速率',
      subtitle: '插入、更新、删除',
      metric: 'postgresql_tup_inserted_rate',
      guide: [{ label: '数据操作', detail: '行级插入、更新、删除操作速率。' }],
      series: [
        { metric: 'postgresql_tup_inserted_rate', label: '插入', color: PG_PALETTE.blue, unit: 'cps' },
        { metric: 'postgresql_tup_updated_rate', label: '更新', color: PG_PALETTE.orange, unit: 'cps' },
        { metric: 'postgresql_tup_deleted_rate', label: '删除', color: PG_PALETTE.rose, unit: 'cps' }
      ]
    },
    {
      title: '缓存与磁盘读',
      subtitle: '缓存命中与磁盘读',
      metric: 'postgresql_blks_hit_rate',
      guide: [
        { label: '缓存命中', detail: '由共享缓冲区满足的块读取速率。' },
        { label: '磁盘读取', detail: '需要从磁盘读取的块速率。' }
      ],
      series: [
        { metric: 'postgresql_blks_hit_rate', label: '缓存命中', color: PG_PALETTE.emerald, unit: 'cps' },
        { metric: 'postgresql_blks_read_rate', label: '磁盘读取', color: PG_PALETTE.orange, unit: 'cps' }
      ]
    },
    {
      title: '缓冲区写入活动',
      subtitle: '检查点与后端写入',
      metric: 'postgresql_buffers_checkpoint_rate',
      guide: [{ label: '缓冲区写入', detail: '检查点、后端和后台清理写出缓冲区的速率。' }],
      series: [
        { metric: 'postgresql_buffers_checkpoint_rate', label: '检查点写入', color: PG_PALETTE.blue, unit: 'cps' },
        { metric: 'postgresql_buffers_backend_rate', label: '后端写入', color: PG_PALETTE.orange, unit: 'cps' },
        { metric: 'postgresql_maxwritten_clean_rate', label: '后台清理', color: PG_PALETTE.indigo, unit: 'cps' }
      ]
    },
    {
      title: '查询行读取趋势',
      subtitle: '返回与提取行数',
      metric: 'postgresql_tup_returned_rate',
      guide: [
        { label: '返回行', detail: '查询结果集中返回行速率。' },
        { label: '提取行', detail: '查询期间从存储提取行速率。' }
      ],
      series: [
        { metric: 'postgresql_tup_returned_rate', label: '返回行', color: PG_PALETTE.blue, unit: 'cps' },
        { metric: 'postgresql_tup_fetched_rate', label: '提取行', color: PG_PALETTE.cyan, unit: 'cps' }
      ]
    },
    {
      title: '检查点趋势',
      subtitle: '定时与请求触发',
      metric: 'postgresql_checkpoints_timed_rate',
      guide: [
        { label: '定时检查点', detail: '系统按计划触发的检查点速率。' },
        { label: '请求检查点', detail: '因 WAL 压力请求触发的检查点速率。' }
      ],
      series: [
        { metric: 'postgresql_checkpoints_timed_rate', label: '定时检查点', color: PG_PALETTE.blue, unit: 'cps' },
        { metric: 'postgresql_checkpoints_req_rate', label: '请求检查点', color: PG_PALETTE.orange, unit: 'cps' }
      ]
    }
  ],
  barPanels: [
    {
      title: '异常事件热点',
      subtitle: '回滚、死锁、冲突与临时文件',
      showTrend: true,
      guide: [{ label: '异常事件', detail: '回滚、死锁、并发冲突与临时文件创建速率，用于快速定位异常负载。' }],
      items: [
        { label: '回滚速率', metric: 'postgresql_xact_rollback_rate', color: PG_PALETTE.rose, unit: 'cps' },
        { label: '死锁速率', metric: 'postgresql_deadlocks_rate', color: PG_PALETTE.orange, unit: 'cps' },
        { label: '并发冲突', metric: 'postgresql_conflicts_rate', color: PG_PALETTE.amber, unit: 'cps' },
        { label: '临时文件', metric: 'postgresql_temp_files_rate', color: PG_PALETTE.indigo, unit: 'cps' }
      ]
    },
    {
      title: '缓冲区写入来源',
      subtitle: '检查点、后端与后台',
      showTrend: true,
      guide: [{ label: '写入来源', detail: '比较检查点、后端和后台清理写出缓冲区的压力来源。' }],
      items: [
        { label: '检查点写入', metric: 'postgresql_buffers_checkpoint_rate', color: PG_PALETTE.blue, unit: 'cps' },
        { label: '后端写入', metric: 'postgresql_buffers_backend_rate', color: PG_PALETTE.orange, unit: 'cps' },
        { label: '后台清理', metric: 'postgresql_maxwritten_clean_rate', color: PG_PALETTE.indigo, unit: 'cps' }
      ]
    }
  ],
  details: []
};
