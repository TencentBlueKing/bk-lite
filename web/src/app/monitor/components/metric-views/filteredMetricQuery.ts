import type { ChartData, MetricItem } from '@/app/monitor/types';
import {
  FILTERED_METRIC_QUERY_HOLD_MS,
  acquireMetricRequestSlot,
} from '@/app/monitor/utils/metricRequestSlot';
import { seriesHasPoints } from './directoryQuery';
import type { FilteredQueryContext, FilteredQueryResult } from './useFilteredMetricRound';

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

export function toFilteredQueryResult(
  viewData: ChartData[],
  displayUnit?: string,
  seriesBudget?: MetricItem['seriesBudget'],
): FilteredQueryResult {
  const hasPoints = seriesHasPoints(viewData);
  return {
    hasPoints,
    payload: hasPoints ? { viewData, displayUnit, seriesBudget } : undefined,
  };
}
