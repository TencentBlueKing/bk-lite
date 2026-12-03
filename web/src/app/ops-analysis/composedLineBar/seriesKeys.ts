import type { LineBarMappingPlan } from '@/app/ops-analysis/utils/lineBarFieldMapping';

/** 和 seriesFromTransform 使用同一套系列键。单值用字段名，不用裸的 value。 */
export const composedDrawSeriesKey = (
  plan: LineBarMappingPlan,
  index: number,
  itemName: string,
): string => {
  if (plan.kind === 'wide') return plan.valueFields[index] || itemName;
  if (plan.kind === 'single' || plan.kind === 'legacy') return plan.valueField || itemName;
  return itemName;
};

export const composedSlotRows = (raw: unknown, slot: 0 | 1): unknown => {
  if (!raw || typeof raw !== 'object' || !('payloads' in raw)) return undefined;
  const payloads = (raw as { payloads?: unknown }).payloads;
  if (!Array.isArray(payloads)) return undefined;
  const payload = payloads[slot];
  if (!payload || typeof payload !== 'object') return undefined;
  if ('failed' in payload && (payload as { failed?: boolean }).failed) return undefined;
  return 'rows' in payload ? (payload as { rows?: unknown }).rows : undefined;
};
