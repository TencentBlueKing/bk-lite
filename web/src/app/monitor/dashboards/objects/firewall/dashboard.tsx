'use client';

import React from 'react';
import { FIREWALL_DASHBOARD_CONFIG } from './config';
import { SnmpDashboard, PERFORMANCE_TRENDS } from '../common/snmp/dashboard';
import { useHealthDashboard } from '../common/snmp/health';
import InterfaceBoard from '../common/interface-board';

const KPI_TITLES = ['运行时长', 'CPU 使用率', '内存使用率', '活动会话/连接', '入向总流量'];

export default function FirewallDashboardPage() {
  const device = useHealthDashboard(FIREWALL_DASHBOARD_CONFIG, 'firewall');

  return (
    <SnmpDashboard
      device={device}
      Interfaces={InterfaceBoard}
      kpiTitles={KPI_TITLES}
      kpiCols={6}
      sections={[
        PERFORMANCE_TRENDS,
        {
          title: '会话与连接',
          charts: [['活动会话/连接趋势', 6], ['会话利用率趋势', 6], ['VPN 隧道数趋势', 12]]
        }
      ]}
    />
  );
}
