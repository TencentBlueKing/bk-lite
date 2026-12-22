import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { buildNodePanels } from '../common/kubernetes/nodePanels';

export const NODE_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'k8s-node',
  pageTitle: 'K8s 节点监控仪表盘',
  objectFallbackName: 'K8s 节点',
  instanceType: 'k8s',
  clusterFilter: true,
  collectionStatusQuery:
    "count(prometheus_remote_write_kube_node_info{instance_type='k8s', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'k8s'],
  ...buildNodePanels({
    node_status_condition: 'prometheus_remote_write_kube_node_status_condition{instance_type="k8s",condition="Ready",status="true",__$labels__}',
    node_cpu_utilization: '100 - avg by (instance_id, node) (prometheus_remote_write_cpu_usage_idle{instance_type="k8s", cpu="cpu-total", __$labels__})',
    node_cpu_user_rate: 'prometheus_remote_write_cpu_usage_user{instance_type="k8s",cpu="cpu-total", __$labels__}',
    node_cpu_system_rate: 'prometheus_remote_write_cpu_usage_system{instance_type="k8s",cpu="cpu-total", __$labels__}',
    node_cpu_iowait_rate: 'prometheus_remote_write_cpu_usage_iowait{instance_type="k8s",cpu="cpu-total", __$labels__}',
    node_memory_utilization: 'prometheus_remote_write_mem_used_percent{instance_type="k8s", __$labels__}',
    node_memory_available: 'prometheus_remote_write_mem_available{instance_type="k8s", __$labels__}',
    node_memory_cached: 'prometheus_remote_write_mem_cached{instance_type="k8s", __$labels__}',
    node_memory_buffered: 'prometheus_remote_write_mem_buffered{instance_type="k8s", __$labels__}',
    node_memory_shared: 'prometheus_remote_write_mem_shared{instance_type="k8s", __$labels__}',
    node_memory_swap_free: 'prometheus_remote_write_mem_swap_free{instance_type="k8s", __$labels__}',
    node_disk_usage_rate: 'max by (instance_id, node, device) (prometheus_remote_write_disk_used_percent{instance_type="k8s", __$labels__})',
    node_disk_free: 'max by (instance_id, node, device) (prometheus_remote_write_disk_free{instance_type="k8s", __$labels__})',
    node_disk_inodes_used_percent: 'max by (instance_id, node, device) (prometheus_remote_write_disk_inodes_used_percent{instance_type="k8s", __$labels__})',
    node_diskio_io_util: 'prometheus_remote_write_diskio_io_util{instance_type="k8s", __$labels__}',
    node_diskio_reads_rate: 'rate(prometheus_remote_write_diskio_reads{instance_type="k8s", __$labels__}[__$window__])',
    node_diskio_writes_rate: 'rate(prometheus_remote_write_diskio_writes{instance_type="k8s", __$labels__}[__$window__])',
    node_diskio_read_bytes_rate: 'rate(prometheus_remote_write_diskio_read_bytes{instance_type="k8s", __$labels__}[__$window__])',
    node_diskio_write_bytes_rate: 'rate(prometheus_remote_write_diskio_write_bytes{instance_type="k8s", __$labels__}[__$window__])',
    node_disk_read_latency: 'rate(prometheus_remote_write_diskio_read_time{instance_type="k8s", __$labels__}[__$window__]) / clamp_min(rate(prometheus_remote_write_diskio_reads{instance_type="k8s", __$labels__}[__$window__]), 1e-9)',
    node_disk_write_latency: 'rate(prometheus_remote_write_diskio_write_time{instance_type="k8s", __$labels__}[__$window__]) / clamp_min(rate(prometheus_remote_write_diskio_writes{instance_type="k8s", __$labels__}[__$window__]), 1e-9)',
    node_net_bytes_recv_rate: 'rate(prometheus_remote_write_net_bytes_recv{instance_type="k8s", __$labels__}[__$window__])',
    node_net_bytes_sent_rate: 'rate(prometheus_remote_write_net_bytes_sent{instance_type="k8s", __$labels__}[__$window__])',
    node_net_packets_recv_rate: 'rate(prometheus_remote_write_net_packets_recv{instance_type="k8s", __$labels__}[__$window__])',
    node_net_packets_sent_rate: 'rate(prometheus_remote_write_net_packets_sent{instance_type="k8s", __$labels__}[__$window__])',
    node_cpu_load1: 'prometheus_remote_write_system_load1{instance_type="k8s", __$labels__}'
  })
};
