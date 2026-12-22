import { rawMetric, rateMetric } from '../common/metric-config';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

/** Redis 监控高对比鲜活科技色板 */
export const REDIS_PALETTE = {
  emerald: '#10B981',   // 缓存命中率、键命中频率、网络出流量
  blue: '#2563EB',      // 内存使用量、网络入流量、客户端连接数
  indigo: '#6366F1',    // 运行时长、键过期频率
  cyan: '#06B6D4',      // 命令处理速率
  amber: '#F59E0B',     // 内存使用率、内存碎片率
  orange: '#F97316',    // 阻塞客户端
  rose: '#EF4444',      // 键驱逐频率、键未命中、连接拒绝
  neutral: '#94A3B8',   // 内存上限虚线
  neutralSoft: '#E2E8F0'
} as const;

/**
 * Redis 仪表盘配置(config-driven)。
 *
 * Redis metrics.json 的全部指标均为实例级,无 db/keyspace 等自由维度,
 * 故不设「TopN 排行」分区(见审计计划 dimensionTopN=null)。
 *
 * 内存使用率 / 缓存命中率均带 maxmemory>0 / 命中分母的空态语义:
 * 查询层用 clamp_min / clamp_max 规避除零,UI 层无数据自动降级为 '--'。
 */
export const REDIS_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'redis',
  pageTitle: 'Redis 监控仪表盘',
  objectFallbackName: 'Redis',
  instanceType: 'redis',
  collectionStatusQuery: "count({instance_type='redis', collect_type='database', __$labels__}) by (instance_id)",
  metrics: [
    rawMetric('redis_uptime', '运行时长', {
      description: 'Redis 实例持续运行时间，反映服务稳定性。',
      unit: 's',
      color: REDIS_PALETTE.indigo
    }),
    rawMetric('redis_used_memory', '内存使用量', {
      description: 'Redis 实例当前占用的总内存，包括数据存储和内部数据结构。',
      unit: 'bytes',
      color: REDIS_PALETTE.blue
    }),
    rawMetric('redis_maxmemory', '内存上限配置', {
      description: 'Redis 实例配置的最大可用内存限制。',
      unit: 'bytes',
      color: REDIS_PALETTE.neutral
    }),
    {
      name: 'redis_mem_available',
      display_name: '剩余可用内存',
      description: '配置上限内尚可使用的内存(上限减去已用),用于环图占比展示。',
      unit: 'bytes',
      query: 'clamp_min(max by (instance_id) (redis_maxmemory{__$labels__}) - max by (instance_id) (redis_used_memory{__$labels__}), 0)',
      color: REDIS_PALETTE.neutralSoft
    },
    {
      name: 'redis_memory_utilization',
      display_name: '内存使用率',
      description: '当前内存使用量占配置上限的比例。',
      unit: 'percent',
      query: 'clamp_max(100 * max by (instance_id) (redis_used_memory{__$labels__}) / on(instance_id) clamp_min(max by (instance_id) (redis_maxmemory{__$labels__}), 1), 100)',
      color: REDIS_PALETTE.amber
    },
    rawMetric('redis_mem_fragmentation_ratio', '内存碎片率', {
      description: '操作系统分配内存与 Redis 实际使用内存的比值，高比值表示碎片严重。',
      unit: 'none',
      color: REDIS_PALETTE.amber
    }),
    rateMetric('redis_total_commands_processed_rate', '命令处理速率', {
      description: 'Redis 实例处理命令的平均速率。',
      unit: 'cps',
      color: REDIS_PALETTE.cyan
    }),
    {
      name: 'redis_instantaneous_ops_per_sec',
      display_name: '瞬时命令速率',
      description: 'Redis 当前每秒处理的命令数，反映瞬时负载。查询使用采集侧已有指标名，不是 rate 派生。',
      unit: 'cps',
      query: 'last_over_time(redis_instantaneous_ops_per_sec{__$labels__}[5m])',
      color: REDIS_PALETTE.blue
    },
    rateMetric('redis_keyspace_hits_rate', '键命中频率', {
      description: '键空间成功命中的频率，反映缓存命中效率。',
      unit: 'cps',
      color: REDIS_PALETTE.emerald
    }),
    rateMetric('redis_keyspace_misses_rate', '键未命中频率', {
      description: '键空间未命中的频率，高频率可能需要优化缓存策略。',
      unit: 'cps',
      color: REDIS_PALETTE.rose
    }),
    rawMetric('redis_keyspace_hitrate', '缓存命中率', {
      description: '键空间命中操作占总操作的比例，核心缓存性能指标。',
      unit: 'percent',
      color: REDIS_PALETTE.emerald
    }),
    rateMetric('redis_total_net_input_bytes_rate', '网络入流量', {
      description: 'Redis 实例接收网络数据的速率。',
      unit: 'byteps',
      color: REDIS_PALETTE.blue
    }),
    rateMetric('redis_total_net_output_bytes_rate', '网络出流量', {
      description: 'Redis 实例发送网络数据的速率。',
      unit: 'byteps',
      color: REDIS_PALETTE.emerald
    }),
    rawMetric('redis_clients', '客户端连接数', {
      description: '当前活跃的客户端连接数量。',
      unit: 'counts',
      color: REDIS_PALETTE.blue
    }),
    rawMetric('redis_blocked_clients', '阻塞客户端数', {
      description: '当前处于阻塞等待状态的客户端数量。',
      unit: 'counts',
      color: REDIS_PALETTE.orange
    }),
    rateMetric('redis_expired_keys_rate', '键过期频率', {
      description: '键因到期自动删除的频率。',
      unit: 'cps',
      color: REDIS_PALETTE.indigo
    }),
    rateMetric('redis_evicted_keys_rate', '键驱逐频率', {
      description: '因内存达到上限而被主动淘汰的键频率，非零说明内存压力大。',
      unit: 'cps',
      color: REDIS_PALETTE.rose
    }),
    rateMetric('redis_rejected_connections_rate', '连接拒绝频率', {
      description: '因达到最大连接数而被拒绝的连接请求频率。',
      unit: 'cps',
      color: REDIS_PALETTE.rose
    }),
    rawMetric('redis_connected_slaves', '副本连接数', {
      description: '当前连接到本实例的副本数量，用于观察主从拓扑是否完整。',
      unit: 'counts',
      color: REDIS_PALETTE.emerald
    }),
    rawMetric('redis_master_link_status', '主从链接状态', {
      description: '副本与主节点之间的链接是否健康。1 为健康，0 为断链。',
      unit: 'none',
      color: REDIS_PALETTE.rose
    }),
    rawMetric('redis_repl_backlog_active', '复制积压启用', {
      description: '复制积压是否已启用，便于副本在短暂离线后继续追赶。',
      unit: 'none',
      color: REDIS_PALETTE.indigo
    }),
    rawMetric('redis_repl_backlog_size', '复制积压大小', {
      description: '复制积压的容量。过小可能导致离线副本无法增量追赶。',
      unit: 'bytes',
      color: REDIS_PALETTE.neutral
    }),
    rawMetric('redis_repl_backlog_histlen', '复制积压已用长度', {
      description: '复制积压中当前已占用的数据长度。',
      unit: 'bytes',
      color: REDIS_PALETTE.blue
    }),
    rawMetric('redis_master_repl_offset', '主复制偏移', {
      description: '主节点当前复制进度，用于对照副本追赶情况。',
      unit: 'counts',
      color: REDIS_PALETTE.cyan
    }),
    rawMetric('redis_slave_repl_offset', '副本复制偏移', {
      description: '副本当前已追赶的复制进度。',
      unit: 'counts',
      color: REDIS_PALETTE.emerald
    }),
    rawMetric('redis_mem_replication_backlog', '积压内存', {
      description: '复制积压占用的内存。',
      unit: 'bytes',
      color: REDIS_PALETTE.amber
    }),
    rawMetric('redis_cluster_enabled', '集群模式', {
      description: '实例是否以集群形态运行。1 为已开启。',
      unit: 'none',
      color: REDIS_PALETTE.indigo
    }),
    rawMetric('redis_cluster_connections', '集群连接数', {
      description: '集群节点之间的连接数量。',
      unit: 'counts',
      color: REDIS_PALETTE.blue
    })
  ],
  summaryCards: [
    {
      title: '运行时长',
      metric: 'redis_uptime',
      unit: 's',
      formatter: 'duration',
      isUptimeCard: true,
      color: REDIS_PALETTE.indigo,
      icon: 'clock',
      guide: [{ label: '运行时长', detail: 'Redis 实例持续运行时间,反映服务稳定性;期间发生重启会重新计时。' }],
      footer: [{ label: '启动', metric: 'redis_uptime', formatter: 'startedAt' }]
    },
    {
      title: '内存使用率',
      metric: 'redis_memory_utilization',
      color: REDIS_PALETTE.amber,
      icon: 'memory',
      compare: true,
      guide: [{ label: '内存使用率', detail: '已用内存占配置上限的比例,接近 100% 时可能触发键驱逐。未配置内存上限时无数据。' }],
      footer: [
        { label: '已用内存', metric: 'redis_used_memory', unit: 'bytes' }
      ]
    },
    {
      title: '缓存命中率',
      metric: 'redis_keyspace_hitrate',
      color: REDIS_PALETTE.emerald,
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'up',
      guide: [{ label: '缓存命中率', detail: '键空间命中占总查询的比例,偏低说明热点数据未驻留缓存。' }],
      footer: [{ label: '未命中频率', metric: 'redis_keyspace_misses_rate', unit: 'cps' }]
    },
    {
      title: '键驱逐频率',
      metric: 'redis_evicted_keys_rate',
      color: REDIS_PALETTE.rose,
      icon: 'thunder',
      compare: true,
      guide: [{ label: '键驱逐', detail: '因内存达到上限被主动淘汰的键频率,非零说明内存压力大。' }],
      footer: [{ label: '键过期频率', metric: 'redis_expired_keys_rate', unit: 'cps' }]
    },
    {
      title: '客户端连接数',
      metric: 'redis_clients',
      color: REDIS_PALETTE.blue,
      icon: 'node',
      guide: [{ label: '客户端连接', detail: '当前活跃的客户端连接数量。阻塞非零常见于 BLPOP/BRPOP 等待；连接拒绝非零说明触及 maxclients。' }],
      footer: [
        { label: '连接拒绝', metric: 'redis_rejected_connections_rate', unit: 'cps' }
      ]
    }
  ],
  charts: [
    {
      title: '内存压力趋势',
      subtitle: '已用内存与上限',
      metric: 'redis_used_memory',
      guide: [
        { label: '已用内存', detail: 'Redis 实例当前占用内存。' },
        { label: '内存上限', detail: '配置的内存上限,虚线表示;未配置时无此线。' }
      ],
      series: [
        { metric: 'redis_used_memory', label: '已用内存', color: REDIS_PALETTE.blue, unit: 'bytes' },
        { metric: 'redis_maxmemory', label: '内存上限', color: REDIS_PALETTE.neutral, unit: 'bytes', style: 'limit' }
      ]
    },
    {
      title: '缓存命中趋势',
      subtitle: '键命中与未命中频率',
      metric: 'redis_keyspace_hits_rate',
      guide: [
        { label: '键命中', detail: '键空间成功命中频率。' },
        { label: '键未命中', detail: '键空间未命中频率,持续升高需优化缓存策略。' }
      ],
      series: [
        { metric: 'redis_keyspace_hits_rate', label: '键命中', color: REDIS_PALETTE.emerald, unit: 'cps' },
        { metric: 'redis_keyspace_misses_rate', label: '键未命中', color: REDIS_PALETTE.rose, unit: 'cps' }
      ]
    },
    {
      title: '命令吞吐趋势',
      subtitle: '命令处理平均速率',
      metric: 'redis_total_commands_processed_rate',
      guide: [
        { label: '命令速率', detail: '所选时间窗口内命令处理平均速率；与其他 rate 指标口径一致。' }
      ],
      series: [
        { metric: 'redis_total_commands_processed_rate', label: '命令速率', color: REDIS_PALETTE.cyan, unit: 'cps' }
      ]
    },
    {
      title: '键生命周期',
      subtitle: '过期与驱逐',
      metric: 'redis_expired_keys_rate',
      guide: [
        { label: '键过期频率', detail: '键到期被自动清除的速率。' },
        { label: '键驱逐频率', detail: '内存压力下被驱逐键的速率,非零说明内存吃紧。连接拒绝见连接数 KPI 副文案。' }
      ],
      series: [
        { metric: 'redis_expired_keys_rate', label: '键过期频率', color: REDIS_PALETTE.indigo, unit: 'cps' },
        { metric: 'redis_evicted_keys_rate', label: '键驱逐频率', color: REDIS_PALETTE.rose, unit: 'cps' }
      ]
    },
    {
      title: '网络流量',
      subtitle: '入流量与出流量',
      metric: 'redis_total_net_input_bytes_rate',
      guide: [
        { label: '网络入流量', detail: 'Redis 接收网络数据的速率。' },
        { label: '网络出流量', detail: 'Redis 发送网络数据的速率。' }
      ],
      series: [
        { metric: 'redis_total_net_input_bytes_rate', label: '网络入流量', color: REDIS_PALETTE.blue, unit: 'byteps' },
        { metric: 'redis_total_net_output_bytes_rate', label: '网络出流量', color: REDIS_PALETTE.emerald, unit: 'byteps' }
      ]
    },
    {
      title: '内存碎片',
      subtitle: '碎片率',
      metric: 'redis_mem_fragmentation_ratio',
      guide: [
        { label: '内存碎片率', detail: '操作系统分配内存与 Redis 实际使用内存的比值,>1.5 通常表示碎片严重。' }
      ],
      series: [
        { metric: 'redis_mem_fragmentation_ratio', label: '内存碎片率', color: REDIS_PALETTE.amber, unit: 'none' }
      ]
    },
    {
      title: '客户端连接趋势',
      subtitle: '活跃与阻塞',
      metric: 'redis_clients',
      guide: [
        { label: '活跃连接', detail: '当前客户端连接数变化。' },
        { label: '阻塞客户端', detail: '处于阻塞等待的客户端数；持续非零优先查阻塞命令（如 BLPOP）与慢消费。连接拒绝见连接数 KPI 副文案。' }
      ],
      series: [
        { metric: 'redis_clients', label: '活跃连接', color: REDIS_PALETTE.blue, unit: 'counts' },
        { metric: 'redis_blocked_clients', label: '阻塞客户端', color: REDIS_PALETTE.orange, unit: 'counts' }
      ]
    }
  ],
  ringPanels: [],
  barPanels: [],
  details: []
};
