'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { HAPROXY_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function HaproxyDashboardPage() {
  return (
    <CompactDashboard
      config={HAPROXY_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['HTTP 请求速率', '平均响应时间']}
      sections={[
        {
          title: '负载与时延',
          panels: [
            { trend: '前端会话', span: 6 },
            { trend: '前端请求速率', span: 6 },
            { trend: '后端时延拆分', span: 12 }
          ]
        },
        {
          title: '状态、健康与流量',
          panels: [
            { trend: 'HTTP 状态速率', span: 6 },
            { trend: '后端健康与错误', span: 6 },
            { trend: '前端流量', span: 12 }
          ]
        }
      ]}
    />
  );
}
