'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { APACHE_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function ApacheDashboardPage() {
  return (
    <CompactDashboard
      config={APACHE_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['运行时长', '请求处理速率', '数据传输速率', 'Worker 饱和度', '请求变化速率']}
      kpiCols={6}
      sections={[
        {
          title: '性能趋势',
          panels: [
            { trend: '请求速率趋势', span: 4 },
            { trend: '传输速率趋势', span: 4 },
            { trend: 'Worker 状态趋势', span: 4 }
          ]
        },
        {
          title: '分布与负载',
          panels: [
            { ring: 'Worker 使用分布', span: 4 },
            { trend: '系统负载趋势', span: 8 }
          ]
        },
        {
          title: '连接与详情',
          panels: [
            { trend: 'Scoreboard 状态趋势', span: 6 },
            { detail: '运行细节', span: 6 }
          ]
        }
      ]}
    />
  );
}
