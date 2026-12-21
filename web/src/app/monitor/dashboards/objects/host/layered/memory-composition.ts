import type { ChartData } from '@/app/monitor/types';
import { numericValue, primaryChartSeries } from './readings';

export const MEMORY_COMPOSITION_KEYS = ['mem_used', 'mem_cached', 'mem_buffered', 'mem_shared'] as const;

export type MemoryCompositionKey = (typeof MEMORY_COMPOSITION_KEYS)[number];

const MEMORY_COMPOSITION_LABEL: Record<MemoryCompositionKey, 'used' | 'cached' | 'buffered' | 'shared'> = {
  mem_used: 'used',
  mem_cached: 'cached',
  mem_buffered: 'buffered',
  mem_shared: 'shared'
};

export interface MemoryCompositionSources {
  memTotal?: ChartData[];
  memFree?: ChartData[];
  memCached?: ChartData[];
  memBuffered?: ChartData[];
  memShared?: ChartData[];
  /** 没有页缓存、缓冲、共享时，used 段用这条序列。有分解时忽略。 */
  memUsed?: ChartData[];
  /**
   * 可用内存可以随其它序列一起传入。构成不读它，也不用总量减它来顶 used。
   */
  memAvailable?: ChartData[];
}

export interface MemoryCompositionSegment {
  key: MemoryCompositionKey;
  label: 'used' | 'cached' | 'buffered' | 'shared';
  data: ChartData[];
}

const indexPoints = (points: ChartData[] | undefined) => {
  const indexed = new Map<number, number>();
  primaryChartSeries(points).forEach((point) => {
    const time = Number(point.time);
    const value = numericValue(point);
    if (!Number.isFinite(time) || value == null) return;
    indexed.set(time, value);
  });
  return indexed;
};

const toSeries = (indexed: Map<number, number>): ChartData[] => (
  [...indexed.entries()]
    .sort((left, right) => left[0] - right[0])
    .map(([time, value]) => ({ time, value1: value }))
);

const hasPositive = (points: ChartData[]) => points.some((point) => {
  const value = numericValue(point);
  return value != null && value > 0;
});

/**
 * 内存构成：used / cached / buffered / shared。
 * 有分解时 used = max(0, 总量 − 空闲 − 页缓存 − 缓冲)，同一时间点对齐，对不齐丢掉。
 * 不使用采集 mem_used，也不用总量减可用。页缓存已含共享时，图上 cached 再减去 shared，且不为负。
 * 没有分解时只保留采集 mem_used 作为 used，不补另外三段。
 */
export const composeMemorySegments = (
  sources: MemoryCompositionSources
): MemoryCompositionSegment[] => {
  const total = indexPoints(sources.memTotal);
  const free = indexPoints(sources.memFree);
  const cached = indexPoints(sources.memCached);
  const buffered = indexPoints(sources.memBuffered);
  const shared = indexPoints(sources.memShared);
  const hasDecomposition = cached.size > 0 || buffered.size > 0 || shared.size > 0;
  const used = new Map<number, number>();

  if (hasDecomposition) {
    if (total.size > 0 && free.size > 0 && cached.size > 0) {
      const bufferedPresent = buffered.size > 0;
      total.forEach((totalValue, time) => {
        const freeValue = free.get(time);
        const cachedValue = cached.get(time);
        if (freeValue == null || cachedValue == null) return;
        const bufferedValue = buffered.get(time);
        if (bufferedPresent && bufferedValue == null) return;
        const occupied = totalValue - freeValue - cachedValue - (bufferedValue ?? 0);
        used.set(time, occupied > 0 ? occupied : 0);
      });
    }
  } else {
    indexPoints(sources.memUsed).forEach((value, time) => {
      used.set(time, value > 0 ? value : 0);
    });
  }

  const chartCached = new Map<number, number>();
  cached.forEach((cachedValue, time) => {
    const sharedValue = shared.get(time);
    const shown = sharedValue != null && cachedValue >= sharedValue
      ? cachedValue - sharedValue
      : cachedValue;
    chartCached.set(time, shown > 0 ? shown : 0);
  });

  const raw: Record<MemoryCompositionKey, ChartData[]> = {
    mem_used: toSeries(used),
    mem_cached: toSeries(chartCached),
    mem_buffered: toSeries(buffered),
    mem_shared: toSeries(shared)
  };

  return MEMORY_COMPOSITION_KEYS.flatMap((key) => {
    const data = raw[key];
    if (!hasPositive(data)) return [];
    return [{ key, label: MEMORY_COMPOSITION_LABEL[key], data }];
  });
};
