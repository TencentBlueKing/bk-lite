'use client';

import React from 'react';
import type { HomepageAccess } from '@/app/module-link/homepage/api';
import { OpsAnalysisProvider } from '@/app/ops-analysis/context/common';
import Dashboard from '@/app/ops-analysis/(pages)/view/dashBoard';
import type { DirItem } from '@/app/ops-analysis/types';

export default function OpsHomepageDashboard({ dashboardId, access }: {
  dashboardId: string;
  access: HomepageAccess;
}) {
  const selectedDashboard: DirItem = {
    id: `homepage-${dashboardId}`,
    data_id: String(dashboardId),
    name: access.name,
    desc: access.desc,
    type: 'dashboard',
    is_build_in: access.is_build_in,
  };

  // 高度只减顶栏 56px：仪表盘首页在根布局锁定了全幅视口（main 无 p-4）。
  return (
    <div className="flex h-[calc(100vh-56px)] min-h-0 w-full flex-col overflow-hidden">
      <OpsAnalysisProvider>
        <Dashboard selectedDashboard={selectedDashboard} homepageMode />
      </OpsAnalysisProvider>
    </div>
  );
}
