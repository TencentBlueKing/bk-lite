'use client';

import React from 'react';
import { WIRELESS_DASHBOARD_CONFIG } from './config';
import { TrafficDashboard } from '../common/snmp/dashboard';
import WirelessApSummary from './ap-summary';

export default function WirelessDashboardPage() {
  return <TrafficDashboard config={WIRELESS_DASHBOARD_CONFIG} Summary={WirelessApSummary} />;
}
