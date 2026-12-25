import type { ChartData } from '@/app/monitor/types';
import { mergeChartSeries } from '../../shared/utils/chart-data';
import { latestNumber, primaryChartSeries } from '../host/layered/readings';
import type { MetricSeries } from './simple-dashboard-core';

type Series = Pick<MetricSeries, 'loadState' | 'viewData'>;
type MetricMap = Record<string, Series | undefined>;
interface NamedMetric { name: string; label: string }

const timeSeconds = (time: number) => (time > 1e11 ? time / 1000 : time);

export const layeredPoints = (metricMap: MetricMap, name: string): ChartData[] => (
  primaryChartSeries(metricMap[name]?.loadState === 'success' ? metricMap[name]?.viewData : [])
    .map((point) => ({ time: timeSeconds(Number(point.time)), value1: point.value1 }))
);

export const layeredLatest = (metricMap: MetricMap, name: string) => latestNumber(metricMap[name]);

export const layeredMerged = (metricMap: MetricMap, items: ReadonlyArray<NamedMetric>, count = false) => (
  mergeChartSeries(items.flatMap((item) => {
    const points = layeredPoints(metricMap, item.name);
    if (!points.length) return [];
    const data = count ? points.map((point) => ({
      ...point,
      value1: typeof point.value1 === 'number' ? Math.max(0, point.value1) : 0
    })) : points;
    return [{ key: item.name, label: item.label, data }];
  }))
);

export const windowCount = (points: ChartData[]): number | null => {
  if (!points.length) return null;
  return points.reduce((sum, point) => {
    const value = point.value1;
    return typeof value === 'number' && Number.isFinite(value) ? sum + Math.max(0, value) : sum;
  }, 0);
};

/** 保留数字字符串和 0，忽略空字符串和非有限值。 */
export const finiteValue = (raw: unknown): number | null => {
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  if (typeof raw === 'string' && raw.trim() !== '') {
    const parsed = Number(raw);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
};

export const firstValueNumber = (point: ChartData | undefined): number | null => {
  if (!point) return null;
  let bestIndex = Number.POSITIVE_INFINITY;
  let best: number | null = null;
  Object.entries(point).forEach(([key, raw]) => {
    if (!/^value\d+$/.test(key)) return;
    const value = finiteValue(raw);
    if (value == null) return;
    const index = Number(key.slice(5));
    if (best == null || index < bestIndex) {
      bestIndex = index;
      best = value;
    }
  });
  return best;
};
