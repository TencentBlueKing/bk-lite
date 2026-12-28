'use client';

import PodDashboard from '../common/kubernetes/pod';
import { POD_DASHBOARD_CONFIG } from './config';

export default function K3sPodDashboardPage() {
  return <PodDashboard config={POD_DASHBOARD_CONFIG} />;
}
