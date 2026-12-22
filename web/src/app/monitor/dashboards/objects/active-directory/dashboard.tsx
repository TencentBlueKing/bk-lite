'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { ACTIVE_DIRECTORY_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function ActiveDirectoryDashboardPage() {
  return (
    <CompactDashboard
      config={ACTIVE_DIRECTORY_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['LDAP 成功绑定', 'LDAP 客户端会话', '复制积压', 'ATQ 队列延迟', 'LDAP 探测']}
      kpiCols={6}
      sections={[
        {
          title: 'LDAP 认证与目录服务',
          panels: [
            { ring: 'LDAP 操作构成', span: 4 },
            { trend: 'LDAP 认证与操作', span: 8 },
            { trend: 'NTDS 目录服务', span: 6 },
            { trend: '会话与 ATQ', span: 6 }
          ]
        },
        {
          title: '复制与多域同步 (DRA)',
          panels: [
            { trend: '复制健康', span: 6 },
            { trend: '复制吞吐', span: 6 }
          ]
        },
        {
          title: 'Synthetic 端点探测',
          panels: [{ trend: 'LDAP 端点延迟', span: 12 }]
        }
      ]}
    />
  );
}
