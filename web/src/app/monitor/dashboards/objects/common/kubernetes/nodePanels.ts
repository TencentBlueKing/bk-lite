import { display, palette } from '../metric-config';
import type { SimpleDashboardConfig, SimpleMetricConfig } from '../simple-dashboard-core';

const NODE_CONDITION_ENUM = {
  0: { label: '未就绪', color: '#faad14' },
  1: { label: '就绪', color: '#27c274' }
};

const createMetrics = (instanceType: 'k3s' | 'k8s'): SimpleMetricConfig[] => {
  const sourcePrefix = instanceType === 'k8s' ? 'prometheus_remote_write_' : '';
  const source = (field: string) => `${sourcePrefix}${field}{instance_type="${instanceType}", __$labels__}`;
  const rate = (field: string) => `rate(${source(field)}[__$window__])`;
  const disk = (field: string) => `max by (instance_id, node, device) (${source(field)})`;

  return [
    {
      name: 'node_status_condition',
      display_name: '节点状态',
      ...display('none', palette.green, '节点 Ready 状态(0 未就绪 / 1 就绪)。'),
      query: `prometheus_remote_write_kube_node_status_condition{instance_type="${instanceType}",condition="Ready",status="true",__$labels__}`
    },
    {
      name: 'node_cpu_utilization',
      display_name: 'CPU 使用率',
      ...display('percent', palette.blue, '节点 CPU 总体使用率(100 - idle)。'),
      query: `100 - avg by (instance_id, node) (${sourcePrefix}cpu_usage_idle{instance_type="${instanceType}", cpu="cpu-total", __$labels__})`
    },
    {
      name: 'node_cpu_user_rate',
      display_name: '用户态',
      ...display('percent', palette.teal, '用户态进程占用的 CPU 百分比。'),
      query: `${sourcePrefix}cpu_usage_user{instance_type="${instanceType}",cpu="cpu-total", __$labels__}`
    },
    {
      name: 'node_cpu_system_rate',
      display_name: '内核态',
      ...display('percent', palette.indigo, '内核态进程占用的 CPU 百分比。'),
      query: `${sourcePrefix}cpu_usage_system{instance_type="${instanceType}",cpu="cpu-total", __$labels__}`
    },
    {
      name: 'node_cpu_iowait_rate',
      display_name: 'IO 等待',
      ...display('percent', palette.orange, 'CPU 等待 I/O 完成的时间百分比。'),
      query: `${sourcePrefix}cpu_usage_iowait{instance_type="${instanceType}",cpu="cpu-total", __$labels__}`
    },
    {
      name: 'node_memory_utilization',
      display_name: '内存使用率',
      ...display('percent', palette.green, '节点已用内存百分比。'),
      query: source('mem_used_percent')
    },
    {
      name: 'node_memory_available',
      display_name: '可用内存',
      ...display('bytes', '#73d13d', '可供应用使用的内存量。'),
      query: source('mem_available')
    },
    {
      name: 'node_memory_cached',
      display_name: '缓存',
      ...display('bytes', '#36cfc9', '用于文件缓存的内存(可回收)。'),
      query: source('mem_cached')
    },
    {
      name: 'node_memory_buffered',
      display_name: '缓冲',
      ...display('bytes', '#4096ff', '用于块设备 I/O 缓冲的内存。'),
      query: source('mem_buffered')
    },
    {
      name: 'node_memory_shared',
      display_name: '共享',
      ...display('bytes', palette.lavender, '多进程间共享的内存。'),
      query: source('mem_shared')
    },
    {
      name: 'node_memory_swap_free',
      display_name: 'Swap 剩余',
      ...display('bytes', '#b37feb', '剩余可用的 swap 空间。'),
      query: source('mem_swap_free')
    },
    {
      name: 'node_disk_usage_rate',
      display_name: '磁盘使用率',
      ...display('percent', palette.orange, '磁盘空间使用百分比。'),
      dimensions: [{ name: 'device' }],
      query: disk('disk_used_percent')
    },
    {
      name: 'node_disk_free',
      display_name: '磁盘可用',
      ...display('bytes', '#73d13d', '当前可用的磁盘空间。'),
      dimensions: [{ name: 'device' }],
      query: disk('disk_free')
    },
    {
      name: 'node_disk_inodes_used_percent',
      display_name: 'inode 使用率',
      ...display('percent', palette.gold, '文件系统 inode 使用百分比。'),
      dimensions: [{ name: 'device' }],
      query: disk('disk_inodes_used_percent')
    },
    {
      name: 'node_diskio_io_util',
      display_name: 'I/O 繁忙度',
      ...display('percent', '#ff7a45', '磁盘设备处理 I/O 的时间占比。'),
      dimensions: [{ name: 'name' }],
      query: source('diskio_io_util')
    },
    {
      name: 'node_diskio_reads_rate',
      display_name: '读 IOPS',
      ...display('counts', palette.lavender, '每秒磁盘读操作次数。'),
      dimensions: [{ name: 'name' }],
      query: rate('diskio_reads')
    },
    {
      name: 'node_diskio_writes_rate',
      display_name: '写 IOPS',
      ...display('counts', '#f5a623', '每秒磁盘写操作次数。'),
      dimensions: [{ name: 'name' }],
      query: rate('diskio_writes')
    },
    {
      name: 'node_diskio_read_bytes_rate',
      display_name: '读吞吐',
      ...display('byteps', palette.lavender, '每秒从磁盘读取的数据量。'),
      dimensions: [{ name: 'name' }],
      query: rate('diskio_read_bytes')
    },
    {
      name: 'node_diskio_write_bytes_rate',
      display_name: '写吞吐',
      ...display('byteps', '#f5a623', '每秒写入磁盘的数据量。'),
      dimensions: [{ name: 'name' }],
      query: rate('diskio_write_bytes')
    },
    {
      name: 'node_disk_read_latency',
      display_name: '读延迟',
      ...display('ms', palette.lavender, '磁盘读操作平均延迟。'),
      dimensions: [{ name: 'name' }],
      query: `${rate('diskio_read_time')} / clamp_min(${rate('diskio_reads')}, 1e-9)`
    },
    {
      name: 'node_disk_write_latency',
      display_name: '写延迟',
      ...display('ms', '#f5a623', '磁盘写操作平均延迟。'),
      dimensions: [{ name: 'name' }],
      query: `${rate('diskio_write_time')} / clamp_min(${rate('diskio_writes')}, 1e-9)`
    },
    {
      name: 'node_net_bytes_recv_rate',
      display_name: '接收吞吐',
      ...display('byteps', palette.teal, '网络接口每秒接收的数据量。'),
      dimensions: [{ name: 'interface' }],
      query: rate('net_bytes_recv')
    },
    {
      name: 'node_net_bytes_sent_rate',
      display_name: '发送吞吐',
      ...display('byteps', palette.indigo, '网络接口每秒发送的数据量。'),
      dimensions: [{ name: 'interface' }],
      query: rate('net_bytes_sent')
    },
    {
      name: 'node_net_packets_recv_rate',
      display_name: '接收包速率',
      ...display('cps', '#36cfc9', '网络接口每秒接收的数据包数。'),
      dimensions: [{ name: 'interface' }],
      query: rate('net_packets_recv')
    },
    {
      name: 'node_net_packets_sent_rate',
      display_name: '发送包速率',
      ...display('cps', palette.lavender, '网络接口每秒发送的数据包数。'),
      dimensions: [{ name: 'interface' }],
      query: rate('net_packets_sent')
    },
    {
      name: 'node_cpu_load1',
      display_name: '1 分钟负载',
      ...display('counts', palette.blue, '最近 1 分钟系统平均负载。'),
      query: source('system_load1')
    }
  ];
};

export const buildNodePanels = (
  instanceType: 'k3s' | 'k8s'
): Pick<SimpleDashboardConfig, 'metrics' | 'summaryCards' | 'charts' | 'details' | 'ringPanels'> => ({
  metrics: createMetrics(instanceType),
  summaryCards: [
    {
      title: '节点状态',
      guide: [{ label: '节点状态', detail: '节点 Ready 状态:就绪 = 可正常调度 Pod,未就绪 = 节点异常。未就绪时查看本页 CPU / 内存 / 磁盘水位及 kubelet。' }],
      metric: 'node_status_condition',
      unit: 'none',
      color: '#27c274',
      icon: 'health',
      enumMap: NODE_CONDITION_ENUM
    },
    {
      title: 'CPU 使用率',
      guide: [{ label: 'CPU 使用率', detail: '节点 CPU 总体使用率,越低越好。' }],
      metric: 'node_cpu_utilization',
      unit: 'percent',
      color: '#2f6bff',
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down'
    },
    {
      title: '内存使用率',
      guide: [{ label: '内存使用率', detail: '节点已用内存百分比,越低越好。' }],
      metric: 'node_memory_utilization',
      unit: 'percent',
      color: '#27c274',
      icon: 'memory',
      compare: true,
      compareFavorableDirection: 'down',
      footer: [{ label: '可用', metric: 'node_memory_available', unit: 'bytes' }]
    },
    {
      title: '磁盘使用率',
      guide: [{ label: '磁盘使用率', detail: '节点磁盘空间使用百分比,越低越好。' }],
      metric: 'node_disk_usage_rate',
      unit: 'percent',
      color: '#ff8a1f',
      icon: 'database',
      compare: true,
      compareFavorableDirection: 'down'
    },
    {
      title: '1 分钟负载',
      guide: [{ label: '系统负载', detail: '最近 1 分钟系统平均负载。' }],
      metric: 'node_cpu_load1',
      unit: 'counts',
      color: '#2f6bff',
      icon: 'node',
      compare: true,
      compareFavorableDirection: 'down'
    }
  ],
  charts: [
    {
      title: '资源水位趋势',
      subtitle: 'CPU / 内存 / 磁盘 使用率',
      guide: [{ label: '资源水位', detail: '节点 CPU、内存、磁盘使用率随时间变化;三条线越高说明资源越吃紧(接近占满)。' }],
      metric: 'node_cpu_utilization',
      series: [
        { metric: 'node_cpu_utilization', label: 'CPU 使用率', color: '#2f6bff', unit: 'percent' },
        { metric: 'node_memory_utilization', label: '内存使用率', color: '#27c274', unit: 'percent' },
        { metric: 'node_disk_usage_rate', label: '磁盘使用率', color: '#ff8a1f', unit: 'percent' }
      ]
    },
    {
      title: '吞吐趋势',
      subtitle: '网络与磁盘 I/O',
      guide: [{ label: '吞吐', detail: '网络收发与磁盘读写吞吐速率。' }],
      metric: 'node_net_bytes_recv_rate',
      series: [
        { metric: 'node_net_bytes_recv_rate', label: '网络接收', color: '#13c2c2', unit: 'byteps' },
        { metric: 'node_net_bytes_sent_rate', label: '网络发送', color: '#597ef7', unit: 'byteps' },
        { metric: 'node_diskio_read_bytes_rate', label: '磁盘读', color: '#9254de', unit: 'byteps' },
        { metric: 'node_diskio_write_bytes_rate', label: '磁盘写', color: '#f5a623', unit: 'byteps' }
      ]
    }
  ],
  ringPanels: [
    {
      title: 'CPU 时间分布',
      subtitle: '用户/内核/等待',
      guide: [{ label: 'CPU 时间分布', detail: 'CPU 时间在用户态、内核态、IO 等待间的分布。' }],
      centerMetric: 'node_cpu_utilization',
      centerCaption: 'CPU 使用率',
      centerUnit: 'percent',
      segments: [
        { label: '用户态', metric: 'node_cpu_user_rate', color: '#13c2c2', unit: 'percent' },
        { label: '内核态', metric: 'node_cpu_system_rate', color: '#597ef7', unit: 'percent' },
        { label: 'IO 等待', metric: 'node_cpu_iowait_rate', color: '#ff8a1f', unit: 'percent' }
      ]
    },
    {
      title: '内存构成',
      subtitle: '缓存/缓冲/共享/可用',
      guide: [{ label: '内存构成', detail: '节点内存在缓存、缓冲、共享与可用之间的分布。' }],
      centerMetric: 'node_memory_utilization',
      centerCaption: '内存使用率',
      centerUnit: 'percent',
      segments: [
        { label: '缓存', metric: 'node_memory_cached', color: '#36cfc9', unit: 'bytes' },
        { label: '缓冲', metric: 'node_memory_buffered', color: '#4096ff', unit: 'bytes' },
        { label: '共享', metric: 'node_memory_shared', color: '#9254de', unit: 'bytes' },
        { label: '可用', metric: 'node_memory_available', color: '#73d13d', unit: 'bytes' }
      ]
    }
  ],
  details: [
    {
      title: '磁盘 I/O 与压力',
      subtitle: '延迟 · 繁忙度 · inode · IOPS',
      rows: [
        { label: '读延迟', metric: 'node_disk_read_latency', unit: 'ms' },
        { label: '写延迟', metric: 'node_disk_write_latency', unit: 'ms' },
        { label: 'I/O 繁忙度', metric: 'node_diskio_io_util', unit: 'percent' },
        { label: 'inode 使用率', metric: 'node_disk_inodes_used_percent', unit: 'percent' },
        { label: '读 IOPS', metric: 'node_diskio_reads_rate', unit: 'counts' },
        { label: '写 IOPS', metric: 'node_diskio_writes_rate', unit: 'counts' }
      ]
    }
  ]
});
