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
  ...buildNodePanels('k3s')
};
