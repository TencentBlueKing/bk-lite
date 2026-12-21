'use client';

import React from 'react';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredSummaryCards, DashboardSectionLabel } from '../common/dashboard-components';
import { TrendChartPanel } from '../../shared/widgets';
import { getBrandLabel } from '@/app/monitor/utils/common';
import { resolveCapability, isMetricVisible } from '../../shared/capability-matrix';
import { FIREWALL_DASHBOARD_CONFIG } from './config';
import InterfaceBoard from '../common/interface-board';
import styles from './index.module.scss';

// 所有防火墙品牌都采集 CPU / 会话或连接 / 接口流量 / 运行时长，故健康面板恒显示。
// 内存（部分型号无 SNMP 指标）与会话（个别型号无计数）取不到时对应卡片显示「--」、趋势显示空。
const KPI_TITLES = ['运行时长', 'CPU 使用率', '内存使用率', '活动会话/连接', '入向总流量'];
const CHART_TITLES = [
  'CPU 与内存使用率趋势',
  '设备收发流量趋势',
  '活动会话/连接趋势',
  '会话利用率趋势',
  'VPN 隧道数趋势'
];

export default function FirewallDashboardPage() {
  const dashboard = useSimpleDashboardData(FIREWALL_DASHBOARD_CONFIG);

  const idText =
    (dashboard.idValues?.length ? dashboard.idValues.join('_') : '') ||
    String(dashboard.instanceId ?? '');
  const resolved = resolveCapability('firewall', idText);

  const filteredCards = useFilteredSummaryCards(dashboard.summaryCards, KPI_TITLES);
  // 品牌命中时按"矩阵×数据"门控卡片（不支持→剔除；支持但无数据→保留显示 --）；未命中不动。
  const summaryCards = resolved.matched
    ? filteredCards.filter((c) =>
      isMetricVisible(
        resolved,
        'firewall',
        c.card?.metric,
        Array.isArray(c.trendData) && c.trendData.length > 0
      )
    )
    : filteredCards;
  const charts = useFilteredChartPanels(dashboard.chartPanels, CHART_TITLES);

  const cpuMemChart = charts.find((c) => c?.chart.title === 'CPU 与内存使用率趋势');
  const trafficChart = charts.find((c) => c?.chart.title === '设备收发流量趋势');
  const sessionChart = charts.find((c) => c?.chart.title === '活动会话/连接趋势');
  const sessionUtilChart = charts.find((c) => c?.chart.title === '会话利用率趋势');
  const vpnChart = charts.find((c) => c?.chart.title === 'VPN 隧道数趋势');

  const renderTrend = (chart: (typeof charts)[number], className: string) =>
    chart && isMetricVisible(resolved, 'firewall', chart.chart.metric, true) ? (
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
        className={`${className} ${styles.compactTrend}`}
        styles={styles}
      />
    ) : null;

  // 头部品牌标签：识别到品牌显示品牌名，否则降级「通用 SNMP」。
  const brandLabel = getBrandLabel(idText) ?? '通用 SNMP';

  return (
    <DashboardShell
      dashboard={dashboard}
      brandLabel={brandLabel}
      styles={styles}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection dashboard={dashboard} summaryCards={summaryCards} kpiCols={6} styles={styles} />

          {/* Row 1: CPU&内存 span6 + 收发流量 span6 */}
          <DashboardSectionLabel styles={styles}>性能趋势</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderTrend(cpuMemChart, styles.span6)}
            {renderTrend(trafficChart, styles.span6)}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>会话与连接</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderTrend(sessionChart, styles.span6)}
            {renderTrend(sessionUtilChart, styles.span6)}
            {renderTrend(vpnChart, styles.span12)}
          </FlexiblePanelSection>
        </>
      }
      interfaceContent={<InterfaceBoard dashboard={dashboard} styles={styles} />}
    />
  );
}
