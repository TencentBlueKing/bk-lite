'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { ETCD_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function EtcdDashboardPage() {
  return (
    <CompactDashboard
      config={ETCD_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['本机角色', '后端存储使用率', '提案积压', 'WAL fsync P99']}
      kpiCols={5}
      sections={[
        {
          title: '磁盘与共识',
          panels: [
            { trend: '磁盘时延', span: 6 },
            { trend: '切主与心跳', span: 6 },
            { trend: 'Apply Lag', span: 6 },
            { trend: '提案吞吐', span: 6 }
          ]
        },
        {
          title: '容量与写入',
          panels: [
            { trend: '后端碎片率', span: 6 },
            { trend: 'Put / Delete', span: 6 }
          ]
        }
      ]}
    />
  );
}
