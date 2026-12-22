'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { VLLM_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function VllmDashboardPage() {
  return (
    <CompactDashboard
      config={VLLM_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['排队请求数', '首 Token 时延 P95', 'KV 缓存占用', 'TPOT P95', 'QPS']}
      kpiCols={6}
      sections={[
        {
          panels: [
            { trend: '请求队列趋势', span: 8 },
            { ring: '请求队列分布', span: 4 }
          ]
        },
        {
          title: '时延拆解',
          panels: [{ trend: '时延拆解', span: 12 }]
        },
        {
          title: 'KV 缓存',
          panels: [{ trend: 'KV 缓存占用', span: 12 }]
        },
        {
          title: '吞吐',
          panels: [
            { trend: 'ITL / E2E', span: 6 },
            { trend: '输入 / 输出 TPM', span: 6 }
          ]
        },
        {
          title: '单实例',
          panels: [
            { trend: '输入 Token 长度', span: 6 },
            { trend: '输出 Token 长度', span: 6 }
          ]
        }
      ]}
    />
  );
}
