'use client';

import React from 'react';
import { useDashboardSwitcher } from '../common/use-dashboard-switcher';
import { RankingSection, useDashboardRankings } from '../common/dashboard-rankings';
import { renderCompactTrend } from '../common/compact-dashboard';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredSummaryCards,
  DashboardSectionLabel
} from '../common/dashboard-components';
import { DOCKER_DASHBOARD_CONFIG } from './config';
import DockerCategoryLayout from './layered/category-layout';
import { DOCKER_TOP_QUERIES } from './queries';
import styles from './index.module.scss';

const SUMMARY_TITLES = ['运行容器数', '停止容器占比', '时段内重启', '容器 CPU 使用率', '容器内存使用率'];
const RESOURCE_CHART_TITLES = ['容器资源使用趋势', '块设备吞吐趋势'];
const NETWORK_CHART_TITLES = ['网络吞吐趋势', '网络错误速率'];

export default function DockerDashboardPage() {
  const { layout, viewSwitcher, instanceIdKeys } = useDashboardSwitcher('docker');
  const dashboard = useSimpleDashboardData(
    DOCKER_DASHBOARD_CONFIG,
    layout === 'category' ? { metricNames: [], reuseLoadedSeries: true } : undefined
  );

  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const resourceCharts = useFilteredChartPanels(dashboard.chartPanels, RESOURCE_CHART_TITLES);
  const networkCharts = useFilteredChartPanels(dashboard.chartPanels, NETWORK_CHART_TITLES);

  const [resourceChart, blockIoChart] = resourceCharts;
  const [networkChart, networkErrorChart] = networkCharts;

  const ranking = useDashboardRankings(dashboard, layout, instanceIdKeys, DOCKER_TOP_QUERIES, 2);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      preserveLayouts
      unifiedChrome
      viewSwitcher={viewSwitcher}
      pageClassName={layout === 'category' ? styles.proPage : undefined}
      shellClassName={layout === 'category' ? styles.proShell : undefined}
      categoryContent={(
        <DockerCategoryLayout
          instanceId={dashboard.instanceId}
          monitorObjectId={dashboard.monitorObjectId}
          idValues={dashboard.idValues}
          instanceIdKeys={instanceIdKeys}
          timeValues={dashboard.timeValues}
          queryTimeRange={dashboard.queryTimeRange}
          intervalSec={dashboard.currentInstanceInterval}
          reloadKey={dashboard.loadTick}
        />
      )}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} kpiCols={6} styles={styles} />

          <DashboardSectionLabel styles={styles}>性能趋势</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {[resourceChart, blockIoChart].map((chart) => renderCompactTrend(dashboard, styles, chart, 6))}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>网络观察</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {[networkChart, networkErrorChart].map((chart) => renderCompactTrend(dashboard, styles, chart, 6))}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>容器资源排行</DashboardSectionLabel>
          <RankingSection {...ranking} styles={styles} span={6} />
        </>
      }
    />
  );
}
