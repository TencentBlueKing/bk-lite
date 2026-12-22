import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { buildPodPanels } from '../common/kubernetes/podPanels';

const POD_STATUS_PHASE_QUERY =
  'max by (instance_id, pod) (' +
  '(prometheus_remote_write_kube_pod_status_phase{instance_type="k8s",phase="Pending",__$labels__} == 1) * 0' +
  ' or (prometheus_remote_write_kube_pod_status_phase{instance_type="k8s",phase="Running",__$labels__} == 1) * 1' +
  ' or (prometheus_remote_write_kube_pod_status_phase{instance_type="k8s",phase="Succeeded",__$labels__} == 1) * 2' +
  ' or (prometheus_remote_write_kube_pod_status_phase{instance_type="k8s",phase="Failed",__$labels__} == 1) * 3' +
  ' or (prometheus_remote_write_kube_pod_status_phase{instance_type="k8s",phase="Unknown",__$labels__} == 1) * 4' +
  ')';

export const POD_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'k8s-pod',
  pageTitle: 'K8s Pod 监控仪表盘',
  objectFallbackName: 'Pod',
  instanceType: 'k8s',
  clusterFilter: true,
  collectionStatusQuery:
    "count(prometheus_remote_write_kube_pod_info{instance_type='k8s', __$labels__}) by (instance_id)",
  metaItems: ['cAdvisor', 'k8s'],
  ...buildPodPanels({
    pod_status_phase: POD_STATUS_PHASE_QUERY,
    pod_container_restarts_total: 'prometheus_remote_write_kube_pod_container_status_restarts_total{instance_type="k8s",__$labels__}',
    pod_cpu_utilization: '100 * ( sum(irate(prometheus_remote_write_container_cpu_usage_seconds_total{instance_type="k8s",__$labels__}[__$window__])) by (instance_id,pod) / on(instance_id,pod) sum(prometheus_remote_write_kube_pod_container_resource_limits{instance_type="k8s", resource="cpu",__$labels__}) by (instance_id,pod) )',
    pod_memory_utilization: '100 * ( sum(prometheus_remote_write_container_memory_working_set_bytes{instance_type="k8s",__$labels__}) by (instance_id,pod) / on(instance_id,pod) sum(prometheus_remote_write_kube_pod_container_resource_limits{instance_type="k8s", resource="memory",__$labels__}) by (instance_id,pod) )',
    pod_network_in_rate: 'sum by (instance_id,pod) ( rate(prometheus_remote_write_container_network_receive_bytes_total{instance_type="k8s",__$labels__}[__$window__]) )',
    pod_network_out_rate: 'sum by (instance_id,pod) ( rate(prometheus_remote_write_container_network_transmit_bytes_total{instance_type="k8s",__$labels__}[__$window__]) )',
    pod_io_reads_rate: 'sum by (instance_id,pod,device) ( rate(prometheus_remote_write_container_fs_reads_total{instance_type="k8s",__$labels__}[__$window__]) )',
    pod_io_writes_rate: 'sum by (instance_id,pod,device) ( rate(prometheus_remote_write_container_fs_writes_total{instance_type="k8s",__$labels__}[__$window__]) )'
  })
};
