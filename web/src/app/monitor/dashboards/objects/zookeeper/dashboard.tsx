'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { ZOOKEEPER_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

export default function ZookeeperDashboardPage() {
  return (
    <CompactDashboard
      config={ZOOKEEPER_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['存活连接数', '未完成请求', '平均延迟', 'Fsync 风险', 'FD 使用率']}
      kpiCols={6}
      sections={[
        {
          title: '性能趋势',
          panels: [
            { trend: '包收发速率趋势', span: 6 },
            { trend: '请求延迟趋势', span: 6 }
          ]
        },
        {
          title: '负载趋势',
          panels: [
            { trend: '连接数趋势', span: 4 },
            { trend: '未完成请求趋势', span: 4 },
            { trend: '数据对象趋势', span: 4 }
          ]
        },
        {
          title: '分布与详情',
          panels: [
            { ring: '文件描述符分布', span: 4 },
            { bar: 'Fsync 超阈快照', span: 4 },
            { detail: 'Zookeeper 详情', span: 4 }
          ]
        }
      ]}
    />
  );
}
