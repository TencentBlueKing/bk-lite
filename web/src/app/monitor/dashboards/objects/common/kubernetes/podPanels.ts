import type { SimpleDashboardConfig, SimpleMetricConfig } from '../simple-dashboard-core';

const POD_PHASE_ENUM = {
  0: { label: 'Pending', color: '#faad14' },
  1: { label: 'Running', color: '#1ac44a' },
  2: { label: 'Succeeded', color: '#8c8c8c' },
  3: { label: 'Failed', color: '#ff4d4f' },
  4: { label: 'Unknown', color: '#bfbfbf' }
};

const metrics = {
  pod_status_phase: {
    display_name: 'Pod 状态',
    description: 'Pod 生命周期阶段：0 Pending / 1 Running / 2 Succeeded / 3 Failed / 4 Unknown。',
    unit: 'none',
    color: '#1ac44a'
  },
  pod_container_restarts_total: {
    display_name: '容器重启数',
    description: 'Pod 内容器自启动以来的累计重启次数,抖动上升常表示崩溃循环。',
    unit: 'counts',
    color: '#ff4d4f',
    dimensions: [{ name: 'container' }]
  },
  pod_cpu_utilization: {
    display_name: 'CPU 使用率',
    description: 'Pod 实际 CPU 使用量占其 CPU limit 的比例(所选时间窗口均值)。',
    unit: 'percent',
    color: '#2f6bff'
  },
  pod_memory_utilization: {
    display_name: '内存使用率',
    description: 'Pod 工作集内存(实际占用、不可被回收的内存)占 memory limit 的比例,越低越好。',
    unit: 'percent',
    color: '#27c274'
  },
  pod_network_in_rate: {
    display_name: '入站吞吐',
    description: 'Pod 网络入站流量速率。',
    unit: 'byteps',
    color: '#13c2c2'
  },
  pod_network_out_rate: {
    display_name: '出站吞吐',
    description: 'Pod 网络出站流量速率。',
    unit: 'byteps',
    color: '#597ef7'
  },
  pod_io_reads_rate: {
    display_name: '磁盘读 IOPS',
    description: 'Pod 每秒磁盘读操作次数。',
    unit: 'cps',
    color: '#9254de',
    dimensions: [{ name: 'device' }]
  },
  pod_io_writes_rate: {
    display_name: '磁盘写 IOPS',
    description: 'Pod 每秒磁盘写操作次数。',
    unit: 'cps',
    color: '#f5a623',
    dimensions: [{ name: 'device' }]
  }
} satisfies Record<string, Omit<SimpleMetricConfig, 'name' | 'query'>>;

type MetricName = keyof typeof metrics;

export const buildPodPanels = (
  queries: Record<MetricName, string>
): Pick<SimpleDashboardConfig, 'metrics' | 'summaryCards' | 'charts' | 'details'> => ({
  metrics: (Object.keys(metrics) as MetricName[]).map((name) => ({
    name,
    ...metrics[name],
    query: queries[name]
  })),
  summaryCards: [
    {
      title: 'Pod 状态',
      guide: [{ label: 'Pod 状态', detail: 'Pending 查调度/镜像；Failed 查退出与 CrashLoop；Succeeded 为 Job 正常结束；Unknown 查节点失联。' }],
      metric: 'pod_status_phase',
      unit: 'none',
      color: '#1ac44a',
      icon: 'health',
      enumMap: POD_PHASE_ENUM
    },
    {
      title: 'CPU 使用率',
      guide: [{ label: 'CPU 使用率', detail: '占 CPU limit 比例；持续逼近 100% 需扩容 limit 或优化热点容器。' }],
      metric: 'pod_cpu_utilization',
      unit: 'percent',
      color: '#2f6bff',
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down'
    },
    {
      title: '内存使用率',
      guide: [{ label: '内存使用率', detail: '工作集占 memory limit 比例；逼近 100% 可能 OOMKill，需扩容或查泄漏。' }],
      metric: 'pod_memory_utilization',
      unit: 'percent',
      color: '#27c274',
      icon: 'memory',
      compare: true,
      compareFavorableDirection: 'down'
    },
    {
      title: '容器重启数',
      guide: [{ label: '容器重启数', detail: 'Pod 内各容器自启动以来的累计重启次数(计数,非当前状态)。数字持续上升时,查看该 Pod 容器日志与上次退出原因。' }],
      metric: 'pod_container_restarts_total',
      unit: 'counts',
      color: '#ff4d4f',
      icon: 'unacked'
    }
  ],
  charts: [
    {
      title: '资源使用趋势',
      subtitle: 'CPU 与内存使用率',
      guide: [{ label: '资源使用', detail: 'Pod CPU 与内存使用率随时间变化。' }],
      metric: 'pod_cpu_utilization',
      series: [
        { metric: 'pod_cpu_utilization', label: 'CPU 使用率', color: '#2f6bff', unit: 'percent' },
        { metric: 'pod_memory_utilization', label: '内存使用率', color: '#27c274', unit: 'percent' }
      ]
    },
    {
      title: '网络吞吐趋势',
      subtitle: '入站与出站',
      guide: [{ label: '网络吞吐', detail: 'Pod 入站与出站网络流量速率。' }],
      metric: 'pod_network_in_rate',
      series: [
        { metric: 'pod_network_in_rate', label: '入站', color: '#13c2c2', unit: 'byteps' },
        { metric: 'pod_network_out_rate', label: '出站', color: '#597ef7', unit: 'byteps' }
      ]
    }
  ],
  details: [
    {
      title: '磁盘 I/O',
      subtitle: '读 · 写 IOPS',
      rows: [
        { label: '读 IOPS', metric: 'pod_io_reads_rate', unit: 'cps' },
        { label: '写 IOPS', metric: 'pod_io_writes_rate', unit: 'cps' }
      ]
    }
  ]
});
