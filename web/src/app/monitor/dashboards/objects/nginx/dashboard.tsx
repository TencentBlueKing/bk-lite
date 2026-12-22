'use client';

import React from 'react';
import { useDashboardSwitcher } from '../common/use-dashboard-switcher';
import { renderCompactTrend } from '../common/compact-dashboard';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  DetailSection,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredRingPanels,
  useFilteredSummaryCards,
  DashboardSectionLabel
} from '../common/dashboard-components';
import { RingChartPanel } from '../../shared/widgets';
import { NGINX_DASHBOARD_CONFIG } from './config';
import NginxProLayout from './layered/nginx-pro-layout';
import styles from './index.module.scss';

const SUMMARY_TITLES = ['活跃连接数', '请求速率', '繁忙连接占比', '连接处理完成率'];
const CHART_TITLES = ['连接状态趋势', '连接接受/处理速率', '连接占比趋势'];
const RING_TITLES = ['连接状态分布'];
export default function NginxDashboardPage() {
  const { viewSwitcher } = useDashboardSwitcher('nginx');
  const dashboard = useSimpleDashboardData(NGINX_DASHBOARD_CONFIG);

  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const charts = useFilteredChartPanels(dashboard.chartPanels, CHART_TITLES);
  const rings = useFilteredRingPanels(dashboard.ringPanels, RING_TITLES);
  const [connectionTrendChart, rateTrendChart, connectionRatioChart] = charts;
  const [connectionRing] = rings;

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      preserveLayouts
      unifiedChrome
      viewSwitcher={viewSwitcher}
      categoryContent={(
        <NginxProLayout
          instanceId={String(dashboard.instanceId || '')}
          monitorObjectId={dashboard.monitorObjectId}
          timeValues={dashboard.timeValues}
          queryTimeRange={dashboard.queryTimeRange}
          instanceLoading={dashboard.instanceLoading}
          intervalSeconds={dashboard.currentInstanceInterval}
          reloadKey={dashboard.loadTick}
          linkedNodeId={dashboard.linkedNodeId}
          linkedIp={dashboard.linkedIp}
        />
      )}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} styles={styles} />
          <DashboardSectionLabel styles={styles}>性能趋势与分布</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {/* R1: 速率折线 span8 + 连接分布环 span4 = 12 */}
            {renderCompactTrend(dashboard, styles, rateTrendChart, 8)}
            {connectionRing ? (
              <RingChartPanel
                key={connectionRing.panel.title}
                title={connectionRing.panel.title}
                subtitle={connectionRing.panel.subtitle}
                guide={connectionRing.panel.guide}
                data={connectionRing.data}
                centerValue={connectionRing.centerValue}
                centerCaption={connectionRing.panel.centerCaption}
                isEmpty={connectionRing.isEmpty}
                className={styles.span4}
                styles={styles}
              />
            ) : null}
            {/* R2: 占比折线 + 连接状态趋势并排 */}
            {renderCompactTrend(dashboard, styles, connectionRatioChart, 6)}
            {renderCompactTrend(dashboard, styles, connectionTrendChart, 6)}
          </FlexiblePanelSection>
          <DetailSection detailPanels={dashboard.detailPanels} styles={styles} />
        </>
      }
    />
  );
}
