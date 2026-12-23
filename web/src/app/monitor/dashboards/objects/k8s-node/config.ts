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
  ...buildNodePanels('k8s')
};
