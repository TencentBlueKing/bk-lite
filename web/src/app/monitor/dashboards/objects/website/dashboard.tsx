'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { WEBSITE_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-legend.module.scss';

export default function WebsiteDashboardPage() {
  return (
    <CompactDashboard
      config={WEBSITE_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['探测成功率', '平均响应时间']}
      kpiCols={3}
      sections={[
        {
          title: '趋势',
          panels: [
            { trend: '探测成功率趋势', span: 6 },
            { trend: '响应时间趋势', span: 6 }
          ]
        },
        {
          title: '失败归因',
          panels: [
            { ring: '探测结果分布', span: 6 },
            { ring: '状态码分布', span: 6 }
          ]
        }
      ]}
    />
  );
}
