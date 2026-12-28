/** 控制当前页面内的刷新与单指标请求归属。全站并发计数由请求层维护。 */
export function shouldSkipPeriodicRefresh(inFlight: boolean): boolean {
  return (typeof document !== 'undefined' && document.hidden) || inFlight;
}

export function occupyMetricRequestSlot(
  slots: Map<number, AbortController>,
  metricId: number,
  controller: AbortController,
): void {
  slots.set(metricId, controller);
}

export function isCurrentMetricRequestSlot(
  slots: Map<number, AbortController>,
  metricId: number,
  controller: AbortController,
): boolean {
  return slots.get(metricId) === controller;
}

export function releaseMetricRequestSlotIfCurrent(
  slots: Map<number, AbortController>,
  metricId: number,
  controller: AbortController,
): boolean {
  if (!isCurrentMetricRequestSlot(slots, metricId, controller)) {
    return false;
  }
  slots.delete(metricId);
  return true;
}
