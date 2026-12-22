'use client';

import React, { useCallback, useMemo, useState } from 'react';
import { useDashboardSwitcher } from '../common/use-dashboard-switcher';
import { RankingSection, useDashboardRankings } from '../common/dashboard-rankings';
import { renderCompactTrend } from '../common/compact-dashboard';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  DetailSection,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredSummaryCards,
  DashboardSectionLabel
} from '../common/dashboard-components';
import { ClusterHealthCard } from './cluster-health-card';
import { ELASTICSEARCH_DASHBOARD_CONFIG } from './config';
import { ES_TOP_NODE_QUERIES } from './queries';
import ElasticsearchCategoryLayout from './layered/category-layout';
import { useElasticsearchProData } from './layered/use-pro-data';

const roleChipClass = 'inline-flex h-5 shrink-0 items-center rounded-full border border-[color-mix(in_srgb,var(--color-primary)_32%,var(--color-border))] bg-[color-mix(in_srgb,var(--color-primary)_10%,var(--color-bg))] px-2 text-[12px] font-medium leading-none text-[var(--color-text-1)]';
import styles from './index.module.scss';

const HEALTH_CARD_TITLE = '集群健康状态';
const SUMMARY_TITLES = ['未分配分片', '主分片分配率', '节点可用磁盘', 'JVM 堆使用率'];
const ES_CATEGORY_METRICS: readonly string[] = [];

const PRIMARY_CHART_TITLES = ['线程池队列', '熔断器触发', 'HTTP 新建连接'];
const SECONDARY_CHART_TITLES = ['资源使用率', 'GC 耗时速率趋势'];

export default function ElasticsearchDashboardPage() {
  const { layout, viewSwitcher, instanceIdKeys } = useDashboardSwitcher('elasticsearch');
  const dashboard = useSimpleDashboardData(
    ELASTICSEARCH_DASHBOARD_CONFIG,
    layout === 'category' ? { metricNames: ES_CATEGORY_METRICS, reuseLoadedSeries: true } : undefined
  );
  const [alertState, setAlertState] = useState<{ count: number | null; pending: boolean }>({ count: null, pending: true });
  const onAlertChange = useCallback((next: { count: number | null; pending: boolean }) => {
    setAlertState((prev) => (
      prev.count === next.count && prev.pending === next.pending ? prev : next
    ));
  }, []);
  const proView = useElasticsearchProData({
    enabled: layout === 'category',
    instanceReady: !dashboard.instanceLoading,
    instanceId: dashboard.instanceId,
    monitorObjectId: dashboard.monitorObjectId,
    idValues: dashboard.idValues,
    instanceIdKeys,
    timeValues: dashboard.timeValues,
    intervalSeconds: dashboard.currentInstanceInterval,
    loadTick: dashboard.loadTick,
    alertCount: alertState.count,
    alertPending: alertState.pending
  });

  const healthCard = useMemo(
    () => dashboard.summaryCards.find((c) => c.card.title === HEALTH_CARD_TITLE),
    [dashboard.summaryCards]
  );
  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const primaryCharts = useFilteredChartPanels(dashboard.chartPanels, PRIMARY_CHART_TITLES);
  const secondaryCharts = useFilteredChartPanels(dashboard.chartPanels, SECONDARY_CHART_TITLES);

  const [threadQueueChart, breakerTrigChart, httpChart] = primaryCharts;
  const [resourceChart, gcChart] = secondaryCharts;

  const ranking = useDashboardRankings(dashboard, layout, instanceIdKeys, ES_TOP_NODE_QUERIES);

  return (
    <DashboardShell
      dashboard={dashboard}
      styles={styles}
      preserveLayouts
      unifiedChrome
      identityExtra={layout === 'category' && proView.roles.length ? (
        <span className="inline-flex h-5 max-w-full items-center gap-1" data-es-roles="">
          {proView.roles.map((role) => (
            <span key={role} className={roleChipClass} data-es-role={role}>{role}</span>
          ))}
        </span>
      ) : undefined}
      viewSwitcher={viewSwitcher}
      categoryContent={(
        <ElasticsearchCategoryLayout
          instanceId={dashboard.instanceId}
          monitorObjectId={dashboard.monitorObjectId}
          linkedNodeId={dashboard.linkedNodeId}
          linkedIp={dashboard.linkedIp}
          instanceLoading={dashboard.instanceLoading}
          timeValues={dashboard.timeValues}
          queryTimeRange={dashboard.queryTimeRange}
          view={proView}
          onAlertChange={onAlertChange}
        />
      )}
      dashboardContent={
        <>
          <DashboardSectionLabel styles={styles}>健康概览</DashboardSectionLabel>
          <KpiSection
            dashboard={dashboard}
            summaryCards={summaryCards}
            extraCards={healthCard ? <ClusterHealthCard prepared={healthCard} styles={styles} /> : undefined}
            styles={styles}
          />

          {/* 线程池队列 + 熔断器触发 两张折线同行 span6 + span6 = 12 */}
          <DashboardSectionLabel styles={styles}>线程池与熔断</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderCompactTrend(dashboard, styles, threadQueueChart, 6)}
            {renderCompactTrend(dashboard, styles, breakerTrigChart, 6)}
          </FlexiblePanelSection>

          {/* 节点压力排行:按 node_name 的 topk/bottomk,HorizontalBarPanel × span4 = 12 */}
          <DashboardSectionLabel styles={styles}>节点压力排行</DashboardSectionLabel>
          <RankingSection {...ranking} styles={styles} span={4} />

          {/* 资源使用率 + GC 耗时趋势 两张折线同行 span6 + span6 = 12 */}
          <DashboardSectionLabel styles={styles}>资源与 GC</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderCompactTrend(dashboard, styles, resourceChart, 6)}
            {renderCompactTrend(dashboard, styles, gcChart, 6)}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>流量与连接</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderCompactTrend(dashboard, styles, httpChart, 12)}
          </FlexiblePanelSection>

          <DetailSection detailPanels={dashboard.detailPanels} styles={styles} />
        </>
      }
    />
  );
}
