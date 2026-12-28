'use client';

import React from 'react';
import { WANOPT_DASHBOARD_CONFIG } from './config';
import { SnmpDashboard, PERFORMANCE_TRENDS } from '../common/snmp/dashboard';
import { useHealthDashboard } from '../common/snmp/health';

const KPI_TITLES = ['运行时长', 'CPU 使用率', '内存使用率', '最高温度', '入向总流量'];

export default function WanoptDashboardPage() {
  const device = useHealthDashboard(WANOPT_DASHBOARD_CONFIG, 'wanopt');

  return (
    <SnmpDashboard
      device={device}
      kpiTitles={KPI_TITLES}
      kpiCols={6}
      sections={[
        PERFORMANCE_TRENDS,
        { title: '温度', charts: [['机箱温度趋势', 12]] }
      ]}
    />
  );
}
