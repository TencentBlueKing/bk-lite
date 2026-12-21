import type { MetricItem } from '@/app/monitor/types';

export function metricHasViewData(viewData: MetricItem['viewData']): boolean {
  return Array.isArray(viewData) && viewData.length > 0;
}

/**
 * 已经画过曲线时，刷新失败留着原图。
 * 第一次加载失败（还没有点）才显示「加载失败 / 重试」。
 */
export function shouldShowMetricQueryFailure(input: {
  failed: boolean;
  loading: boolean;
  loaded: boolean;
  hasViewData: boolean;
}): boolean {
  if (!input.failed || input.loading) {
    return false;
  }
  if (input.loaded && input.hasViewData) {
    return false;
  }
  return true;
}

/** 过期请求的取消回写不能盖住新一轮。 */
export function shouldRecordCancelledMetric(
  generation: number,
  currentGeneration: number,
): boolean {
  return generation === currentGeneration;
}
