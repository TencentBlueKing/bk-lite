'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { PING_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-legend.module.scss';

export default function PingDashboardPage() {
  return (
    <CompactDashboard
      config={PING_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['平均丢包率', '平均延迟']}
      kpiCols={3}
      sections={[
        {
          title: '趋势与归因',
          panels: [
            { trend: '丢包率趋势', span: 4 },
            { trend: '延迟趋势', span: 4 },
            { ring: '结果码分布', span: 4 }
          ]
        }
      ]}
    />
  );
}
