'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { LLAMASERVER_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function LlamaServerDashboardPage() {
  return (
    <CompactDashboard
      config={LLAMASERVER_DASHBOARD_CONFIG}
      styles={styles}
      kpiCols={6}
      sections={[
        {
          title: '队列与吞吐',
          panels: [
            { trend: '请求队列趋势', span: 8 },
            { ring: '请求队列分布', span: 4 },
            { trend: 'Token 吞吐趋势', span: 6 },
            { trend: '平均吞吐对比', span: 6 }
          ]
        },
        {
          title: 'Decode 与累计',
          panels: [
            { trend: 'Decode 效率', span: 6 },
            { trend: '累计 Token', span: 6 }
          ]
        }
      ]}
    />
  );
}
