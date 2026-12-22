'use client';

import React from 'react';
import { CompactDashboard } from '../common/compact-dashboard';
import { IIS_DASHBOARD_CONFIG } from './config';
import styles from '../common/compact-dashboard.module.scss';

const IisSectionLabel = ({ children }: { children: string }) => (
  <div className={styles.sectionLabel}>{children}</div>
);

export default function IisDashboardPage() {
  return (
    <CompactDashboard
      config={IIS_DASHBOARD_CONFIG}
      styles={styles}
      SectionLabel={IisSectionLabel}
      kpiTitles={['当前连接', '请求速率', '请求队列', '非运行应用池', '站点探测']}
      kpiCols={6}
      sections={[
        {
          title: '站点流量',
          panels: [
            { ring: '在线用户构成', span: 4 },
            { trend: '连接与吞吐', span: 8 },
            { trend: '请求方法', span: 6 },
            { trend: 'HTTP 错误', span: 6 }
          ]
        },
        {
          title: '应用程序池与工作进程',
          panels: [
            { trend: '应用程序池', span: 6 },
            { trend: '工作进程', span: 6 }
          ]
        },
        {
          title: 'HTTP.sys 请求队列',
          panels: [{ trend: 'HTTP.sys 队列', span: 12 }]
        },
        {
          title: '站点探测',
          panels: [{ trend: '站点探测延迟', span: 12 }]
        }
      ]}
    />
  );
}
