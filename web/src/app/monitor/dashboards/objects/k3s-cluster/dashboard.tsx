'use client';

import { useRouter } from 'next/navigation';
import ClusterDashboard from '../common/kubernetes/cluster';
import * as metrics from './queries';

export default function K3sClusterDashboardPage() {
  const router = useRouter();
  return <ClusterDashboard platform="K3s" metrics={metrics} router={router} />;
}
