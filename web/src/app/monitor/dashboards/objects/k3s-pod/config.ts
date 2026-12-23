import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';
import { buildPodPanels } from '../common/kubernetes/podPanels';

export const POD_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'k3s-pod',
  pageTitle: 'K3s Pod 监控仪表盘',
  objectFallbackName: 'Pod',
  instanceType: 'k3s',
  clusterFilter: true,
  collectionStatusQuery:
    "count(prometheus_remote_write_kube_pod_info{instance_type='k3s', __$labels__}) by (instance_id)",
  metaItems: ['cAdvisor', 'k3s'],
  ...buildPodPanels('k3s')
};
