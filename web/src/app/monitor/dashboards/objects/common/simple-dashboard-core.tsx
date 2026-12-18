'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import dayjs, { Dayjs } from 'dayjs';
import { useRouter, useSearchParams } from 'next/navigation';
import { ChartData, Dimension, MetricItem, TimeSelectorDefaultValue, TimeValuesProps } from '@/app/monitor/types';
import useMonitorApi from '@/app/monitor/api';
import useViewApi from '@/app/monitor/api/view';
import {
  normalizeDisplayText,
  resolveDashboardInstanceIdentity,
  resolveDashboardInstanceIdValues,
  encodeInstanceIdValuesParam,
  isInstanceOptionForIdentity,
  buildInstanceDisplayName,
  buildInstanceSearchTokens,
  formatEnumValue,
  formatMetricValue,
  formatSamplingRate,
  buildSearchParams,
  getLatestChartValue,
  mergeChartSeries,
  resolveUnavailableSentinelLabel,
  stripUnavailableSentinelPoints,
  buildPreviousPeriodTimeValues,
  freezeTimeValues,
  getPeriodCompare,
  runWithConcurrency,
  toMetricSeries,
  buildMetricItem,
  getCollectionStatus,
  buildCollectionStatusTimeline,
  formatCollectionStatusTimelineHint,
  resolveCollectionStatusRange,
  useLoadSequence,
  buildClusterFilterOptions,
  filterInstanceOptionsByCluster,
  selectFirstInstanceInCluster,
  DashboardInstanceOption,
  fetchDashboardInstancePages,
  readOptionalInstanceText
} from '../../shared/utils';
import {
  CompareFavorableDirection,
  GuideItem,
  MetricEnumMap,
  MetricUnit,
  TrendLegendItem
} from '../../shared/types';
import {
  DashboardDisplayMode,
  getDashboardDisplayModeFromParams,
  setDashboardDisplayModeInParams
} from '../../shared/utils/display-mode-route';
import { CHART_COLORS } from '@/app/monitor/constants';
import { resolveCapability, type ObjectType } from '../../shared/capability-matrix';
import {
  overlayGuideWithContract,
  overlayMetricsWithContracts
} from '../../shared/unavailable-contract';
import {
  GENERIC_DEVICE_TEMPERATURE_CHART_GUIDE,
  GENERIC_DEVICE_TEMPERATURE_KPI_GUIDE
} from './device-temperature-guide';
import {
  dashboardDatasetKey,
  dashboardMetricScopeKey,
  metricNamesFromScopeKey,
  metricNamesNeedingFetch,
  resolveLiveAbortController,
  shouldSkipEmptyScopeSilentRefresh
} from './metric-series-reuse';

export type SimpleMetricUnit = MetricUnit;

export interface SimpleMetricConfig {
  name: string;
  display_name: string;
  description: string;
  unit: SimpleMetricUnit;
  query: string;
  color: string;
  dimensions?: Dimension[];
  /** Linux-only metric: hide on Windows Host dashboards instead of showing fake zeros. */
  linuxOnly?: boolean;
  /**
   * 由 unavailable-contract 按 collect_type 注入；config 禁止手写魔法数。
   * keep_for_display 时保留哨兵样本以便 KPI 显示 unavailableLabel，与「--」(无数据)区分。
   */
  unavailableSentinels?: number[];
  /** 命中 unavailableSentinels 时的主值文案（契约 displayLabel）。 */
  unavailableLabel?: string;
}

export interface MetricSeries extends SimpleMetricConfig {
  viewData: ChartData[];
  loadState: 'success' | 'error';
}

type InstanceOption = DashboardInstanceOption & { searchTokens: string[] };

export interface SummaryFieldConfig {
  label: string;
  metric: string;
  unit?: SimpleMetricUnit;
  formatter?: 'duration' | 'enumHealth' | 'startedAt' | 'samplingRate';
  enumMap?: MetricEnumMap;
  /** 详情行语义色：error→红 / warning→琥珀 / 缺省→中性蓝。仅影响缩略图与数值配色。 */
  tone?: 'error' | 'warning' | 'normal';
  /** 为 true 时不渲染 sparkline/进度条缩略图，仅展示数值。 */
  hideViz?: boolean;
}

export interface SummaryCardConfig {
  title: string;
  guide: GuideItem[];
  metric: string;
  unit?: SimpleMetricUnit;
  color: string;
  icon: 'api' | 'clock' | 'database' | 'node' | 'thunder' | 'health' | 'memory' | 'unacked' | 'backlog' | 'publish';
  compare?: boolean;
  compareFavorableDirection?: CompareFavorableDirection;
  footer?: SummaryFieldConfig[];
  hideTrend?: boolean;
  formatter?: 'duration' | 'enumHealth' | 'startedAt' | 'samplingRate';
  enumMap?: MetricEnumMap;
  /** 标记为运行时长卡片，启用 relaxed 布局 + 运行状态指示器 */
  isUptimeCard?: boolean;
  /**
   * 无序列时主值文案（缺省 '--'）。用于可选能力（如未配置端口探测）明示「未配置」而非空白。
   */
  emptyValue?: string;
  /**
   * 指标已成功返回且无序列时不展示该 KPI（可选采集项）；加载中/失败仍保留卡片避免闪烁。
   */
  hideWhenNoData?: boolean;
  /** Hide this card on Windows Host instances (loadavg and similar). */
  linuxOnly?: boolean;
}

export interface ChartConfig {
  title: string;
  subtitle: string;
  guide: GuideItem[];
  metric: string;
  series: Array<{
    metric: string;
    label: string;
    color: string;
    unit?: SimpleMetricUnit;
    /** 'limit' renders a dashed, dimmed ceiling line (e.g. mem_limit). Defaults to solid. */
    style?: 'solid' | 'limit';
    linuxOnly?: boolean;
  }>;
  /** 保留指标维度序列（如 queue/vhost），不把多线求和成一条。 */
  keepDimensionSeries?: boolean;
  linuxOnly?: boolean;
}

export interface DetailPanelConfig {
  title: string;
  subtitle: string;
  rows: SummaryFieldConfig[];
  /** rows=标签·缩略图·数值行；tiles=网格磁贴(标签在上、数值在下)。 */
  layout?: 'rows' | 'tiles';
  /** @deprecated 请改用 layout: 'tiles' */
  compact?: boolean;
}

export const isDetailTilesLayout = (panel: Pick<DetailPanelConfig, 'layout' | 'compact'>): boolean =>
  panel.layout === 'tiles' || Boolean(panel.compact);

/** Hide Linux-only Host metrics/cards on Windows instances instead of showing fake zeros. */
export const isVisibleOnOs = (
  item: { linuxOnly?: boolean } | undefined,
  operatingSystem?: string
): boolean => !(item?.linuxOnly && operatingSystem === 'windows');

export interface RingSegmentConfig {
  label: string;
  metric: string;
  color: string;
  unit?: SimpleMetricUnit;
  transform?: 'percentRemaining';
  linuxOnly?: boolean;
}

export interface RingPanelConfig {
  title: string;
  subtitle: string;
  guide: GuideItem[];
  centerMetric: string;
  centerCaption: string;
  centerUnit?: SimpleMetricUnit;
  centerFormatter?: 'duration';
  segments: RingSegmentConfig[];
  /**
   * 全部分段无数据或数值均为 0 时视为空态（如拨测尚未拿到 HTTP 状态码）。
   */
  emptyWhenAllZero?: boolean;
  /** 空态说明；缺省「暂无数据」。 */
  emptyDescription?: string;
  linuxOnly?: boolean;
}

export interface BarPanelConfig {
  title: string;
  subtitle: string;
  guide: GuideItem[];
  items: Array<{ label: string; metric: string; color: string; unit?: SimpleMetricUnit }>;
  /** true 时每行渲染 sparkline 趋势(速率/计数类);缺省保留进度条(分布/对比类)。 */
  showTrend?: boolean;
  /**
   * 全部 item 无数据或数值均为 0 时视为空态，展示 emptyDescription。
   * 用于拨测状态码等「全 0 ≠ 健康、可能尚未拿到该维度样本」的归因图。
   */
  emptyWhenAllZero?: boolean;
  /** 空态说明；缺省「暂无数据」。 */
  emptyDescription?: string;
}

/** A binary/flag signal shown as a status row (dot + state badge) rather than a value bar.
 *  By default any non-zero value is treated as "firing" (alarm tone); an enumMap supplies
 *  state labels. Set `invertTone` for "1 = healthy" flags (e.g. Consul passing), where a
 *  positive value is the OK state and zero is the alarm state. */
export interface StatusItemConfig {
  label: string;
  metric: string;
  enumMap?: MetricEnumMap;
  invertTone?: boolean;
}

export interface StatusPanelConfig {
  title: string;
  subtitle: string;
  guide: GuideItem[];
  items: StatusItemConfig[];
}

export interface SimpleDashboardConfig {
  routeKey: string;
  pageTitle: string;
  objectFallbackName: string;
  instanceType: string;
  collectionStatusQuery: string;
  metrics: SimpleMetricConfig[];
  metaItems?: string[];
  /**
   * 标题头(对象名后)动态展示的指标 chip(如版本)。通用能力:每个对象按需声明,
   * 指标有数据则显示「label: 值」,无数据自动跳过。适合版本/构建号等静态身份信息。
   */
  metaMetrics?: Array<{ label: string; metric: string; unit?: SimpleMetricUnit }>;
  summaryCards: SummaryCardConfig[];
  charts: ChartConfig[];
  ringPanels?: RingPanelConfig[];
  barPanels?: BarPanelConfig[];
  statusPanels?: StatusPanelConfig[];
  details: DetailPanelConfig[];
  clusterFilter?: boolean;
}

export interface PreparedSummaryCard {
  card: SummaryCardConfig;
  mainValue: { value: string; unit: string };
  valueColor?: string;
  compare: ReturnType<typeof getPeriodCompare> | null;
  footerItems: Array<{ label: string; value: string }>;
  trendData: ChartData[];
  noDataType: 'empty' | 'error';
  /** 运行时长卡片的重启状态，仅 isUptimeCard=true 时有值 */
  uptimeState?: { label: string; tone: 'success' | 'warning' | 'empty' };
}

export interface PreparedChartPanel {
  chart: ChartConfig;
  data: ChartData[];
  metric: MetricItem;
  unit: SimpleMetricUnit;
  legends: TrendLegendItem[];
  seriesStyles: Array<{
    color: string;
    unit?: SimpleMetricUnit;
    fillOpacity?: number;
    strokeOpacity?: number;
    strokeWidth?: number;
    strokeDasharray?: string;
  }>;
}

export interface PreparedRingPanel {
  panel: RingPanelConfig;
  data: Array<{ name: string; value: number; color: string; display: string }>;
  centerValue: string;
  isEmpty: boolean;
  emptyDescription?: string;
}

export interface PreparedBarPanel {
  panel: BarPanelConfig;
  items: Array<{ label: string; value: number; display: string; color: string; max: number; trend?: ChartData[] }>;
  isEmpty: boolean;
  emptyDescription?: string;
}

export interface PreparedStatusPanel {
  panel: StatusPanelConfig;
  items: Array<{ label: string; state: string; tone: 'ok' | 'alarm' | 'unknown' }>;
}

export type DetailRowViz = 'bar' | 'spark' | 'none';

export interface PreparedDetailRow {
  label: string;
  value: string;
  /** bar=百分比进度条；spark=速率/计数迷你趋势；none=纯数值(状态/枚举/时长/无时序) */
  viz: DetailRowViz;
  /** spark 用:完整时序 */
  trend: ChartData[];
  /** bar 用:当前值 clamp 到 0–100 */
  barValue: number;
  tone: 'error' | 'warning' | 'normal';
  /** 枚举/状态行:枚举项自带的语义色(undefined=非枚举或无匹配) */
  statusColor?: string;
  /** sparkline 语义色:取该指标 config.color,与 KPI 卡 / 趋势图 / 异常信号条同源,统一缩略图配色 */
  color?: string;
}

export interface PreparedDetailPanel {
  panel: DetailPanelConfig;
  rows: PreparedDetailRow[];
  hasData: boolean;
}

const METRIC_QUERY_CONCURRENCY = 4;

export const countRestartsInRange = (data: ChartData[] = []): number => {
  const points = data
    .map((point) => ({ time: Number(point.time), value: Number(point.value1 ?? 0) }))
    .filter((p) => Number.isFinite(p.time) && Number.isFinite(p.value) && p.value >= 0)
    .sort((a, b) => a.time - b.time);

  if (points.length < 2) return 0;

  let restartCount = 0;
  for (let i = 1; i < points.length; i++) {
    const prev = points[i - 1];
    const curr = points[i];
    const drop = prev.value - curr.value;
    const gapSeconds = Math.max((curr.time - prev.time) / 1000, 0);
    const tolerance = Math.max(30, gapSeconds * 0.2);
    if (drop > tolerance && curr.value < prev.value * 0.98) restartCount++;
  }
  return restartCount;
};

export const formatDuration = (seconds: number) => {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0s';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m`;
  return `${Math.floor(seconds)}s`;
};

const CLUSTER_HEALTH_COLORS = {
  normal: '#27c274',
  warning: '#ff8a1f',
  critical: '#ff4d4f',
  unknown: '#94a3b8'
} as const;

const formatClusterHealth = (value: number) => {
  if (!Number.isFinite(value)) return { value: '--', unit: '', color: CLUSTER_HEALTH_COLORS.unknown };
  if (value <= 1) return { value: '正常', unit: '', color: CLUSTER_HEALTH_COLORS.normal };
  if (value <= 2) return { value: '警告', unit: '', color: CLUSTER_HEALTH_COLORS.warning };
  return { value: '严重', unit: '', color: CLUSTER_HEALTH_COLORS.critical };
};

const formatMappedEnum = (value: number, enumMap?: MetricEnumMap) => {
  const formatted = formatEnumValue(value, enumMap);
  return { value: formatted.value, unit: '', color: formatted.color };
};

export interface SimpleDashboardLoadOptions {
  /** 只拉这些指标，并在每条返回时写入序列。未传则保持原整页加载。空数组也是作用域（不拉主机指标）。 */
  metricNames?: readonly string[];
  /**
   * 作用域变化时保留已加载序列，只补当前代缺失的 name。
   * 同一实例与时间选择有效；改时间 / 静默刷新仍更新可见集。
   */
  reuseLoadedSeries?: boolean;
}

export function useSimpleDashboardData(
  config: SimpleDashboardConfig,
  options?: SimpleDashboardLoadOptions
) {
  const viewApi = useViewApi();
  const monitorApi = useMonitorApi();
  const router = useRouter();

  // Stabilize API functions — useViewApi/useMonitorApi return new objects every render,
  // so we must ref-stabilize them to prevent useCallback deps from constantly changing.
  const getInstanceQueryRef = useRef(viewApi.getInstanceQuery);
  const getInstanceListRef = useRef(monitorApi.getInstanceList);
  const getInstanceQueryParamsRef = useRef(viewApi.getInstanceQueryParams);
  useEffect(() => { getInstanceQueryRef.current = viewApi.getInstanceQuery; });
  useEffect(() => { getInstanceListRef.current = monitorApi.getInstanceList; });
  useEffect(() => { getInstanceQueryParamsRef.current = viewApi.getInstanceQueryParams; });

  const getInstanceQuery = useCallback(
    (...args: Parameters<typeof viewApi.getInstanceQuery>) => getInstanceQueryRef.current(...args),
    []
  );
  const getInstanceList = useCallback(
    (...args: Parameters<typeof monitorApi.getInstanceList>) => getInstanceListRef.current(...args),
    []
  );
  const getInstanceQueryParams = useCallback(
    (...args: Parameters<typeof viewApi.getInstanceQueryParams>) =>
      getInstanceQueryParamsRef.current(...args),
    []
  );
  const searchParams = useSearchParams();
  const timerRef = useRef<NodeJS.Timeout | null>(null);

  const [loading, setLoading] = useState(true);
  const [pendingMetricNames, setPendingMetricNames] = useState<ReadonlySet<string>>(() => new Set());
  const requestedMetricNames = options?.metricNames;
  const metricNamesProvided = requestedMetricNames != null;
  const metricScopeKey = dashboardMetricScopeKey(requestedMetricNames);
  const reuseLoadedSeries = Boolean(options?.reuseLoadedSeries);
  const inflightRef = useRef<AbortController | null>(null);
  const inflightNamesRef = useRef<Set<string>>(new Set());
  const seriesIdentityRef = useRef('');
  const seriesDatasetKeyRef = useRef('');
  const metricGenerationRef = useRef(0);
  const loadedGenerationRef = useRef<Map<string, number>>(new Map());
  const frozenTimeRef = useRef<TimeValuesProps | null>(null);
  const currentLoadSeqRef = useRef(0);
  const lastScopeKeyRef = useRef('');
  const epochRef = useRef(0);
  const nameEpochRef = useRef<Map<string, number>>(new Map());
  const [displayMode, setDisplayModeState] = useState<DashboardDisplayMode>(() =>
    getDashboardDisplayModeFromParams(new URLSearchParams(searchParams.toString()))
  );
  const [timeValues, setTimeValues] = useState<TimeValuesProps>({ timeRange: [], originValue: 15 });
  const [timeDefaultValue, setTimeDefaultValue] = useState<TimeSelectorDefaultValue>({ selectValue: 15, rangePickerVaule: null });
  const [frequence, setFrequence] = useState<number>(0);
  const [series, setSeries] = useState<Record<string, MetricSeries>>({});
  const [previousSeries, setPreviousSeries] = useState<Record<string, MetricSeries>>({});
  const [collectionStatusMetric, setCollectionStatusMetric] = useState<MetricSeries | null>(null);
  const [queryTimeRange, setQueryTimeRange] = useState<{ startMs: number; endMs: number } | null>(null);
  const [instanceOptions, setInstanceOptions] = useState<InstanceOption[]>([]);
  const [instanceLoading, setInstanceLoading] = useState(false);
  const [clusterNameById, setClusterNameById] = useState<Record<string, string>>({});
  const [metricsRefreshSignal, setMetricsRefreshSignal] = useState(0);
  // 每次 loadMetrics(含静默自动刷新)递增,供 bespoke 取数面板(如 ES/PG 的 TopN)
  // 与核心盘同步刷新——核心盘重载即 bespoke 面板重载,而非各自维护定时器。
  const [loadTick, setLoadTick] = useState(0);
  const loadSequence = useLoadSequence();

  const monitorObjectId = searchParams.get('monitorObjId') || '';
  const monitorObjectName = searchParams.get('name') || config.objectFallbackName;
  const monitorObjDisplayName = searchParams.get('monitorObjDisplayName') || config.objectFallbackName;
  const rawInstanceIdKeys = searchParams.get('instance_id_keys') || 'instance_id';
  const instanceName = searchParams.get('instance_name') || '--';

  // Stable memoized values - avoids new array references on every render
  const instanceIdentity = useMemo(
    () => resolveDashboardInstanceIdentity(new URLSearchParams(searchParams.toString())),
    [searchParams]
  );
  const instanceId: React.Key = instanceIdentity.instanceId;
  const idValues = instanceIdentity.idValues;
  const instanceIdKeys = useMemo(
    () => rawInstanceIdKeys.split(',').filter(Boolean),
    [rawInstanceIdKeys]
  );
  const objectDisplayText = normalizeDisplayText(monitorObjDisplayName) || normalizeDisplayText(monitorObjectName) || config.objectFallbackName;
  const normalizedInstanceName = normalizeDisplayText(instanceName);
  const isDashboardMode = displayMode === 'dashboard';

  useEffect(() => {
    setDisplayModeState(getDashboardDisplayModeFromParams(new URLSearchParams(searchParams.toString())));
  }, [searchParams]);

  const setDisplayMode = useCallback((mode: DashboardDisplayMode) => {
    setDisplayModeState(mode);
    const params = setDashboardDisplayModeInParams(new URLSearchParams(searchParams.toString()), mode);
    router.replace(`?${params.toString()}`, { scroll: false });
  }, [router, searchParams]);

  useEffect(() => {
    if (!monitorObjectId) {
      setInstanceOptions([]);
      return;
    }
    let active = true;
    const loadInstances = async () => {
      try {
        setInstanceLoading(true);
        const data = await fetchDashboardInstancePages(getInstanceList, monitorObjectId);
        if (!active) return;
        const uniqueOptions = new Map<string, InstanceOption>();
        (data.results || []).forEach((item: any) => {
          const value = String(item.instance_id || '');
          if (!value || uniqueOptions.has(value)) return;
          const label = buildInstanceDisplayName(item);
          const facts = item.summary_facts && typeof item.summary_facts === 'object' ? item.summary_facts : {};
          uniqueOptions.set(value, {
            label,
            value,
            instanceIdValues: resolveDashboardInstanceIdValues(item),
            searchTokens: buildInstanceSearchTokens(item, label),
            interval: Number(item.interval) || undefined,
            operatingSystem: String(item.operating_system || '').trim().toLowerCase() || undefined,
            nodeId: String(item.node_id || '').trim(),
            ip: readOptionalInstanceText(item.ip || facts['asset.ip']),
            version: readOptionalInstanceText(item.version ?? facts.version),
            port: readOptionalInstanceText(item.port ?? facts.port)
          });
        });
        setInstanceOptions(Array.from(uniqueOptions.values()));
      } catch {
        if (active) setInstanceOptions([]);
      } finally {
        if (active) setInstanceLoading(false);
      }
    };
    loadInstances();
    return () => {
      active = false;
    };
  }, [getInstanceList, monitorObjectId]);

  useEffect(() => {
    if (!config.clusterFilter || !monitorObjectName) {
      setClusterNameById({});
      return;
    }
    let active = true;
    const loadClusterNames = async () => {
      try {
        const enumData = await getInstanceQueryParams(monitorObjectName, {
          monitor_object_id: monitorObjectId || undefined
        });
        if (!active) return;
        const clusters = Array.isArray(enumData?.cluster) ? enumData.cluster : [];
        const next: Record<string, string> = {};
        clusters.forEach((item: { id?: unknown; name?: unknown }) => {
          const id = String(item?.id ?? '').trim();
          if (!id) return;
          const name = String(item?.name ?? '').trim();
          next[id] = name || id;
        });
        setClusterNameById(next);
      } catch {
        if (active) setClusterNameById({});
      }
    };
    loadClusterNames();
    return () => {
      active = false;
    };
  }, [config.clusterFilter, getInstanceQueryParams, monitorObjectId, monitorObjectName]);

  const idValuesKey = useMemo(() => JSON.stringify(idValues), [idValues]);
  const currentInstanceCandidates = useMemo(
    () => instanceOptions.filter((item) => isInstanceOptionForIdentity(item, instanceId, idValues)),
    [instanceOptions, instanceId, idValues]
  );
  const currentInstanceOption = useMemo(
    () =>
      currentInstanceCandidates.find((item) => normalizedInstanceName && item.label === normalizedInstanceName) ||
      currentInstanceCandidates[0],
    [currentInstanceCandidates, normalizedInstanceName]
  );
  const resolvedInstanceName = useMemo(
    () => currentInstanceOption?.label || normalizedInstanceName || '--',
    [currentInstanceOption, normalizedInstanceName]
  );
  const hasReadableInstanceName = Boolean(normalizedInstanceName && normalizedInstanceName !== String(instanceId || ''));
  const clusterFilterEnabled = Boolean(config.clusterFilter);
  const activeCluster = clusterFilterEnabled ? (idValues[0] ? String(idValues[0]) : undefined) : undefined;
  const clusterFilterOptions = useMemo(
    () =>
      clusterFilterEnabled
        ? buildClusterFilterOptions(instanceOptions, clusterNameById)
        : [],
    [clusterFilterEnabled, clusterNameById, instanceOptions]
  );
  const instanceSelectOptions = useMemo(() => {
    const options = filterInstanceOptionsByCluster(instanceOptions, activeCluster);
    const selectedValue = String(instanceId || '');
    if (selectedValue && hasReadableInstanceName && !options.some((item) => item.value === selectedValue)) {
      options.unshift({
        value: selectedValue,
        label: normalizedInstanceName,
        instanceIdValues: idValues.length ? idValues : resolveDashboardInstanceIdValues({ instance_id: selectedValue }),
        searchTokens: [normalizedInstanceName],
        interval: currentInstanceOption?.interval,
        operatingSystem: currentInstanceOption?.operatingSystem,
        nodeId: currentInstanceOption?.nodeId,
        ip: currentInstanceOption?.ip,
        version: currentInstanceOption?.version,
        port: currentInstanceOption?.port
      });
    }
    return options;
  }, [activeCluster, currentInstanceOption?.interval, currentInstanceOption?.ip, currentInstanceOption?.nodeId, currentInstanceOption?.operatingSystem, currentInstanceOption?.port, currentInstanceOption?.version, hasReadableInstanceName, idValues, instanceId, instanceOptions, normalizedInstanceName]);
  const instanceSelectValue = currentInstanceOption?.value || (hasReadableInstanceName && instanceId ? String(instanceId) : undefined);
  const currentInstanceInterval = currentInstanceOption?.interval;
  const currentOperatingSystem = currentInstanceOption?.operatingSystem;

  // 品牌 collect_type 来自 instance_id 模板；契约按 collect_type 覆盖 query / 哨兵 / 指引。
  const instanceIdText = useMemo(
    () => (idValues?.length ? idValues.join('_') : '') || String(instanceId ?? ''),
    [idValues, instanceId]
  );
  const capabilityObjectType = config.instanceType as ObjectType;
  const resolvedCollectType = useMemo(() => {
    if (!['switch', 'router', 'firewall', 'loadbalance'].includes(capabilityObjectType)) {
      return undefined;
    }
    return resolveCapability(capabilityObjectType, instanceIdText).collectType;
  }, [capabilityObjectType, instanceIdText]);
  const activeMetrics = useMemo(
    () =>
      overlayMetricsWithContracts(config.metrics, resolvedCollectType).filter((metric) =>
        isVisibleOnOs(metric, currentOperatingSystem)
      ),
    [config.metrics, currentOperatingSystem, resolvedCollectType]
  );
  const activeMetricByName = useMemo(() => {
    const map: Record<string, SimpleMetricConfig> = {};
    activeMetrics.forEach((metric) => {
      map[metric.name] = metric;
    });
    return map;
  }, [activeMetrics]);

  // Metrics that StatCards directly depend on — loaded first so KPI cards fill in quickly.
  const visibleSummaryCards = useMemo(
    () => config.summaryCards.filter((card) => isVisibleOnOs(card, currentOperatingSystem)),
    [config.summaryCards, currentOperatingSystem]
  );
  const visibleCharts = useMemo(
    () =>
      config.charts
        .filter((chart) => isVisibleOnOs(chart, currentOperatingSystem))
        .map((chart) => ({
          ...chart,
          series: chart.series.filter((item) => isVisibleOnOs(item, currentOperatingSystem))
        }))
        .filter((chart) => chart.series.length > 0),
    [config.charts, currentOperatingSystem]
  );
  const visibleRingPanels = useMemo(
    () =>
      (config.ringPanels || [])
        .filter((panel) => isVisibleOnOs(panel, currentOperatingSystem))
        .map((panel) => ({
          ...panel,
          segments: panel.segments.filter((item) => isVisibleOnOs(item, currentOperatingSystem))
        }))
        .filter((panel) => panel.segments.length > 0),
    [config.ringPanels, currentOperatingSystem]
  );
  const summaryMetricNames = useMemo(
    () => new Set(visibleSummaryCards.map((c) => c.metric)),
    [visibleSummaryCards]
  );

  const loadSingleMetric = useCallback(
    (metric: SimpleMetricConfig, tv: TimeValuesProps) =>
      getInstanceQuery(buildSearchParams(
        metric.query,
        metric.unit,
        idValues,
        instanceIdKeys,
        tv,
        undefined,
        false,
        currentInstanceInterval,
        { monitorObjectId, instanceId },
      ))
        .then((result) => [metric.name, toMetricSeries(metric, result, instanceId, resolvedInstanceName, idValues, instanceIdKeys)] as const)
        .catch(() => [metric.name, { ...metric, viewData: [], loadState: 'error' as const }] as const),
    [currentInstanceInterval, getInstanceQuery, idValues, instanceId, instanceIdKeys, monitorObjectId, resolvedInstanceName]
  );

  const loadMetrics = useCallback(async (silent = false) => {
    const scoped = metricNamesProvided;
    const datasetKey = dashboardDatasetKey(String(instanceId), idValuesKey, timeValues);
    const sameDataset = seriesDatasetKeyRef.current === datasetKey;
    const scopeChanged = lastScopeKeyRef.current !== metricScopeKey;
    lastScopeKeyRef.current = metricScopeKey;
    const wantedCount = scoped ? metricNamesFromScopeKey(metricScopeKey).length : null;
    if (shouldSkipEmptyScopeSilentRefresh(reuseLoadedSeries, sameDataset, silent, wantedCount)) {
      return;
    }
    // 只在切作用域时复用已有序列。手动刷新 / 静默刷新仍重拉当前可见集。
    const incremental = reuseLoadedSeries && scoped && sameDataset && !silent && scopeChanged;
    let loadSeq = currentLoadSeqRef.current;
    if (!incremental) {
      loadSeq = loadSequence.begin();
      currentLoadSeqRef.current = loadSeq;
      setLoadTick((value) => value + 1);
      inflightRef.current?.abort();
      inflightRef.current = new AbortController();
      inflightNamesRef.current = new Set();
      metricGenerationRef.current += 1;
      seriesDatasetKeyRef.current = datasetKey;
      frozenTimeRef.current = freezeTimeValues(timeValues);
    } else {
      const live = resolveLiveAbortController(inflightRef.current);
      if (live !== inflightRef.current) {
        inflightNamesRef.current = new Set();
      }
      inflightRef.current = live;
    }
    const controller = inflightRef.current as AbortController;
    const signal = controller.signal;
    const generation = metricGenerationRef.current;

    if (!silent && !scoped) setLoading(true);
    try {
      if (displayMode === 'dashboard') {
        // 侧栏切换对象时 URL 会短暂缺少 instance_id；身份未就绪前不发指标请求，避免空打与刷屏。
        if (!idValues.length) {
          seriesIdentityRef.current = '';
          seriesDatasetKeyRef.current = '';
          loadedGenerationRef.current = new Map();
          setSeries({});
          setPreviousSeries({});
          setCollectionStatusMetric(null);
          setPendingMetricNames(new Set());
          if (!silent) setLoading(false);
          return;
        }
        const seriesIdentity = `${String(instanceId)}|${idValuesKey}`;
        const keepSeries = seriesIdentityRef.current === seriesIdentity;
        seriesIdentityRef.current = seriesIdentity;
        if (!keepSeries) {
          loadedGenerationRef.current = new Map();
          setSeries({});
          setPreviousSeries({});
        }
        if (scoped) {
          if (!incremental) {
            const scopedWindow = frozenTimeRef.current ?? freezeTimeValues(timeValues);
            const frozenRange = resolveCollectionStatusRange(scopedWindow);
            if (frozenRange) setQueryTimeRange(frozenRange);
          }
          const wanted = new Set(metricNamesFromScopeKey(metricScopeKey));
          const metricsWanted = activeMetrics.filter((metric) => wanted.has(metric.name));
          const wantedNames = metricsWanted.map((metric) => metric.name);
          const names = incremental
            ? metricNamesNeedingFetch(
              wantedNames,
              loadedGenerationRef.current,
              generation,
              inflightNamesRef.current
            )
            : wantedNames;
          const nameSet = new Set(names);
          const metricsForLoad = metricsWanted.filter((metric) => nameSet.has(metric.name));
          const epochs = new Map<string, number>();
          names.forEach((name) => {
            const epoch = epochRef.current + 1;
            epochRef.current = epoch;
            nameEpochRef.current.set(name, epoch);
            epochs.set(name, epoch);
          });
          if (!silent) {
            if (incremental) {
              setPendingMetricNames((prev) => {
                if (!names.length) return prev.size ? new Set() : prev;
                const next = new Set(prev);
                names.forEach((name) => next.add(name));
                return next;
              });
              setLoading(false);
            } else {
              setPendingMetricNames(new Set(names));
              setLoading(names.length > 0);
              if (keepSeries && names.length) {
                setSeries((prev) => {
                  let changed = false;
                  const next = { ...prev };
                  names.forEach((name) => {
                    if (!(name in next)) return;
                    delete next[name];
                    changed = true;
                  });
                  return changed ? next : prev;
                });
              }
            }
          } else if (names.length) {
            setPendingMetricNames((prev) => (prev.size ? new Set() : prev));
          }
          if (!names.length) {
            setPendingMetricNames((prev) => (prev.size ? new Set() : prev));
            if (!silent) setLoading(false);
            return;
          }
          const frozenTimeValues = frozenTimeRef.current ?? freezeTimeValues(timeValues);
          await runWithConcurrency(metricsForLoad, METRIC_QUERY_CONCURRENCY, async (metric) => {
            const epoch = epochs.get(metric.name);
            inflightNamesRef.current.add(metric.name);
            let series: MetricSeries | undefined;
            try {
              const result = await getInstanceQuery(
                buildSearchParams(
                  metric.query,
                  metric.unit,
                  idValues,
                  instanceIdKeys,
                  frozenTimeValues,
                  undefined,
                  false,
                  currentInstanceInterval,
                  { monitorObjectId, instanceId }
                ),
                { signal }
              );
              if (signal.aborted || nameEpochRef.current.get(metric.name) !== epoch || !loadSequence.isCurrent(loadSeq)) return;
              series = toMetricSeries(metric, result, instanceId, resolvedInstanceName, idValues, instanceIdKeys);
            } catch {
              if (signal.aborted || nameEpochRef.current.get(metric.name) !== epoch || !loadSequence.isCurrent(loadSeq)) return;
              series = { ...metric, viewData: [], loadState: 'error' };
            } finally {
              if (metricGenerationRef.current === generation) {
                inflightNamesRef.current.delete(metric.name);
              }
            }
            if (!series) return;
            loadedGenerationRef.current.set(metric.name, generation);
            setSeries((prev) => ({ ...prev, [metric.name]: series }));
            setPendingMetricNames((prev) => {
              if (!prev.has(metric.name)) return prev;
              const next = new Set(prev);
              next.delete(metric.name);
              return next;
            });
          });
          if (!silent) setLoading(false);
          return;
        }
        setPendingMetricNames((prev) => (prev.size ? new Set() : prev));
        // 本次刷新冻结一个绝对时间窗,所有序列(含 KPI/采集状态/趋势/对比)复用,
        // 避免每条序列各自现算 now 导致时间戳网格错位、多序列面板 tooltip 只显示一条。
        const frozenTimeValues = freezeTimeValues(timeValues);
        const frozenRange = resolveCollectionStatusRange(frozenTimeValues);
        if (frozenRange) setQueryTimeRange(frozenRange);
        const previousTimeValues = buildPreviousPeriodTimeValues(frozenTimeValues);
        const compareMetrics = activeMetrics.filter((m) => visibleSummaryCards.some((c) => c.compare && c.metric === m.name));

        // ── Group 1: summary metrics (StatCard values) ──
        const summaryMetrics = activeMetrics.filter((m) => summaryMetricNames.has(m.name));
        const trendMetrics = activeMetrics.filter((m) => !summaryMetricNames.has(m.name));

        const summaryResultsPromise = runWithConcurrency(
          summaryMetrics,
          METRIC_QUERY_CONCURRENCY,
          (metric) => loadSingleMetric(metric, frozenTimeValues)
        );
        const collectionStatusPromise: Promise<MetricSeries> = getInstanceQuery(
          buildSearchParams(
            config.collectionStatusQuery,
            'counts',
            idValues,
            instanceIdKeys,
            frozenTimeValues,
            undefined,
            false,
            currentInstanceInterval,
            { monitorObjectId, instanceId },
          )
        )
          .then((result) =>
            toMetricSeries(
              {
                name: `${config.routeKey}_collection_status`,
                display_name: '采集状态',
                description: `${config.objectFallbackName} 监控探针采集状态。`,
                unit: 'counts',
                query: config.collectionStatusQuery,
                color: '#27c274'
              },
              result,
              instanceId,
              resolvedInstanceName,
              idValues,
              instanceIdKeys
            )
          )
          .catch(
            () =>
              ({
                name: `${config.routeKey}_collection_status`,
                display_name: '采集状态',
                description: `${config.objectFallbackName} 监控探针采集状态。`,
                unit: 'counts',
                query: config.collectionStatusQuery,
                color: '#27c274',
                viewData: [],
                loadState: 'error' as const
              }) satisfies MetricSeries
          );
        const previousMetricResultsPromise = previousTimeValues
          ? runWithConcurrency(
            compareMetrics,
            METRIC_QUERY_CONCURRENCY,
            (metric) => loadSingleMetric(metric, previousTimeValues)
          )
          : Promise.resolve([] as Array<readonly [string, MetricSeries]>);

        if (!silent) {
          setPreviousSeries({});
        }

        previousMetricResultsPromise.then((previousResults) => {
          if (!loadSequence.isCurrent(loadSeq)) return;
          setPreviousSeries(Object.fromEntries(previousResults));
        });

        // KPI cards and collection status should render as soon as their data is ready.
        const [summaryResults, collectionStatus] = await Promise.all([
          summaryResultsPromise,
          collectionStatusPromise
        ]);

        if (!loadSequence.isCurrent(loadSeq)) return;

        setSeries((prev) => ({ ...prev, ...Object.fromEntries(summaryResults) }));
        setCollectionStatusMetric(collectionStatus);
        if (!silent) setLoading(false);

        // ── Group 2: trend/chart metrics — loaded async in background ──
        // 同一实例刷新先留着旧曲线，全部返回后再换成这一轮的结果，避免中途被清空。
        if (trendMetrics.length > 0) {
          runWithConcurrency(trendMetrics, METRIC_QUERY_CONCURRENCY, (metric) => loadSingleMetric(metric, frozenTimeValues))
            .then((trendResults) => {
              if (!loadSequence.isCurrent(loadSeq)) return;
              const summaryMap = Object.fromEntries(summaryResults);
              const trendMap = Object.fromEntries(trendResults);
              if (keepSeries) {
                setSeries({ ...summaryMap, ...trendMap });
                return;
              }
              setSeries((prev) => ({ ...prev, ...trendMap }));
            });
        } else if (keepSeries) {
          setSeries(Object.fromEntries(summaryResults));
        }
      } else {
        setSeries({});
        setPreviousSeries({});
        setCollectionStatusMetric(null);
        if (!silent) setLoading(false);
      }
    } catch {
      if (loadSequence.isCurrent(loadSeq) && !silent) setLoading(false);
    }
  }, [activeMetrics, config, currentInstanceInterval, displayMode, getInstanceQuery, idValues, idValuesKey, instanceId, instanceIdKeys, loadSequence, loadSingleMetric, metricNamesProvided, metricScopeKey, resolvedInstanceName, reuseLoadedSeries, summaryMetricNames, timeValues, visibleSummaryCards]);

  const refetchMetricNames = useCallback((names: string[]) => {
    const wanted = names
      .map((name) => activeMetricByName[name])
      .filter((metric): metric is SimpleMetricConfig => Boolean(metric));
    if (!wanted.length || !idValues.length) return;
    const signal = inflightRef.current?.signal;
    if (signal?.aborted) return;
    const epochs = new Map<string, number>();
    wanted.forEach((metric) => {
      const epoch = epochRef.current + 1;
      epochRef.current = epoch;
      nameEpochRef.current.set(metric.name, epoch);
      epochs.set(metric.name, epoch);
    });
    setPendingMetricNames((prev) => {
      const next = new Set(prev);
      wanted.forEach((metric) => next.add(metric.name));
      return next;
    });
    setSeries((prev) => {
      const next = { ...prev };
      wanted.forEach((metric) => {
        delete next[metric.name];
      });
      return next;
    });
    const frozenTimeValues = freezeTimeValues(timeValues);
    runWithConcurrency(wanted, METRIC_QUERY_CONCURRENCY, async (metric) => {
      const epoch = epochs.get(metric.name);
      let series: MetricSeries;
      try {
        const result = await getInstanceQuery(
          buildSearchParams(
            metric.query,
            metric.unit,
            idValues,
            instanceIdKeys,
            frozenTimeValues,
            undefined,
            false,
            currentInstanceInterval,
            { monitorObjectId, instanceId }
          ),
          signal ? { signal } : undefined
        );
        if (signal?.aborted || nameEpochRef.current.get(metric.name) !== epoch) return;
        series = toMetricSeries(metric, result, instanceId, resolvedInstanceName, idValues, instanceIdKeys);
      } catch {
        if (signal?.aborted || nameEpochRef.current.get(metric.name) !== epoch) return;
        series = { ...metric, viewData: [], loadState: 'error' };
      }
      loadedGenerationRef.current.set(metric.name, metricGenerationRef.current);
      setSeries((prev) => ({ ...prev, [metric.name]: series }));
      setPendingMetricNames((prev) => {
        if (!prev.has(metric.name)) return prev;
        const next = new Set(prev);
        next.delete(metric.name);
        return next;
      });
    });
  }, [activeMetricByName, currentInstanceInterval, getInstanceQuery, idValues, instanceId, instanceIdKeys, monitorObjectId, resolvedInstanceName, timeValues]);

  useEffect(() => {
    if (displayMode === 'dashboard') {
      loadMetrics();
      return () => {
        inflightRef.current?.abort();
      };
    }
    setLoading(false);
    // loadMetrics already captures displayMode, idValuesKey, instanceId, timeValues internally.
    // Do NOT add timeValues here to avoid double-trigger infinite loop.
     
  }, [loadMetrics]);

  useEffect(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (frequence > 0 && displayMode === 'dashboard') {
      timerRef.current = setInterval(() => loadMetrics(true), frequence);
    }
    return () => {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [displayMode, frequence, loadMetrics]);

  const metricMap = useMemo(() => series, [series]);
  const previousMetricMap = useMemo(() => previousSeries, [previousSeries]);

  const getLatest = useCallback((name: string) => getLatestChartValue(metricMap[name]?.viewData || []), [metricMap]);
  const hasMetricData = useCallback((name: string) => {
    const target = metricMap[name];
    return target?.loadState === 'success' && Array.isArray(target.viewData) && target.viewData.length > 0;
  }, [metricMap]);
  const getNoDataType = useCallback((...metricNames: string[]): 'empty' | 'error' => {
    const targets = metricNames.map((name) => metricMap[name]).filter(Boolean);
    return targets.length > 0 && targets.every((metric) => metric?.loadState === 'error') ? 'error' : 'empty';
  }, [metricMap]);
  const formatField = useCallback((field: SummaryFieldConfig) => {
    const value = getLatest(field.metric);
    if (!hasMetricData(field.metric)) return '--';
    if (field.formatter === 'duration') return formatDuration(value);
    // enumMap 优先：拨测结果码等业务枚举；无 enumMap 时 enumHealth 才走集群健康三态。
    if (field.enumMap) return formatMappedEnum(value, field.enumMap).value;
    if (field.formatter === 'enumHealth') return formatClusterHealth(value).value;
    if (field.formatter === 'startedAt') {
      if (!Number.isFinite(value) || value < 0) return '--';
      return dayjs().subtract(Math.floor(value), 'second').format('YYYY-MM-DD HH:mm:ss');
    }
    const formatted = formatMetricValue(value, field.unit || metricMap[field.metric]?.unit || 'none');
    return `${formatted.value}${formatted.unit}`;
  }, [getLatest, hasMetricData, metricMap]);
  const getTransformedValue = useCallback((metric: string, transform?: RingSegmentConfig['transform']) => {
    const value = getLatest(metric);
    if (!hasMetricData(metric)) return 0;
    if (transform === 'percentRemaining') return Math.max(100 - value, 0);
    return Math.max(value, 0);
  }, [getLatest, hasMetricData]);
  const formatTransformedValue = useCallback((metric: string, unit?: SimpleMetricUnit, transform?: RingSegmentConfig['transform']) => {
    if (!hasMetricData(metric)) return '--';
    const metricUnit = unit || metricMap[metric]?.unit || 'none';
    const formatted = formatMetricValue(getTransformedValue(metric, transform), metricUnit);
    return `${formatted.value}${formatted.unit}`;
  }, [getTransformedValue, hasMetricData, metricMap]);

  const summaryCards = useMemo<PreparedSummaryCard[]>(() => (
    visibleSummaryCards
      .filter((card) => {
        if (!card.hideWhenNoData) return true;
        const target = metricMap[card.metric];
        // 仅在查询成功且无序列时隐藏；加载中/失败保留卡片，避免可选指标闪烁。
        return !(target?.loadState === 'success' && (!Array.isArray(target.viewData) || target.viewData.length === 0));
      })
      .map((card) => {
        const guideFallback =
          card.metric === 'device_temperature_celsius' ? GENERIC_DEVICE_TEMPERATURE_KPI_GUIDE : undefined;
        const overlaidGuide = overlayGuideWithContract(
          card.guide,
          card.metric,
          resolvedCollectType,
          guideFallback
        );
        const cardWithGuide = overlaidGuide ? { ...card, guide: overlaidGuide } : card;
        const hasData = hasMetricData(card.metric);
        const metricConfig = metricMap[card.metric] || activeMetricByName[card.metric] || config.metrics.find((metric) => metric.name === card.metric);
        const latest = hasData ? getLatest(card.metric) : NaN;
        const unavailableLabel = resolveUnavailableSentinelLabel(
          latest,
          metricConfig?.unavailableSentinels,
          metricConfig?.unavailableLabel
        );
        const healthResult = card.formatter === 'enumHealth' && !card.enumMap && hasData && !unavailableLabel
          ? formatClusterHealth(latest)
          : null;
        const enumResult = card.enumMap && hasData && !unavailableLabel
          ? formatMappedEnum(latest, card.enumMap)
          : null;

        const mainValue = unavailableLabel
          ? { value: unavailableLabel, unit: '' }
          : !hasData
            ? { value: card.emptyValue || '--', unit: '' }
            : card.formatter === 'duration'
              ? { value: formatDuration(latest), unit: '' }
              : card.formatter === 'samplingRate'
                ? formatSamplingRate(latest)
                : healthResult
                  ? { value: healthResult.value, unit: healthResult.unit }
                  : enumResult
                    ? { value: enumResult.value, unit: enumResult.unit }
                    : formatMetricValue(latest, card.unit || metricMap[card.metric]?.unit || 'none');

        const uptimeState = card.isUptimeCard
          ? !hasData
            ? { label: '状态未知', tone: 'empty' as const }
            : countRestartsInRange(metricMap[card.metric]?.viewData || []) > 0
              ? { label: '期间有重启', tone: 'warning' as const }
              : { label: '运行正常', tone: 'success' as const }
          : undefined;

        // 枚举卡失配时趋势线无语义（连续浮点冒充 0/1），清空避免误导。
        const enumUnresolved = Boolean(card.enumMap && hasData && enumResult?.value === '未知');
        const hideNumericExtras = Boolean(unavailableLabel) || enumUnresolved;

        return {
          card: hideNumericExtras ? { ...cardWithGuide, hideTrend: true } : cardWithGuide,
          mainValue,
          valueColor: unavailableLabel
            ? '#8c95a8'
            : enumResult?.color || healthResult?.color || (!hasData && card.emptyValue ? '#8c95a8' : undefined),
          // 无数据时 getLatest 会退化成 0，若仍算环比会误显示「较上一周期 0.0%」。
          compare: card.compare && hasData && !unavailableLabel
            ? getPeriodCompare(latest, getLatestChartValue(previousMetricMap[card.metric]?.viewData || []))
            : null,
          footerItems: (card.footer || []).map((field) => ({ label: field.label, value: formatField(field) })),
          trendData: hideNumericExtras
            ? []
            : stripUnavailableSentinelPoints(
              metricMap[card.metric]?.viewData || [],
              metricConfig?.unavailableSentinels
            ),
          noDataType: getNoDataType(card.metric),
          uptimeState
        };
      })
  ), [activeMetricByName, visibleSummaryCards, config.metrics, formatField, getLatest, getNoDataType, hasMetricData, metricMap, previousMetricMap, resolvedCollectType]);

  const formatDimensionLegendLabel = (
    details: Array<{ name: string; label: string; value: string }> | undefined
  ) => {
    if (!details?.length) return '';
    const queue = details.find((item) => item.name === 'queue')?.value;
    const vhost = details.find((item) => item.name === 'vhost')?.value;
    if (queue && vhost) return `${queue} (${vhost})`;
    if (queue) return queue;
    return details.map((item) => item.value).filter(Boolean).join(' / ');
  };

  const valueKeysFromChartData = (point?: ChartData) =>
    point
      ? Object.keys(point).filter((key) => /^value\d+$/.test(key)).sort()
      : [];

  const chartPanels = useMemo<PreparedChartPanel[]>(() => (
    visibleCharts.map((chart) => {
      const guideFallback =
        chart.metric === 'device_temperature_celsius' ? GENERIC_DEVICE_TEMPERATURE_CHART_GUIDE : undefined;
      const overlaidGuide = overlayGuideWithContract(
        chart.guide,
        chart.metric,
        resolvedCollectType,
        guideFallback
      );
      const chartWithGuide = overlaidGuide ? { ...chart, guide: overlaidGuide } : chart;
      const metricSentinels = (metricName: string) =>
        (metricMap[metricName] || activeMetricByName[metricName] || config.metrics.find((metric) => metric.name === metricName))
          ?.unavailableSentinels;
      if (chart.keepDimensionSeries) {
        const viewData = stripUnavailableSentinelPoints(
          metricMap[chart.metric]?.viewData || [],
          metricSentinels(chart.metric)
        );
        const latest = viewData[viewData.length - 1];
        const valueKeys = valueKeysFromChartData(latest);
        const legends = valueKeys.length
          ? valueKeys.map((key, index) => ({
            label: formatDimensionLegendLabel(latest?.details?.[key]) || chart.series[0]?.label || key,
            color: CHART_COLORS[index % CHART_COLORS.length],
            primary: index === 0
          }))
          : chart.series.map((item, index) => ({
            label: item.label,
            color: item.color,
            primary: index === 0
          }));
        return {
          chart: chartWithGuide,
          data: viewData,
          metric: buildMetricItem(metricMap[chart.metric] || activeMetricByName[chart.metric] || config.metrics.find((metric) => metric.name === chart.metric) || config.metrics[0]),
          unit: metricMap[chart.metric]?.unit || config.metrics.find((metric) => metric.name === chart.metric)?.unit || 'none',
          legends,
          seriesStyles: legends.map((item, index) => ({
            color: item.color,
            unit: chart.series[0]?.unit || metricMap[chart.metric]?.unit,
            fillOpacity: index === 0 ? 0.08 : 0.03,
            strokeOpacity: index === 0 ? 1 : 0.72,
            strokeWidth: index === 0 ? 2.8 : 2.2
          }))
        };
      }
      return {
        chart: chartWithGuide,
        data: mergeChartSeries(chart.series.map((item) => ({
          key: item.metric,
          label: item.label,
          data: stripUnavailableSentinelPoints(
            metricMap[item.metric]?.viewData || [],
            metricSentinels(item.metric)
          )
        }))),
        metric: buildMetricItem(metricMap[chart.metric] || activeMetricByName[chart.metric] || config.metrics.find((metric) => metric.name === chart.metric) || config.metrics[0]),
        unit: metricMap[chart.metric]?.unit || config.metrics.find((metric) => metric.name === chart.metric)?.unit || 'none',
        legends: chart.series.map((item, index) => ({ label: item.label, color: item.color, primary: index === 0 })),
        seriesStyles: chart.series.map((item, index) => {
          const isLimit = item.style === 'limit';
          return {
            color: item.color,
            unit: item.unit || metricMap[item.metric]?.unit,
            fillOpacity: isLimit ? 0 : index === 0 ? 0.08 : 0.03,
            strokeOpacity: isLimit ? 0.55 : index === 0 ? 1 : 0.72,
            strokeWidth: isLimit ? 1.6 : index === 0 ? 2.8 : 2.2,
            strokeDasharray: isLimit ? '6 4' : undefined
          };
        })
      };
    })
  ), [activeMetricByName, visibleCharts, config.metrics, metricMap, resolvedCollectType]);

  const ringPanels = useMemo<PreparedRingPanel[]>(() => (
    visibleRingPanels.map((panel) => {
      const data = panel.segments.map((item) => ({
        name: item.label,
        value: getTransformedValue(item.metric, item.transform),
        color: item.color,
        display: formatTransformedValue(item.metric, item.unit, item.transform)
      }));
      const anySegmentData = panel.segments.some((item) => hasMetricData(item.metric));
      const allZero = data.every((item) => item.value <= 0);
      const isEmpty =
        (!hasMetricData(panel.centerMetric) && !anySegmentData) ||
        Boolean(panel.emptyWhenAllZero && allZero);
      return {
        panel,
        data,
        centerValue: hasMetricData(panel.centerMetric)
          ? panel.centerFormatter === 'duration'
            ? formatDuration(getLatest(panel.centerMetric))
            : formatTransformedValue(panel.centerMetric, panel.centerUnit)
          : '--',
        isEmpty,
        emptyDescription: panel.emptyDescription
      };
    })
  ), [visibleRingPanels, formatTransformedValue, getLatest, getTransformedValue, hasMetricData]);

  const barPanels = useMemo<PreparedBarPanel[]>(() => (
    (config.barPanels || []).map((panel) => {
      const items = panel.items.map((item) => {
        const value = hasMetricData(item.metric) ? Math.max(getLatest(item.metric), 0) : 0;
        const formatted = hasMetricData(item.metric)
          ? formatMetricValue(value, item.unit || metricMap[item.metric]?.unit || 'none')
          : { value: '--', unit: '' };
        return {
          label: item.label,
          value,
          display: `${formatted.value}${formatted.unit}`,
          color: item.color,
          max: 1,
          // 速率/计数类面板(showTrend)透传时序 → 渲染 sparkline;分布类不传 → 保留进度条。
          trend: panel.showTrend ? (metricMap[item.metric]?.viewData ?? []) : undefined
        };
      });
      const max = Math.max(...items.map((item) => item.value), 1);
      const anyData = panel.items.some((item) => hasMetricData(item.metric));
      const allZero = items.every((item) => item.value <= 0);
      const isEmpty = !anyData || Boolean(panel.emptyWhenAllZero && allZero);
      return {
        panel,
        items: items.map((item) => ({ ...item, max })),
        isEmpty,
        emptyDescription: panel.emptyDescription
      };
    })
  ), [config.barPanels, getLatest, hasMetricData, metricMap]);

  const statusPanels = useMemo<PreparedStatusPanel[]>(() => (
    (config.statusPanels || []).map((panel) => ({
      panel,
      items: panel.items.map((item) => {
        if (!hasMetricData(item.metric)) {
          return { label: item.label, state: '--', tone: 'unknown' as const };
        }
        const value = Math.round(getLatest(item.metric));
        const isOk = item.invertTone ? value > 0 : value <= 0;
        const tone = isOk ? ('ok' as const) : ('alarm' as const);
        const mapped = item.enumMap?.[value];
        // Map known enum states directly; otherwise fall back to tone-based wording so
        // a non-boolean reading (e.g. 835) still reads as "告警" rather than a raw number.
        const state = mapped ? mapped.label : tone === 'ok' ? '正常' : '告警';
        return { label: item.label, state, tone };
      })
    }))
  ), [config.statusPanels, getLatest, hasMetricData]);

  const detailPanels = useMemo<PreparedDetailPanel[]>(() => (
    config.details.map((panel) => {
      const rows: PreparedDetailRow[] = panel.rows
        .map((row) => {
          const value = formatField(row);
          // 状态/枚举/时长类不画图(趋势无意义),只展示文本。
          const isTextual = Boolean(row.formatter || row.enumMap);
          // 仅真实可度量的数值型指标才画图;unit 缺省或 'none'(标识符编码/版本号等)一律纯文本。
          const isChartableUnit = Boolean(row.unit) && row.unit !== 'none';
          const series = metricMap[row.metric]?.viewData ?? [];
          const hasSeries = series.length > 0;
          let viz: DetailRowViz = 'none';
          if (
            !row.hideViz
            && value !== '--'
            && !isTextual
            && isChartableUnit
            && hasSeries
            && !isDetailTilesLayout(panel)
          ) {
            // 实时数值统一用 sparkline 呈现趋势(含百分比——趋势比静态"满度"更有意义)。
            viz = 'spark';
          }
          const latest = getLatest(row.metric);
          // 枚举/状态行:取枚举项自带语义色(与 KPI 卡 valueColor 口径一致);无 enumMap/无数据/无匹配则 undefined。
          const statusColor = row.enumMap && hasMetricData(row.metric) ? formatMappedEnum(latest, row.enumMap).color : undefined;
          // sparkline 语义色:取该指标 config.color,使详情行缩略图与 KPI/趋势/异常信号条配色一致。
          const color = config.metrics.find((m) => m.name === row.metric)?.color;
          // barValue 是「满度条」填充百分比,仅对 percent 单位有意义。其他单位(bytes/counts/rate 等)
          // 的原始量级裁到 0–100 会得到误导性的满格条,故非百分比一律给 0。
          const barValue =
            row.unit === 'percent' && Number.isFinite(latest) ? Math.max(0, Math.min(100, latest)) : 0;
          return {
            label: row.label,
            value,
            viz,
            trend: series,
            barValue,
            tone: row.tone ?? 'normal',
            statusColor,
            color
          };
        })
        .filter((row) => row.value !== '--');

      return {
        panel,
        rows,
        hasData: rows.length > 0
      };
    })
  ), [config.details, formatField, metricMap, getLatest, hasMetricData]);

  const collectionStatus = getCollectionStatus(collectionStatusMetric, config.objectFallbackName);
  const activeTimeRange = queryTimeRange ?? resolveCollectionStatusRange(timeValues);
  const collectionStatusTimeline = buildCollectionStatusTimeline(
    collectionStatusMetric?.loadState,
    collectionStatusMetric?.viewData,
    activeTimeRange?.startMs ?? Date.now() - 15 * 60_000,
    activeTimeRange?.endMs ?? Date.now(),
    undefined,
    currentInstanceInterval ? currentInstanceInterval * 1000 : undefined
  );
  const collectionStatusTimelineHint = activeTimeRange
    ? formatCollectionStatusTimelineHint(activeTimeRange.startMs, activeTimeRange.endMs)
    : undefined;
  const pageTitle = displayMode === 'metrics'
    ? `${objectDisplayText} 全量指标`
    : displayMode === 'interfaces'
      ? `${objectDisplayText} 接口视图`
      : config.pageTitle;
  // 标题头 meta-metric chips:有数据则「label: 值」放对象名后,无数据自动跳过(通用能力)。
  const metaMetricChips = (config.metaMetrics || [])
    .filter((m) => hasMetricData(m.metric))
    .map((m) => `${m.label}: ${formatField({ label: m.label, metric: m.metric, unit: m.unit })}`);
  // 与对象展示名仅大小写/分隔符不同的 meta（如 Ping vs ping、TCP vs tcp）视为重复，不再展示。
  const normalizeMetaKey = (value: string) => value.trim().toLowerCase().replace(/[-_\s]+/g, '');
  const objectMetaKey = normalizeMetaKey(objectDisplayText);
  const dedupedConfigMetaItems = (config.metaItems || []).filter(
    (item) => normalizeMetaKey(item) !== objectMetaKey
  );
  const objectMetaItems = [objectDisplayText, ...metaMetricChips, ...dedupedConfigMetaItems, '时区: Asia/Shanghai']
    .filter((item) => config.routeKey !== 'redis' || !/telegraf|database|datasource/i.test(item));

  const onTimeChange = (val: number[], originValue: number | null) => setTimeValues({ timeRange: val, originValue });
  const onXRangeChange = (arr: [Dayjs, Dayjs]) => {
    if (!arr?.[0] || !arr?.[1]) return;
    const start = arr[0].valueOf();
    const end = arr[1].valueOf();
    if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end) return;
    setTimeDefaultValue((prev) => ({ ...prev, rangePickerVaule: arr, selectValue: 0 }));
    setTimeValues({ timeRange: [start, end], originValue: 0 });
  };
  const onInstanceChange = (value: string) => {
    const target = instanceOptions.find((item) => item.value === value);
    const params = new URLSearchParams(searchParams.toString());
    params.set('instance_id', value);
    params.set('instance_name', String(target?.label || normalizedInstanceName || resolvedInstanceName || ''));
    params.set('instance_id_values', encodeInstanceIdValuesParam(
      target?.instanceIdValues?.length
        ? target.instanceIdValues
        : resolveDashboardInstanceIdValues({ instance_id: value }),
    ));
    router.push(`/monitor/view/dashboard/${config.routeKey}?${params.toString()}`);
  };
  const onClusterFilterChange = (cluster: string) => {
    if (cluster === activeCluster) return;
    const first = selectFirstInstanceInCluster(instanceOptions, cluster);
    if (first) onInstanceChange(first.value);
  };
  const onRefresh = () => {
    if (displayMode === 'dashboard') {
      loadMetrics();
    } else {
      setMetricsRefreshSignal((value) => value + 1);
    }
  };

  return {
    loading,
    displayMode,
    setDisplayMode,
    pageTitle,
    timeValues,
    queryTimeRange,
    timeDefaultValue,
    frequence,
    setFrequence,
    metricsRefreshSignal,
    loadTick,
    monitorObjectId,
    monitorObjectName,
    instanceId,
    resolvedInstanceName,
    idValues,
    collectionStatus,
    collectionStatusTimeline,
    collectionStatusTimelineHint,
    objectMetaItems,
    objectFallbackName: config.objectFallbackName,
    instanceSelectValue,
    instanceLoading,
    instanceSelectOptions,
    clusterFilterEnabled,
    clusterFilterValue: activeCluster,
    clusterFilterOptions,
    currentInstanceInterval,
    operatingSystem: currentOperatingSystem,
    currentInstanceLabel: currentInstanceOption?.label || normalizedInstanceName || resolvedInstanceName,
    isDashboardMode,
    summaryCards,
    chartPanels,
    ringPanels,
    barPanels,
    statusPanels,
    detailPanels,
    onTimeChange,
    onRefresh,
    onXRangeChange,
    onInstanceChange,
    onClusterFilterChange,
    routeKey: config.routeKey,
    linkedNodeId: currentInstanceOption?.nodeId || '',
    linkedIp: currentInstanceOption?.ip || '',
    instanceVersion: currentInstanceOption?.version || '',
    instancePort: currentInstanceOption?.port || '',
    metricSeries: metricMap,
    pendingMetricNames,
    refetchMetricNames
  };
}
