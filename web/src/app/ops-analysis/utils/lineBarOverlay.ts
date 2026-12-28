import { persistLineBarOverlay, type LineBarFormFields } from './lineBarFieldMapping';
import type {
  ChartFieldMapping,
  LineBarChartData,
  SeriesDataItem,
} from '@/app/ops-analysis/utils/chartDataTransform';
import {
  presentBar,
  readChartDisplay,
  type ChartDisplaySource,
} from '@/app/ops-analysis/utils/chartDisplay';
import type { ChartValueFormatConfig } from '@/app/ops-analysis/utils/chartValueFormat';
import type { BuiltLineBarSeries } from '@/app/ops-analysis/utils/lineBarSeries';
import { isReferenceGuideSeriesId } from '@/app/ops-analysis/utils/barLineGuides';
import { resolveComposedLinePointMark } from '@/app/ops-analysis/composedLineBar/lineSymbol';

export const LINE_BAR_OVERLAY_KEYS = [
  'overlayFields',
  'overlaySeriesField',
  'overlayRightAxis',
  'overlayUnit',
  'overlayUnitId',
  'overlayConversionFactor',
  'overlayDecimalPlaces',
] as const;

/** 在已合并的配置上写入整组叠加字段。未持久化的键必须从旧图清掉。 */
export function applyLineBarOverlay(target: LineBarFormFields, values: LineBarFormFields) {
  const overlay = persistLineBarOverlay(values);
  const record = target as Record<string, unknown>;
  for (const key of LINE_BAR_OVERLAY_KEYS) {
    if (overlay[key] === undefined) delete record[key];
    else record[key] = overlay[key];
  }
}

const DUAL_AXIS_THRESHOLD = 20;

export interface LineBarAxisSeries {
  overlay?: boolean;
  data?: Array<number | null>;
}

export interface LineBarAxisPlan {
  mode: 'single' | 'auto' | 'overlay';
  /** 与数据系列对齐。0 是左轴。 */
  yAxisIndex: number[];
}

/**
 * 没选叠加时，折线沿用 20 倍自动分轴，柱状不分。
 * 选了叠加且右轴关闭时不分轴。右轴打开时，叠加系列在右，主系列在左。
 */
export const planLineBarYAxis = (input: {
  chartType: 'line' | 'bar';
  series: readonly LineBarAxisSeries[];
  rightAxis: boolean;
}): LineBarAxisPlan => {
  const overlay = input.series.some((item) => item.overlay);
  if (!overlay) {
    if (input.chartType !== 'line') {
      return { mode: 'single', yAxisIndex: input.series.map(() => 0) };
    }
    const right = autoDualAxisRightIndexes(input.series);
    if (right.length === 0) {
      return { mode: 'single', yAxisIndex: input.series.map(() => 0) };
    }
    const rightSet = new Set(right);
    return {
      mode: 'auto',
      yAxisIndex: input.series.map((_, index) => (rightSet.has(index) ? 1 : 0)),
    };
  }
  if (!input.rightAxis) {
    return { mode: 'single', yAxisIndex: input.series.map(() => 0) };
  }
  return {
    mode: 'overlay',
    yAxisIndex: input.series.map((item) => (item.overlay ? 1 : 0)),
  };
};

const autoDualAxisRightIndexes = (series: readonly LineBarAxisSeries[]): number[] => {
  if (series.length < 2) return [];
  const seriesMaxValues = series.map((item) => {
    const nums = (item.data || []).filter((value): value is number => (
      typeof value === 'number' && value > 0
    ));
    return nums.length > 0 ? Math.max(...nums) : 0;
  });
  const maxVal = Math.max(...seriesMaxValues);
  const positive = seriesMaxValues.filter((value) => value > 0);
  const minVal = positive.length > 0 ? Math.min(...positive) : 0;
  if (!(minVal > 0 && maxVal / minVal >= DUAL_AXIS_THRESHOLD)) return [];
  const threshold = maxVal / DUAL_AXIS_THRESHOLD;
  const large = new Set(
    seriesMaxValues.flatMap((value, index) => (value >= threshold ? [index] : [])),
  );
  return series.map((_, index) => index).filter((index) => !large.has(index));
};

export const overlayValueFormat = (config?: {
  overlayUnit?: string;
  overlayUnitId?: string;
  overlayConversionFactor?: number;
  overlayDecimalPlaces?: number;
}): ChartValueFormatConfig => ({
  unit: config?.overlayUnit,
  unitId: config?.overlayUnitId,
  conversionFactor: config?.overlayConversionFactor,
  decimalPlaces: config?.overlayDecimalPlaces,
});

export const lineBarPointFormat = (
  config: ChartValueFormatConfig & {
    overlayRightAxis?: boolean;
    overlayUnit?: string;
    overlayUnitId?: string;
    overlayConversionFactor?: number;
    overlayDecimalPlaces?: number;
  } | undefined,
  series: { overlay?: true } | undefined,
): ChartValueFormatConfig | undefined => {
  if (series?.overlay && config?.overlayRightAxis === true) {
    return overlayValueFormat(config);
  }
  return config;
};

/** 柱是方块，线是圆点。纯折线或纯柱与原来的标记一致。 */
export const lineBarTooltipMarkerRadius = (
  seriesType: string | undefined,
  scaledSquare: number,
): string => (seriesType === 'bar' ? `${scaledSquare}px` : '50%');

export const overlaySeriesStack = (
  series: readonly { type?: string }[],
  stackBars: boolean,
): Array<string | undefined> => series.map((item) => (
  stackBars && item.type === 'bar' ? 'total' : undefined
));

export const hasOverlaySeries = (
  chart: { series?: readonly { overlay?: true }[] },
): boolean => chart.series?.some((series) => series.overlay === true) ?? false;

/**
 * 柱状图始终走 presentBar。折线只在叠了柱时才按柱侧重排。
 * 没叠时原样返回，空叠加的折线不经过条数和排序。
 */
export const presentConfiguredLineBar = (
  chart: LineBarChartData,
  config: ChartDisplaySource | undefined,
  input: {
    rawData: unknown;
    mapping: ChartFieldMapping | undefined;
    otherName: string;
    chartType: 'line' | 'bar';
  },
): LineBarChartData => {
  const overlay = hasOverlaySeries(chart);
  if (input.chartType !== 'bar' && !overlay) return chart;
  const source = { ...config, chartType: input.chartType };
  return presentBar(chart, readChartDisplay(source), {
    rawData: input.rawData,
    mapping: input.mapping,
    otherName: input.otherName,
    ...(overlay
      ? {
        barSeries: (series: SeriesDataItem) => (
          input.chartType === 'line' ? series.overlay === true : series.overlay !== true
        ),
      }
      : {}),
  });
};

/** 与合并图 categoryAxis 相同。放不下的刻度交给图表省略，不强制每个月都画出来。 */
export const OVERLAY_CATEGORY_LABEL_INTERVAL = 'auto' as const;

export const overlayLegendMark = (seriesType: string | undefined): 'line' | undefined => (
  seriesType === 'line' ? 'line' : undefined
);

export const overlayDashedPointer = (color: string, width: number) => ({
  type: 'line' as const,
  lineStyle: {
    color,
    type: 'dashed' as const,
    width,
  },
});

const BAR_Z = 2;
const LINE_Z = 3;

/**
 * 有叠加时套用合并图的折线：去掉面积，空心圆点，折线画在柱上面。
 * 平滑和柱的圆角、大屏光晕留在 buildLineBarSeries 里。
 */
export const restyleOverlayComboSeries = (
  series: BuiltLineBarSeries[],
  input: {
    plotWidth: number;
    categoryCount: number;
    screenScale?: number;
    palette: readonly string[];
  },
): void => {
  const lineMark = resolveComposedLinePointMark({
    plotWidth: input.plotWidth,
    categoryCount: input.categoryCount,
    screenScale: input.screenScale,
  });
  series.forEach((item, index) => {
    if (isReferenceGuideSeriesId(item.id)) return;
    const color = input.palette[index % Math.max(input.palette.length, 1)];
    if (item.type === 'bar') {
      item.z = BAR_Z;
      if (color) {
        item.itemStyle = { ...(item.itemStyle ?? {}), color };
      }
      return;
    }
    if (item.type !== 'line') return;
    delete item.areaStyle;
    item.z = LINE_Z;
    item.showSymbol = lineMark.showSymbol;
    item.showAllSymbol = lineMark.showAllSymbol;
    item.symbol = lineMark.symbol;
    item.symbolSize = lineMark.symbolSize;
    if (color) {
      item.itemStyle = { color };
      item.lineStyle = {
        ...(item.lineStyle ?? {}),
        color,
        type: 'solid',
      };
    }
  });
};

/** 有折线时左轴用虚线网格，右轴不画网格。 */
export const dashOverlayValueSplits = (yAxis: unknown): void => {
  const axes = Array.isArray(yAxis) ? yAxis : [yAxis];
  axes.forEach((axis, index) => {
    if (!axis || typeof axis !== 'object') return;
    const record = axis as {
      splitLine?: { show?: boolean; lineStyle?: Record<string, unknown> };
    };
    if (index > 0) {
      record.splitLine = { ...(record.splitLine ?? {}), show: false };
      return;
    }
    record.splitLine = {
      ...(record.splitLine ?? {}),
      show: true,
      lineStyle: {
        ...(record.splitLine?.lineStyle ?? {}),
        type: 'dashed',
      },
    };
  });
};
