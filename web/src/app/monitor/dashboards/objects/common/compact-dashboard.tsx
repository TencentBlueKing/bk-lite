'use client';

import React from 'react';
import { HorizontalBarPanel, RingChartPanel, TrendChartPanel } from '../../shared/widgets';
import {
  DashboardSectionLabel,
  DashboardShell,
  DetailPanelCard,
  FlexiblePanelSection,
  KpiSection,
  useFilteredSummaryCards,
  type DashboardStyles
} from './dashboard-components';
import {
  useSimpleDashboardData,
  type PreparedChartPanel,
  type SimpleDashboardConfig
} from './simple-dashboard-core';

type Dashboard = ReturnType<typeof useSimpleDashboardData>;
type Span = 4 | 6 | 8 | 12;
type Panel = { span: Span } & (
  | { trend: string }
  | { ring: string }
  | { bar: string }
  | { detail: string }
);

interface CompactDashboardProps {
  config: SimpleDashboardConfig;
  styles: DashboardStyles;
  kpiTitles?: string[];
  kpiCols?: number;
  sections: { title?: string; panels: Panel[] }[];
  SectionLabel?: typeof DashboardSectionLabel;
}

export function renderCompactTrend(
  dashboard: Dashboard,
  styles: DashboardStyles,
  panel: PreparedChartPanel | undefined,
  span: Span
) {
  if (!panel) return null;
  return (
    <TrendChartPanel
      key={panel.chart.title}
      title={panel.chart.title}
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
}

interface CompactTrendSectionProps {
  dashboard: Dashboard;
  styles: DashboardStyles;
  title: string;
  charts: (PreparedChartPanel | undefined)[];
  span?: Span;
}

export function CompactTrendSection({ dashboard, styles, title, charts, span = 6 }: CompactTrendSectionProps) {
  const panels = charts.map((chart) => renderCompactTrend(dashboard, styles, chart, span));
  return (
    <>
      <DashboardSectionLabel styles={styles}>{title}</DashboardSectionLabel>
      <FlexiblePanelSection styles={styles}>
        {/* 单图缺失时传 null，避免 FlexiblePanelSection 把空槽当作一行。 */}
        {panels.length === 1 ? panels[0] : panels}
      </FlexiblePanelSection>
    </>
  );
}

function renderPanel(dashboard: Dashboard, styles: DashboardStyles, panel: Panel) {
  const className = styles[`span${panel.span}`];
  if ('trend' in panel) {
    const chart = dashboard.chartPanels.find(({ chart }) => chart.title === panel.trend);
    return renderCompactTrend(dashboard, styles, chart, panel.span);
  }
  if ('ring' in panel) {
    const ring = dashboard.ringPanels.find(({ panel: item }) => item.title === panel.ring);
    return ring ? (
      <RingChartPanel
        key={panel.ring}
        title={panel.ring}
        subtitle={ring.panel.subtitle}
        guide={ring.panel.guide}
        data={ring.data}
        centerValue={ring.centerValue}
        centerCaption={ring.panel.centerCaption}
        isEmpty={ring.isEmpty}
        emptyDescription={ring.emptyDescription}
        className={className}
        styles={styles}
      />
    ) : null;
  }
  if ('bar' in panel) {
    const bar = dashboard.barPanels.find(({ panel: item }) => item.title === panel.bar);
    return bar ? (
      <HorizontalBarPanel
        key={panel.bar}
        title={panel.bar}
        subtitle={bar.panel.subtitle}
        guide={bar.panel.guide}
        items={bar.items}
        className={className}
        styles={styles}
      />
    ) : null;
  }
  const detail = dashboard.detailPanels.find(({ panel: item }) => item.title === panel.detail);
  return detail ? (
    <DetailPanelCard key={panel.detail} detailPanel={detail} className={className} styles={styles} />
  ) : null;
}

export function CompactDashboard({
  config,
  styles,
  kpiTitles,
  kpiCols,
  sections,
  SectionLabel = DashboardSectionLabel
}: CompactDashboardProps) {
  const dashboard = useSimpleDashboardData(config);
  const cards = useFilteredSummaryCards(dashboard.summaryCards, kpiTitles ?? []);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      dashboardContent={
        <>
          <SectionLabel styles={styles}>健康概览</SectionLabel>
          <KpiSection
            dashboard={dashboard}
            summaryCards={kpiTitles ? cards : dashboard.summaryCards}
            kpiCols={kpiCols}
            styles={styles}
          />
          {sections.map(({ title, panels }) => (
            <React.Fragment key={title ?? 'overview'}>
              {title && <SectionLabel styles={styles}>{title}</SectionLabel>}
              <FlexiblePanelSection styles={styles}>
                {panels.length === 1
                  ? renderPanel(dashboard, styles, panels[0])
                  : panels.map((panel) => renderPanel(dashboard, styles, panel))}
              </FlexiblePanelSection>
            </React.Fragment>
          ))}
        </>
      }
    />
  );
}
