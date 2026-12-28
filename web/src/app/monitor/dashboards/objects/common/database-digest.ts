import type { ChartData } from '@/app/monitor/types';

export interface LabeledPoints {
  id: string;
  labels: Record<string, string>;
  points: Array<{ time: number; value: number }>;
}

interface DigestSeries { loadState: string; viewData: ChartData[] }
type Points = LabeledPoints['points'];

export const digestLoad = (
  rowsLength: number,
  series: Array<{ loadState?: string } | undefined>
): 'collected' | 'not_collected' | 'query_failed' => {
  if (rowsLength > 0) return 'collected';
  if (series.some((item) => item?.loadState === 'error')) return 'query_failed';
  return 'not_collected';
};

export const labeledSeries = (
  series: DigestSeries | undefined,
  idOf: (labels: Record<string, string>) => string
): LabeledPoints[] => {
  if (!series || series.loadState !== 'success' || !series.viewData?.length) return [];
  const keys = new Set<string>();
  series.viewData.forEach((point) => {
    Object.keys(point.seriesMetrics || {}).forEach((key) => keys.add(key));
  });
  return Array.from(keys).flatMap((key) => {
    const labels = series.viewData.find((point) => point.seriesMetrics?.[key])?.seriesMetrics?.[key];
    if (!labels) return [];
    const id = idOf(labels).trim();
    if (!id) return [];
    const points = series.viewData.flatMap((point) => {
      const value = point[key];
      return typeof value === 'number' && Number.isFinite(value)
        ? [{ time: Number(point.time), value }]
        : [];
    }).filter((point) => Number.isFinite(point.time));
    if (!points.length) return [];
    return [{ id, labels, points }];
  });
};

/** increase() 序列取窗口终点，单点也表示窗口总量。 */
export const windowTotal = (points: Points): number | null => {
  const sorted = points
    .filter((point) => Number.isFinite(point.time) && Number.isFinite(point.value))
    .sort((left, right) => left.time - right.time);
  return sorted.length ? sorted[sorted.length - 1].value : null;
};

export const roundedCount = (points: Points): number | null => {
  const value = windowTotal(points);
  return value == null ? null : Math.round(value);
};

/** 少于两个有效点时，界面显示数据不足。 */
export const rateTrend = (points: Points, scale = 1): Points => {
  const sorted = [...points]
    .filter((point) => Number.isFinite(point.time) && Number.isFinite(point.value))
    .sort((left, right) => left.time - right.time)
    .map((point) => ({ time: point.time, value: point.value * scale }));
  return sorted.length >= 2 ? sorted : [];
};

const rank = (value: number | null | undefined) => (
  value == null || !Number.isFinite(value) ? Number.NEGATIVE_INFINITY : value
);

export const statementStatistics = <T extends {
  id: string;
  totalTimeMs: number | null;
  calls: number | null;
}>(rows: T[]): Array<T & { timeShare: number | null; avgSeconds: number | null }> => {
  const totalMs = rows.reduce((sum, row) => sum + (row.totalTimeMs && row.totalTimeMs > 0 ? row.totalTimeMs : 0), 0);
  return rows.map((row) => ({
    ...row,
    timeShare: row.totalTimeMs == null ? null : (totalMs > 0 ? Math.max(0, row.totalTimeMs) / totalMs : 0),
    avgSeconds: row.totalTimeMs == null || row.calls == null || row.calls <= 0
      ? null
      : (row.totalTimeMs / 1000) / row.calls
  })).sort((left, right) => (
    rank(right.timeShare) - rank(left.timeShare)
    || rank(right.calls) - rank(left.calls)
    || left.id.localeCompare(right.id)
  )).slice(0, 20);
};

const trimDigits = (value: number, digits: number) => {
  const text = value.toFixed(digits);
  return text.replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1');
};

export const formatTimeShare = (ratio: number | null | undefined) => {
  if (ratio == null || !Number.isFinite(ratio)) return '--';
  return `${trimDigits(Math.max(0, ratio) * 100, 1)}%`;
};

export const formatAverageLatency = (seconds: number | null | undefined) => {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '--';
  if (seconds === 0) return '0 µs';
  if (seconds < 0.001) {
    const micros = seconds * 1e6;
    return `${trimDigits(micros, micros >= 10 ? 0 : 1)} µs`;
  }
  if (seconds < 1) {
    const millis = seconds * 1e3;
    return `${trimDigits(millis, millis >= 10 ? 1 : 2)} ms`;
  }
  return `${trimDigits(seconds, seconds >= 10 ? 1 : 2)} s`;
};

const collectionParam = (value: unknown) => {
  const text = value == null ? '' : String(value).trim();
  return !text || text === '--' ? '' : text;
};

export const collectionConfigPath = (target?: {
  monitorObjectId?: string | number | null;
  instanceId?: string | null;
  instanceName?: string | null;
} | null) => {
  const objectId = collectionParam(target?.monitorObjectId);
  const instanceId = collectionParam(target?.instanceId);
  const instanceName = collectionParam(target?.instanceName);
  const params = new URLSearchParams();
  if (/^\d+$/.test(objectId)) params.set('objId', objectId);
  if (instanceId) params.set('instance_id', instanceId);
  if (instanceName) params.set('instance_name', instanceName);
  const query = params.toString();
  return query ? `/monitor/integration/asset?${query}` : '/monitor/integration/asset';
};
