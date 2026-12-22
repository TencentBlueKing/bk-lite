'use client';

import React from 'react';
import { type SimpleDashboardConfig, useSimpleDashboardData } from '../simple-dashboard-core';
import {
  DashboardShell,
  KpiSection,
  FlexiblePanelSection,
  DetailPanelCard, DashboardSectionLabel } from '../dashboard-components';
import { TrendChartPanel } from '../../../shared/widgets';
import styles from './workload.module.scss';

export default function PodDashboard({ config }: { config: SimpleDashboardConfig }) {
  const dashboard = useSimpleDashboardData(config);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={dashboard.summaryCards} kpiCols={5} styles={styles} />
          <DashboardSectionLabel styles={styles}>资源趋势</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {dashboard.chartPanels.map((chart) => (
              <TrendChartPanel
                key={chart.chart.title}
                title={chart.chart.title}
                subtitle={chart.chart.subtitle}
                guide={chart.chart.guide}
                legends={chart.legends}
                data={chart.data}
                metric={chart.metric}
                unit={chart.unit}
                loading={dashboard.loading}
                seriesStyles={chart.seriesStyles}
                onXRangeChange={dashboard.onXRangeChange}
                className={`${styles.span4} ${styles.compactTrend}`}
                styles={styles}
              />
            ))}
          </FlexiblePanelSection>
          <DashboardSectionLabel styles={styles}>详情</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {dashboard.detailPanels.map((detailPanel) => (
              <DetailPanelCard
                key={detailPanel.panel.title}
                detailPanel={detailPanel}
                className={styles.span4}
                styles={styles}
              />
            ))}
          </FlexiblePanelSection>
        </>
      }
    />
  );
}
