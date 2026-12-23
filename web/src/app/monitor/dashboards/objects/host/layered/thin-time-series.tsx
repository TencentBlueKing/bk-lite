'use client';

import React, { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Tooltip } from 'antd';
import { ExclamationCircleOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { useECharts } from '../../../shared/widgets/useECharts';
import { ChartData } from '@/app/monitor/types';
import { formatMetricValue } from '../../../shared/utils/format';
import type { MetricUnit } from '../../../shared/types';
import { CHART_COLORS } from '@/app/monitor/constants';
import { CardAlertDot, cardAlertClass } from './card-alert';
import { seriesMarkerColor } from './readings';
import type { TabAlertLevel } from './tab-level';
import { clipChartDataToWindow } from '../../../shared/utils/pro-chart-window';
import { describeFocusAxis, seriesSampleValues } from './focus-axis';
import { dedupeAxisLabels } from '../../../shared/utils/axis-label';
import { useProTimeWindow } from './pro-time-window';
import { useThemeColors } from './theme-color';
import ProDashLoading from './pro-dash-loading';
import classic from '../index.module.scss';
import styles from './layered.module.scss';

export interface ThinLegend {
  label: string;
  color: string;
  /** 图例文字用这条线的颜色。不传时保持图例默认字色。 */
  labelColor?: string;
  /** 悬停与折线 tooltip 用的完整名称。缺省时与 label 相同。 */
  title?: string;
  /** 图例项仍放不下时改用的更短文案。 */
  compactLabel?: string;
  /** 紧跟维度名的当前读数，例如「CPU 14.1%」「load1 0.88」。 */
  reading?: string;
  readingTone?: string;
  /** 参考线：虚线、略细，不盖过主序列。 */
  dashed?: boolean;
  /**
   * 双轴卡上这条线自己的单位。缺省跟整张图的 unit。
   * 只在 independentAxes 时分别格式化左右轴和 tooltip。
   */
  unit?: MetricUnit;
  /**
   * 高亮其它线时，把这条降透明。缺省不传，线宽、颜色和透明度都保持原样。
   * 只有 Docker 动态多容器趋势会设；主机 / MySQL / Redis / Nginx 不传。
   */
  muted?: boolean;
}

interface ThinTimeSeriesProps {
  title: string;
  data: ChartData[];
  legends: ThinLegend[];
  unit?: MetricUnit;
  loading?: boolean;
  reading?: string;
  readingTone?: string;
  emptyText?: string;
  /** 标题旁的说明，悬停问号时展示。 */
  hint?: string;
  /** 已做好的浅色分段说明。传入后不再套深色问号气泡。 */
  hintNode?: React.ReactNode;
  /** 标题下的灰色副行。 */
  subtitle?: string;
  /** 标题右侧的附加操作，例如本机趋势磁盘图的「更多」。 */
  titleExtra?: React.ReactNode;
  className?: string;
  /** 嵌进已有卡片时不再套一层 panel。 */
  bare?: boolean;
  /** 标题降成弱标签。组合卡右侧用，避免和主读数标题抢视线。 */
  mutedTitle?: boolean;
  /**
   * 重点关注 spark：Y 轴只留数字，单位改到卡片标题右侧。
   * 实例趋势不要开。
   */
  numericAxis?: boolean;
  /**
   * 钉死数值轴，不让图表库按数据 nice 扩轴。
   * 百分比图传 0–100，避免 94 被抬到 120。
   */
  valueBounds?: { min: number; max: number };
  /**
   * 用当前窗口里的采样决定锁轴。比静态 valueBounds 优先。
   * 采样已去掉 null，并已裁到图表窗口。
   */
  resolveValueBounds?: (samples: readonly number[]) => { min: number; max: number } | null;
  /** 每条序列一根 Y 轴。进程 CPU 可超过 100%，与内存共轴时会把内存压扁。 */
  independentAxes?: boolean;
  /**
   * 已不再打开图例。可见序列数等于 1 时整段图例不渲染，本开关和 reading 都不能把它打开。
   */
  showSeriesName?: boolean;
  /**
   * 双维卡即使只有一条线有采点，也保留全部图例名，并在 tooltip 里补上缺席的维度。
   * 单维卡不要开，避免主机盘把本该隐藏的图例重新打开。
   */
  keepLegend?: boolean;
  /**
   * 多维折线把图例和当前值放到图外。图内只留折线。
   * 颜色和 tooltip 仍用 legends。
   */
  hideLegend?: boolean;
  /** 本图达档。不传或 none 时不打点、不加框。 */
  alertLevel?: TabAlertLevel;
  onRetry?: () => void;
  /**
   * 单序列且窗口内只有一个数值时，不画左侧 Y 轴数字。
   * 刻度线还在。数值有起伏时仍显示刻度。
   */
  hideFlatAxisLabels?: boolean;
  /** 次数等非负轴下限钉在 0。全 0 仍留出 0 以上的空档，平线抬进图区。 */
  pinAxisZero?: boolean;
  /**
   * 折线下浅面积，色同线。缺省不填，全站趋势仍是纯线。
   * 约 0.08–0.14。
   */
  areaOpacity?: number;
  /**
   * 贴在轴下限时仍用序列色。缺省沿用贴地改轴线色，避免全 0 速率线看不见。
   */
  keepSeriesColor?: boolean;
  /**
   * 整窗全是 0 的计数折线保持序列色，线宽略强于轴线，并画出采样点。
   * 不改成轴线色，不上下错开，也不在线下铺浅面积。
   * 只给活跃与排队。其它趋势全 0 仍走原来的贴轴处理。
   */
  markZeroCount?: boolean;
  /**
   * 整张卡共用的读数。传入后轴刻度和悬浮都走它，不再按每个点各自换单位。
   * 不传时保持原来的刻度和悬浮。
   */
  formatReading?: (value: number) => string;
  /**
   * 纵轴只留短数字。悬浮仍走 formatReading。
   * 单位已经写在标题旁时打开，避免轴端再写一套。
   */
  axisNumbersOnly?: boolean;
  /**
   * 重点关注折线：轴域上下留边，全 0 和近 0 也不贴底。
   * 不改常规趋势「从 0 起」。
   */
  padValueAxis?: boolean;
  /**
   * 采样不超过它、且线会贴在 0 上时，轴顶至少抬到这个值，零线离开底边。
   * 已经高于它的序列保持原来的从 0 起，不把流量轴改成对称留白。
   */
  axisFloor?: number;
  /** 图区高度。等待构成用它和右侧 Top 5 行对齐。 */
  plotHeight?: number;
  /**
   * 全零彩色笔画中心离开 X 轴的像素。缺省不启用，原有贴轴和影子偏移保持不变。
   * 只移动绘制，采样仍是 0。
   */
  floorStrokeLiftPx?: number;
  /**
   * 传了才堆叠。缺省不堆叠，已有折线仍是各自的线。
   * 全图都是 0 时改走统一上移，不再叠在轴上。
   */
  stackId?: string;
  /**
   * 纵轴从 0 起，刻度间隔均匀；全 0 固定顶到 1，线贴在 0 上，不上移。
   * 缺省关闭，其它图仍走原来的留白或贴轴上移。
   */
  baselineEvenAxis?: boolean;
  /**
   * 卡面状态。不传时沿用原来的加载和空态。
   * error 只显示加载失败和重试，不把失败画成 0 或暂无数据。
   */
  status?: 'loading' | 'error' | 'empty' | 'ready';
}

const areaKeys = (data: ChartData[]) => {
  const keys = new Set<string>();
  data.forEach((point) => {
    Object.keys(point).forEach((key) => {
      if (key.startsWith('value')) keys.add(key);
    });
  });
  return Array.from(keys).sort();
};

const isFlatSeries = (data: ChartData[], key: string) => {
  let seen: number | null = null;
  let count = 0;
  data.forEach((point) => {
    const value = point[key];
    if (typeof value !== 'number' || !Number.isFinite(value)) return;
    count += 1;
    if (seen == null) {
      seen = value;
      return;
    }
    const scale = Math.max(Math.abs(seen), Math.abs(value), 1);
    if (Math.abs(value - seen) > scale * 1e-6) seen = Number.NaN;
  });
  return count > 0 && seen != null && Number.isFinite(seen);
};

const TICK_LADDER = [1, 2, 2.5, 5, 10];

const RATE_UNITS = new Set<MetricUnit>([
  'cps', 'pps', 'msps',
  'byteps', 'kibyteps', 'mibyteps', 'gibyteps', 'tibyteps', 'pibyteps', 'Bps',
  'bitps', 'kbitps', 'mbitps', 'gbitps', 'tbitps', 'pbitps'
]);

const INTEGER_COUNT_UNITS = new Set<MetricUnit>([
  'counts', 'thousand', 'million', 'billion', 'trillion',
  'quadrillion', 'quintillion', 'sextillion', 'septillion'
]);

const SCALE_FAMILIES: ReadonlyArray<{
  units: readonly MetricUnit[];
  labels: readonly string[];
  base: number;
}> = [
  {
    units: ['bytes', 'kibibytes', 'mebibytes', 'gibibytes', 'tebibytes', 'pebibytes'],
    labels: ['Bytes', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'],
    base: 1024
  },
  {
    units: ['byteps', 'kibyteps', 'mibyteps', 'gibyteps', 'tibyteps', 'pibyteps'],
    labels: ['Bytes/s', 'KiB/s', 'MiB/s', 'GiB/s', 'TiB/s', 'PiB/s'],
    base: 1024
  },
  {
    units: ['bits', 'kilobits', 'megabits', 'gigabits', 'terabits', 'petabits'],
    labels: ['b', 'Kb', 'Mb', 'Gb', 'Tb', 'Pb'],
    base: 1000
  },
  {
    units: ['bitps', 'kbitps', 'mbitps', 'gbitps', 'tbitps', 'pbitps'],
    labels: ['b/s', 'Kb/s', 'Mb/s', 'Gb/s', 'Tb/s', 'Pb/s'],
    base: 1000
  },
  {
    units: ['counts', 'thousand', 'million', 'billion', 'trillion', 'quadrillion', 'quintillion', 'sextillion', 'septillion'],
    labels: ['', 'K', 'Mil', 'Bil', 'Tri', 'Quadr', 'Quint', 'Sext', 'Sept'],
    base: 1000
  }
];

/** 次/秒、字节/秒一类非负速率。百分比、计数、字节不走这条。 */
export const isRateUnit = (unit: MetricUnit) => RATE_UNITS.has(unit);

/** 百分比轴只留 0、中点、100。步长取整段一半，上限不会被 nice 抬过 max。 */
export const fixedPercentAxis = (min = 0, max = 100) => ({
  min,
  max,
  interval: (max - min) / 2,
  scale: false as const
});

const tidyAxis = (value: number) => (
  Number.isFinite(value) ? Number(value.toPrecision(12)) : 0
);

const niceStep = (span: number, maxTicks: number) => {
  const rough = span / Math.max(maxTicks - 1, 1);
  if (!(rough > 0)) return 1;
  const exp = Math.floor(Math.log10(rough));
  const base = 10 ** exp;
  const fraction = rough / base;
  const picked = TICK_LADDER.find((step) => step + 1e-9 >= fraction) ?? 10;
  return tidyAxis(picked * base);
};

const bumpStep = (step: number) => {
  const exp = Math.floor(Math.log10(step));
  const base = 10 ** exp;
  const fraction = step / base;
  const picked = TICK_LADDER.find((item) => item > fraction + 1e-6) ?? 10;
  return tidyAxis(picked * base);
};

export interface AxisBounds {
  min: number;
  max: number;
  interval: number;
}

/**
 * 最多 4 个刻度。速率（/s、cps、msps、byteps 等）下限钉在 0。
 * 非速率序列在数据离 0 较远时保持原基线，不把一小段起伏拉成贴底线。
 * 样本都 ≥ 0 时下限不再垫到负数。全 0 停在 0，不出现 -1。
 */
export const sparseAxisBounds = (
  values: number[],
  unit: MetricUnit = 'none',
  pinZero = false
): AxisBounds | null => {
  if (!values.length) return null;
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  const rate = isRateUnit(unit);
  const pin = rate || pinZero;
  const floorZero = pin || values.every((value) => value >= 0);
  if (!(hi > lo)) {
    const pad = Math.abs(lo) > 0 ? Math.abs(lo) * 0.5 : 1;
    lo -= pad;
    hi += pad;
  }
  if (pin) {
    lo = 0;
    if (!(hi > lo)) hi = 1;
  } else if (floorZero) {
    lo = Math.max(0, lo);
  }
  const span = hi - lo;
  if (!pin && lo > 0 && lo < span * 0.25) lo = 0;
  if (!floorZero && hi < 0 && Math.abs(hi) < span * 0.25) hi = 0;
  const integerCount = INTEGER_COUNT_UNITS.has(unit) && values.every((value) => Number.isInteger(value));
  let interval = niceStep(Math.max(hi - lo, Number.EPSILON), 4);
  if (integerCount && interval < 1) interval = 1;
  let min = tidyAxis(Math.floor(lo / interval) * interval);
  let max = tidyAxis(Math.ceil(hi / interval) * interval);
  if (floorZero && min < 0) min = 0;
  let guard = 0;
  while (max > min && Math.round((max - min) / interval) + 1 > 4 && guard < 8) {
    interval = bumpStep(interval);
    min = tidyAxis(Math.floor(lo / interval) * interval);
    max = tidyAxis(Math.ceil(hi / interval) * interval);
    if (floorZero && min < 0) min = 0;
    guard += 1;
  }
  if (!(max > min)) max = tidyAxis(min + interval);
  if (floorZero && min < 0) min = 0;
  return { min, max, interval };
};

const seriesAxisValues = (data: ChartData[], key: string) => {
  const values: number[] = [];
  data.forEach((point) => {
    const value = point[key];
    if (typeof value === 'number' && Number.isFinite(value)) values.push(value);
  });
  return values;
};

/** 这条序列有采样且全是 0。按序列判断，空的对照序列不能把主序列的零值线藏掉。 */
export const markedZeroSeries = (
  markZeroCount: boolean,
  samples: readonly number[]
) => markZeroCount && samples.length > 0 && samples.every((value) => value === 0);

/**
 * 整段贴在数值轴下限。速率轴把全 0 钉在 0，1.6px 描边和轴线重合，图区像没画。
 * 略高于下限的平线已经落在轴内，不抬。
 */
export const seriesSitsOnAxisFloor = (
  samples: readonly number[],
  axisMin: number,
  axisMax: number
) => {
  if (!samples.length || !(axisMax > axisMin)) return false;
  let lo = samples[0];
  let hi = samples[0];
  for (let index = 1; index < samples.length; index += 1) {
    const value = samples[index];
    if (value < lo) lo = value;
    if (value > hi) hi = value;
  }
  const slop = Math.max((axisMax - axisMin) * 0.004, 1e-9);
  return hi <= axisMin + slop && lo >= axisMin - slop;
};

/** 多条都贴底时错开几像素，颜色还能分开。采样值不动。 */
const FLOOR_LINE_LIFTS = [-8, -5, -2] as const;

/** 坐标轴线默认 1px。全 0 计数线略强一档，避免和 X 轴脊线融在一起。 */
const ZERO_COUNT_LINE_WIDTH = 2;
const ZERO_COUNT_SYMBOL_SIZE = 6;

const floorLineLift = (index: number) => (
  FLOOR_LINE_LIFTS[Math.min(index, FLOOR_LINE_LIFTS.length - 1)]
);

const trimTick = (text: string) => text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');

/**
 * 非计数轴刻度。≥10 最多 1 位小数，≥100 取整，避免 208.815 / 208.18708333333334。
 * 小于 1 的刻度保留能分辨的短小数，不把 0.002 收成 0.0。
 */
export const formatPlainTick = (value: number) => {
  if (!Number.isFinite(value)) return '--';
  const abs = Math.abs(value);
  if (abs === 0) return '0';
  if (abs >= 1000) {
    const rounded = Math.round(value);
    const sign = rounded < 0 ? '-' : '';
    return `${sign}${String(Math.abs(rounded)).replace(/\B(?=(\d{3})+(?!\d))/g, ',')}`;
  }
  if (abs >= 100) return trimTick(value.toFixed(0));
  if (abs >= 1) return trimTick(value.toFixed(1));
  const digits = Math.min(4, Math.max(1, Math.ceil(-Math.log10(abs))));
  return trimTick(value.toFixed(digits));
};

/** 轴上文案里的超长小数收成短刻度。单位后缀保留。 */
export const sanitizeTickLabel = (text: string) => (
  text.replace(/-?\d[\d,]*\.\d{2,}/g, (token) => {
    const numeric = Number(token.replace(/,/g, ''));
    return Number.isFinite(numeric) ? formatPlainTick(numeric) : token;
  })
);

const shortNumber = (value: number) => formatPlainTick(value);

const lockScale = (unit: MetricUnit, peak: number) => {
  const normalized = unit === 'Bps' ? 'byteps' : unit;
  const perSecond = normalized === 'cps' || normalized === 'pps';
  const lookup = perSecond ? 'counts' : normalized;
  const family = SCALE_FAMILIES.find((item) => (item.units as readonly string[]).includes(lookup));
  if (!family) return null;
  const start = family.units.indexOf(lookup as MetricUnit);
  let index = Math.max(0, start);
  let next = Math.abs(peak);
  while (next >= family.base && index < family.labels.length - 1) {
    next /= family.base;
    index += 1;
  }
  return {
    divisor: family.base ** (index - Math.max(0, start)),
    suffix: `${family.labels[index]}${perSecond ? '/s' : ''}`
  };
};

/** 轴上把 70.00/s 收成 70/s。tooltip 仍走完整格式。峰值锁定单位，避免一根轴混用 Bytes 和 MiB。 */
export const formatAxisTick = (value: number, unit: MetricUnit, peak = Math.abs(value)) => {
  const locked = lockScale(unit, peak);
  if (locked) return sanitizeTickLabel(`${shortNumber(value / locked.divisor)}${locked.suffix}`);
  const formatted = formatMetricValue(value, unit);
  const text = formatted.value
    .replace(/(\.\d*?[1-9])0+(?=\D|$)/g, '$1')
    .replace(/\.0+(?=\D|$)/g, '');
  return sanitizeTickLabel(`${text}${formatted.unit || ''}`);
};

export const axisTickLabels = (bounds: AxisBounds, unit: MetricUnit) => {
  const peak = Math.max(Math.abs(bounds.min), Math.abs(bounds.max));
  const steps = Math.max(1, Math.round((bounds.max - bounds.min) / bounds.interval));
  const labels: string[] = [];
  for (let index = 0; index <= steps && index < 8; index += 1) {
    labels.push(formatAxisTick(tidyAxis(bounds.min + bounds.interval * index), unit, peak));
  }
  return labels;
};

const labelsRepeat = (labels: readonly string[]) => (
  labels.length > 1 && labels.slice(1).some((label, index) => label === labels[index])
);

/** 刻度文案能分辨的最小步长。小于它时，相邻刻度会格式化成同一个字。 */
const tickQuantum = (peak: number, unit: MetricUnit) => {
  if (unit === 'percent' || unit === 'percentunit') return 0.1;
  const locked = lockScale(unit, peak);
  if (!locked || !(locked.divisor > 0)) return 0;
  const scaled = Math.abs(peak) / locked.divisor;
  const digits = scaled >= 100 || scaled === 0 ? 0 : scaled >= 1 ? 1 : 2;
  return (10 ** -digits) * locked.divisor;
};

const snapBounds = (
  anchorLo: number,
  anchorHi: number,
  interval: number,
  floorZero: boolean
): AxisBounds => {
  let min = tidyAxis(Math.floor(anchorLo / interval) * interval);
  let max = tidyAxis(Math.ceil(anchorHi / interval) * interval);
  if (floorZero && min < 0) min = 0;
  if (!(max > min)) max = tidyAxis(min + interval);
  return { min, max, interval };
};

/** 相邻刻度格式化成同一个字时，把步长加大，避免竖排叠成一串相同数字。 */
export const readableAxisBounds = (
  values: number[],
  unit: MetricUnit = 'none',
  pinZero = false
): AxisBounds | null => {
  const bounds = sparseAxisBounds(values, unit, pinZero);
  if (!bounds) return null;
  const floorZero = pinZero || isRateUnit(unit) || values.every((value) => value >= 0);
  const anchorLo = bounds.min;
  const anchorHi = bounds.max;
  let { min, max, interval } = bounds;
  const quantum = tickQuantum(Math.max(Math.abs(anchorLo), Math.abs(anchorHi)), unit);
  if (quantum > 0 && interval < quantum) {
    interval = niceStep(quantum * 3, 4);
    if (interval < quantum) interval = tidyAxis(quantum);
    ({ min, max, interval } = snapBounds(anchorLo, anchorHi, interval, floorZero));
  }
  let guard = 0;
  while (guard < 6 && labelsRepeat(axisTickLabels({ min, max, interval }, unit))) {
    interval = bumpStep(interval);
    ({ min, max, interval } = snapBounds(anchorLo, anchorHi, interval, floorZero));
    guard += 1;
  }
  // 数据本身不超过 100 时，命中率轴顶不再被 nice 抬过 100。超过 100 的用量（如进程 CPU）保持原轴。
  if (unit === 'percent' && max > 100 && values.every((value) => value <= 100 + 1e-9)) {
    return { min: 0, max: 100, interval: 50 };
  }
  if (unit === 'percent' && min < 0 && values.every((value) => value >= -1e-9)) min = 0;
  return { min, max, interval };
};

/** formatPlainTick 在这个量级上能分开的最小步长。小于它时，相邻刻度会收成同一个字。 */
const plainTickQuantum = (peak: number) => {
  const abs = Math.abs(peak);
  if (!(abs > 0)) return 1;
  if (abs >= 100) return 1;
  if (abs >= 1) return 0.1;
  const digits = Math.min(4, Math.max(1, Math.ceil(-Math.log10(abs))));
  return 10 ** -digits;
};

/** 与 ECharts 一致：刻度从 ceil(min / interval) 起，不把没对齐的轴下限当成一格。 */
export const axisTickValues = (bounds: AxisBounds): number[] => {
  const { min, max, interval } = bounds;
  if (!(interval > 0) || !(max >= min)) return [];
  const values: number[] = [];
  let tick = tidyAxis(Math.ceil((min - interval * 1e-9) / interval) * interval);
  const limit = max + interval * 1e-6;
  let guard = 0;
  while (tick <= limit && guard < 12) {
    if (tick >= min - interval * 1e-6) {
      values.push(tidyAxis(Math.abs(tick) < 1e-8 ? 0 : tick));
    }
    tick = tidyAxis(tick + interval);
    guard += 1;
  }
  return values;
};

/** 轴上实际会画出来的短数字。负数刻度默认不计入。 */
export const plainTickLabels = (bounds: AxisBounds, hideNegative = true) => (
  axisTickValues(bounds)
    .filter((value) => !hideNegative || value >= -1e-9)
    .map((value) => formatPlainTick(value))
);

/**
 * 全 0 的非负轴。0 是第一格刻度，下面留出不到一格的空白，零线离开底边。
 * 空白不落在刻度上，所以不会写出 -1。
 */
export const flatDomainBounds = (headroom: number, unit: MetricUnit = 'none'): AxisBounds => {
  const integer = INTEGER_COUNT_UNITS.has(unit);
  const positive = Math.max(Math.abs(headroom), integer ? 1 : 0, Number.EPSILON);
  let interval = integer
    ? Math.max(1, Math.ceil(positive - 1e-9))
    : niceStep(positive, 2);
  if (integer) interval = Math.max(1, Math.round(interval));
  let max = tidyAxis(Math.ceil((positive - 1e-12) / interval) * interval);
  if (!(max > 0)) max = interval;
  if (max / interval > 1 + 1e-6 && positive <= interval + 1e-9) interval = max;
  const min = tidyAxis(-interval * 0.8);
  return { min, max, interval };
};

/** 第一格如果会落在负数上，把下限收到不到一格的空白里，刻度仍从 0 起。 */
const withoutNegativeTicks = (bounds: AxisBounds): AxisBounds => {
  const { max, interval } = bounds;
  if (!(interval > 0)) return bounds;
  const first = tidyAxis(Math.ceil((bounds.min - interval * 1e-9) / interval) * interval);
  if (first >= -1e-9) return bounds;
  return { min: tidyAxis(-interval * 0.8), max, interval };
};

const distinctPlainBounds = (
  bounds: AxisBounds,
  anchorLo: number,
  anchorHi: number,
  floorZero: boolean
): AxisBounds => {
  let current = bounds;
  const peak = Math.max(Math.abs(anchorLo), Math.abs(anchorHi), Math.abs(bounds.max));
  const quantum = plainTickQuantum(peak);
  if (quantum > 0 && current.interval < quantum - 1e-12) {
    let interval = niceStep(quantum, 2);
    if (interval < quantum) interval = tidyAxis(quantum);
    current = snapBounds(anchorLo, anchorHi, interval, floorZero);
  }
  let guard = 0;
  while (guard < 6 && labelsRepeat(plainTickLabels(current))) {
    current = snapBounds(anchorLo, anchorHi, bumpStep(current.interval), floorZero);
    guard += 1;
  }
  return current;
};

/**
 * 计数轴只出整数。近 0 用 flatDomainBounds 把零线抬进图区；
 * 离 0 很近的小计数补上 0 刻度；离 0 远的计数保持原来的基线，不拉成从 0 起的平线。
 */
export const nonNegativeCountBounds = (values: number[]): AxisBounds | null => {
  const finite = values.filter((value) => Number.isFinite(value));
  if (!finite.length) return null;
  const peak = finite.reduce((max, value) => Math.max(max, value), 0);
  if (!(peak >= 1)) return flatDomainBounds(1, 'counts');
  const drawn = readableAxisBounds(finite, 'counts', false);
  if (!drawn) return flatDomainBounds(Math.max(1, peak), 'counts');
  let { min, max, interval } = drawn;
  interval = Math.max(1, Math.round(interval));
  min = tidyAxis(Math.floor(min / interval) * interval);
  max = tidyAxis(Math.ceil(Math.max(peak, max) / interval) * interval);
  if (min > 0 && min <= interval + 1e-9) min = 0;
  if (min < 0) min = 0;
  if (!(max > min)) max = tidyAxis(min + interval);
  if (max < peak) max = tidyAxis(Math.ceil((peak - min) / interval) * interval + min);
  return { min, max, interval };
};

/**
 * 重点关注折线的轴域。按数据留边，不把全 0 / 近 0 钉在 0–1 的底边上。
 * 非负指标不标负数刻度；小量程步长避开文案撞车。
 * 有幅度、本来从 0 起的常规趋势仍走 readableAxisBounds。
 */
export const focusPaddedAxisBounds = (
  values: number[],
  unit: MetricUnit = 'none'
): AxisBounds | null => {
  const finite = values.filter((value) => Number.isFinite(value));
  if (!finite.length) return null;
  if (unit === 'percent') {
    const peak = finite.reduce((max, value) => Math.max(max, value), 0);
    if (finite.every((value) => value <= 100 + 1e-9) && peak >= 90) {
      return { min: 0, max: 100, interval: 50 };
    }
  }
  if (INTEGER_COUNT_UNITS.has(unit)) return nonNegativeCountBounds(finite);
  const nonNegative = finite.every((value) => value >= -1e-9);
  if (nonNegative && finite.every((value) => Math.abs(value) <= 1e-12)) {
    return flatDomainBounds(1, unit);
  }
  let lo = Math.min(...finite);
  let hi = Math.max(...finite);
  const dataMin = lo;
  const dataMax = hi;
  if (!(hi > lo)) {
    const pad = Math.abs(lo) > 0 ? Math.abs(lo) * 0.5 : 1;
    lo -= pad;
    hi += pad;
  } else {
    const span = hi - lo;
    const pad = Math.max(span * 0.18, Math.abs(hi) * 0.05, 1e-6);
    lo -= pad;
    hi += pad;
  }
  const floorZero = nonNegative && dataMin > 1e-9;
  let interval = niceStep(Math.max(hi - lo, Number.EPSILON), 4);
  const quantum = plainTickQuantum(Math.max(Math.abs(lo), Math.abs(hi), Math.abs(dataMax)));
  if (quantum > 0 && interval < quantum) {
    interval = niceStep(quantum, 2);
    if (interval < quantum) interval = tidyAxis(quantum);
  }
  let min = tidyAxis(Math.floor(lo / interval) * interval);
  let max = tidyAxis(Math.ceil(hi / interval) * interval);
  if (floorZero && min < 0) min = 0;
  if (!(max > min)) max = tidyAxis(min + interval);
  if (min >= dataMin) min = tidyAxis(min - interval);
  if (floorZero && min < 0) min = 0;
  if (max <= dataMax) max = tidyAxis(max + interval);
  let bounds = distinctPlainBounds(
    { min, max, interval },
    Math.min(lo, min),
    Math.max(hi, max),
    floorZero
  );
  if (nonNegative) bounds = withoutNegativeTicks(bounds);
  if (nonNegative && dataMin <= 1e-12 && bounds.min >= -1e-12) {
    bounds = withoutNegativeTicks({ ...bounds, min: tidyAxis(-bounds.interval * 0.8) });
  }
  return bounds;
};

/**
 * 只有全 0（或没有任何非 0 峰值）才锁成从 0 起的均匀轴：速率 0、0.5、1，计数 0、1。
 * 只要有一个非 0 有限值就返回 null，交给原来的 layoutValueAxis，避免小峰值被锁死刻度。
 */
export const baselineEvenAxisBounds = (
  values: readonly number[],
  integer = false
): AxisBounds | null => {
  const finite = values.filter((value) => Number.isFinite(value));
  const peak = finite.reduce((max, value) => Math.max(max, value), 0);
  if (peak > 1e-12) return null;
  return integer
    ? { min: 0, max: 1, interval: 1 }
    : { min: 0, max: 1, interval: 0.5 };
};

/**
 * 一张折线实际用的纵轴。
 * 重点关注、以及显式给出 axisFloor 的全 0 / 近 0 图，走同一套留白。
 * 峰值已经高于 floor、或序列有真实幅度时，保持从 0 起的原轴。
 */
export const layoutValueAxis = ({
  samples,
  unit = 'none',
  padValueAxis = false,
  numericAxis = false,
  pinAxisZero = false,
  axisFloor,
  markZeroCount = false,
  useSparse = true
}: {
  samples: number[];
  unit?: MetricUnit;
  padValueAxis?: boolean;
  numericAxis?: boolean;
  pinAxisZero?: boolean;
  axisFloor?: number;
  markZeroCount?: boolean;
  useSparse?: boolean;
}): AxisBounds | null => {
  if (padValueAxis) return focusPaddedAxisBounds(samples, unit);
  if (numericAxis && unit === 'percent') {
    const peak = samples.reduce((max, value) => Math.max(max, value), 0);
    if (samples.every((value) => value <= 100 + 1e-9) && peak >= 90) {
      return { min: 0, max: 100, interval: 50 };
    }
  }
  if (numericAxis && INTEGER_COUNT_UNITS.has(unit) && !markZeroCount) {
    return nonNegativeCountBounds(samples);
  }
  const sparse = useSparse ? readableAxisBounds(samples, unit, pinAxisZero) : null;
  if (samples.length && samples.every((value) => value >= -1e-9)
    && unit !== 'percent' && unit !== 'percentunit' && !markZeroCount) {
    const peak = samples.reduce((max, value) => Math.max(max, value), 0);
    const floorAsked = typeof axisFloor === 'number' && axisFloor > 0;
    const withinFloor = !floorAsked || peak <= axisFloor + 1e-9;
    if ((numericAxis || floorAsked) && withinFloor && sparse && seriesSitsOnAxisFloor(samples, sparse.min, sparse.max)) {
      const headroom = floorAsked ? Math.max(axisFloor, 1e-6) : Math.max(sparse.max, 1);
      return flatDomainBounds(headroom, unit);
    }
  }
  return sparse;
};


const formatTooltipReading = (raw: unknown, unit: MetricUnit) => {
  const value = typeof raw === 'number' ? raw : Number.NaN;
  if (!Number.isFinite(value)) return '--';
  if (unit === 'none') return String(Number(value.toFixed(2)));
  const formatted = formatMetricValue(value, unit);
  return `${formatted.value}${formatted.unit || ''}`;
};

export default function ThinTimeSeries({
  title,
  data,
  legends,
  unit = 'none',
  loading = false,
  reading,
  readingTone,
  emptyText = '暂无数据',
  hint,
  hintNode,
  subtitle,
  titleExtra,
  className,
  bare = false,
  mutedTitle = false,
  numericAxis = false,
  valueBounds,
  resolveValueBounds,
  independentAxes = false,
  keepLegend = false,
  hideLegend = false,
  alertLevel,
  onRetry,
  hideFlatAxisLabels = false,
  pinAxisZero = false,
  areaOpacity,
  keepSeriesColor = false,
  markZeroCount = false,
  formatReading,
  axisNumbersOnly = false,
  padValueAxis = false,
  axisFloor,
  plotHeight,
  floorStrokeLiftPx,
  stackId,
  baselineEvenAxis = false,
  status
}: ThinTimeSeriesProps) {
  const proTime = useProTimeWindow();
  const chartWindow = proTime?.window ?? null;
  const suspend = Boolean(proTime?.suspend);
  const plotted = useMemo(
    () => clipChartDataToWindow(data, chartWindow),
    [chartWindow, data]
  );
  const theme = useThemeColors();
  const axisColor = theme['--color-border'];
  const mutedColor = theme['--color-text-3'];
  const textColor = theme['--color-text-1'];
  const panelColor = theme['--color-bg'];
  const legendKey = legends.map((item) => `${item.label}\0${item.title || ''}\0${item.color}\0${item.reading || ''}\0${item.dashed ? '1' : '0'}\0${item.unit || ''}\0${item.muted ? '1' : '0'}`).join('\n');
  const legendBoxRef = useRef<HTMLDivElement>(null);
  const legendWidthRef = useRef(0);
  const [legendCompact, setLegendCompact] = useState(false);
  const [trackedLegendKey, setTrackedLegendKey] = useState(legendKey);
  if (trackedLegendKey !== legendKey) {
    setTrackedLegendKey(legendKey);
    setLegendCompact(false);
    legendWidthRef.current = 0;
  }
  useLayoutEffect(() => {
    const box = legendBoxRef.current;
    if (!box) return undefined;
    const canCompact = legends.some((item) => item.compactLabel && item.compactLabel !== item.label);
    if (!canCompact) return undefined;
    const measure = () => {
      const width = box.clientWidth;
      const grew = legendWidthRef.current > 0 && width > legendWidthRef.current + 8;
      legendWidthRef.current = width;
      if (grew) {
        setLegendCompact(false);
        return;
      }
      if (legendCompact) return;
      const clipped = Array.from(box.querySelectorAll<HTMLElement>('[data-legend-item]')).some(
        (node) => node.scrollWidth > node.clientWidth + 1
      );
      if (clipped) setLegendCompact(true);
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, [legendCompact, legendKey, legends]);
  const keys = useMemo(() => {
    const all = areaKeys(plotted);
    // 单图例只画一条线。value2 通常是同一指标的 or 回退，叠上去会双计。
    if (legends.length <= 1) return all.slice(0, 1);
    return all;
  }, [legends.length, plotted]);
  const seriesColors = useMemo(
    () => keys.map((_, index) => legends[index]?.color || CHART_COLORS[index % CHART_COLORS.length]),
    // legendKey 锁内容。legends 每次渲染都是新数组，放进依赖会让图在刷新时反复 setOption。
    [keys, legendKey]
  );
  const splitAxes = independentAxes && keys.length > 1;
  const option = useMemo(() => {
    if (suspend || !plotted.length || !keys.length) return null;
    let minTime = chartWindow?.startSec ?? Number.POSITIVE_INFINITY;
    let maxTime = chartWindow?.endSec ?? Number.NEGATIVE_INFINITY;
    if (!chartWindow) {
      plotted.forEach((point) => {
        const time = Number(point.time);
        if (!Number.isFinite(time)) return;
        if (time < minTime) minTime = time;
        if (time > maxTime) maxTime = time;
      });
    }
    const timeSpan = Number.isFinite(minTime) && Number.isFinite(maxTime) ? maxTime - minTime : 0;
    const formatAxisTime = dedupeAxisLabels((value: number) => {
      const stamp = dayjs(value * 1000);
      if (!stamp.isValid()) return '';
      if (timeSpan <= 36 * 3600) return stamp.format('HH:mm');
      return stamp.format('MM-DD');
    });
    const focusAxis = numericAxis
      ? describeFocusAxis(unit, seriesSampleValues(plotted))
      : null;
    const flatAxis = hideFlatAxisLabels && keys.length === 1 && isFlatSeries(plotted, keys[0]);
    const rateAxis = isRateUnit(unit);
    const useSparse = !padValueAxis && !flatAxis && (!focusAxis || rateAxis);
    const layoutOf = (samples: number[], axisUnit: MetricUnit) => {
      const laidOut = () => layoutValueAxis({
        samples,
        unit: axisUnit,
        padValueAxis,
        numericAxis,
        pinAxisZero,
        axisFloor,
        markZeroCount,
        useSparse
      });
      if (!baselineEvenAxis) return laidOut();
      const pinned = baselineEvenAxisBounds(samples, INTEGER_COUNT_UNITS.has(axisUnit));
      return pinned ?? laidOut();
    };
    const labeledAxis = !flatAxis && !focusAxis;
    const resolvedBounds = resolveValueBounds
      ? resolveValueBounds(keys.flatMap((key) => seriesAxisValues(plotted, key)))
      : null;
    const lockedSource = resolvedBounds ?? valueBounds ?? null;
    const lockedAxis = lockedSource ? fixedPercentAxis(lockedSource.min, lockedSource.max) : null;
    const unitAt = (index: number): MetricUnit => (
      splitAxes ? (legends[index]?.unit || unit) : unit
    );
    const extentOf = (samples: number[], axisUnit: MetricUnit) => {
      if (lockedAxis) return { min: lockedAxis.min, max: lockedAxis.max };
      const bounds = layoutOf(samples, axisUnit);
      if (!bounds) return null;
      return { min: bounds.min, max: bounds.max };
    };
    const sharedExtent = splitAxes
      ? null
      : extentOf(keys.flatMap((key) => seriesAxisValues(plotted, key)), unit);
    const valueAxis = (samples: number[], color: string, showSplit: boolean, axisUnit: MetricUnit) => {
      const bounds = lockedAxis ? null : layoutOf(samples, axisUnit);
      const axisMin = lockedAxis?.min ?? bounds?.min ?? 0;
      const axisMax = lockedAxis?.max ?? bounds?.max ?? 0;
      const peak = Math.max(Math.abs(axisMin), Math.abs(axisMax));
      const samplePeak = samples.reduce((max, value) => (
        Number.isFinite(value) ? Math.max(max, value) : max
      ), 0);
      const integerBaseline = baselineEvenAxis
        && INTEGER_COUNT_UNITS.has(axisUnit)
        && !(samplePeak > 1e-12);
      return {
        type: 'value' as const,
        ...(lockedAxis
          ? lockedAxis
          : bounds
            ? {
              min: bounds.min,
              max: bounds.max,
              interval: bounds.interval,
              ...(integerBaseline ? { minInterval: 1 } : {})
            }
            : { splitNumber: 3 }),
        axisLabel: {
          fontSize: 10,
          margin: focusAxis?.labelMargin ?? 8,
          hideOverlap: true,
          showMinLabel: !(bounds && bounds.min < -1e-8 && samples.every((value) => value >= -1e-9)),
          showMaxLabel: true,
          overflow: 'none' as const,
          color,
          show: !flatAxis,
          formatter: (value: number) => {
            if (bounds && bounds.min < -1e-8 && samples.every((sample) => sample >= -1e-9) && Number(value) < -1e-8) {
              return '';
            }
            if (axisNumbersOnly) return formatPlainTick(Number(value));
            if (formatReading) return sanitizeTickLabel(formatReading(Number(value)));
            if (focusAxis) return sanitizeTickLabel(focusAxis.formatTick(Number(value)));
            return formatAxisTick(Number(value), axisUnit, peak);
          }
        },
        axisTick: { show: false },
        axisLine: { show: false },
        splitLine: showSplit
          ? { lineStyle: { color: axisColor, width: 1 } }
          : { show: false }
      };
    };
    return {
      animation: false,
      backgroundColor: 'transparent',
      color: seriesColors,
      grid: {
        top: 8,
        right: labeledAxis ? 8 : (splitAxes ? 48 : 10),
        bottom: labeledAxis ? 4 : 28,
        left: flatAxis ? 8 : (focusAxis ? focusAxis.left : 4),
        containLabel: labeledAxis
      },
      xAxis: {
        type: 'value' as const,
        min: chartWindow ? chartWindow.startSec : 'dataMin' as const,
        max: chartWindow ? chartWindow.endSec : 'dataMax' as const,
        splitNumber: 3,
        axisLabel: {
          show: true,
          color: mutedColor,
          fontSize: 10,
          hideOverlap: true,
          showMinLabel: true,
          showMaxLabel: true,
          margin: 6,
          formatter: (value: number, index?: number) => formatAxisTime(Number(value), index)
        },
        axisTick: { show: true, length: 3, lineStyle: { color: axisColor } },
        axisLine: { lineStyle: { color: axisColor } },
        splitLine: { show: false }
      },
      yAxis: splitAxes
        ? keys.map((key, index) => ({
          ...valueAxis(seriesAxisValues(plotted, key), seriesColors[index] || mutedColor, index === 0, unitAt(index)),
          position: index === 0 ? 'left' as const : 'right' as const
        }))
        : valueAxis(
          keys.flatMap((key) => seriesAxisValues(plotted, key)),
          mutedColor,
          true,
          unit
        ),
      tooltip: {
        show: true,
        trigger: 'axis' as const,
        appendToBody: false,
        confine: true,
        backgroundColor: panelColor,
        borderColor: axisColor,
        borderWidth: 1,
        textStyle: { fontSize: 12, color: textColor },
        axisPointer: {
          type: 'line' as const,
          lineStyle: { color: mutedColor, width: 1, type: 'dashed' as const }
        },
        formatter: (params: any[]) => {
          if (!params.length) return '';
          const time = dayjs(Number(params[0].axisValue) * 1000).format('YYYY-MM-DD HH:mm:ss');
          const items = keepLegend
            ? keys.map((key, index) => {
              const name = legends[index]?.title || legends[index]?.label || key;
              const found = params.find((item) => item.seriesIndex === index)
                || params.find((item) => item.seriesName === name);
              return found || {
                seriesName: name,
                seriesIndex: index,
                color: legends[index]?.color,
                value: null
              };
            })
            : params;
          const rows = items
            .map((item) => {
              const raw = Array.isArray(item.value) ? item.value[1] : item.value;
              const name = item.seriesName || '';
              const color = seriesMarkerColor(legends, name, item.seriesIndex, item.color);
              const seriesUnit = typeof item.seriesIndex === 'number' ? unitAt(item.seriesIndex) : unit;
              const numeric = typeof raw === 'number' && Number.isFinite(raw) ? raw : null;
              const readingText = numeric == null
                ? '--'
                : (formatReading ? formatReading(numeric) : formatTooltipReading(numeric, seriesUnit));
              return `<div style="display:flex;align-items:center;justify-content:space-between;gap:16px"><span style="display:flex;align-items:center;gap:6px"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${color}"></span><span>${name}</span></span><span style="font-variant-numeric:tabular-nums;font-weight:600;color:${color}">${readingText}</span></div>`;
            })
            .join('');
          return `<div style="min-width:160px"><div style="margin-bottom:6px;color:var(--color-text-3)">${time}</div>${rows}</div>`;
        }
      },
      series: keys.map((key, index) => {
        const color = seriesColors[index];
        const dashed = Boolean(legends[index]?.dashed);
        const seriesMuted = Boolean(legends[index]?.muted);
        const highlightOn = legends.some((item) => item.muted);
        const samples = seriesAxisValues(plotted, key);
        const extent = splitAxes ? extentOf(samples, unitAt(index)) : sharedExtent;
        const liftPx = floorStrokeLiftPx && floorStrokeLiftPx > 0 ? floorStrokeLiftPx : 0;
        const domainLifted = Boolean(extent && extent.min < -1e-6);
        const flatZero = samples.length > 0 && samples.every((value) => value === 0);
        const chartAllZero = keys.every((item) => {
          const itemSamples = seriesAxisValues(plotted, item);
          return itemSamples.length > 0 && itemSamples.every((value) => value === 0);
        });
        if (liftPx > 0 && flatZero && !domainLifted && (!stackId || chartAllZero)) {
          // 全 0 只画一条落在 y=0 的无点实线，盖住浅灰轴线。不用阴影，避免再叠出一条同色副本。
          return {
            type: 'line' as const,
            name: legends[index]?.title || legends[index]?.label || key,
            ...(splitAxes ? { yAxisIndex: index } : {}),
            showSymbol: false,
            symbol: 'circle' as const,
            symbolSize: 4,
            smooth: 0.15,
            connectNulls: true,
            clip: false as const,
            z: highlightOn ? (seriesMuted ? 3 : 6) : 5,
            itemStyle: { color },
            emphasis: { scale: true },
            data: plotted.map((point) => {
              const value = point[key];
              return [point.time, typeof value === 'number' ? value : null];
            }),
            lineStyle: {
              width: 2,
              color,
              type: dashed ? 'dashed' as const : 'solid' as const,
              ...(seriesMuted ? { opacity: 0.22 } : {})
            }
          };
        }
        // 贴底描边改成轴线色，彩色影子抬进图区。数值仍是采样本身，不造非零点。
        // 全 0 的这条线不走贴底：留在 0，靠序列色和采样点认出来。对照序列没点时也不要把主序列藏掉。
        const zeroCountLine = markedZeroSeries(markZeroCount, samples);
        const hoverPoint = liftPx > 0 && !zeroCountLine;
        const sitsOnFloor = !baselineEvenAxis && !zeroCountLine && Boolean(
          axisColor
          && extent
          && seriesSitsOnAxisFloor(samples, extent.min, extent.max)
        );
        const onFloor = sitsOnFloor && !keepSeriesColor;
        // 保留序列色时，0 仍贴在共用轴底部，描边抬 2px，避免被轴线裁掉。
        const coloredFloor = sitsOnFloor && keepSeriesColor;
        const showArea = !zeroCountLine && !dashed && typeof areaOpacity === 'number' && areaOpacity > 0;
        const line = {
          type: 'line' as const,
          name: legends[index]?.title || legends[index]?.label || key,
          ...(splitAxes ? { yAxisIndex: index } : {}),
          showSymbol: zeroCountLine,
          symbol: zeroCountLine || hoverPoint ? 'circle' as const : 'none' as const,
          ...(hoverPoint ? { symbolSize: 4, emphasis: { scale: true } } : {}),
          ...(zeroCountLine ? { showAllSymbol: true, symbolSize: ZERO_COUNT_SYMBOL_SIZE, large: false } : {}),
          smooth: onFloor || coloredFloor || zeroCountLine ? 0 : 0.15,
          connectNulls: true,
          ...(onFloor ? { clip: false as const, z: 8 } : {}),
          ...(coloredFloor ? { clip: false as const, z: 5 } : {}),
          ...(zeroCountLine ? { clip: false as const, z: 4 } : {}),
          ...(highlightOn ? { z: seriesMuted ? 2 : 6 } : {}),
          itemStyle: { color },
          data: plotted.map((point) => {
            const value = point[key];
            return [point.time, typeof value === 'number' ? value : null];
          }),
          ...(showArea ? {
            areaStyle: { color, opacity: seriesMuted ? areaOpacity * 0.25 : areaOpacity }
          } : {}),
          lineStyle: onFloor
            ? {
              width: dashed ? 1.2 : 2,
              color: axisColor,
              type: dashed ? 'dashed' as const : 'solid' as const,
              shadowColor: color,
              shadowBlur: 0,
              shadowOffsetY: floorLineLift(index),
              ...(seriesMuted ? { opacity: 0.22 } : {})
            }
            : coloredFloor
              ? {
                width: dashed ? 1.2 : 2,
                color,
                type: dashed ? 'dashed' as const : 'solid' as const,
                shadowColor: color,
                shadowBlur: 0,
                shadowOffsetY: -2,
                ...(seriesMuted ? { opacity: 0.22 } : {})
              }
              : {
                width: zeroCountLine ? ZERO_COUNT_LINE_WIDTH : (dashed ? 1.2 : 1.6),
                color,
                ...(seriesMuted ? { opacity: 0.22 } : (showArea ? { opacity: 1 } : {})),
                type: dashed ? 'dashed' as const : 'solid' as const
              }
        };
        if (!stackId) return line;
        return {
          ...line,
          stack: stackId,
          ...(showArea ? {} : { areaStyle: { color, opacity: 0.18 } })
        };
      })
    };
  }, [areaOpacity, axisColor, axisFloor, axisNumbersOnly, baselineEvenAxis, chartWindow, floorStrokeLiftPx, formatReading, hideFlatAxisLabels, keepLegend, keepSeriesColor, keys, legendKey, markZeroCount, mutedColor, numericAxis, padValueAxis, panelColor, pinAxisZero, plotted, resolveValueBounds, seriesColors, splitAxes, stackId, suspend, textColor, unit, valueBounds?.min, valueBounds?.max]);
  const { containerRef } = useECharts(option);
  const drawnSeriesCount = keys.filter((key) => plotted.some((point) => {
    const value = point[key];
    return typeof value === 'number' && Number.isFinite(value);
  })).length;
  const showLegend = hideLegend ? false : (keepLegend ? legends.length > 0 : drawnSeriesCount >= 2);
  const chart = (
    <>
      {title || reading || showLegend ? (
        <div className={styles.chartHead}>
          {title || reading ? (
            <div className={styles.chartTitleGroup}>
              {title ? (
                <div className={styles.chartTitleBlock}>
                  <div className={mutedTitle
                    ? `${styles.chartTitle} text-[12px]! font-medium! text-[var(--color-text-3)]!`
                    : styles.chartTitle}
                  >
                    {hintNode ? (
                      <span className="inline-flex items-center gap-1">
                        {title}
                        {hintNode}
                      </span>
                    ) : hint ? (
                      <span className="inline-flex items-center gap-1">
                        {title}
                        <Tooltip
                          title={hint.includes('\n') ? (
                            <div className="max-w-[360px] whitespace-pre-line text-[13px] font-normal leading-[1.55]">{hint}</div>
                          ) : hint}
                          styles={{ body: { maxWidth: 360 } }}
                        >
                          <QuestionCircleOutlined
                            className="cursor-help text-[12px] text-[var(--color-text-3)] hover:text-[var(--color-primary)]"
                            aria-label={hint}
                          />
                        </Tooltip>
                      </span>
                    ) : title}
                  </div>
                  {subtitle ? <div className={styles.chartSubtitle}>{subtitle}</div> : null}
                </div>
              ) : null}
              {titleExtra}
              {reading ? (
                <div className={styles.chartReading} style={readingTone ? { color: readingTone } : undefined}>
                  {reading}
                </div>
              ) : null}
            </div>
          ) : null}
          {showLegend ? (
            <div className={styles.chartLegend} ref={legendBoxRef}>
              {legends.map((item, index) => {
                const shown = legendCompact && item.compactLabel ? item.compactLabel : item.label;
                const hover = item.title || item.label;
                const chip = (
                  <span
                    key={`${hover}-${index}`}
                    className={styles.legendItem}
                    title={hover}
                    data-legend-item=""
                    style={item.labelColor ? { color: item.labelColor } : undefined}
                  >
                    <span
                      className={styles.legendSwatch}
                      style={item.dashed
                        ? {
                          width: 14,
                          height: 0,
                          borderRadius: 0,
                          borderTop: `1.5px dashed ${item.color}`,
                          background: 'transparent'
                        }
                        : { background: item.color }}
                    />
                    {shown}
                    {item.reading ? (
                      <span
                        className={styles.legendReading}
                        style={{ color: item.readingTone || item.color }}
                      >
                        {item.reading}
                      </span>
                    ) : null}
                  </span>
                );
                if (!item.title) return chip;
                return (
                  <Tooltip key={`${hover}-${index}`} title={hover}>
                    {chip}
                  </Tooltip>
                );
              })}
            </div>
          ) : null}
        </div>
      ) : null}
      <div
        className={styles.chartBody}
        style={plotHeight ? { height: plotHeight, minHeight: plotHeight, flex: 'none' } : undefined}
      >
        {status === 'error' ? (
          <div className={styles.chartEmpty}>
            <span className="inline-flex flex-col items-center gap-2 text-[14px] text-[var(--color-text-3)]">
              <ExclamationCircleOutlined className="text-[20px]" />
              加载失败
              {onRetry ? (
                <button type="button" className="text-[var(--color-primary)]" onClick={onRetry}>重试</button>
              ) : null}
            </span>
          </div>
        ) : status === 'loading' || status === 'empty' || suspend || !plotted.length ? (
          <div className={styles.chartEmpty}>
            {status === 'loading' || suspend || (status !== 'empty' && loading) ? <ProDashLoading /> : (
              <span className={status === 'empty'
                ? 'text-[14px] text-[var(--color-text-3)]'
                : 'text-[13px] font-semibold text-[var(--color-text-2)]'}
              >
                {emptyText}
              </span>
            )}
            {!loading && status !== 'loading' && status !== 'empty' && onRetry ? (
              <button
                type="button"
                className="ml-2 text-[var(--color-primary)]"
                onClick={onRetry}
              >
                重试
              </button>
            ) : null}
          </div>
        ) : (
          <div ref={containerRef} className="h-full w-full" />
        )}
      </div>
    </>
  );

  if (bare) return <div className={`min-w-0 ${className || ''}`}>{chart}</div>;
  return (
    <section className={`${classic.panel} ${styles.chartPanel} ${cardAlertClass(alertLevel)} ${className || ''}`}>
      <CardAlertDot level={alertLevel} />
      {chart}
    </section>
  );
}
