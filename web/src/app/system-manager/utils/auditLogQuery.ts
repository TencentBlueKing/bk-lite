export const AUDIT_LOG_DEFAULT_RANGE_MINUTES = 7 * 24 * 60;

export interface TimeSelectorHandle {
  getValue?: () => number[] | null;
}

export function freshAuditLogDefaultRange(): number[] {
  const end = Date.now();
  return [end - AUDIT_LOG_DEFAULT_RANGE_MINUTES * 60 * 1000, end];
}

export function resolveAuditLogTimeRange(
  value: number[] | null | undefined,
  fallback: number[],
): number[] {
  if (Array.isArray(value) && value.length === 2 && value[0] && value[1]) {
    return [value[0], value[1]];
  }
  if (Array.isArray(value) && value.length === 0) {
    return [];
  }
  return fallback;
}

export function isAuditLogFilterableValue(value: unknown): boolean {
  if (value == null) {
    return false;
  }
  const text = String(value).trim();
  return Boolean(text) && text !== '--' && text !== 'unrecorded';
}

export function isAuditLogFilterApplied(value: unknown): boolean {
  if (value == null) {
    return false;
  }
  return String(value).trim() !== '';
}

export function countAppliedMoreFilters<T extends object>(
  filters: T,
  keys: Array<keyof T>,
): number {
  return keys.filter((key) => isAuditLogFilterApplied(filters[key])).length;
}
