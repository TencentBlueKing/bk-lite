'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { TCP_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-legend.module.scss';

export default function TcpDashboardPage() {
  return (
    <CompactDashboard
      config={TCP_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['连通成功率', '平均响应时间']}
      kpiCols={3}
      sections={[
        {
          title: '趋势与归因',
          panels: [
            { trend: '连通成功率趋势', span: 4 },
            { trend: '响应时间趋势', span: 4 },
            { ring: '结果码分布', span: 4 }
          ]
        }
      ]}
    />
  );
}
