'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { RABBITMQ_DASHBOARD_CONFIG } from './config';
import styles from './index.module.scss';

export default function RabbitMQDashboardPage() {
  return (
    <CompactDashboard
      config={RABBITMQ_DASHBOARD_CONFIG}
      styles={styles}
      kpiTitles={['运行时长', '节点健康', '内存使用率', '未确认占比', '消息积压']}
      kpiCols={6}
      sections={[
        {
          title: '内存与压力',
          panels: [
            { ring: '节点内存分布', span: 4 },
            { trend: '内存压力趋势', span: 8 }
          ]
        },
        {
          title: '消息与负载',
          panels: [
            { trend: '消息存量趋势', span: 6 },
            { trend: '投递速率', span: 6 },
            { trend: '运行队列趋势', span: 6 },
            { trend: 'Mnesia 事务趋势', span: 6 }
          ]
        },
        {
          title: '资源与详情',
          panels: [
            { trend: '句柄资源趋势', span: 6 },
            { detail: '队列与资源详情', span: 6 }
          ]
        },
        {
          title: '队列',
          panels: [
            { trend: '队列深度', span: 6 },
            { trend: '队列就绪', span: 6 },
            { trend: '队列未确认', span: 6 },
            { trend: '队列消费者', span: 6 }
          ]
        }
      ]}
    />
  );
}
