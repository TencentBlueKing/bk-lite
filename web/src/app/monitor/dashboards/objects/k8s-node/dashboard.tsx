'use client';

import NodeDashboard from '../common/kubernetes/node';
import { NODE_DASHBOARD_CONFIG } from './config';
import { TOP_N } from '../k8s-cluster/queries';
import { K8S_NODE_TOP_POD_CPU, K8S_NODE_TOP_POD_MEM } from './queries';

export default function K8sNodeDashboardPage() {
  return (
    <NodeDashboard
      config={NODE_DASHBOARD_CONFIG}
      cpuQuery={K8S_NODE_TOP_POD_CPU}
      memoryQuery={K8S_NODE_TOP_POD_MEM}
      limit={TOP_N}
    />
  );
}
