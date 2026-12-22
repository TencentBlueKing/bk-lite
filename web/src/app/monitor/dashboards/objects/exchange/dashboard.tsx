'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { EXCHANGE_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function ExchangeDashboardPage() {
  return (
    <CompactDashboard
      config={EXCHANGE_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['邮箱投递队列', 'Poison 队列', 'OWA 在线用户', 'AD LDAP 超时', 'OWA 探测']}
      kpiCols={6}
      sections={[
        {
          title: 'Hub Transport 邮件流',
          panels: [
            { ring: '传输队列构成', span: 4 },
            { trend: '传输队列全景', span: 8 }
          ]
        },
        {
          title: '客户端访问 (CAS)',
          panels: [
            { trend: '客户端访问', span: 4 },
            { trend: '协议与服务发现', span: 4 },
            { trend: 'HttpProxy 性能', span: 4 }
          ]
        },
        {
          title: 'Active Directory 依赖',
          panels: [
            { trend: 'AD 目录依赖', span: 6 },
            { trend: 'Workload 任务', span: 6 }
          ]
        },
        {
          title: 'Synthetic 端点探测',
          panels: [{ trend: 'Synthetic 端点延迟', span: 12 }]
        }
      ]}
    />
  );
}
