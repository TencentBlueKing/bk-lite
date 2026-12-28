'use client';

import React, { useMemo } from 'react';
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
  useFilteredRingPanels,
  useFilteredSummaryCards,
  DashboardSectionLabel
} from '../common/dashboard-components';
import { MSSQL_DASHBOARD_CONFIG } from './config';
import { MSSQL_TOP_DB_QUERIES } from './queries';
import MssqlCategoryLayout from './layered/category-layout';
import { MssqlIdentityExtra } from './layered/identity';
import { MSSQL_PRO_METRIC_NAMES, MSSQL_PRO_METRICS } from './layered/queries';
import styles from './index.module.scss';

// 数据库类对象首行统一带「运行时长」(放首位);采集状态 + 5 张 KPI = 6 列一行。
// 用运行时长替换信息密度较低的「信号等待占比」(其语义仍由「等待时间趋势」图保留)。
const SUMMARY_TITLES = ['运行时长', '读延迟', '批量请求速率', '缓存命中率', '卷可用空间'];
const PRIMARY_CHART_TITLES = ['等待时间趋势', '请求耗时趋势', '读写延迟'];
// 一线排障：阻塞/内存授予与编译/死锁紧挨主趋势，单独成节避免挤进 CPU/吞吐。
const CONCURRENCY_CHART_TITLES = ['并发与内存压力', '计划缓存与死锁'];
const SECONDARY_CHART_TITLES = ['CPU 使用情况', '读写吞吐'];
const RING_TITLES = ['存储空间分布'];
const BAR_TITLES = ['调度器压力'];

export default function MssqlDashboardPage() {
  const { layout, viewSwitcher, instanceIdKeys } = useDashboardSwitcher('mssql');
  const proConfig = useMemo(() => ({
    ...MSSQL_DASHBOARD_CONFIG,
    metrics: MSSQL_PRO_METRICS
  }), []);
  const dashboard = useSimpleDashboardData(
    layout === 'category' ? proConfig : MSSQL_DASHBOARD_CONFIG,
    layout === 'category'
      ? { metricNames: MSSQL_PRO_METRIC_NAMES, reuseLoadedSeries: true }
      : undefined
  );

  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const primaryCharts = useFilteredChartPanels(dashboard.chartPanels, PRIMARY_CHART_TITLES);
  const concurrencyCharts = useFilteredChartPanels(dashboard.chartPanels, CONCURRENCY_CHART_TITLES);
  const secondaryCharts = useFilteredChartPanels(dashboard.chartPanels, SECONDARY_CHART_TITLES);
  const rings = useFilteredRingPanels(dashboard.ringPanels, RING_TITLES);
  const bars = useFilteredBarPanels(dashboard.barPanels, BAR_TITLES);

  const ranking = useDashboardRankings(dashboard, layout, instanceIdKeys, MSSQL_TOP_DB_QUERIES);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      preserveLayouts
      unifiedChrome
      identityExtra={layout === 'category' ? (
        <MssqlIdentityExtra
          instanceName={dashboard.resolvedInstanceName}
          instanceId={String(dashboard.instanceId || '')}
          idValues={dashboard.idValues}
          version={dashboard.instanceVersion}
          port={dashboard.instancePort}
        />
      ) : undefined}
      viewSwitcher={viewSwitcher}
      pageClassName={layout === 'category' ? styles.proPage : undefined}
      shellClassName={layout === 'category' ? styles.proShell : undefined}
      categoryContent={(
        <MssqlCategoryLayout
          instanceId={dashboard.instanceId}
          monitorObjectId={dashboard.monitorObjectId}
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
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} kpiCols={6} styles={styles} />

          <DashboardSectionLabel styles={styles}>性能与等待趋势</DashboardSectionLabel>
          <TrendSection charts={primaryCharts} onXRangeChange={dashboard.onXRangeChange} loading={dashboard.loading} styles={styles} />

          <DashboardSectionLabel styles={styles}>并发与故障</DashboardSectionLabel>
          <TrendSection
            charts={concurrencyCharts}
            onXRangeChange={dashboard.onXRangeChange}
            loading={dashboard.loading}
            spanClass={() => styles.span6}
            styles={styles}
          />

          <DashboardSectionLabel styles={styles}>存储与调度</DashboardSectionLabel>
          <InsightSection
            rings={rings}
            bars={bars}
            ringSpanClass={() => styles.span6}
            barSpanClass={() => styles.span6}
            styles={styles}
          />

          <DashboardSectionLabel styles={styles}>CPU 与 I/O 吞吐</DashboardSectionLabel>
          <TrendSection
            charts={secondaryCharts}
            onXRangeChange={dashboard.onXRangeChange}
            loading={dashboard.loading}
            spanClass={() => styles.span6}
            styles={styles}
          />

          <DashboardSectionLabel styles={styles}>数据库压力排行</DashboardSectionLabel>
          <RankingSection {...ranking} styles={styles} span={4} />

          <DetailSection detailPanels={dashboard.detailPanels} styles={styles} />
        </>
      }
    />
  );
}
