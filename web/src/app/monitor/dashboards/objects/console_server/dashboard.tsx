'use client';

import React from 'react';
import { CONSOLE_SERVER_DASHBOARD_CONFIG } from './config';
import { TrafficDashboard } from '../common/snmp/dashboard';

export default function ConsoleServerDashboardPage() {
  return <TrafficDashboard config={CONSOLE_SERVER_DASHBOARD_CONFIG} />;
}
