'use client';

import React from 'react';
import { getBrandLabel } from '@/app/monitor/utils/common';
import { TrendChartPanel } from '../../../shared/widgets';
import {
  DashboardSectionLabel,
  DashboardShell,
  FlexiblePanelSection,
  KpiSection,
  useFilteredSummaryCards
} from '../dashboard-components';
import { useSimpleDashboardData, type SimpleDashboardConfig } from '../simple-dashboard-core';
import styles from './index.module.scss';

export function useSnmpDevice(config: SimpleDashboardConfig) {
  const dashboard = useSimpleDashboardData(config);
  // 采集模板把品牌写入 instance_id，用户自定义的实例名不能用于识别品牌。
  const idText = dashboard.idValues?.join('_') || String(dashboard.instanceId ?? '');
  return { dashboard, idText, brandLabel: getBrandLabel(idText) };
}

interface TrendSection {
  title: string;
  charts: [title: string, span: 4 | 6 | 12][];
}

export const PERFORMANCE_TRENDS: TrendSection = {
  title: '性能趋势',
  charts: [['CPU 与内存使用率趋势', 6], ['设备收发流量趋势', 6]]
};

type SummaryComponent = React.ComponentType<{
  instanceId?: string;
  styles: Record<string, string>;
}>;

interface SnmpDashboardProps {
  device: ReturnType<typeof useSnmpDevice> & {
    isVisible?: (metric: string, hasData: boolean) => boolean;
  };
  kpiTitles: string[];
  kpiCols?: number;
  sections: TrendSection[];
  Summary?: SummaryComponent;
  Interfaces?: typeof import('../interface-board').default;
}

export function SnmpDashboard({
  device: { dashboard, brandLabel, isVisible },
  kpiTitles,
  kpiCols,
  sections,
  Summary,
  Interfaces
}: SnmpDashboardProps) {
  const cards = useFilteredSummaryCards(dashboard.summaryCards, kpiTitles);
  const summaryCards = isVisible
    ? cards.filter(({ card, trendData }) =>
      isVisible(card.metric, Array.isArray(trendData) && trendData.length > 0)
    )
    : cards;

  const renderTrend = ([title, span]: TrendSection['charts'][number]) => {
    const panel = dashboard.chartPanels.find(({ chart }) => chart.title === title);
    if (!panel || (isVisible && !isVisible(panel.chart.metric, true))) return null;

    return (
      <TrendChartPanel
        key={title}
        title={title}
        subtitle={panel.chart.subtitle}
        guide={panel.chart.guide}
        legends={panel.legends}
        data={panel.data}
        metric={panel.metric}
        unit={panel.unit}
        loading={dashboard.loading}
        seriesStyles={panel.seriesStyles}
        onXRangeChange={dashboard.onXRangeChange}
        className={`${styles[`span${span}`]} ${styles.compactTrend}`}
        styles={styles}
      />
    );
  };

  return (
    <DashboardShell
      dashboard={dashboard}
      brandLabel={brandLabel}
      styles={styles}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} kpiCols={kpiCols} styles={styles} />
          {Summary && <Summary instanceId={dashboard.instanceId} styles={styles} />}
          {sections.map(({ title, charts }) => (
            <React.Fragment key={title}>
              <DashboardSectionLabel styles={styles}>{title}</DashboardSectionLabel>
              <FlexiblePanelSection styles={styles}>
                {charts.length === 1 ? renderTrend(charts[0]) : charts.map(renderTrend)}
              </FlexiblePanelSection>
            </React.Fragment>
          ))}
        </>
      }
      interfaceContent={Interfaces && <Interfaces dashboard={dashboard} styles={styles} />}
    />
  );
}

export function TrafficDashboard({
  config,
  Summary
}: {
  config: SimpleDashboardConfig;
  Summary?: SummaryComponent;
}) {
  const device = useSnmpDevice(config);
  return (
    <SnmpDashboard
      device={device}
      kpiTitles={['运行时长', '入向总流量', '出向总流量']}
      kpiCols={6}
      Summary={Summary}
      sections={[{ title: '性能趋势', charts: [['设备收发流量趋势', 12]] }]}
    />
  );
}
