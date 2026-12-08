import {
  applyBarLineGuides,
  isReferenceGuideSeriesId,
} from '@/app/ops-analysis/utils/barLineGuides';
import { ChartDataTransformer } from '@/app/ops-analysis/utils/chartDataTransform';
import type { LineBarChartData } from '@/app/ops-analysis/utils/chartDataTransform';
import {
  presentBar,
  readChartDisplay,
} from '@/app/ops-analysis/utils/chartDisplay';
import {
  formatLineBarAxisTick,
  formatVisibleChartValue,
  getLineBarYAxisName,
  type ChartValueFormatConfig,
} from '@/app/ops-analysis/utils/chartValueFormat';
import {
  getOpsChartTheme,
  type OpsChartTheme,
} from '@/app/ops-analysis/utils/chartTheme';
import {
  AXIS_TOOLTIP_FONT_PX,
  AXIS_TOOLTIP_HEADER_GAP_PX,
  AXIS_TOOLTIP_MARKER_PX,
  AXIS_TOOLTIP_PADDING_Y_PX,
  AXIS_TOOLTIP_ROW_GAP_PX,
  ECHARTS_AXIS_TOOLTIP_BODY_ATTR,
  ECHARTS_AXIS_TOOLTIP_HEADER_ATTR,
  ECHARTS_AXIS_TOOLTIP_SERIES_ATTR,
  axisTooltipSeriesColorStyle,
} from '@/components/echarts-tooltip-card';
import {
  planLineBarMapping,
  toLineBarFieldMapping,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import { withChartLinkPoints, type ChartLinkPoint } from '@/app/ops-analysis/utils/interactionLink';
import {
  buildLineBarSeries,
  type BuiltLineBarSeries,
  type LineBarSeriesStyle,
} from '@/app/ops-analysis/utils/lineBarSeries';
import type { ResponseFieldDefinition } from '@/app/ops-analysis/types/dataSource';

import { alignComposedCategories } from './alignment';
import { composedDrawSeriesKey } from './seriesKeys';
import { resolveComposedLinePointMark } from './lineSymbol';
import { assignComposedSeriesColors } from './seriesColor';
import type {
  ComposedLineBarConfig,
  ComposedLineBarSource,
  ComposedSourceSlot,
} from './config';

export interface ComposedSourcePayload {
  rows?: unknown;
  failed?: boolean;
}

export interface ComposedLineBarRuntimeData {
  payloads: [ComposedSourcePayload, ComposedSourcePayload];
}

export const isComposedLineBarRuntimeData = (
  value: unknown,
): value is ComposedLineBarRuntimeData => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const payloads = (value as { payloads?: unknown }).payloads;
  return Array.isArray(payloads) && payloads.length === 2;
};

export interface ComposeLineBarOptionInput {
  config: ComposedLineBarConfig;
  payloads: [ComposedSourcePayload, ComposedSourcePayload];
  palette: readonly string[];
  singleSeriesName: string;
  otherName?: string;
  schemas?: [ResponseFieldDefinition[] | undefined, ResponseFieldDefinition[] | undefined];
  style?: LineBarSeriesStyle;
  legendSelected?: Record<string, boolean>;
  chrome?: ComposedChartChrome;
  /** 绘图区宽度。未测量时不缩小圆点。 */
  plotWidth?: number;
  screenScale?: number;
}

export interface ComposedLegendItem {
  name: string;
  /** 只有折线传横线。柱不传，沿用普通柱状图的方块。 */
  mark?: 'line';
}

export interface ComposedSourceError {
  slot: ComposedSourceSlot;
  name: string;
}

export interface ComposedChartChrome {
  scale: (designPx: number) => number;
  scaleFloat: (designPx: number) => number;
  theme: OpsChartTheme;
}

export interface ComposedChartOption {
  color: string[];
  animation: false;
  legend: { show: false; selected?: Record<string, boolean> };
  tooltip: Record<string, unknown> & {
    formatter: (params: unknown) => string;
  };
  grid: {
    top: number;
    left: number;
    right: number;
    bottom: number;
    containLabel: true;
  };
  xAxis: Record<string, unknown> & { type: 'category'; data: string[] };
  yAxis: Record<string, unknown> | Array<Record<string, unknown>>;
  series: BuiltLineBarSeries[];
}

export interface ComposedDraw {
  kind: 'chart' | 'no-overlap' | 'empty';
  option?: ComposedChartOption;
  legend: ComposedLegendItem[];
  colors: string[];
  sourceErrors: ComposedSourceError[];
}

export interface ComposedCsvLabels {
  dimension: string;
  time: string;
}

export interface ComposedCsvTable {
  headers: string[];
  rows: string[][];
}

interface NamedSeries {
  slot: ComposedSourceSlot;
  seriesKey: string;
  name: string;
  role: 'line' | 'bar';
  data: Array<number | null>;
  points?: ChartLinkPoint[];
  unit: ChartValueFormatConfig;
  color: string;
}

const identity = (value: number) => value;

const defaultStyle = (): LineBarSeriesStyle => ({
  scale: identity,
  scaleFloat: identity,
  usesScreenChartTheme: false,
  lineWidth: 2,
  lineOpacity: 0.92,
  lineShadowBlur: 0,
  lineShadowColor: 'transparent',
  panelBg: 'var(--color-bg-1)',
  barShadowBlur: 0,
  barShadowColor: 'transparent',
});

const finiteOrNull = (value: number | null | undefined): number | null => (
  typeof value === 'number' && Number.isFinite(value) ? value : null
);

const hiddenId = (slot: ComposedSourceSlot, seriesKey: string) => `${slot}:${seriesKey}`;

const unitConfig = (source: ComposedLineBarSource): ChartValueFormatConfig => ({
  unit: source.unit,
  unitId: source.unitId,
  conversionFactor: source.conversionFactor,
  decimalPlaces: source.decimalPlaces,
});

const unitsShareAxis = (left: ComposedLineBarSource, right: ComposedLineBarSource): boolean => {
  const leftId = left.unitId?.trim() || '';
  const rightId = right.unitId?.trim() || '';
  if (leftId && rightId) return leftId === rightId;
  if (leftId || rightId) return false;
  return (left.unit?.trim() || '') === (right.unit?.trim() || '');
};

const seriesFromTransform = (
  source: ComposedLineBarSource,
  slot: ComposedSourceSlot,
  data: LineBarChartData,
  singleSeriesName: string,
): Array<Omit<NamedSeries, 'color'>> => {
  const plan = planLineBarMapping(source);
  if (data.series?.length) {
    return data.series.map((item, index) => ({
      slot,
      seriesKey: composedDrawSeriesKey(plan, index, item.name),
      name: item.name,
      role: source.chartType,
      data: item.data.map(finiteOrNull),
      points: item.points,
      unit: unitConfig(source),
    }));
  }
  return [{
    slot,
    seriesKey: composedDrawSeriesKey(plan, 0, 'value'),
    name: singleSeriesName,
    role: source.chartType,
    data: (data.values ?? []).map(finiteOrNull),
    points: data.points,
    unit: unitConfig(source),
  }];
};

const toChart = (
  categories: string[],
  series: Array<Omit<NamedSeries, 'color'>>,
): LineBarChartData => ({
  categories,
  series: series.map((item) => ({
    name: hiddenId(item.slot, item.seriesKey),
    data: item.data,
    points: item.points,
  })),
});

const paletteAt = (palette: readonly string[], index: number) => (
  palette[index % Math.max(palette.length, 1)] ?? '#000000'
);

const assignColors = assignComposedSeriesColors;

const suffixPartnerNames = (
  initiator: Array<Omit<NamedSeries, 'color'>>,
  partner: Array<Omit<NamedSeries, 'color'>>,
  partnerTitle: string,
) => {
  const taken = new Set(initiator.map((item) => item.name));
  return partner.map((item) => (
    taken.has(item.name) && partnerTitle
      ? { ...item, name: `${item.name} (${partnerTitle})` }
      : item
  ));
};

const legendItem = (item: { name: string; role: 'line' | 'bar' }): ComposedLegendItem => (
  item.role === 'line' ? { name: item.name, mark: 'line' } : { name: item.name }
);

const paintSeries = (
  series: NamedSeries[],
  categories: string[],
  style: LineBarSeriesStyle,
  yAxisIndex: (slot: ComposedSourceSlot) => number,
  plotWidth: number,
  screenScale: number,
  sources: readonly [ComposedLineBarSource, ComposedLineBarSource],
): BuiltLineBarSeries[] => {
  const lineMark = resolveComposedLinePointMark({
    plotWidth,
    categoryCount: categories.length,
    screenScale,
  });
  return series.map((item) => {
    const [built] = buildLineBarSeries({
      data: {
        categories,
        series: [{ name: item.name, data: item.data }],
      },
      role: item.role,
      palette: [item.color],
      singleSeriesName: item.name,
      style,
    });
    const next = built ?? {
      name: item.name,
      type: item.role,
      data: item.data,
    };
    next.yAxisIndex = yAxisIndex(item.slot);
    (next as BuiltLineBarSeries & { sourceSlot?: ComposedSourceSlot }).sourceSlot = item.slot;
    if (sources[item.slot].interaction?.kind === 'data' && item.points?.length) {
      next.data = withChartLinkPoints(item.data, item.points);
    }
    if (item.role === 'bar') {
      next.itemStyle = { ...(next.itemStyle ?? {}), color: item.color };
    }
    if (item.role === 'line') {
      next.showSymbol = lineMark.showSymbol;
      next.showAllSymbol = lineMark.showAllSymbol;
      next.symbol = lineMark.symbol;
      next.symbolSize = lineMark.symbolSize;
      next.itemStyle = { color: item.color };
      next.lineStyle = {
        ...(next.lineStyle ?? {}),
        color: item.color,
        type: 'solid',
      };
    }
    return next;
  });
};

const defaultChrome = (): ComposedChartChrome => ({
  scale: identity,
  scaleFloat: identity,
  theme: getOpsChartTheme('light'),
});

const valueAxis = (
  source: ComposedLineBarSource,
  chrome: ComposedChartChrome,
  splitLine: 'dashed' | 'solid' | 'hidden',
): Record<string, unknown> => ({
  type: 'value',
  name: getLineBarYAxisName(unitConfig(source)),
  nameGap: 6,
  nameTextStyle: {
    color: chrome.theme.axisLabelColor,
    fontSize: chrome.scale(11),
  },
  minInterval: 1,
  axisTick: { show: false },
  axisLine: { show: false },
  axisLabel: {
    formatter: (value: number) => formatLineBarAxisTick(value, unitConfig(source)),
    textStyle: {
      color: chrome.theme.axisLabelColor,
      fontSize: chrome.scale(11),
    },
  },
  splitLine: splitLine === 'hidden' ? { show: false } : {
    show: true,
    lineStyle: { color: chrome.theme.splitLineColor, type: splitLine },
  },
});

const categoryAxis = (
  categories: string[],
  chrome: ComposedChartChrome,
): ComposedChartOption['xAxis'] => ({
  type: 'category',
  data: categories,
  nameRotate: -90,
  axisLabel: {
    margin: chrome.scale(15),
    textStyle: {
      color: chrome.theme.axisLabelColor,
      fontSize: chrome.scale(11),
    },
    rotate: 0,
    interval: 'auto',
  },
  axisLine: {
    lineStyle: { color: chrome.theme.axisLineColor },
  },
  axisTick: { show: false },
  splitLine: {
    show: false,
    lineStyle: { color: chrome.theme.splitLineColor },
  },
});

const tooltipValue = (value: unknown): number | string | null => {
  if (value == null || value === '') return null;
  if (typeof value === 'number' || typeof value === 'string') return value;
  if (typeof value === 'object' && value && 'value' in value) {
    return tooltipValue((value as { value?: unknown }).value);
  }
  return null;
};

export const formatComposedTooltip = (
  params: unknown,
  units: readonly ChartValueFormatConfig[],
  roles: ReadonlyArray<'line' | 'bar' | undefined>,
  chrome: ComposedChartChrome,
): string => {
  const list = Array.isArray(params) ? params : params == null ? [] : [params];
  const rows: string[] = [];
  let header = '';
  list.forEach((item) => {
    if (!item || typeof item !== 'object') return;
    const row = item as {
      seriesId?: string;
      seriesName?: string;
      seriesIndex?: number;
      value?: unknown;
      axisValueLabel?: string;
      color?: string;
    };
    if (!header && row.axisValueLabel) header = String(row.axisValueLabel);
    if (isReferenceGuideSeriesId(row.seriesId)) return;
    const value = tooltipValue(row.value);
    if (value == null) return;
    const unit = units[row.seriesIndex ?? -1];
    const role = roles[row.seriesIndex ?? -1];
    const markerSize = chrome.scale(AXIS_TOOLTIP_MARKER_PX);
    const markerGap = chrome.scale(6);
    const radius = role === 'bar' ? chrome.scale(2) : '50%';
    rows.push(
      `<div ${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}="${Number.isInteger(row.seriesIndex) ? row.seriesIndex : ''}" style="${axisTooltipSeriesColorStyle(row.color)}display: flex; align-items: center; margin-bottom: ${chrome.scale(AXIS_TOOLTIP_ROW_GAP_PX)}px;"><span style="display: inline-block; width: ${markerSize}px; height: ${markerSize}px; background-color: ${row.color ?? ''}; border-radius: ${radius}; margin-right: ${markerGap}px;"></span><span>${row.seriesName ?? ''}: ${formatVisibleChartValue(value, unit)}</span></div>`,
    );
  });
  if (!header && rows.length === 0) return '';
  const padY = chrome.scale(AXIS_TOOLTIP_PADDING_Y_PX);
  const padX = chrome.scale(8);
  const gap = chrome.scale(AXIS_TOOLTIP_HEADER_GAP_PX);
  return `<div ${ECHARTS_AXIS_TOOLTIP_HEADER_ATTR} style="padding: ${padY}px ${padX}px 0; font-weight: bold;">${header}</div><div ${ECHARTS_AXIS_TOOLTIP_BODY_ATTR} style="padding: ${gap}px ${padX}px ${padY}px;">${rows.join('')}</div>`;
};

const loadSource = (
  source: ComposedLineBarSource,
  slot: ComposedSourceSlot,
  payload: ComposedSourcePayload,
  schema: ResponseFieldDefinition[] | undefined,
  singleSeriesName: string,
  otherName: string,
  alone: boolean,
): { series: Array<Omit<NamedSeries, 'color'>>; categories: string[] } | { failed: true } | { empty: true } => {
  if (payload.failed) return { failed: true };
  const mapping = toLineBarFieldMapping(source, schema);
  let transformed = ChartDataTransformer.transformToLineBarData(payload.rows, mapping);
  if (alone && source.chartType === 'bar') {
    transformed = presentBar(transformed, readChartDisplay(source), {
      rawData: payload.rows,
      mapping,
      otherName,
    });
  }
  if (transformed.categories.length === 0) return { empty: true };
  const series = seriesFromTransform(source, slot, transformed, singleSeriesName);
  return { series, categories: transformed.categories };
};

const drawChart = (
  categories: string[],
  series: NamedSeries[],
  sources: readonly [ComposedLineBarSource, ComposedLineBarSource],
  style: LineBarSeriesStyle,
  legendSelected: Record<string, boolean> | undefined,
  splitAxis: boolean,
  chrome: ComposedChartChrome,
  plotWidth: number,
  screenScale: number,
): ComposedChartOption => {
  const painted = paintSeries(
    series,
    categories,
    style,
    (slot) => (splitAxis ? slot : 0),
    plotWidth,
    screenScale,
    sources,
  );
  const stacks = series.map((item) => (
    item.role === 'bar' && readChartDisplay(sources[item.slot]).stackBars
      ? `composed-stack-${item.slot}`
      : undefined
  ));
  const drawnSlots = new Set(series.map((item) => item.slot));
  const axisGroups = ([0, 1] as const).flatMap((slot) => {
    if (!drawnSlots.has(slot)) return [];
    const source = sources[slot];
    const display = readChartDisplay(source);
    const lines = display.referenceLines ?? [];
    const thresholds = source.thresholdColors;
    if (lines.length === 0 && !(thresholds && thresholds.length > 0)) return [];
    return [{
      yAxisIndex: splitAxis ? slot : 0,
      mergeTitle: source.mergeTitle,
      lines: lines.map((line) => ({ name: line.name, value: line.value, color: line.color })),
      thresholdColors: thresholds,
    }];
  });
  const hasLine = series.some((item) => item.role === 'line');
  const primarySplit = hasLine ? 'dashed' : 'solid';
  const yAxes = splitAxis
    ? [
      valueAxis(sources[0], chrome, primarySplit),
      valueAxis(sources[1], chrome, 'hidden'),
    ]
    : [valueAxis(sources[series[0]?.slot ?? 0], chrome, primarySplit)];
  const axisName = yAxes.some((axis) => Boolean(axis.name));
  const option: ComposedChartOption = {
    color: series.map((item) => item.color),
    animation: false,
    legend: { show: false, ...(legendSelected ? { selected: legendSelected } : {}) },
    tooltip: {
      trigger: 'axis',
      axisPointer: hasLine
        ? {
          type: 'line',
          lineStyle: {
            color: chrome.theme.axisPointerColor,
            type: 'dashed',
            width: chrome.scaleFloat(1),
          },
        }
        : { type: 'shadow' },
      enterable: true,
      confine: true,
      hideDelay: 300,
      transitionDuration: 0,
      backgroundColor: chrome.theme.tooltipBackgroundColor,
      borderWidth: 1,
      borderColor: chrome.theme.tooltipBorderColor,
      extraCssText: `box-shadow: ${chrome.theme.tooltipShadow};`,
      textStyle: {
        fontSize: chrome.scale(AXIS_TOOLTIP_FONT_PX),
        color: chrome.theme.tooltipTextColor,
      },
      formatter: (params) => formatComposedTooltip(
        params,
        series.map((item) => item.unit),
        series.map((item) => item.role),
        chrome,
      ),
    },
    grid: {
      top: chrome.scale(hasLine ? (axisName ? 28 : 18) : (axisName ? 24 : 8)),
      left: chrome.scale(16),
      right: chrome.scale(splitAxis ? 40 : 16),
      bottom: chrome.scale(8),
      containLabel: true,
    },
    xAxis: categoryAxis(categories, chrome),
    yAxis: yAxes.length === 1 ? yAxes[0] : yAxes,
    series: painted,
  };
  applyBarLineGuides({
    series: option.series as Array<BuiltLineBarSeries & { data?: unknown[] }>,
    yAxis: yAxes[0],
    yAxes,
  }, {
    chart: 'bar',
    display: {},
    data: { categories },
    scale: style.scale,
    scaleFloat: style.scaleFloat,
    seriesStack: stacks,
    axisReferenceLines: axisGroups,
  });
  return option;
};

export const composeLineBarOption = (input: ComposeLineBarOptionInput): ComposedDraw => {
  const style = input.style ?? defaultStyle();
  const chrome = input.chrome ?? defaultChrome();
  const otherName = input.otherName ?? '';
  const loaded = ([0, 1] as const).map((slot) => loadSource(
    input.config.sources[slot],
    slot,
    input.payloads[slot],
    input.schemas?.[slot],
    input.singleSeriesName,
    otherName,
    false,
  ));
  const sourceErrors: ComposedSourceError[] = [];
  ([0, 1] as const).forEach((slot) => {
    const result = loaded[slot];
    if (result && 'failed' in result) {
      sourceErrors.push({ slot, name: input.config.sources[slot].mergeTitle });
    }
  });

  const ready = loaded.map((result, index) => (
    result && 'series' in result ? { slot: index as ComposedSourceSlot, ...result } : null
  ));
  const drawable = ready.filter((item): item is NonNullable<typeof item> => item !== null);
  if (drawable.length === 0) {
    return { kind: 'empty', legend: [], colors: [], sourceErrors };
  }

  if (drawable.length === 1) {
    const only = drawable[0];
    const source = input.config.sources[only.slot];
    const alone = loadSource(
      source,
      only.slot,
      input.payloads[only.slot],
      input.schemas?.[only.slot],
      input.singleSeriesName,
      otherName,
      true,
    );
    if (!('series' in alone)) {
      return { kind: 'empty', legend: [], colors: [], sourceErrors };
    }
    const paletteColors = only.slot === 0
      ? assignColors(alone.series.length, 0, input.palette)[0]
      : assignColors(0, alone.series.length, input.palette)[1];
    const colored: NamedSeries[] = alone.series
      .map((item, index) => ({
        ...item,
        color: paletteColors[index] ?? paletteAt(input.palette, index),
      }))
      ;
    if (colored.length === 0) {
      return { kind: 'empty', legend: [], colors: [], sourceErrors };
    }
    const option = drawChart(
      alone.categories,
      colored,
      input.config.sources,
      style,
      input.legendSelected,
      false,
      chrome,
      input.plotWidth ?? Number.POSITIVE_INFINITY,
      input.screenScale ?? 1,
    );
    return {
      kind: 'chart',
      option,
      legend: colored.map(legendItem),
      colors: colored.map((item) => item.color),
      sourceErrors,
    };
  }

  const initiator = ready[0];
  const partner = ready[1];
  if (!initiator || !partner) {
    return { kind: 'empty', legend: [], colors: [], sourceErrors };
  }
  const aligned = alignComposedCategories({
    initiator: {
      role: input.config.sources[0].chartType,
      display: readChartDisplay(input.config.sources[0]),
      data: toChart(initiator.categories, initiator.series),
    },
    partner: {
      role: input.config.sources[1].chartType,
      display: readChartDisplay(input.config.sources[1]),
      data: toChart(partner.categories, partner.series),
    },
  });
  if (aligned.kind === 'no-overlap') {
    return { kind: 'no-overlap', legend: [], colors: [], sourceErrors };
  }
  const namedPartner = suffixPartnerNames(
    initiator.series,
    partner.series,
    input.config.sources[1].mergeTitle,
  );
  const [initiatorColors, partnerColors] = assignColors(
    initiator.series.length,
    namedPartner.length,
    input.palette,
  );
  const project = (
    chart: LineBarChartData,
    series: Array<Omit<NamedSeries, 'color'>>,
    colors: string[],
  ): NamedSeries[] => series.map((item, index) => {
    const alignedSeries = chart.series?.find((row) => row.name === hiddenId(item.slot, item.seriesKey));
    return {
      ...item,
      color: colors[index] ?? paletteAt(input.palette, index),
      points: alignedSeries?.points,
      data: (alignedSeries?.data ?? aligned.categories.map(() => null)).map(finiteOrNull),
    };
  });
  const colored = [
    ...project(aligned.initiator, initiator.series, initiatorColors),
    ...project(aligned.partner, namedPartner, partnerColors),
  ];
  if (colored.length === 0) {
    return { kind: 'empty', legend: [], colors: [], sourceErrors };
  }
  const splitAxis = !unitsShareAxis(input.config.sources[0], input.config.sources[1]);
  const option = drawChart(
    aligned.categories,
    colored,
    input.config.sources,
    style,
    input.legendSelected,
    splitAxis,
    chrome,
    input.plotWidth ?? Number.POSITIVE_INFINITY,
    input.screenScale ?? 1,
  );
  return {
    kind: 'chart',
    option,
    legend: colored.map(legendItem),
    colors: colored.map((item) => item.color),
    sourceErrors,
  };
};

const csvCell = (value: number | null, unit: ChartValueFormatConfig): string => {
  if (value == null) return '';
  return formatVisibleChartValue(value, unit);
};

export const buildComposedLineBarCsv = (
  input: ComposeLineBarOptionInput & { labels: ComposedCsvLabels },
): ComposedCsvTable | null => {
  const loaded = ([0, 1] as const).map((slot) => loadSource(
    input.config.sources[slot],
    slot,
    input.payloads[slot],
    input.schemas?.[slot],
    input.singleSeriesName,
    input.otherName ?? '',
    input.payloads[slot].failed === true
      || input.payloads[slot === 0 ? 1 : 0].failed === true,
  ));
  if (loaded.every((item) => !item || !('series' in item))) return null;
  const initiator = loaded[0] && 'series' in loaded[0] ? loaded[0] : null;
  const partner = loaded[1] && 'series' in loaded[1] ? loaded[1] : null;
  if (!initiator || !partner) {
    const only = initiator ?? partner;
    if (!only) return null;
    const timeAxis = ChartDataTransformer.shouldFormatAsTimeDimension(only.categories);
    return {
      headers: [
        timeAxis ? input.labels.time : input.labels.dimension,
        ...only.series.map((item) => item.name),
      ],
      rows: only.categories.map((category, index) => [
        category,
        ...only.series.map((item) => csvCell(finiteOrNull(item.data[index]), item.unit)),
      ]),
    };
  }
  const aligned = alignComposedCategories({
    initiator: {
      role: input.config.sources[0].chartType,
      display: readChartDisplay(input.config.sources[0]),
      data: toChart(initiator.categories, initiator.series),
    },
    partner: {
      role: input.config.sources[1].chartType,
      display: readChartDisplay(input.config.sources[1]),
      data: toChart(partner.categories, partner.series),
    },
  });
  if (aligned.kind === 'no-overlap') return null;
  const namedPartner = suffixPartnerNames(
    initiator.series,
    partner.series,
    input.config.sources[1].mergeTitle,
  );
  const columns = [
    ...initiator.series.map((item) => ({ ...item, chart: aligned.initiator })),
    ...namedPartner.map((item) => ({ ...item, chart: aligned.partner })),
  ];
  const timeAxis = ChartDataTransformer.shouldFormatAsTimeDimension(aligned.categories);
  return {
    headers: [
      timeAxis ? input.labels.time : input.labels.dimension,
      ...columns.map((item) => item.name),
    ],
    rows: aligned.categories.map((category, index) => [
      category,
      ...columns.map((item) => {
        const row = item.chart.series?.find((series) => series.name === hiddenId(item.slot, item.seriesKey));
        return csvCell(finiteOrNull(row?.data[index]), item.unit);
      }),
    ]),
  };
};
