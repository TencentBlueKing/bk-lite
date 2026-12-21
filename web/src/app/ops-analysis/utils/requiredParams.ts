import dayjs from 'dayjs';
import type { FilterBindings, UnifiedFilterDefinition } from '../types/dashBoard';
import type { ParamItem } from '../types/dataSource';
import { parseConditionGroup } from './conditionFilter';
import { validateDateRangeValue } from './dateRange';
import { isPromqlRowList, promqlRequestValue } from './promqlRows';
import { matchFilterDefinitionForParam } from './scanUnifiedFilterParams';

const hasValue = (value: unknown): boolean => {
  if (Array.isArray(value)) return value.some(hasValue);
  if (typeof value === 'string') return value.trim().length > 0;
  if (typeof value === 'number') return Number.isFinite(value);
  return typeof value === 'boolean';
};

const validTimeRange = (value: unknown): boolean => {
  if (typeof value === 'number') return Number.isFinite(value) && value > 0;
  if (!value || typeof value !== 'object') return false;
  if ('selectValue' in value && typeof value.selectValue === 'number' && value.selectValue > 0) {
    return Number.isFinite(value.selectValue);
  }
  if ('mode' in value && value.mode === 'relative' && 'value' in value) {
    return typeof value.value === 'number' && value.value > 0;
  }
  const pair = Array.isArray(value) ? value
    : 'start' in value && 'end' in value ? [value.start, value.end] : [];
  if (pair.length !== 2) return false;
  const [start, end] = pair.map((part: unknown) =>
    typeof part === 'number' ? part : typeof part === 'string' ? Date.parse(part) : NaN);
  return Number.isFinite(start) && Number.isFinite(end) && start < end;
};

export const isValidRequiredParamValue = (param: ParamItem, value: unknown): boolean => {
  if (param.type === 'date' && dayjs.isDayjs(value)) return value.isValid();
  if (param.type === 'timeRange') return validTimeRange(value);
  if (param.type === 'dateRange') {
    return value != null && validateDateRangeValue(Array.isArray(value)
      ? { rangeType: 'custom', startDate: value[0], endDate: value[1] }
      : value).valid;
  }
  if (param.type === 'conditionFilter') {
    const { items } = parseConditionGroup(value);
    return items.length > 0 && items.every((item) =>
      item.field && item.op && (item.op === 'empty' || hasValue(item.value)));
  }
  if (param.name === 'query' && isPromqlRowList(value)) return !!promqlRequestValue(value);
  return hasValue(value);
};

export const missingRequiredParams = (
  catalog: ParamItem[] | undefined,
  params: Record<string, unknown>,
): ParamItem[] => (catalog ?? []).filter((param) =>
  param.required === true && !isValidRequiredParamValue(param, params[param.name]));

export const linkedFilter = (
  param: ParamItem,
  definitions: UnifiedFilterDefinition[],
  bindings?: FilterBindings | null,
) => {
  if (param.filterType !== 'filter') return undefined;
  const match = matchFilterDefinitionForParam(definitions, param);
  return match?.enabled && bindings?.[match.id] !== false ? match : undefined;
};

export const requiredParamsMessage = (
  missing: ParamItem[],
  t: (id: string, fallback?: string, values?: { label: string }) => string,
  definitions: UnifiedFilterDefinition[] = [],
  bindings?: FilterBindings | null,
): string => {
  const local: string[] = [];
  const global: string[] = [];
  for (const param of missing) {
    const filter = linkedFilter(param, definitions, bindings);
    if (filter) global.push(filter.name || param.alias_name || param.name);
    else local.push(param.alias_name || param.name);
  }
  return [
    local.length && t('dataSource.missingRequiredParams', '请补充必填参数：{label}', { label: local.join('、') }),
    global.length && t('dashboard.filterLinkedRequired', '请选择{label}', { label: global.join('、') }),
  ].filter(Boolean).join(' ');
};
