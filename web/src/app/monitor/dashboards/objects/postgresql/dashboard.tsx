'use client';

import React from 'react';
import { useDashboardSwitcher } from '../common/use-dashboard-switcher';
import { RankingSection, useDashboardRankings } from '../common/dashboard-rankings';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  DetailSection,
  InsightSection,
  KpiSection,
  TrendSection,
  useFilteredBarPanels,
  useFilteredChartPanels,
  useFilteredSummaryCards,
  DashboardSectionLabel
} from '../common/dashboard-components';
import { POSTGRESQL_DASHBOARD_CONFIG } from './config';
import { PG_TOP_DB_QUERIES } from './queries';
import PostgresCategoryLayout from './layered/category-layout';
import { PostgresIdentityPills } from './layered/identity';
import { POSTGRES_CATEGORY_METRIC_NAMES } from './layered/metrics';
import styles from './index.module.scss';

const SUMMARY_TITLES = ['活跃连接数', '事务提交速率', '缓存命中率'];
const PRIMARY_CHART_TITLES = ['事务提交与回滚', '缓存与磁盘读', '检查点趋势'];
const SECONDARY_CHART_TITLES = ['数据操作速率', '查询行读取趋势', '缓冲区写入活动'];
const BAR_TITLES = ['异常事件热点', '缓冲区写入来源'];

export default function PostgresqlDashboardPage() {
  const { layout, viewSwitcher, instanceIdKeys } = useDashboardSwitcher('postgres');
  const dashboard = useSimpleDashboardData(
    POSTGRESQL_DASHBOARD_CONFIG,
    layout === 'category'
      ? { metricNames: POSTGRES_CATEGORY_METRIC_NAMES, reuseLoadedSeries: true }
      : undefined
  );

  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const primaryCharts = useFilteredChartPanels(dashboard.chartPanels, PRIMARY_CHART_TITLES);
  const secondaryCharts = useFilteredChartPanels(dashboard.chartPanels, SECONDARY_CHART_TITLES);
  const bars = useFilteredBarPanels(dashboard.barPanels, BAR_TITLES);

  const ranking = useDashboardRankings(dashboard, layout, instanceIdKeys, PG_TOP_DB_QUERIES);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      preserveLayouts
      unifiedChrome
      identityExtra={layout === 'category' ? (
        <PostgresIdentityPills
          instanceId={dashboard.instanceId}
          monitorObjectId={dashboard.monitorObjectId}
          instanceName={dashboard.resolvedInstanceName}
          idValues={dashboard.idValues}
          instanceIdKeys={instanceIdKeys}
          timeValues={dashboard.timeValues}
          minStepSeconds={dashboard.currentInstanceInterval}
          reloadKey={dashboard.loadTick}
        />
      ) : undefined}
      viewSwitcher={viewSwitcher}
      pageClassName={layout === 'category' ? styles.proPage : undefined}
      shellClassName={layout === 'category' ? styles.proShell : undefined}
      categoryContent={(
        <PostgresCategoryLayout
          instanceId={dashboard.instanceId}
          monitorObjectId={dashboard.monitorObjectId}
          instanceName={dashboard.resolvedInstanceName}
          idValues={dashboard.idValues}
          instanceIdKeys={instanceIdKeys}
          timeValues={dashboard.timeValues}
          queryTimeRange={dashboard.queryTimeRange}
          loading={dashboard.loading}
          pendingMetricNames={dashboard.pendingMetricNames}
          metricMap={dashboard.metricSeries}
          reloadKey={dashboard.loadTick}
          minStepSeconds={dashboard.currentInstanceInterval}
        />
      )}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} styles={styles} />

          <DashboardSectionLabel styles={styles}>事务与缓存</DashboardSectionLabel>
          <TrendSection charts={primaryCharts} onXRangeChange={dashboard.onXRangeChange} loading={dashboard.loading} styles={styles} />

          <DashboardSectionLabel styles={styles}>行操作与查询</DashboardSectionLabel>
          <TrendSection charts={secondaryCharts} onXRangeChange={dashboard.onXRangeChange} loading={dashboard.loading} styles={styles} />

          <DashboardSectionLabel styles={styles}>异常与写入来源</DashboardSectionLabel>
          <InsightSection bars={bars} barSpanClass={() => styles.span6} styles={styles} />

          <DashboardSectionLabel styles={styles}>数据库压力排行</DashboardSectionLabel>
          <RankingSection {...ranking} styles={styles} span={4} />

          <DetailSection detailPanels={dashboard.detailPanels} styles={styles} />
        </>
      }
    />
  );
}
