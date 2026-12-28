'use client';

import React from 'react';
import { TRANSMISSION_DASHBOARD_CONFIG } from './config';
import { TrafficDashboard } from '../common/snmp/dashboard';

export default function TransmissionDashboardPage() {
  return <TrafficDashboard config={TRANSMISSION_DASHBOARD_CONFIG} />;
}
