'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { SGLANG_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function SglangDashboardPage() {
  return (
    <CompactDashboard
      config={SGLANG_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['运行中请求数', '排队请求数', 'Token 用量', '缓存命中率', '生成吞吐']}
      kpiCols={6}
      sections={[
        {
          title: '队列与吞吐',
          panels: [
            { trend: '请求队列趋势', span: 8 },
            { ring: '请求队列分布', span: 4 },
            { trend: 'Token 吞吐趋势', span: 12 }
          ]
        },
        {
          title: '时延多分位',
          panels: [
            { trend: 'TTFT 多分位', span: 6 },
            { trend: 'E2E 多分位', span: 6 }
          ]
        }
      ]}
    />
  );
}
