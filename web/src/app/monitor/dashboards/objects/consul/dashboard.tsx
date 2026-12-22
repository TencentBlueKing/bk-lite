'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { CONSUL_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function ConsulDashboardPage() {
  return (
    <CompactDashboard
      config={CONSUL_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['整体健康状态', '通过率', '警告检查数', '危险检查数']}
      kpiCols={5}
      sections={[
        {
          title: '趋势与分布',
          panels: [
            { trend: '健康检查趋势', span: 8 },
            { ring: '健康检查状态分布', span: 4 }
          ]
        }
      ]}
    />
  );
}
