import dayjs from 'dayjs';
import type { EChartsOption } from 'echarts';
import type { MetricUnit } from '@/app/monitor/dashboards/shared/types';
import { readingParts } from './assemble';
import { ES_LINE_COLORS } from './palette';
import type { EsFormat } from './model';

export interface EsPlotPoint {
  time: number;
  value: number | null;
}

export interface EsPlotSeries {
  name: string;
  points: readonly EsPlotPoint[];
  color?: string;
}

export interface EsLineInput {
  series: readonly EsPlotSeries[];
  unit: MetricUnit;
  curve: 'linear' | 'step';
  kind: 'line' | 'bar';
  stacked?: boolean;
  valueBounds?: { min: number; max: number };
  references?: readonly number[];
  integerAxis?: boolean;
  /** 重点关注小图：横轴按主机同样疏开，水位数字放进图内并上下错开。 */
  focusAxis?: boolean;
}

const finiteValues = (series: readonly EsPlotSeries[]): number[] => {
  const values: number[] = [];
  series.forEach((line) => {
    line.points.forEach((point) => {
      if (typeof point.value === 'number' && Number.isFinite(point.value)) values.push(point.value);
    });
  });
  return values;
};

/** 计数轴只出整数刻度，避免 3.3000000000000003 这类浮点毛刺。 */
export const integerCountAxis = (values: readonly number[]) => {
  const peak = values.reduce((best, value) => Math.max(best, value), 0);
  const max = Math.max(1, Math.ceil(peak));
  const interval = max <= 4 ? 1 : Math.ceil(max / 4);
  const top = interval * Math.ceil(max / interval);
  return { min: 0, max: top, interval };
};

export const formatEsAxisTick = (value: number, integer: boolean): string => {
  if (!Number.isFinite(value)) return '';
  if (integer) return String(Math.round(value));
  const tidy = Number(value.toPrecision(12));
  if (Number.isInteger(tidy)) return String(tidy);
  return String(tidy);
};

const axisFormatOf = (unit: MetricUnit): EsFormat | null => {
  if (unit === 'counts') return 'counts';
  if (unit === 'bytes') return 'bytes';
  if (unit === 'byteps') return 'byteps';
  return null;
};

/** 纵轴刻度和悬浮读数与排行用同一套单位。缩放后的计数带上 K/Mil/Bil，字节按峰值换成 KiB/MiB。 */
export const formatEsAxisReading = (value: number, unit: MetricUnit, anchor: number, integer: boolean): string => {
  if (!Number.isFinite(value)) return '';
  const format = axisFormatOf(unit);
  if (!format) return formatEsAxisTick(value, integer);
  const parts = readingParts(value, format, Math.max(Math.abs(anchor), Math.abs(value)));
  if (format === 'counts' && !parts.unit) return formatEsAxisTick(value, true);
  return parts.unit ? `${parts.text} ${parts.unit}` : parts.text;
};

/** 悬浮读数。空点保持空，不写成 0。 */
export const formatEsHoverValue = (raw: unknown): string | null => {
  const value = Array.isArray(raw) ? raw[1] : raw;
  if (value == null || value === '') return null;
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : null;
  return null;
};

const axisOf = (input: EsLineInput) => {
  if (input.valueBounds) {
    const span = input.valueBounds.max - input.valueBounds.min;
    return {
      min: input.valueBounds.min,
      max: input.valueBounds.max,
      interval: span > 0 ? span / 2 : 1
    };
  }
  const values = finiteValues(input.series);
  if (input.integerAxis || input.unit === 'counts') return integerCountAxis(values);
  if (input.unit === 'percent') {
    const peak = values.reduce((best, value) => Math.max(best, value), 0);
    const max = Math.max(100, Math.ceil(peak / 25) * 25);
    return { min: 0, max, interval: max / 2 };
  }
  const peak = values.reduce((best, value) => Math.max(best, value), 0);
  if (!(peak > 0)) return { min: 0, max: 1, interval: 1 };
  const exp = Math.floor(Math.log10(peak));
  const base = 10 ** exp;
  const fraction = peak / base;
  const step = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
  const max = step * base;
  return { min: 0, max, interval: max / 2 };
};

/**
 * 专业盘折线。平时不画点，全 0 贴在 0 刻度上，空点保持 null。
 */
export const buildEsLineOption = (input: EsLineInput): EChartsOption => {
  const axis = axisOf(input);
  const integer = Boolean(input.integerAxis || input.unit === 'counts');
  const references = input.references ?? [];
  const times = input.series.flatMap((line) => line.points.map((point) => point.time)).filter((time) => Number.isFinite(time));
  const span = times.length ? Math.max(...times) - Math.min(...times) : 0;
  const formatAxisTime = (value: number) => {
    const stamp = dayjs(value * 1000);
    if (!stamp.isValid()) return '';
    return span <= 36 * 3600 ? stamp.format('HH:mm') : stamp.format('MM-DD');
  };
  return {
    animation: false,
    grid: {
      top: input.focusAxis && references.length ? 14 : 8,
      right: input.focusAxis ? 28 : 16,
      bottom: 24,
      left: 16,
      containLabel: true
    },
    xAxis: {
      type: 'value' as const,
      min: 'dataMin',
      max: 'dataMax',
      ...(input.focusAxis ? { splitNumber: 3 } : {}),
      axisLabel: {
        ...(input.focusAxis ? { hideOverlap: true, fontSize: 10, showMinLabel: true, showMaxLabel: true } : {}),
        formatter: (value: number) => formatAxisTime(value)
      }
    },
    yAxis: {
      type: 'value' as const,
      min: axis.min,
      max: axis.max,
      interval: axis.interval,
      scale: false,
      axisLabel: {
        hideOverlap: false,
        overflow: 'none',
        margin: 10,
        formatter: (value: number) => formatEsAxisReading(value, input.unit, axis.max, integer)
      }
    },
    tooltip: {
      show: true,
      trigger: 'axis' as const,
      formatter: (params: unknown) => {
        const list = (Array.isArray(params) ? params : [params]).filter((item) => item && typeof item === 'object') as Array<{ seriesName?: string; value?: unknown }>;
        const rows = list.map((item) => {
          const hover = formatEsHoverValue(item.value);
          const text = hover == null
            ? '--'
            : formatEsAxisReading(Number(hover), input.unit, axis.max, integer);
          return `${item.seriesName ?? ''} ${text}`;
        });
        return rows.join('<br/>');
      }
    },
    series: input.series.map((line, index) => {
      const color = line.color || ES_LINE_COLORS[index % ES_LINE_COLORS.length];
      const data = line.points.map((point) => [point.time, point.value] as [number, number | null]);
      const shared = {
        name: line.name,
        data,
        itemStyle: { color },
        lineStyle: { width: 1.6, color, type: 'solid' as const }
      };
      if (input.kind === 'bar') {
        return {
          ...shared,
          type: 'bar' as const,
          ...(input.stacked ? { stack: 'breaker' } : {})
        };
      }
      return {
        ...shared,
        type: 'line' as const,
        showSymbol: false,
        symbol: 'circle' as const,
        smooth: false,
        step: input.curve === 'step' ? 'end' as const : false,
        connectNulls: true,
        emphasis: { focus: 'series' as const, scale: true },
        ...(index === 0 && references.length ? {
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { type: 'dashed' as const, color: '#94A3B8', width: 1 },
            label: input.focusAxis
              ? { fontSize: 11 }
              : undefined,
            data: references.map((value) => (
              input.focusAxis
                ? {
                  yAxis: value,
                  label: {
                    show: true,
                    formatter: String(value),
                    position: value <= Math.min(...references) && references.length > 1 ? 'insideEndBottom' as const : 'insideEndTop' as const,
                    distance: 3,
                    fontSize: 11
                  }
                }
                : { yAxis: value }
            ))
          }
        } : {})
      };
    })
  };
};
