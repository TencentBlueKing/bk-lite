import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { buildNodePanels } from '../common/kubernetes/nodePanels';

export const NODE_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'k3s-node',
  pageTitle: 'K3s 节点监控仪表盘',
  objectFallbackName: 'K3s 节点',
  instanceType: 'k3s',
  clusterFilter: true,
  collectionStatusQuery:
    "count(prometheus_remote_write_kube_node_info{instance_type='k3s', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'k3s'],
  ...buildNodePanels({
    node_status_condition: 'prometheus_remote_write_kube_node_status_condition{instance_type="k3s",condition="Ready",status="true",__$labels__}',
    node_cpu_utilization: '100 - avg by (instance_id, node) (cpu_usage_idle{instance_type="k3s", cpu="cpu-total", __$labels__})',
    node_cpu_user_rate: 'cpu_usage_user{instance_type="k3s",cpu="cpu-total", __$labels__}',
    node_cpu_system_rate: 'cpu_usage_system{instance_type="k3s",cpu="cpu-total", __$labels__}',
    node_cpu_iowait_rate: 'cpu_usage_iowait{instance_type="k3s",cpu="cpu-total", __$labels__}',
    node_memory_utilization: 'mem_used_percent{instance_type="k3s", __$labels__}',
    node_memory_available: 'mem_available{instance_type="k3s", __$labels__}',
    node_memory_cached: 'mem_cached{instance_type="k3s", __$labels__}',
    node_memory_buffered: 'mem_buffered{instance_type="k3s", __$labels__}',
    node_memory_shared: 'mem_shared{instance_type="k3s", __$labels__}',
    node_memory_swap_free: 'mem_swap_free{instance_type="k3s", __$labels__}',
    node_disk_usage_rate: 'max by (instance_id, node, device) (disk_used_percent{instance_type="k3s", __$labels__})',
    node_disk_free: 'max by (instance_id, node, device) (disk_free{instance_type="k3s", __$labels__})',
    node_disk_inodes_used_percent: 'max by (instance_id, node, device) (disk_inodes_used_percent{instance_type="k3s", __$labels__})',
    node_diskio_io_util: 'diskio_io_util{instance_type="k3s", __$labels__}',
    node_diskio_reads_rate: 'rate(diskio_reads{instance_type="k3s", __$labels__}[__$window__])',
    node_diskio_writes_rate: 'rate(diskio_writes{instance_type="k3s", __$labels__}[__$window__])',
    node_diskio_read_bytes_rate: 'rate(diskio_read_bytes{instance_type="k3s", __$labels__}[__$window__])',
    node_diskio_write_bytes_rate: 'rate(diskio_write_bytes{instance_type="k3s", __$labels__}[__$window__])',
    node_disk_read_latency: 'rate(diskio_read_time{instance_type="k3s", __$labels__}[__$window__]) / clamp_min(rate(diskio_reads{instance_type="k3s", __$labels__}[__$window__]), 1e-9)',
    node_disk_write_latency: 'rate(diskio_write_time{instance_type="k3s", __$labels__}[__$window__]) / clamp_min(rate(diskio_writes{instance_type="k3s", __$labels__}[__$window__]), 1e-9)',
    node_net_bytes_recv_rate: 'rate(net_bytes_recv{instance_type="k3s", __$labels__}[__$window__])',
    node_net_bytes_sent_rate: 'rate(net_bytes_sent{instance_type="k3s", __$labels__}[__$window__])',
    node_net_packets_recv_rate: 'rate(net_packets_recv{instance_type="k3s", __$labels__}[__$window__])',
    node_net_packets_sent_rate: 'rate(net_packets_sent{instance_type="k3s", __$labels__}[__$window__])',
    node_cpu_load1: 'system_load1{instance_type="k3s", __$labels__}'
  })
};
