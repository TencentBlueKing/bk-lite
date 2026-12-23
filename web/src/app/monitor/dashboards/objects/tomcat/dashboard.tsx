'use client';

import React from 'react';
import { renderCompactTrend } from '../common/compact-dashboard';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  DetailPanelCard,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredDetailPanels,
  useFilteredRingPanels,
  useFilteredSummaryCards, DashboardSectionLabel } from '../common/dashboard-components';
import { RingChartPanel } from '../../shared/widgets';
import { TOMCAT_DASHBOARD_CONFIG } from './config';
import styles from './index.module.scss';

const SUMMARY_TITLES = ['线程池利用率', '错误占比', '请求处理速率', 'JVM 堆使用率', '最大处理耗时'];
const CHART_TITLES = ['请求错误趋势', '线程池趋势', 'JVM 内存趋势', '发送流量趋势', 'MemoryPool 趋势'];
const RING_TITLES = ['线程池占用分布'];
const DETAIL_TITLES = ['Connector 实时速率详情'];

export default function TomcatDashboardPage() {
  const dashboard = useSimpleDashboardData(TOMCAT_DASHBOARD_CONFIG);
  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const charts = useFilteredChartPanels(dashboard.chartPanels, CHART_TITLES);
  const rings = useFilteredRingPanels(dashboard.ringPanels, RING_TITLES);
  const details = useFilteredDetailPanels(dashboard.detailPanels, DETAIL_TITLES);

  const [requestChart, threadChart, jvmChart, trafficChart, poolChart] = charts;
  const [threadRing] = rings;
  const [rateDetail] = details;

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} kpiCols={6} styles={styles} />

          <DashboardSectionLabel styles={styles}>性能趋势</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {/* Row 1: two trend charts side-by-side (span6 + span6 = 12) */}
            {renderCompactTrend(dashboard, styles, requestChart, 6)}
            {renderCompactTrend(dashboard, styles, threadChart, 6)}
            {/* Row 2: two trend charts side-by-side (span6 + span6 = 12) */}
            {renderCompactTrend(dashboard, styles, jvmChart, 6)}
            {renderCompactTrend(dashboard, styles, trafficChart, 6)}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>分布与详情</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {/* Footer row: ring(span4) + detail(span4) + memorypool chart(span4) = 12 */}
            {threadRing ? (
              <RingChartPanel
                key={threadRing.panel.title}
                title={threadRing.panel.title}
                subtitle={threadRing.panel.subtitle}
                guide={threadRing.panel.guide}
                data={threadRing.data}
                centerValue={threadRing.centerValue}
                centerCaption={threadRing.panel.centerCaption}
                isEmpty={threadRing.isEmpty}
                className={styles.span4}
                styles={styles}
              />
            ) : null}
            {rateDetail ? (
              <DetailPanelCard
                key={rateDetail.panel.title}
                detailPanel={rateDetail}
                className={styles.span4}
                styles={styles}
              />
            ) : null}
            {renderCompactTrend(dashboard, styles, poolChart, 4)}
          </FlexiblePanelSection>
        </>
      }
    />
  );
}
