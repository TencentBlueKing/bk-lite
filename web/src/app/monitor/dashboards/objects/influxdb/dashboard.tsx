'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { INFLUXDB_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-legend.module.scss';

export default function InfluxdbDashboardPage() {
  return (
    <CompactDashboard
      config={INFLUXDB_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['Series 数', '写请求速率', '持久化失败']}
      sections={[
        {
          title: '请求与完整性',
          panels: [
            { trend: '读写请求', span: 6 },
            { trend: '写入完整性', span: 6 }
          ]
        },
        {
          title: '服务错误与内存',
          panels: [
            { trend: 'HTTP 错误', span: 6 },
            { trend: '堆内存趋势', span: 6 }
          ]
        }
      ]}
    />
  );
}
