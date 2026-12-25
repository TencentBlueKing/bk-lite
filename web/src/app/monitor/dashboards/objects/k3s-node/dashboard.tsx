'use client';

import NodeDashboard from '../common/kubernetes/node';
import { NODE_DASHBOARD_CONFIG } from './config';
import { TOP_N } from '../k3s-cluster/queries';
import { K3S_NODE_TOP_POD_CPU, K3S_NODE_TOP_POD_MEM } from './queries';

export default function K3sNodeDashboardPage() {
  return (
    <NodeDashboard
      config={NODE_DASHBOARD_CONFIG}
      cpuQuery={K3S_NODE_TOP_POD_CPU}
      memoryQuery={K3S_NODE_TOP_POD_MEM}
      limit={TOP_N}
    />
  );
}
