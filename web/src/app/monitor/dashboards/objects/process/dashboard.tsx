'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { PROCESS_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-legend.module.scss';

export default function ProcessDashboardPage() {
  return (
    <CompactDashboard
      config={PROCESS_DASHBOARD_CONFIG}
      styles={styles}
      sections={[
        {
          title: '资源趋势',
          panels: [
            { trend: '资源使用趋势', span: 6 },
            { trend: '内存 RSS 趋势', span: 6 }
          ]
        },
        {
          title: '并发与句柄',
          panels: [
            { trend: '线程数趋势', span: 6 },
            { trend: '打开文件数趋势', span: 6 }
          ]
        }
      ]}
    />
  );
}
