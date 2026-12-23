'use client';

import React, { useMemo } from 'react';
import { useSearchParams } from 'next/navigation';
import { renderCompactTrend } from '../common/compact-dashboard';
import { RankingSection, useDashboardRankings } from '../common/dashboard-rankings';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredSummaryCards, DashboardSectionLabel } from '../common/dashboard-components';
import { ORACLE_DASHBOARD_CONFIG } from './config';
import { ORACLE_TOP_QUERIES } from './queries';
import styles from './index.module.scss';

const SUMMARY_TITLES = ['数据库状态', '会话数', 'User I/O 等待'];
const CHART_TITLES = ['SQL 活性', '事务提交与回滚', 'Wait Class 概览', '内存使用'];
const TOP_CONCURRENCY = 2;

export default function OracleDashboardPage() {
  const dashboard = useSimpleDashboardData(ORACLE_DASHBOARD_CONFIG);
  const searchParams = useSearchParams();
  const instanceIdKeys = useMemo(
    () => (searchParams.get('instance_id_keys') || 'instance_id').split(',').filter(Boolean),
    [searchParams]
  );

  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const charts = useFilteredChartPanels(dashboard.chartPanels, CHART_TITLES);
  const [activityChart, txnChart, waitChart, memoryChart] = charts;

  const ranking = useDashboardRankings(dashboard, 'dashboard', instanceIdKeys, ORACLE_TOP_QUERIES, TOP_CONCURRENCY);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} styles={styles} />

          <DashboardSectionLabel styles={styles}>活性与事务</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderCompactTrend(dashboard, styles, activityChart, 6)}
            {renderCompactTrend(dashboard, styles, txnChart, 6)}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>等待类与内存</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderCompactTrend(dashboard, styles, waitChart, 6)}
            {renderCompactTrend(dashboard, styles, memoryChart, 6)}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>表空间与资源排行</DashboardSectionLabel>
          <RankingSection {...ranking} styles={styles} span={6} />
        </>
      }
    />
  );
}
