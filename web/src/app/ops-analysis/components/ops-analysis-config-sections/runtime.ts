import { formatUnit } from '@/app/ops-analysis/utils/unitFormat';
import { applyValueMapping } from '@/app/ops-analysis/utils/valueMapping';
import type { ThresholdColorConfig, ValueMapping } from './types';

export { formatUnit, applyValueMapping };
export { getUnitCategories } from '@/app/ops-analysis/utils/unitFormat';

export const DEFAULT_THRESHOLD_COLORS: ThresholdColorConfig[] = [
  { color: '#dc2626', value: '70' },
  { color: '#d97706', value: '30' },
  { color: '#2563eb', value: '0' },
];

export const THRESHOLD_COLOR_PRESETS: Record<string, ThresholdColorConfig[]> = {
  default: DEFAULT_THRESHOLD_COLORS,
  traffic: [
    { color: '#ff4d4f', value: '80' },
    { color: '#faad14', value: '50' },
    { color: '#52c41a', value: '0' },
  ],
  temperature: [
    { color: '#ff7a45', value: '60' },
    { color: '#ffa940', value: '40' },
    { color: '#13c2c2', value: '0' },
  ],
};

export const initThresholdColors = (
  colors: ThresholdColorConfig[] | undefined | null,
): ThresholdColorConfig[] => {
  if (colors && Array.isArray(colors)) {
    return [...colors].sort(
      (left, right) => parseFloat(right.value) - parseFloat(left.value),
    );
  }

  return DEFAULT_THRESHOLD_COLORS;
};

export const getColorByThreshold = (
  dataValue: number | string | null | undefined,
  thresholds: ThresholdColorConfig[] = [],
  defaultColor = '#000000',
): string => {
  if (thresholds.length === 0) {
    return defaultColor;
  }

  if (dataValue === null || dataValue === undefined || dataValue === '') {
    return defaultColor;
  }

  const numericValue =
    typeof dataValue === 'string' ? parseFloat(dataValue) : dataValue;
  if (Number.isNaN(numericValue)) {
    return defaultColor;
  }

  const sortedThresholds = [...thresholds].sort(
    (left, right) => parseFloat(right.value) - parseFloat(left.value),
  );

  for (const threshold of sortedThresholds) {
    const thresholdValue = parseFloat(threshold.value);
    if (!Number.isNaN(thresholdValue) && numericValue >= thresholdValue) {
      return threshold.color;
    }
  }

  return sortedThresholds[sortedThresholds.length - 1]?.color || defaultColor;
};

type ThresholdMessage = (
  id: string,
  defaultMessage?: string,
  values?: Record<string, string | number>,
) => string;

const formatThresholdFallback: ThresholdMessage = (id, defaultMessage, values) => {
  const template = defaultMessage ?? id;
  if (!values) return template;
  return template.replace(/\{(\w+)\}/g, (match, key: string) => {
    const value = values[key];
    return value == null ? match : String(value);
  });
};

export const validateThresholds = (
  thresholds: ThresholdColorConfig[],
  translate?: ThresholdMessage,
) => {
  const t: ThresholdMessage = translate ?? formatThresholdFallback;
  const errors: string[] = [];

  thresholds.forEach((threshold, index) => {
    const values = { index: index + 1 };
    if (!threshold.color || !threshold.color.match(/^#[0-9A-Fa-f]{6}$/)) {
      errors.push(
        t(
          'dashboard.thresholdColorInvalid',
          '第 {index} 个阈值的颜色格式无效',
          values,
        ),
      );
    }

    if (Number.isNaN(parseFloat(threshold.value))) {
      errors.push(
        t(
          'dashboard.thresholdValueInvalid',
          '第 {index} 个阈值的数值无效',
          values,
        ),
      );
    }
  });

  return {
    isValid: errors.length === 0,
    errors,
  };
};

const isFiniteNumber = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value);

export const formatDisplayValue = (
  value: number | string | null | undefined,
  unit?: string,
  decimalPlaces?: number,
  conversionFactor?: number,
  unitId?: string,
): string => {
  const resolvedDecimalPlaces = isFiniteNumber(decimalPlaces)
    ? decimalPlaces
    : undefined;
  const resolvedConversionFactor = isFiniteNumber(conversionFactor)
    ? conversionFactor
    : undefined;

  if (unitId && unitId.trim()) {
    return formatUnit(value, unitId, {
      decimals: resolvedDecimalPlaces,
      conversionFactor: resolvedConversionFactor,
    }).text;
  }

  if (value === null || value === undefined || value === '') {
    return '--';
  }

  const numericValue = typeof value === 'string' ? parseFloat(value) : value;
  if (Number.isNaN(numericValue)) {
    return String(value);
  }

  const factor = resolvedConversionFactor ?? 1;
  const convertedValue = numericValue * factor;
  let formattedValue =
    resolvedDecimalPlaces !== undefined
      ? convertedValue.toFixed(resolvedDecimalPlaces)
      : String(convertedValue);

  if (unit && unit.trim()) {
    formattedValue += unit;
  }

  return formattedValue;
};

export const getValueByPath = (
  obj: unknown,
  path: string | undefined,
): unknown => {
  if (!path || obj === null || obj === undefined) {
    return undefined;
  }

  const normalizedPath = path.replace(/\[(\d+)\]/g, '.$1');
  const keys = normalizedPath.split('.');
  let current: unknown = obj;

  for (const key of keys) {
    if (current === null || current === undefined) {
      return undefined;
    }

    if (Array.isArray(current)) {
      const index = parseInt(key, 10);
      if (!Number.isNaN(index) && index >= 0 && index < current.length) {
        current = current[index];
        continue;
      }

      current =
        current.length > 0 &&
        current[0] &&
        typeof current[0] === 'object'
          ? (current[0] as Record<string, unknown>)[key]
          : undefined;
      continue;
    }

    if (typeof current === 'object') {
      current = (current as Record<string, unknown>)[key];
      continue;
    }

    return undefined;
  }

  return current;
};

export const mapValueText = (
  raw: unknown,
  mappings: ValueMapping[] | undefined,
  fallback: string,
): string => {
  const result = applyValueMapping(raw, mappings);
  return result && result.text !== undefined ? result.text : fallback;
};

export const mapValueColor = (
  raw: unknown,
  mappings: ValueMapping[] | undefined,
): string | undefined => {
  const result = applyValueMapping(raw, mappings);
  return result?.color;
};
