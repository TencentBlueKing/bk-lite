import { SITE_METRIC_REQUEST_SLOT_LIMIT } from '@/app/monitor/utils/metricRequestSlot';

export const MAX_CONCURRENT_METRIC_REQUESTS = SITE_METRIC_REQUEST_SLOT_LIMIT;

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

export function canEnterMetricRequestSlot(
  slots: Map<number, AbortController>,
  limit = MAX_CONCURRENT_METRIC_REQUESTS,
): boolean {
  return slots.size < limit;
}

interface ExecuteMetricViewRequestInput<T> {
  slots: Map<number, AbortController>;
  metricId: number;
  controller: AbortController;
  post: () => Promise<T>;
  handleResponse?: (response: T) => void | Promise<void>;
  onCancelled?: () => void;
  onFailed?: () => void;
  onCurrentSettled?: () => void;
}

function isDiscardedMetricQueryError(error: unknown): boolean {
  const name = errorName(error);
  if (name === 'AbortError' || name === 'CanceledError' || name === 'CancelledError') {
    return true;
  }
  if (error && typeof error === 'object' && 'code' in error) {
    return (error as { code?: unknown }).code === 'ERR_CANCELED';
  }
  return false;
}

function errorName(error: unknown): string {
  if (error && typeof error === 'object' && 'name' in error) {
    return String((error as { name: unknown }).name);
  }
  return '';
}

export async function executeMetricViewRequest<T>(
  input: ExecuteMetricViewRequestInput<T>,
): Promise<void> {
  occupyMetricRequestSlot(input.slots, input.metricId, input.controller);
  try {
    const response = await input.post();
    if (!isCurrentMetricRequestSlot(input.slots, input.metricId, input.controller)) {
      return;
    }
    await input.handleResponse?.(response);
  } catch (error: unknown) {
    if (isDiscardedMetricQueryError(error)) {
      input.onCancelled?.();
    } else {
      input.onFailed?.();
    }
  } finally {
    if (releaseMetricRequestSlotIfCurrent(input.slots, input.metricId, input.controller)) {
      input.onCurrentSettled?.();
    }
  }
}
