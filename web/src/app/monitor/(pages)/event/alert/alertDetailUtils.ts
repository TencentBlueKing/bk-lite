import type { ChartData, GapInterval } from '@/app/monitor/types';
import { attachGapIntervals } from '@/app/monitor/utils/gapIntervals';
import { buildMonitorStrategyDetailUrl } from '@/app/monitor/utils/policyRouteUtils';

export type AlertSnapshotPoint = [number, string];

export const alertConditionTabLabel = (ref: string, metricName?: string | null): string => {
  const name = String(metricName || '').trim();
  const identity = String(ref || '').trim();
  return name ? `${identity} ${name}`.trim() : identity;
};

interface AlertSnapshot {
  type?: string;
  event_time?: string;
  snapshot_time?: string;
  current_value?: number | null;
  baseline_value?: number | null;
  compared_value?: number | null;
  result_unit?: string;
  raw_data?: {
    values?: AlertSnapshotPoint[];
    series?: Record<string, { values?: AlertSnapshotPoint[] }>;
  } | Record<string, never>;
}

export interface AlertSnapshotOverlay {
  currentValue?: number | null;
  baselineValue?: number | null;
  comparedValue?: number | null;
}

export interface AlertConditionChart {
  ref: string;
  label: string;
  unit: string;
  threshold: Array<{ level: string; method: string; value: number | null }>;
  data: ChartData[];
  overlay?: AlertSnapshotOverlay;
}

export interface AlertTriggerPoint {
  time: number;
  value: string;
}

export interface AlertSnapshotChartModel {
  values: AlertSnapshotPoint[];
  dataValues: AlertSnapshotPoint[];
  gapIntervals: GapInterval[];
  xAxisDomain: [number, number] | null;
  noDataTimes: number[];
  overlay?: AlertSnapshotOverlay;
  triggerPoints: AlertTriggerPoint[];
}

const hasRawData = (rawData: AlertSnapshot['raw_data']): boolean =>
  !!rawData && Object.keys(rawData).length > 0;

const toUnixSeconds = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value > 1e12 ? Math.floor(value / 1000) : value;
  }
  if (typeof value !== 'string' || !value.trim()) {
    return null;
  }
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed)) {
    return null;
  }
  return Math.floor(parsed / 1000);
};

const toEventUnixSeconds = (value: unknown): number | null => {
  if (typeof value === 'string' && value.includes(' ') && !value.includes('T')) {
    return toUnixSeconds(value.replace(' ', 'T'));
  }
  return toUnixSeconds(value);
};

const ALERT_OPERATION_ACTIONS = new Set([
  'claimed',
  'assigned',
  'reassigned',
  'closed'
]);

export interface AlertOperationMarker {
  time: number;
  label: string;
}

const ALERT_GAP_FIRST_STAGE_SECONDS = 30 * 60;
const ALERT_GAP_SECOND_STAGE_SECONDS = 24 * 60 * 60;
const ALERT_GAP_TEN_MINUTES = 600;
const ALERT_GAP_ONE_HOUR = 3600;

export const buildAlertGapIntervalThreshold = (startedAt: unknown) => {
  const start = toEventUnixSeconds(startedAt);
  if (start == null) {
    return undefined;
  }
  return (_previousTime: number, nextTime: number, medianInterval: number) => {
    const medianThreshold = medianInterval * 2;
    const duration = nextTime - start;
    if (duration < ALERT_GAP_FIRST_STAGE_SECONDS) {
      return medianThreshold;
    }
    const bucket =
      duration < ALERT_GAP_SECOND_STAGE_SECONDS
        ? ALERT_GAP_TEN_MINUTES
        : ALERT_GAP_ONE_HOUR;
    return Math.max(medianThreshold, bucket * 2);
  };
};

export const collectAlertOperationMarkers = (
  events: ReadonlyArray<object> = [],
  actionMap: Record<string, string> = {}
): AlertOperationMarker[] => {
  const markers: AlertOperationMarker[] = [];
  events.forEach((event) => {
    const item = event as { action?: unknown; event_time?: unknown };
    const action = String(item.action || '');
    if (!ALERT_OPERATION_ACTIONS.has(action)) {
      return;
    }
    const time = toEventUnixSeconds(item.event_time);
    if (time == null) {
      return;
    }
    markers.push({
      time,
      label: actionMap[action] || action
    });
  });
  return markers.sort((left, right) => left.time - right.time);
};

export const expandAlertChartXAxisDomain = (
  domain: [number, number] | null | undefined,
  markers: Array<{ time: number }> = []
): [number, number] | null => {
  const markerTimes = markers
    .map((marker) => marker.time)
    .filter((time) => Number.isFinite(time));
  if (!domain) {
    if (!markerTimes.length) {
      return null;
    }
    return [Math.min(...markerTimes), Math.max(...markerTimes)];
  }
  if (!markerTimes.length) {
    return domain;
  }
  return [
    Math.min(domain[0], ...markerTimes),
    Math.max(domain[1], ...markerTimes)
  ];
};

export const resolveAlertChartXAxisDomain = (
  data: Array<{ time?: number }> = [],
  domain: [number, number] | null | undefined,
  markers: AlertOperationMarker[] = [],
  alwaysPassDomain = false
): [number, number] | undefined => {
  if (!markers.length) {
    return alwaysPassDomain ? domain || undefined : undefined;
  }
  const dataTimes = data
    .map((item) => item.time)
    .filter((time): time is number => typeof time === 'number' && Number.isFinite(time));
  const base =
    domain ||
    (dataTimes.length
      ? ([Math.min(...dataTimes), Math.max(...dataTimes)] as [number, number])
      : null);
  const expanded = expandAlertChartXAxisDomain(base, markers);
  if (!expanded) {
    return alwaysPassDomain ? domain || undefined : undefined;
  }
  if (alwaysPassDomain) {
    return expanded;
  }
  if (!base || expanded[0] < base[0] || expanded[1] > base[1]) {
    return expanded;
  }
  return undefined;
};

const readPointList = (values: AlertSnapshotPoint[] | undefined): AlertSnapshotPoint[] => {
  const points: AlertSnapshotPoint[] = [];
  (values || []).forEach((point) => {
    if (!Array.isArray(point) || point.length < 2) return;
    const timestamp = toUnixSeconds(Number(point[0]));
    if (timestamp == null) return;
    points.push([timestamp, String(point[1])]);
  });
  return points;
};

const snapshotSeries = (
  snapshot: AlertSnapshot
): Record<string, { values?: AlertSnapshotPoint[] }> | undefined => {
  const raw = snapshot.raw_data;
  if (!raw || !('series' in raw) || !raw.series || Array.isArray(raw.series)) {
    return undefined;
  }
  return raw.series;
};

export const listAlertSnapshotSeriesRefs = (
  snapshots: AlertSnapshot[] = []
): string[] => {
  const refs: string[] = [];
  snapshots.forEach((snapshot) => {
    const series = snapshotSeries(snapshot);
    if (!series) return;
    Object.keys(series).forEach((ref) => {
      if (!refs.includes(ref)) refs.push(ref);
    });
  });
  return refs;
};

const readSnapshotPoints = (
  snapshot: AlertSnapshot,
  seriesRef?: string
): AlertSnapshotPoint[] => {
  if (!hasRawData(snapshot.raw_data)) {
    return [];
  }
  const series = snapshotSeries(snapshot);
  if (seriesRef) {
    return readPointList(series?.[seriesRef]?.values);
  }
  const raw = snapshot.raw_data;
  if (raw && 'values' in raw && Array.isArray(raw.values) && raw.values.length) {
    return readPointList(raw.values);
  }
  const first = series ? Object.values(series)[0] : undefined;
  return readPointList(first?.values);
};

const buildNoDataGapIntervals = (
  noDataTimes: number[],
  valueTimes: number[]
): GapInterval[] => {
  const uniqueNoDataTimes = [...new Set(noDataTimes)]
    .filter((time) => Number.isFinite(time))
    .sort((left, right) => left - right);
  if (!uniqueNoDataTimes.length) {
    return [];
  }

  const uniqueValueTimes = [...new Set(valueTimes)]
    .filter((time) => Number.isFinite(time))
    .sort((left, right) => left - right);
  const clusters: number[][] = [[uniqueNoDataTimes[0]]];

  uniqueNoDataTimes.slice(1).forEach((time) => {
    const cluster = clusters[clusters.length - 1];
    const lastTime = cluster[cluster.length - 1];
    const hasValueBetween = uniqueValueTimes.some(
      (valueTime) => valueTime > lastTime && valueTime < time
    );
    if (hasValueBetween) {
      clusters.push([time]);
      return;
    }
    cluster.push(time);
  });

  return clusters.map((cluster) => {
    const firstNoData = cluster[0];
    const lastNoData = cluster[cluster.length - 1];
    const lastValueBefore = [...uniqueValueTimes]
      .reverse()
      .find((time) => time <= firstNoData);
    const firstValueAfter = uniqueValueTimes.find((time) => time > lastNoData);
    // 最后一个真实点之后已经没有新采样，空窗接到该点；不把最后一个 Y 值水平拖进空窗。
    const start = lastValueBefore ?? firstNoData;
    const end = uniqueValueTimes.includes(lastNoData)
      ? lastNoData
      : (firstValueAfter ?? lastNoData);
    return {
      start,
      end,
      duration: end - start,
      align: 'exact' as const
    };
  });
};

// 只有 type === event 的扫描是触发点。时间优先用 event_time，高度用该窗口最后一个采样。
const collectAlertTriggerPoints = (
  snapshots: AlertSnapshot[],
  options?: { alertType?: string; seriesRef?: string }
): AlertTriggerPoint[] => {
  if (options?.alertType === 'no_data') {
    return [];
  }
  const byTime = new Map<number, string>();
  snapshots.forEach((snapshot) => {
    if (snapshot.type !== 'event') return;
    const samples = readSnapshotPoints(snapshot, options?.seriesRef);
    if (!samples.length) return;
    const last = samples[samples.length - 1];
    const eventTime = toUnixSeconds(snapshot.event_time);
    const time = eventTime ?? last[0];
    if (!Number.isFinite(time)) return;
    byTime.set(time, last[1]);
  });
  return [...byTime.entries()].map(([time, value]) => ({ time, value }));
};

export const buildAlertSnapshotChartModel = (
  snapshots: AlertSnapshot[] = [],
  options?: { alertType?: string; seriesRef?: string }
): AlertSnapshotChartModel => {
  const isNoDataAlert = options?.alertType === 'no_data';
  const preAlertPoints = new Map<number, string>();
  const otherPoints = new Map<number, string>();
  const noDataTimes: number[] = [];

  snapshots.forEach((snapshot) => {
    if (snapshot.type === 'no_data') {
      const snapshotTime = toUnixSeconds(
        snapshot.snapshot_time || snapshot.event_time
      );
      if (snapshotTime != null) {
        noDataTimes.push(snapshotTime);
      }
      return;
    }

    const target = snapshot.type === 'pre_alert' ? preAlertPoints : otherPoints;
    const points = readSnapshotPoints(snapshot, options?.seriesRef);
    points.forEach(([timestamp, value]) => {
      target.set(timestamp, value);
    });
    // 阈值告警详情跟扫描时间轴：汇聚窗口的 values 时间戳可能不再前进，
    // 但 event_time 仍表示这一轮评估仍在触发。无数据告警不走这条路径。
    if (!isNoDataAlert && points.length) {
      const scanTime = toUnixSeconds(
        snapshot.event_time || snapshot.snapshot_time
      );
      if (scanTime != null) {
        target.set(scanTime, points[points.length - 1][1]);
      }
    }
  });

  const lastNoDataTime = noDataTimes.length ? Math.max(...noDataTimes) : null;
  const dataPoints = new Map<number, string>(preAlertPoints);
  otherPoints.forEach((value, timestamp) => {
    if (isNoDataAlert && lastNoDataTime != null && timestamp < lastNoDataTime) {
      return;
    }
    dataPoints.set(timestamp, value);
  });

  const uniqueNoDataTimes = [...new Set(noDataTimes)]
    .filter((time) => Number.isFinite(time))
    .sort((left, right) => left - right);
  const dataValues = [...dataPoints.entries()]
    .sort((left, right) => left[0] - right[0])
    .map(([timestamp, value]) => [timestamp, value] as AlertSnapshotPoint);
  const gapIntervals = isNoDataAlert
    ? buildNoDataGapIntervals(
      uniqueNoDataTimes,
      dataValues.map(([timestamp]) => timestamp)
    )
    : [];
  const domainTimes = isNoDataAlert
    ? [...dataPoints.keys(), ...uniqueNoDataTimes]
    : [...dataPoints.keys()];
  const xAxisDomain = domainTimes.length
    ? ([Math.min(...domainTimes), Math.max(...domainTimes)] as [number, number])
    : null;

  const overlay = [...snapshots]
    .reverse()
    .map((snapshot) => ({
      currentValue: snapshot.current_value,
      baselineValue: snapshot.baseline_value,
      comparedValue: snapshot.compared_value
    }))
    .find(
      (item) =>
        item.currentValue != null ||
        item.baselineValue != null ||
        item.comparedValue != null
    );

  return {
    values: dataValues,
    dataValues,
    gapIntervals,
    xAxisDomain,
    noDataTimes: isNoDataAlert ? uniqueNoDataTimes : [],
    overlay,
    triggerPoints: collectAlertTriggerPoints(snapshots, options)
  };
};

export const buildAlertSnapshotChartValues = (
  snapshots: AlertSnapshot[] = []
): AlertSnapshotPoint[] => buildAlertSnapshotChartModel(snapshots).dataValues;

const hasPlotValueKey = (item: ChartData): boolean =>
  Object.keys(item).some((key) => /^value\d+$/.test(key));

const hasFinitePlotValue = (item: ChartData): boolean =>
  Object.keys(item).some(
    (key) =>
      /^value\d+$/.test(key) &&
      typeof item[key] === 'number' &&
      Number.isFinite(item[key] as number)
  );

const ensureAlertSnapshotPlotSeries = (data: ChartData[]): ChartData[] => {
  if (!data.length || data.some(hasPlotValueKey)) {
    return data;
  }
  // 纯无数据快照没有 Y 值。Recharts 的 ReferenceArea 需要同轴 Area 才能画出空窗。
  return data.map((item) => ({
    ...item,
    value1: null,
  }));
};

export const decorateAlertSnapshotChartData = (
  chartData: ChartData[],
  gapIntervals: GapInterval[],
  xAxisDomain: [number, number] | null,
  noDataTimes: number[] = []
): ChartData[] => {
  let data = chartData;
  const times = new Set(data.map((item) => item.time));
  const extras: ChartData[] = [];
  const uniqueNoDataTimes = [...new Set(noDataTimes)]
    .filter((time) => Number.isFinite(time))
    .sort((left, right) => left - right);
  const noDataTimeSet = new Set(uniqueNoDataTimes);

  if (xAxisDomain) {
    if (!times.has(xAxisDomain[0])) {
      extras.push({ time: xAxisDomain[0] });
      times.add(xAxisDomain[0]);
    }
    if (xAxisDomain[1] !== xAxisDomain[0] && !times.has(xAxisDomain[1])) {
      extras.push({ time: xAxisDomain[1] });
      times.add(xAxisDomain[1]);
    }
  }

  uniqueNoDataTimes.forEach((time) => {
    if (times.has(time)) {
      return;
    }
    extras.push({
      time,
      value1: null,
      noDataSnapshot: true,
    });
    times.add(time);
  });

  gapIntervals.forEach((gap) => {
    if (!(gap.end > gap.start)) {
      return;
    }
    const hasInteriorNoData = uniqueNoDataTimes.some(
      (time) => time > gap.start && time < gap.end
    );
    if (hasInteriorNoData) {
      return;
    }
    const hasLeftValue = data.some(
      (item) => item.time <= gap.start && hasFinitePlotValue(item)
    );
    const hasRightValue = data.some(
      (item) => item.time >= gap.end && hasFinitePlotValue(item)
    );
    if (!(hasLeftValue && hasRightValue)) {
      return;
    }
    const mid = (gap.start + gap.end) / 2;
    if (!times.has(mid)) {
      extras.push({ time: mid, value1: null });
      times.add(mid);
    }
  });

  if (extras.length) {
    data = [...data, ...extras].sort((left, right) => left.time - right.time);
  }

  data = data.map((item) => {
    if (!noDataTimeSet.has(item.time) || hasFinitePlotValue(item)) {
      return item;
    }
    return {
      ...item,
      value1: hasPlotValueKey(item) ? item.value1 ?? null : null,
      noDataSnapshot: true,
    };
  });

  if (!gapIntervals.length) {
    return ensureAlertSnapshotPlotSeries(data);
  }

  return ensureAlertSnapshotPlotSeries(attachGapIntervals(data, gapIntervals));
};

export interface AlertDetailMetricQuery {
  id: number;
  monitor_object_id?: string | number;
}

const isUsableObjectId = (value: unknown): value is string | number => {
  if (typeof value === 'number') {
    return Number.isFinite(value) && value > 0;
  }
  if (typeof value !== 'string') {
    return false;
  }
  const trimmed = value.trim();
  return Boolean(trimmed) && trimmed !== 'all';
};

const resolveAlertDetailMetricId = (alert: Record<string, any>): number | undefined => {
  const queryCondition = alert.policy?.query_condition;
  if (queryCondition?.type !== 'metric' || queryCondition.metric_id == null) {
    return undefined;
  }
  const metricId = Number(queryCondition.metric_id);
  if (!Number.isFinite(metricId) || metricId <= 0) {
    return undefined;
  }
  return metricId;
};

/**
 * 告警详情只查这一条指标定义。对象 ID 必须来自告警策略，不得复用左侧树的「全部」。
 */
export const buildAlertDetailMetricQuery = (
  alert: Record<string, any>
): AlertDetailMetricQuery | null => {
  const metricId = resolveAlertDetailMetricId(alert);
  const objectId = alert.policy?.monitor_object;
  if (metricId == null || !isUsableObjectId(objectId)) {
    return null;
  }
  return { id: metricId, monitor_object_id: objectId };
};

export const resolveAlertDetailMetric = (
  alert: Record<string, any>,
  metricInfo: Record<string, any> = {}
): Record<string, any> => {
  const queryCondition = alert.policy?.query_condition;
  const displayUnit =
    alert.policy?.calculation_unit || alert.policy?.metric_unit || metricInfo.unit;

  if (queryCondition?.type === 'formula') {
    const resultName = queryCondition.result_name || metricInfo.display_name || metricInfo.name || '--';
    return {
      ...metricInfo,
      name: metricInfo.name || resultName,
      display_name: resultName,
      unit: displayUnit || ''
    };
  }

  return {
    ...metricInfo,
    unit: displayUnit || ''
  };
};

export const resolveAlertDetailChartUnit = (
  alert: Record<string, any>,
  responseUnit: string | null | undefined
): string =>
  responseUnit ||
  alert.policy?.threshold_unit ||
  alert.policy?.calculation_unit ||
  alert.policy?.metric_unit ||
  alert.metric?.unit ||
  '';

export const resolveAlertConditionChartUnit = (
  query?: {
    calculation_unit?: string | null;
    threshold_unit?: string | null;
    metric_unit?: string | null;
  } | null,
  catalogUnit?: string | null
): string =>
  query?.calculation_unit ||
  query?.threshold_unit ||
  catalogUnit ||
  query?.metric_unit ||
  '';

export const listAlertConditionCatalogMetricIds = (
  queries: Array<{
    metric_id?: number | null;
    calculation_unit?: string | null;
    threshold_unit?: string | null;
  }> = []
): number[] => {
  const ids: number[] = [];
  queries.forEach((query) => {
    if (query.calculation_unit || query.threshold_unit) return;
    const metricId = Number(query.metric_id);
    if (!Number.isFinite(metricId) || metricId <= 0 || ids.includes(metricId)) return;
    ids.push(metricId);
  });
  return ids;
};

export const formatAlertDetailOverlayValue = (
  value: number | null | undefined
): string => {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return '—';
  }
  return value.toFixed(2).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
};

export const formatAlertChartHeading = (
  name: string | null | undefined,
  unitLabel: string | null | undefined
): string => {
  const title = name == null ? '' : String(name);
  const unit = String(unitLabel || '').trim();
  return unit ? `${title}（${unit}）` : title;
};

export const markAlertChartTriggers = (
  chartData: ChartData[],
  triggerPoints: AlertTriggerPoint[] = []
): ChartData[] => {
  if (!chartData.length || !triggerPoints.length) {
    return chartData;
  }
  const times = new Set(triggerPoints.map((point) => point.time));
  return chartData.map((item) =>
    times.has(item.time) ? { ...item, trigger: true } : item
  );
};

export const buildAlertPolicyNameUrl = (input: {
  policy?: {
    id?: string | number | null;
    name?: string | null;
    monitor_object?: string | number | null;
    policy_group?: {
      id?: string | number | null;
      rule_id?: string | number | null;
    } | null;
  } | null;
  monitorName?: string | null;
}): string | null => {
  const policy = input.policy;
  if (
    policy?.id == null ||
    policy.id === '' ||
    policy.monitor_object == null ||
    policy.monitor_object === ''
  ) {
    return null;
  }
  const monitorName = input.monitorName || '';
  const group = policy.policy_group;
  if (group?.id != null && group.id !== '') {
    if (group.rule_id != null && group.rule_id !== '') {
      return buildMonitorStrategyDetailUrl('groupRule', {
        monitorObjId: policy.monitor_object,
        monitorName,
        id: policy.id,
        name: policy.name || '',
        groupId: group.id,
        ruleId: group.rule_id
      });
    }
    return `/monitor/event/policy-group?${new URLSearchParams({
      objId: String(policy.monitor_object),
      groupId: String(group.id)
    }).toString()}`;
  }
  return buildMonitorStrategyDetailUrl('edit', {
    monitorObjId: policy.monitor_object,
    monitorName,
    id: policy.id,
    name: policy.name || ''
  });
};
