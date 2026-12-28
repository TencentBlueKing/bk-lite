'use client';

import React from 'react';
import { NETWORK_SERVICE_DASHBOARD_CONFIG } from './config';
import { TrafficDashboard } from '../common/snmp/dashboard';

export default function NetworkServiceDashboardPage() {
  return <TrafficDashboard config={NETWORK_SERVICE_DASHBOARD_CONFIG} />;
}
