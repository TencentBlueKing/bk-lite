import {
  formatMetricValue as formatWidgetMetricValue,
  formatEnumValue,
  getCompareTone,
} from '@/app/monitor/components/monitor-dashboard-widgets/runtime';
import type { MetricUnit } from '../types';

export { formatEnumValue, getCompareTone };

const TIME_UNITS = ['ns', 'µs', 'ms', 's', 'm', 'h', 'd'] as const;
const DOWNSCALE_FACTORS = [0, 1000, 1000, 1000, 60, 60, 24] as const;

export const formatSamplingRate = (value: number): { value: string; unit: string } => {
  if (!Number.isFinite(value) || value <= 0) {
    return { value: '--', unit: '' };
  }
  const rounded = Math.round(value);
  return {
    value: `1:${rounded.toLocaleString(undefined, { maximumFractionDigits: 0 })}`,
    unit: '',
  };
};

export const formatMetricValue = (value: number, unit: MetricUnit): { value: string; unit: string } => {
  if (!Number.isFinite(value)) return { value: '--', unit: '' };

  const normalizedUnit = unit === 'Bps' ? 'byteps' : unit === 'pps' ? 'cps' : unit;
  const timeUnit = normalizedUnit === 'us' ? 'µs' : normalizedUnit;
  let nextValue = value;
  let nextUnit: MetricUnit = normalizedUnit;
  let index = TIME_UNITS.findIndex((candidate) => candidate === timeUnit);
  // 对象看板将小于当前单位的非零时长换算成更小的单位。
  while (index > 0 && Math.abs(nextValue) > 0 && Math.abs(nextValue) < 1) {
    nextValue *= DOWNSCALE_FACTORS[index];
    nextUnit = TIME_UNITS[--index];
  }

  const formatted = formatWidgetMetricValue(nextValue, nextUnit);
  if (normalizedUnit === 'bytes' && formatted.unit === 'B') return { ...formatted, unit: 'Bytes' };
  if (normalizedUnit === 'byteps' && formatted.unit === 'B/s') return { ...formatted, unit: 'Bytes/s' };
  return formatted;
};
