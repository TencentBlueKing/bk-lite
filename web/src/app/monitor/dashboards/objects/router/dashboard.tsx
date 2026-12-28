'use client';

import React from 'react';
import { ROUTER_DASHBOARD_CONFIG } from './config';
import { SnmpDashboard, PERFORMANCE_TRENDS } from '../common/snmp/dashboard';
import { useHealthDashboard } from '../common/snmp/health';
import InterfaceBoard from '../common/interface-board';

const KPI_TITLES = ['运行时长', 'CPU 使用率', '内存使用率', '入向总流量'];

export default function RouterDashboardPage() {
  const device = useHealthDashboard(ROUTER_DASHBOARD_CONFIG, 'router');

  return (
    <SnmpDashboard
      device={device}
      Interfaces={InterfaceBoard}
      kpiTitles={KPI_TITLES}
      kpiCols={6}
      sections={[PERFORMANCE_TRENDS]}
    />
  );
}
