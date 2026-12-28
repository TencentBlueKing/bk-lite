'use client';

import React from 'react';
import { ACCESS_DASHBOARD_CONFIG } from './config';
import { TrafficDashboard } from '../common/snmp/dashboard';

export default function AccessDashboardPage() {
  return <TrafficDashboard config={ACCESS_DASHBOARD_CONFIG} />;
}
