'use client';

import React from 'react';
import { VOICE_GATEWAY_DASHBOARD_CONFIG } from './config';
import { TrafficDashboard } from '../common/snmp/dashboard';

export default function VoiceGatewayDashboardPage() {
  return <TrafficDashboard config={VOICE_GATEWAY_DASHBOARD_CONFIG} />;
}
