'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { MINIO_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function MinioDashboardPage() {
  return (
    <CompactDashboard
      config={MINIO_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['集群状态', '可用空闲容量', '在线驱动器', 'S3 接收流量']}
      kpiCols={5}
      sections={[
        {
          title: '容量与冗余',
          panels: [
            { trend: '空闲容量', span: 6 },
            { trend: '容量使用率', span: 6 },
            { trend: '冗余与成员', span: 12 }
          ]
        },
        {
          title: 'S3 服务',
          panels: [
            { trend: 'S3 流量', span: 6 },
            { trend: 'S3 请求队列', span: 6 },
            { trend: '鉴权拒绝', span: 12 }
          ]
        }
      ]}
    />
  );
}
