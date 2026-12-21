'use client';

/**
 * Shared layout components for unified dashboards.
 *
 * All "simple" dashboards (MSSQL, Nginx, PostgreSQL, Elasticsearch, …) share
 * the same page shell, KPI grid, chart sections, and detail panels. These
 * components eliminate copy-paste boilerplate while keeping each dashboard's
 * data-filtering logic (titles arrays, span overrides) in its own file.
 */

import React, { useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import {
  ApiOutlined,
  ClockCircleOutlined,
  DatabaseOutlined,
  NodeIndexOutlined,
  ThunderboltOutlined
} from '@ant-design/icons';
import {
  HealthIcon,
  MemoryIcon,
  UnackedIcon,
  BacklogIcon,
  PublishIcon
} from '../../shared/widgets/metric-icons';
import MetricViews from '@/app/monitor/components/metric-views';
import {
  CollectionStatusCard,
  DashboardInstanceCard,
  DashboardPageHeader,
  HorizontalBarPanel,
  MiniTrendChart,
  RingChartPanel,
  StatCard,
  TitleWithGuide,
  TrendChartPanel
} from '../../shared/widgets';
import { DashboardProtocolBarSlot } from '../../shared/widgets/dashboard-protocol-bar-slot';
import { LinkedHostSegment } from '../../shared/widgets/linked-host-segment';
import { useLinkedHost } from '../../shared/use-linked-host';
import { GuideItem } from '../../shared/types';
import { FLOW_VIEW_SWITCH_ROUTE_KEYS, resolvePreferredCollectTypeFromRoute } from '../../shared/utils/flow-view-navigation';
import { getProfessionalDashboardKey } from '../../metadata';
import { isFlowSupportedObjectName } from '../flow-common/constants';
import {
  PreparedSummaryCard,
  PreparedChartPanel,
  PreparedRingPanel,
  PreparedBarPanel,
  PreparedStatusPanel,
  PreparedDetailPanel,
  DetailRowViz,
  SummaryCardConfig,
  isDetailTilesLayout,
  useSimpleDashboardData
} from './simple-dashboard-core';
import { ChartData } from '@/app/monitor/types';
import { useDashboardText } from '../../shared/utils/content-i18n';
import { allowCategoryChromeMeta, hasProDashboard } from '../../shared/utils/pro-dashboard';

// ─── Icon helper ─────────────────────────────────────────────────────────────

export const getIcon = (type: SummaryCardConfig['icon']): React.ReactNode => {
  const iconMap: Record<string, React.ReactNode> = {
    api: <ApiOutlined />,
    clock: <ClockCircleOutlined />,
    database: <DatabaseOutlined />,
    node: <NodeIndexOutlined />,
    thunder: <ThunderboltOutlined />,
    // Bespoke duotone metric icons (KPI cards)
    health: <HealthIcon />,
    memory: <MemoryIcon />,
    unacked: <UnackedIcon />,
    backlog: <BacklogIcon />,
    publish: <PublishIcon />
  };
  return iconMap[type] ?? <DatabaseOutlined />;
};

// ─── Panel-filtering hook ─────────────────────────────────────────────────────

const pickDefined = <T,>(items: Array<T | undefined>): T[] =>
  items.filter((item): item is T => Boolean(item));

export const DashboardSectionLabel = ({
  children,
  styles
}: {
  children: string;
  styles: DashboardStyles;
}) => {
  const { dt } = useDashboardText();
  return <div className={styles.sectionLabel}>{dt(children)}</div>;
};

/**
 * Filters prepared panels by an ordered list of titles, preserving order.
 * Panels not found in the list are omitted; extra entries in the list are
 * silently skipped rather than throwing.
 */
export function useFilteredPanels<T extends { title: string }>(
  allPanels: Array<{ title: T } | { card: T } | { chart: T } | { panel: T }>,
  titles: string[]
): typeof allPanels {
  return useMemo(
    () =>
      pickDefined(
        titles.map((title) =>
          (allPanels as Array<Record<string, unknown>>).find(
            (item) =>
              (item.card as T)?.title === title ||
              (item.chart as T)?.title === title ||
              (item.panel as T)?.title === title
          )
        )
      ) as typeof allPanels,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [allPanels, titles.join(',')]
  );
}

// Typed convenience overloads ---

export function useFilteredSummaryCards(
  all: PreparedSummaryCard[],
  titles: string[]
): PreparedSummaryCard[] {
  return useMemo(
    () => pickDefined(titles.map((t) => all.find((c) => c.card.title === t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, titles.join(',')]
  );
}

export function useFilteredChartPanels(
  all: PreparedChartPanel[],
  titles: string[]
): PreparedChartPanel[] {
  return useMemo(
    () => pickDefined(titles.map((t) => all.find((c) => c.chart.title === t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, titles.join(',')]
  );
}

export function useFilteredRingPanels(
  all: PreparedRingPanel[],
  titles: string[]
): PreparedRingPanel[] {
  return useMemo(
    () => pickDefined(titles.map((t) => all.find((p) => p.panel.title === t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, titles.join(',')]
  );
}

export function useFilteredBarPanels(
  all: PreparedBarPanel[],
  titles: string[]
): PreparedBarPanel[] {
  return useMemo(
    () => pickDefined(titles.map((t) => all.find((p) => p.panel.title === t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, titles.join(',')]
  );
}

export function useFilteredStatusPanels(
  all: PreparedStatusPanel[],
  titles: string[]
): PreparedStatusPanel[] {
  return useMemo(
    () => pickDefined(titles.map((t) => all.find((p) => p.panel.title === t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, titles.join(',')]
  );
}

export function useFilteredDetailPanels(
  all: PreparedDetailPanel[],
  titles: string[]
): PreparedDetailPanel[] {
  return useMemo(
    () => pickDefined(titles.map((t) => all.find((p) => p.panel.title === t))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, titles.join(',')]
  );
}

// ─── Shared style type ────────────────────────────────────────────────────────

export type DashboardStyles = Record<string, string>;

// ─── SummaryStatCard ─────────────────────────────────────────────────────────

export interface SummaryStatCardProps {
  summaryCard: PreparedSummaryCard;
  /** Optional span/grid class so a single KPI card can sit inside a panel row. */
  className?: string;
  styles: DashboardStyles;
}

/**
 * Renders one prepared summary card as a StatCard. Shared by KpiSection (KPI
 * grid) and by dashboards that need a standalone KPI card inside a panel row.
 */
export const SummaryStatCard = ({ summaryCard, className, styles }: SummaryStatCardProps) => {
  const { dt } = useDashboardText();
  const { card, mainValue, valueColor, compare, footerItems, trendData, noDataType, uptimeState } = summaryCard;
  const isUptime = card.isUptimeCard;
  // 运行时长卡统一样式:不画折线,只显示「所选时间范围内是否发生重启」(运行正常 / 期间有重启 / 状态未知)。
  const uptimeToneSuffix =
    uptimeState?.tone === 'warning' ? 'Warning' : uptimeState?.tone === 'success' ? 'Success' : 'Empty';
  const mergedClassName = `${isUptime ? styles.statCardRelaxed : ''} ${className ?? ''}`.trim();

  return (
    <StatCard
      title={<TitleWithGuide title={card.title} items={card.guide} styles={styles} />}
      value={typeof mainValue.value === 'string' ? dt(mainValue.value) : mainValue.value}
      unit={mainValue.unit}
      icon={getIcon(card.icon)}
      iconStyle={{ background: `${valueColor ?? card.color}1c`, color: valueColor ?? card.color }}
      color={valueColor ?? card.color}
      footer={footerItems.map((item) => (
        <span key={item.label} className={styles.statMetaItem}>
          <span className={styles.statMetaLabel}>{dt(item.label)}</span>
          <span className={styles.statMetaValue}>{item.value}</span>
        </span>
      ))}
      compare={compare}
      compareFavorableDirection={card.compareFavorableDirection}
      trendData={trendData}
      hideTrend={isUptime ? true : card.hideTrend}
      noDataType={noDataType}
      className={mergedClassName || undefined}
      bodyClassName={isUptime ? styles.statBodyRelaxed : undefined}
      extra={isUptime ? (
        <div className={`${styles.uptimeStatus} ${styles[`uptimeStatus${uptimeToneSuffix}`]}`}>
          <span className={styles.uptimeStatusDot} />
          <div className={styles.uptimeStatusMainWrap}>
            <span className={styles.uptimeStatusMain}>
              {dt(uptimeState?.label ?? '状态未知')}
            </span>
          </div>
        </div>
      ) : undefined}
      styles={styles}
    />
  );
};

// ─── KpiSection ──────────────────────────────────────────────────────────────

export interface KpiSectionProps {
  dashboard: ReturnType<typeof useSimpleDashboardData>;
  summaryCards: PreparedSummaryCard[];
  /** Extra cards rendered between CollectionStatusCard and the StatCards. */
  extraCards?: React.ReactNode;
  /** Override the grid column count (default: summaryCards.length + 1). */
  kpiCols?: number;
  styles: DashboardStyles;
}

export const KpiSection = ({
  dashboard,
  summaryCards,
  extraCards,
  kpiCols,
  styles
}: KpiSectionProps) => {
  const extraCount = React.Children.count(extraCards);
  const cols = Math.min(kpiCols ?? summaryCards.length + 1 + extraCount, 6);

  return (
    <section
      className={styles.kpiGrid}
      style={{ '--kpi-cols': cols } as React.CSSProperties}
    >
      <CollectionStatusCard
        status={dashboard.collectionStatus}
        timeline={dashboard.collectionStatusTimeline}
        timelineHint={dashboard.collectionStatusTimelineHint}
        guideItems={[
          {
            label: '采集状态',
            detail: `展示当前选中时间窗内该 ${dashboard.objectFallbackName} 实例监控采集是否正常、缺失或异常。`
          },
          {
            label: '状态时间线',
            detail: '时间线覆盖当前时间窗并均分为 18 段；绿色表示该段有采集，灰色表示该段无数据，红色表示采集或查询异常。'
          }
        ]}
        styles={styles}
      />
      {extraCards}
      {summaryCards.map((summaryCard) => (
        <SummaryStatCard key={summaryCard.card.title} summaryCard={summaryCard} styles={styles} />
      ))}
    </section>
  );
};

// ─── TrendSection ─────────────────────────────────────────────────────────────

export interface TrendSectionProps {
  charts: PreparedChartPanel[];
  onXRangeChange: ReturnType<typeof useSimpleDashboardData>['onXRangeChange'];
  /** Whether metrics are still loading — forwarded to EChartsLineChart to show Spin vs Empty. */
  loading?: boolean;
  /**
   * Map from chart index → CSS span class name.
   * Defaults to `styles.span4` for every chart when unspecified.
   * Pass `(i, total) => styles.span6` to override per-item.
   */
  spanClass?: (index: number, total: number) => string;
  styles: DashboardStyles;
}

const autoTrendSpan = (total: number, styles: DashboardStyles): string => {
  if (total === 1) return styles.span12;
  if (total === 2) return styles.span6;
  return styles.span4;
};

export const TrendSection = ({
  charts,
  onXRangeChange,
  loading = false,
  spanClass,
  styles
}: TrendSectionProps) => {
  if (charts.length === 0) return null;
  const defaultSpan = autoTrendSpan(charts.length, styles);
  return (
    <section className={styles.dashboardSection}>
      <div className={styles.sectionGrid}>
        {charts.map(({ chart, data, metric, unit, legends, seriesStyles }, index) => (
          <TrendChartPanel
            key={chart.title}
            title={chart.title}
            subtitle={chart.subtitle}
            guide={chart.guide}
            legends={legends}
            data={data}
            metric={metric}
            unit={unit}
            loading={loading}
            seriesStyles={seriesStyles}
            onXRangeChange={onXRangeChange}
            className={`${styles.panel} ${spanClass ? spanClass(index, charts.length) : defaultSpan}`}
            styles={styles}
          />
        ))}
      </div>
    </section>
  );
};

// ─── InsightSection ──────────────────────────────────────────────────────────

/**
 * Derive a sensible default span class so that panels fill the 12-column grid
 * without leaving empty columns.
 *
 * Total panels → span per panel:
 *   1  → span12
 *   2  → span6
 *   3  → span4
 *   4  → span3
 *   6  → span4 (2 rows of 3)
 *   otherwise → span4 (wraps naturally)
 */
const autoSpan = (total: number, styles: DashboardStyles): string => {
  if (total === 1) return styles.span12;
  if (total === 2) return styles.span6;
  if (total === 4) return styles.span3;
  return styles.span4; // 3, 6, or other multiples of 3
};

export interface InsightSectionProps {
  rings?: PreparedRingPanel[];
  bars: PreparedBarPanel[];
  ringSpanClass?: (index: number, total: number) => string;
  barSpanClass?: (index: number, total: number) => string;
  styles: DashboardStyles;
}

export const InsightSection = ({
  rings = [],
  bars,
  ringSpanClass,
  barSpanClass,
  styles
}: InsightSectionProps) => {
  if (rings.length === 0 && bars.length === 0) return null;
  const total = rings.length + bars.length;
  const defaultSpan = autoSpan(total, styles);
  return (
    <section className={styles.dashboardSection}>
      <div className={styles.sectionGrid}>
        {rings.map(({ panel, data, centerValue, isEmpty, emptyDescription }, index) => (
          <RingChartPanel
            key={panel.title}
            title={panel.title}
            subtitle={panel.subtitle}
            guide={panel.guide}
            data={data}
            centerValue={centerValue}
            centerCaption={panel.centerCaption}
            isEmpty={isEmpty}
            emptyDescription={emptyDescription}
            className={`${styles.panel} ${ringSpanClass ? ringSpanClass(index, rings.length) : defaultSpan}`}
            styles={styles}
          />
        ))}
        {bars.map(({ panel, items, isEmpty, emptyDescription }, index) => (
          <HorizontalBarPanel
            key={panel.title}
            title={panel.title}
            subtitle={panel.subtitle}
            guide={panel.guide}
            items={items}
            isEmpty={isEmpty}
            emptyDescription={emptyDescription}
            className={`${styles.panel} ${barSpanClass ? barSpanClass(index, bars.length) : defaultSpan}`}
            styles={styles}
          />
        ))}
      </div>
    </section>
  );
};

// ─── DetailSection ────────────────────────────────────────────────────────────

const DETAIL_TONE_COLORS: Record<'error' | 'warning' | 'normal', string> = {
  error: '#ff4d4f',
  warning: '#faad14',
  normal: '#2f6bff'
};

export interface DetailMetricRowProps {
  label: string;
  value: React.ReactNode;
  /** spark=速率/计数迷你趋势；bar=百分比进度条；none=纯数值 */
  viz?: DetailRowViz;
  /** spark 用:完整时序 */
  trend?: ChartData[];
  /** bar 用:当前值(0–100) */
  barValue?: number;
  tone?: 'error' | 'warning' | 'normal';
  /** 枚举/状态行:状态语义色(前置色点 + 文案着色),优先于 tone */
  statusColor?: string;
  /** sparkline 配色:取该指标语义色,与 KPI/趋势/异常信号条统一;缺省回退 tone 色 */
  color?: string;
  /** 提供时在标签后渲染 (i) 帮助,悬停显示口径说明(术语行如「用户断言」「游标超时数」)。 */
  guide?: GuideItem[];
  /** 紧凑模式：不渲染缩略图列。 */
  compact?: boolean;
  styles: DashboardStyles;
}

/**
 * 详情面板单行:标签 · 缩略图 · 数值。共享给 DetailPanelCard 以及自定义仪表盘
 * (如 MongoDB)的详情面板,确保实时数值的缩略图渲染口径一致。
 */
export const DetailMetricRow = ({
  label,
  value,
  viz = 'none',
  trend = [],
  barValue = 0,
  tone = 'normal',
  statusColor,
  color,
  guide,
  compact = false,
  styles
}: DetailMetricRowProps) => {
  const toneColor = DETAIL_TONE_COLORS[tone];
  // sparkline/进度条配色:优先指标语义色(与 KPI/趋势/异常信号条同源),回退 tone 色。
  const vizColor = color ?? toneColor;
  // 数值文字颜色:枚举状态色优先,其次手动 tone(error/warning),否则默认。
  const valueColor = statusColor ?? (tone === 'normal' ? undefined : toneColor);
  const rowClassName = compact
    ? `${styles.detailMetricRow} ${styles.detailMetricRowCompact}`
    : styles.detailMetricRow;
  return (
    <div className={rowClassName}>
      {guide && guide.length > 0 ? (
        <TitleWithGuide title={label} items={guide} className={styles.detailMetricLabel} styles={styles} />
      ) : (
        <span className={styles.detailMetricLabel}>{label}</span>
      )}
      {!compact && (
        <span className={styles.detailRowViz}>
          {viz === 'spark' && <MiniTrendChart data={trend} color={vizColor} styles={styles} />}
          {viz === 'bar' && (
            <span className={styles.detailBar}>
              <span className={styles.detailBarFill} style={{ width: `${barValue}%`, background: vizColor }} />
            </span>
          )}
        </span>
      )}
      <span className={styles.detailMetricValue} style={valueColor ? { color: valueColor } : undefined}>
        {statusColor && <span className={styles.detailStatusDot} style={{ background: statusColor }} />}
        {value}
      </span>
    </div>
  );
};

export interface DetailPanelCardProps {
  detailPanel: PreparedDetailPanel;
  className?: string;
  styles: DashboardStyles;
}

export const DetailPanelCard = ({ detailPanel, className, styles }: DetailPanelCardProps) => {
  const { dt } = useDashboardText();
  const { panel, rows, hasData } = detailPanel;
  const useTiles = isDetailTilesLayout(panel);

  if (useTiles) {
    return (
      <div className={[styles.panel, styles.snapshotTilesPanel, className].filter(Boolean).join(' ')}>
        <div className={styles.snapshotTilesHeader}>
          <h3 className={styles.snapshotTilesTitle}>{dt(panel.title)}</h3>
          {panel.subtitle ? <div className={styles.snapshotTilesSubTitle}>{dt(panel.subtitle)}</div> : null}
        </div>
        {hasData ? (
          <div className={styles.snapshotTilesGrid}>
            {rows.map((row) => {
              const toneColor = DETAIL_TONE_COLORS[row.tone];
              const valueColor = row.statusColor ?? (row.tone === 'normal' ? undefined : toneColor);
              return (
                <div key={row.label} className={styles.snapshotTile}>
                  <div className={styles.snapshotTileLabel}>{dt(row.label)}</div>
                  <div
                    className={styles.snapshotTileValue}
                    style={valueColor ? { color: valueColor } : undefined}
                  >
                    {row.statusColor ? (
                      <span className={styles.detailStatusDot} style={{ background: row.statusColor }} />
                    ) : null}
                    {row.value}
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className={styles.detailEmpty}>{dt('当前时间范围内暂无可展示详情')}</div>
        )}
      </div>
    );
  }

  return (
    <div className={[styles.panel, className].filter(Boolean).join(' ')}>
      <h3 className={styles.panelTitle}>{dt(panel.title)}</h3>
      <div className={styles.panelSubTitle}>{dt(panel.subtitle)}</div>
      {hasData ? (
        <div className={styles.detailRowsFill}>
          {rows.map((row) => (
            <DetailMetricRow
              key={row.label}
              label={dt(row.label)}
              value={row.value}
              viz={row.viz}
              trend={row.trend}
              barValue={row.barValue}
              tone={row.tone}
              statusColor={row.statusColor}
              color={row.color}
              styles={styles}
            />
          ))}
        </div>
      ) : (
        <div className={styles.detailEmpty}>{dt('当前时间范围内暂无可展示详情')}</div>
      )}
    </div>
  );
};

export interface FlexiblePanelSectionProps {
  children: React.ReactNode;
  styles: DashboardStyles;
}

export const FlexiblePanelSection = ({ children, styles }: FlexiblePanelSectionProps) => {
  if (!React.Children.count(children)) return null;

  return (
    <section className={styles.dashboardSection}>
      <div className={styles.sectionGrid}>{children}</div>
    </section>
  );
};

export interface DetailSectionProps {
  detailPanels: PreparedDetailPanel[];
  styles: DashboardStyles;
}

export const DetailSection = ({ detailPanels, styles }: DetailSectionProps) => {
  if (detailPanels.length === 0) return null;
  return (
    <section className={styles.detailGridBalanced}>
      {detailPanels.map((detailPanel) => (
        <DetailPanelCard
          key={detailPanel.panel.title}
          detailPanel={detailPanel}
          styles={styles}
        />
      ))}
    </section>
  );
};

// ─── MetricsSection ───────────────────────────────────────────────────────────

export interface MetricsSectionProps {
  dashboard: ReturnType<typeof useSimpleDashboardData>;
  styles: DashboardStyles;
}

export const MetricsSection = ({ dashboard, styles }: MetricsSectionProps) => {
  const isHost = String(dashboard.monitorObjectName || '').toLowerCase() === 'host';
  const isFlowMetrics = isFlowSupportedObjectName(dashboard.monitorObjectName)
    || FLOW_VIEW_SWITCH_ROUTE_KEYS.has(dashboard.routeKey);
  const preferredCollectType = resolvePreferredCollectTypeFromRoute(dashboard.routeKey);

  return (
  <div className={styles.metricsMode}>
    <div className={`${styles.panel} ${styles.fullPanel}`}>
      <div className={styles.sectionHeading}>
        <h3 className={styles.panelTitle}>
          <TitleWithGuide
            title="监控指标全量"
            items={
              isHost
                ? [
                  {
                    label: '主机指标',
                    detail: '通过插件页签切换主机采集来源，查看完整 OS 指标历史曲线。'
                  },
                  {
                    label: '进程 (Telegraf)',
                    detail:
                        '在同一插件页签中切换「进程 (Telegraf)」，按主机 instance_id 查看该主机下进程历史折线。'
                  }
                ]
                : isFlowMetrics
                  ? [
                    {
                      label: '插件页签',
                      detail: '通过下方插件页签切换 SNMP、NetFlow、sFlow 等不同采集来源，查看完整原始指标曲线。'
                    },
                    {
                      label: '监控指标全景',
                      detail: '承载完整原始监控视图，适合在仪表盘发现异常后继续下钻排查。'
                    }
                  ]
                  : [
                    {
                      label: '监控指标全景',
                      detail:
                          '承载完整原始监控视图，适合在仪表盘发现异常后继续下钻排查。'
                    }
                  ]
            }
            styles={styles}
          />
        </h3>
      </div>
      <MetricViews
        monitorObjectId={dashboard.monitorObjectId}
        monitorObjectName={dashboard.monitorObjectName}
        instanceId={dashboard.instanceId}
        instanceName={dashboard.resolvedInstanceName}
        idValues={dashboard.idValues}
        externalTimeValues={dashboard.timeValues}
        externalTimeDefaultValue={dashboard.timeDefaultValue}
        externalFrequence={dashboard.frequence}
        externalRefreshSignal={dashboard.metricsRefreshSignal}
        collectionInterval={dashboard.currentInstanceInterval}
        preferredCollectType={preferredCollectType}
        hideTimeSelector
        onExternalXRangeChange={dashboard.onXRangeChange}
      />
    </div>
  </div>
  );
};

// ─── DashboardShell ───────────────────────────────────────────────────────────

export interface DashboardViewSwitcher {
  mode: string;
  onChange: (mode: string) => void;
  control?: 'segmented' | 'select' | 'pill';
  options: ReadonlyArray<{
    labelKey: string;
    fallback: string;
    value: string;
  }>;
}

export interface DashboardShellProps {
  dashboard: ReturnType<typeof useSimpleDashboardData>;
  /** Dashboard content (only shown in dashboard display mode). */
  dashboardContent: React.ReactNode;
  /** 第三视图。未提供时，未知模式仍回落到仪表盘内容。 */
  categoryContent?: React.ReactNode;
  /** 覆盖默认全量指标区（如主机需叠加进程指标页签）。 */
  metricsContent?: React.ReactNode;
  /** 交换机、路由器、防火墙、负载均衡的接口清单。 */
  interfaceContent?: React.ReactNode;
  /** 主机详情用标题旁 pill 切换布局，其它对象保持分段按钮。 */
  viewSwitcher?: DashboardViewSwitcher;
  /**
   * 标题行与实例栏收进同一白卡，内容在卡外、与白卡同宽。
   * 模式入口是标题旁 pill。没有的能力仍留在菜单里，置灰不可点。
   */
  unifiedChrome?: boolean;
  /**
   * 打开过的传统盘和专业盘保持挂载，只隐藏。来回切换时不拆掉这两套页面。
   * 全量指标不保活，切走即卸载。
   */
  preserveLayouts?: boolean;
  /** 可选品牌标签（如 'Cisco'）：共享对象仪表盘按实例品牌在头部高亮显示，便于辨认当前盘属于哪个品牌。 */
  brandLabel?: string;
  /** 实例名右侧的小徽章，例如 Redis 架构芯片。 */
  identityExtra?: React.ReactNode;
  /** 叠在共享 .page 上。专业盘用来取消 min-height:100%，短 Tab 不再撑满一屏灰底。 */
  pageClassName?: string;
  /** 叠在共享 .shell 上。 */
  shellClassName?: string;
  styles: DashboardStyles;
}

/**
 * Top-level shell: page wrapper, header controls, instance selector, and the
 * dashboard ↔ metrics mode toggle.  Pass your layout as `dashboardContent`.
 */
export const DashboardShell = ({
  dashboard,
  dashboardContent,
  categoryContent,
  metricsContent,
  interfaceContent,
  viewSwitcher,
  preserveLayouts = false,
  unifiedChrome = true,
  brandLabel,
  identityExtra,
  pageClassName,
  shellClassName,
  styles
}: DashboardShellProps) => {
  const { dt } = useDashboardText();
  const router = useRouter();
  const showProtocolBar = FLOW_VIEW_SWITCH_ROUTE_KEYS.has(dashboard.routeKey);
  const snmpDashboardKey = getProfessionalDashboardKey(dashboard.monitorObjectName);
  const interfaceViewViaSnmp = !interfaceContent
    && (dashboard.routeKey === 'netflow' || dashboard.routeKey === 'sflow')
    && ['switch', 'router', 'firewall', 'loadbalance'].includes(snmpDashboardKey || '');
  const professionalCapable = hasProDashboard(dashboard.routeKey) && Boolean(categoryContent);
  const requestedMode = viewSwitcher?.mode ?? dashboard.displayMode;
  const activeMode = !professionalCapable && requestedMode === 'category'
    ? 'dashboard'
    : requestedMode === 'interfaces' && !interfaceContent
      ? 'dashboard'
      : requestedMode;
  // 专业盘顶栏复用所属主机槽。主机盘自己就是主机，不再链出去。
  const showLinkedHost = activeMode === 'category' && dashboard.routeKey !== 'host';
  const linkedHost = useLinkedHost(
    dashboard.linkedNodeId,
    dashboard.linkedIp,
    showLinkedHost && !dashboard.instanceLoading
  );
  const showsDashboardChrome = viewSwitcher
    ? activeMode !== 'metrics'
    : dashboard.isDashboardMode || activeMode === 'interfaces';
  const [visitedModes, setVisitedModes] = useState<string[]>(() => (
    preserveLayouts && activeMode !== 'metrics' ? [activeMode] : []
  ));
  useEffect(() => {
    if (!preserveLayouts || activeMode === 'metrics') return;
    setVisitedModes((prev) => (prev.includes(activeMode) ? prev : [...prev, activeMode]));
  }, [activeMode, preserveLayouts]);
  const mountedModes = preserveLayouts && activeMode !== 'metrics' && !visitedModes.includes(activeMode)
    ? [...visitedModes, activeMode]
    : visitedModes;
  const openSnmpInterfaceView = () => {
    if (!snmpDashboardKey) return;
    const params = new URLSearchParams(window.location.search);
    params.set('view', 'interfaces');
    router.push(`/monitor/view/dashboard/${snmpDashboardKey}?${params.toString()}`);
  };
  useEffect(() => {
    if (requestedMode === 'interfaces' && interfaceViewViaSnmp) openSnmpInterfaceView();
  }, [interfaceViewViaSnmp, requestedMode]);
  const onDisplayModeChange = (mode: string) => {
    if (mode === 'interfaces' && interfaceViewViaSnmp) {
      openSnmpInterfaceView();
      return;
    }
    if (viewSwitcher && mode !== 'interfaces') {
      viewSwitcher.onChange(mode);
      return;
    }
    if (mode === 'dashboard' || mode === 'metrics' || mode === 'interfaces') {
      dashboard.setDisplayMode(mode);
    }
  };
  const metricsNode = metricsContent || <MetricsSection dashboard={dashboard} styles={styles} />;
  const renderLayout = (mode: string, node: React.ReactNode) => {
    if (!node) return null;
    const bodyClass = unifiedChrome
      ? (mode === 'category' ? styles.unifiedCategoryBody : styles.unifiedBody)
      : undefined;
    if (!preserveLayouts || mode === 'metrics') {
      if (activeMode !== mode) return null;
      if (!unifiedChrome) return node;
      return <div className={bodyClass}>{node}</div>;
    }
    if (!mountedModes.includes(mode)) return null;
    return (
      <div className={bodyClass} hidden={activeMode !== mode}>
        {node}
      </div>
    );
  };

  const pageHeader = (
    <DashboardPageHeader
      title={dashboard.pageTitle}
      displayMode={activeMode}
      onDisplayModeChange={onDisplayModeChange}
      modeControl={professionalCapable && (unifiedChrome || viewSwitcher?.control === 'pill') ? 'pill' : viewSwitcher?.control}
      modeOptions={(viewSwitcher?.options ?? [
        { labelKey: 'dashboardMode', fallback: '传统仪表盘', value: 'dashboard' },
        { labelKey: 'categoryTabMode', fallback: '专业仪表盘', value: 'category' },
        { labelKey: 'metricsMode', fallback: '全量指标', value: 'metrics' },
        ...(interfaceContent || interfaceViewViaSnmp
          ? [{ labelKey: 'interfaceMode', fallback: '接口视图', value: 'interfaces' }]
          : [])
      ]).map((item) => ({
        ...item,
        disabled: item.value === 'category'
          ? !professionalCapable
          : item.value === 'dashboard'
            ? dashboardContent == null
            : false
      }))}
      timeDefaultValue={dashboard.timeDefaultValue}
      onTimeChange={dashboard.onTimeChange}
      onFrequenceChange={dashboard.setFrequence}
      onRefresh={dashboard.onRefresh}
      showTimeSelector={false}
      viewSwitchSlot={
        showProtocolBar && activeMode === 'dashboard' ? (
          <DashboardProtocolBarSlot className={styles.protocolBarSlot} />
        ) : null
      }
      styles={styles}
    />
  );
  const instanceCard = (
    <DashboardInstanceCard
      instanceName={dashboard.resolvedInstanceName}
      metaItems={[
        ...(brandLabel
          ? [
            <span key="brand" className={styles.instanceMetaInline}>{dt(brandLabel)}</span>
          ]
          : []),
        ...dashboard.objectMetaItems
          .filter((item) => (
            activeMode !== 'category'
            || typeof item !== 'string'
            || allowCategoryChromeMeta(dashboard.routeKey, item)
          ))
          .map((item, index) => (
            <span key={index} className={styles.instanceMetaInline}>{typeof item === 'string' ? dt(item) : item}</span>
          )),
        ...(showLinkedHost
          ? [
            <LinkedHostSegment
              key="linked-host"
              host={linkedHost.host}
              href={linkedHost.href}
              pending={dashboard.instanceLoading || linkedHost.pending}
              address={dashboard.linkedIp}
            />
          ]
          : [])
      ]}
      icon={<DatabaseOutlined />}
      selectorValue={dashboard.instanceSelectValue}
      selectorLoading={dashboard.instanceLoading}
      selectorOptions={dashboard.instanceSelectOptions}
      onInstanceChange={dashboard.onInstanceChange}
      clusterOptions={dashboard.clusterFilterEnabled ? dashboard.clusterFilterOptions : undefined}
      clusterValue={dashboard.clusterFilterValue}
      onClusterChange={dashboard.onClusterFilterChange}
      selectorPlaceholder={
        dashboard.resolvedInstanceName !== '--' ? dashboard.resolvedInstanceName : dt('选择实例')
      }
      selectorTitle={dashboard.currentInstanceLabel}
      isDashboardMode={showsDashboardChrome}
      timeSelectorProps={{
        timeDefaultValue: dashboard.timeDefaultValue,
        onTimeChange: dashboard.onTimeChange,
        onFrequenceChange: dashboard.setFrequence,
        onRefresh: dashboard.onRefresh
      }}
      identityExtra={identityExtra}
      styles={styles}
    />
  );
  const layouts = (
    <>
      {renderLayout('dashboard', dashboardContent)}
      {renderLayout('category', categoryContent)}
      {renderLayout('interfaces', interfaceContent)}
      {renderLayout('metrics', metricsNode)}
    </>
  );

  return (
  <div className={[styles.page, pageClassName].filter(Boolean).join(' ')}>
    <div className={[styles.shell, shellClassName].filter(Boolean).join(' ')} data-view-mode={activeMode}>
      {unifiedChrome ? (
        <>
          <div className={styles.unifiedShell} data-dashboard-shell="unified">
            <div className={styles.pageIntro}>{pageHeader}</div>
            <div className={styles.unifiedHostBar}>{instanceCard}</div>
          </div>
          <div className={styles.unifiedBelow}>
            {layouts}
          </div>
        </>
      ) : (
        <>
          <div className={styles.pageHeader}>
            {pageHeader}
            {instanceCard}
          </div>
          {layouts}
        </>
      )}
    </div>
  </div>
  );
};
