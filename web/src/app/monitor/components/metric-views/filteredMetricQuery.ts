import type { ChartData, MetricItem } from '@/app/monitor/types';
import { acquireMetricRequestSlot } from '@/utils/metricRequestSlot';
import { seriesHasPoints } from './directoryQuery';
import type { FilteredQueryContext, FilteredQueryResult } from './useFilteredMetricRound';

/** 过滤无数据时，已经发出的一张查询最多占路约 5 分钟。 */
export const FILTERED_METRIC_QUERY_HOLD_MS = 5 * 60 * 1000;

/** 占到全站槽之后才发出。大约 5 分钟只从发出那一刻算。 */
export async function withFilteredMetricSlot<T>(
  context: FilteredQueryContext,
  run: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const release = await acquireMetricRequestSlot({
    signal: context.signal,
    holdTimeoutMs: FILTERED_METRIC_QUERY_HOLD_MS,
    onHoldTimeout: context.onHoldTimeout,
  });
  try {
    return await run(context.signal);
  } finally {
    release();
  }
}

/**
 * 有没有数只看查询体里的 values 点对，0 也算。
 * 渲染后的图是 time/value1，不能拿来判断。
 */
export function toFilteredQueryResult(
  queryResult: unknown,
  viewData: ChartData[],
  displayUnit?: string,
  seriesBudget?: MetricItem['seriesBudget'],
): FilteredQueryResult {
  const hasPoints = seriesHasPoints(queryResult);
  return {
    hasPoints,
    payload: hasPoints ? { viewData, displayUnit, seriesBudget } : undefined,
  };
}
