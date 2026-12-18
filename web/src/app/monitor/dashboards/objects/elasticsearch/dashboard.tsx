'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import useViewApi from '@/app/monitor/api/view';
import { useSimpleDashboardData } from '../common/simple-dashboard-core';
import {
  DashboardShell,
  DetailSection,
  FlexiblePanelSection,
  KpiSection,
  useFilteredChartPanels,
  useFilteredSummaryCards, DashboardSectionLabel } from '../common/dashboard-components';
import { HorizontalBarPanel, TitleWithGuide, TrendChartPanel } from '../../shared/widgets';
import type { BarItem } from '../../shared/widgets';
import { buildSearchParams, runWithConcurrency } from '../../shared/utils';
import {
  dashboardModeOptions,
  resolveObjectDashboardMode,
  writeObjectDashboardMode,
  type ObjectDashboardMode
} from '../../shared/utils/pro-dashboard';
import { ClusterHealthCard } from './cluster-health-card';
import { ELASTICSEARCH_DASHBOARD_CONFIG } from './config';
import { ES_TOP_NODE_QUERIES } from './queries';
import { topNodeBars } from './parse';
import ElasticsearchCategoryLayout from './layered/category-layout';
import { useElasticsearchProData } from './layered/use-pro-data';

const roleChipClass = 'inline-flex h-5 shrink-0 items-center rounded-full border border-[color-mix(in_srgb,var(--color-primary)_32%,var(--color-border))] bg-[color-mix(in_srgb,var(--color-primary)_10%,var(--color-bg))] px-2 text-[12px] font-medium leading-none text-[var(--color-text-1)]';
import styles from './index.module.scss';

const HEALTH_CARD_TITLE = '集群健康状态';
const SUMMARY_TITLES = ['未分配分片', '主分片分配率', '节点可用磁盘', 'JVM 堆使用率'];
const ES_CATEGORY_METRICS: readonly string[] = [];

const isElasticsearchMode = (mode: string): mode is ObjectDashboardMode => (
  mode === 'dashboard' || mode === 'metrics' || mode === 'category'
);
const PRIMARY_CHART_TITLES = ['线程池队列', '熔断器触发', 'HTTP 新建连接'];
const SECONDARY_CHART_TITLES = ['资源使用率', 'GC 耗时速率趋势'];
const TOP_NODE_CONCURRENCY = 3;

export default function ElasticsearchDashboardPage() {
  const router = useRouter();
  const layoutParams = useSearchParams();
  const layout = resolveObjectDashboardMode('elasticsearch', new URLSearchParams(layoutParams.toString()));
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
    instanceIdKeys: (layoutParams.get('instance_id_keys') || 'instance_id').split(',').filter(Boolean),
    timeValues: dashboard.timeValues,
    intervalSeconds: dashboard.currentInstanceInterval,
    loadTick: dashboard.loadTick,
    alertCount: alertState.count,
    alertPending: alertState.pending
  });
  const onLayoutChange = (mode: string) => {
    if (!isElasticsearchMode(mode) || mode === layout) return;
    const params = writeObjectDashboardMode(new URLSearchParams(layoutParams.toString()), mode);
    router.replace(`?${params.toString()}`, { scroll: false });
  };
  const { getInstanceQuery } = useViewApi();
  const instanceIdKeys = useMemo(
    () => (layoutParams.get('instance_id_keys') || 'instance_id').split(',').filter(Boolean),
    [layoutParams]
  );

  const healthCard = useMemo(
    () => dashboard.summaryCards.find((c) => c.card.title === HEALTH_CARD_TITLE),
    [dashboard.summaryCards]
  );
  const summaryCards = useFilteredSummaryCards(dashboard.summaryCards, SUMMARY_TITLES);
  const primaryCharts = useFilteredChartPanels(dashboard.chartPanels, PRIMARY_CHART_TITLES);
  const secondaryCharts = useFilteredChartPanels(dashboard.chartPanels, SECONDARY_CHART_TITLES);

  const [threadQueueChart, breakerTrigChart, httpChart] = primaryCharts;
  const [resourceChart, gcChart] = secondaryCharts;

  const renderChart = (chart: typeof primaryCharts[number], spanClass: string) =>
    chart ? (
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
        className={`${spanClass} ${styles.compactTrend}`}
        styles={styles}
      />
    ) : null;

  // 「节点压力排行」为 bespoke 取数:config-driven 核心无法表达按 node_name 的动态 TopN,
  // 故复用实例/时间上下文,自行发 topk(by node_name) 查询并解析为 BarList(照搬 postgresql dbname TopN)。
  const { idValues, timeValues, isDashboardMode, loadTick, currentInstanceInterval } = dashboard;
  const [topNode, setTopNode] = useState<Record<string, BarItem[]>>({});
  const idValuesKey = JSON.stringify(idValues);
  const timeKey = JSON.stringify(timeValues);

  useEffect(() => {
    if (layout !== 'dashboard' || !isDashboardMode || !idValues.length) {
      setTopNode({});
      return;
    }
    let active = true;
    runWithConcurrency(ES_TOP_NODE_QUERIES, TOP_NODE_CONCURRENCY, async (q) =>
      // autoConvert=false:禁用服务端单位自动换算,否则会与前端 formatMetricValue 双重换算
      //(如 bytes 被后端先缩成 GiB,前端再按 bytes 缩放)。见 postgresql / host 同因。
      getInstanceQuery(buildSearchParams(q.query, q.unit, idValues, instanceIdKeys, timeValues, undefined, false, currentInstanceInterval, {
        monitorObjectId: dashboard.monitorObjectId,
        instanceId: dashboard.instanceId,
      }))
        .then((res: any) => [q.key, topNodeBars(res, q.unit, q.color)] as const)
        .catch(() => [q.key, [] as BarItem[]] as const)
    ).then((entries) => {
      if (active) {
        setTopNode(Object.fromEntries(entries));
      }
    });
    return () => {
      active = false;
    };
    // loadTick 随核心盘每次加载(含自动刷新)递增,使 TopN 与核心盘同步刷新。
  }, [currentInstanceInterval, idValuesKey, timeKey, isDashboardMode, instanceIdKeys, getInstanceQuery, layout, loadTick]);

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
      viewSwitcher={{
        mode: layout,
        onChange: onLayoutChange,
        control: 'pill',
        options: dashboardModeOptions('elasticsearch')
      }}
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
            {renderChart(threadQueueChart, styles.span6)}
            {renderChart(breakerTrigChart, styles.span6)}
          </FlexiblePanelSection>

          {/* 节点压力排行:按 node_name 的 topk/bottomk,HorizontalBarPanel × span4 = 12 */}
          <DashboardSectionLabel styles={styles}>节点压力排行</DashboardSectionLabel>
          <section className={styles.dashboardSection}>
            <div className={styles.sectionGrid}>
              {ES_TOP_NODE_QUERIES.map((q) => (
                <HorizontalBarPanel
                  key={q.key}
                  styles={styles}
                  className={`${styles.panel} ${styles.span4}`}
                  title={<TitleWithGuide styles={styles} title={q.title} items={q.guide} className={styles.panelTitleWithGuide} />}
                  items={topNode[q.key] || []}
                />
              ))}
            </div>
          </section>

          {/* 资源使用率 + GC 耗时趋势 两张折线同行 span6 + span6 = 12 */}
          <DashboardSectionLabel styles={styles}>资源与 GC</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderChart(resourceChart, styles.span6)}
            {renderChart(gcChart, styles.span6)}
          </FlexiblePanelSection>

          <DashboardSectionLabel styles={styles}>流量与连接</DashboardSectionLabel>
          <FlexiblePanelSection styles={styles}>
            {renderChart(httpChart, styles.span12)}
          </FlexiblePanelSection>

          <DetailSection detailPanels={dashboard.detailPanels} styles={styles} />
        </>
      }
    />
  );
}
