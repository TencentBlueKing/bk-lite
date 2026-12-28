import type { LineBarChartData } from '@/app/ops-analysis/utils/chartDataTransform';
import { withChartLinkPoints } from '@/app/ops-analysis/utils/interactionLink';
import {
  countRenderableLinePoints,
  resolveLineSeriesPointMark,
} from '@/app/ops-analysis/utils/lineSeriesSymbol';

const LINE_SMOOTHNESS = 0.36;

export interface LineBarSeriesStyle {
  scale: (designPx: number) => number;
  scaleFloat: (designPx: number) => number;
  usesScreenChartTheme: boolean;
  lineWidth: number;
  lineOpacity: number;
  lineShadowBlur: number;
  lineShadowColor: string;
  panelBg: string;
  barShadowBlur: number;
  barShadowColor: string;
}

export interface BuiltLineBarSeries {
  id?: string;
  name: string;
  /** 图例和 tooltip 上的原名。name 在同名系列里改成稳定键。 */
  displayName?: string;
  type: 'line' | 'bar';
  data: unknown[];
  triggerEvent?: string;
  smooth?: number;
  smoothMonotone?: string;
  showSymbol?: boolean;
  showAllSymbol?: boolean;
  symbol?: string;
  symbolSize?: number;
  yAxisIndex?: number;
  z?: number;
  barMaxWidth?: number;
  lineStyle?: Record<string, unknown>;
  itemStyle?: Record<string, unknown>;
  areaStyle?: { color: unknown };
  emphasis?: Record<string, unknown>;
}

export interface BuildLineBarSeriesInput {
  data: LineBarChartData;
  role: 'line' | 'bar';
  /** 带 overlay 标记的系列用这个形状。缺省时仍全部用 role。 */
  overlayRole?: 'line' | 'bar';
  palette: readonly string[];
  singleSeriesName: string;
  style: LineBarSeriesStyle;
}

const withAlpha = (color: string, alpha: number) => {
  const normalized = color.trim();
  if (normalized.startsWith('rgba(')) {
    const parts = normalized.slice(5, -1).split(',').map((part) => part.trim());
    return `rgba(${parts[0]}, ${parts[1]}, ${parts[2]}, ${alpha})`;
  }
  if (normalized.startsWith('rgb(')) {
    const parts = normalized.slice(4, -1).split(',').map((part) => part.trim());
    return `rgba(${parts[0]}, ${parts[1]}, ${parts[2]}, ${alpha})`;
  }
  return color;
};

const seriesAreaColor = (color: string) => {
  const top = 0.12;
  return {
    type: 'linear' as const,
    x: 0,
    y: 0,
    x2: 0,
    y2: 1,
    colorStops: [
      { offset: 0, color: withAlpha(color, top) },
      { offset: 0.52, color: withAlpha(color, top * 0.4) },
      { offset: 1, color: withAlpha(color, 0) },
    ],
  };
};

const linePointMark = (data: unknown, scale: (designPx: number) => number) => {
  const mark = resolveLineSeriesPointMark(countRenderableLinePoints(data));
  return {
    showSymbol: mark.showSymbol,
    showAllSymbol: mark.showAllSymbol,
    symbol: mark.symbol,
    symbolSize: scale(mark.symbolSize),
  };
};

const lineSeries = (
  name: string,
  rawData: unknown,
  points: LineBarChartData['points'],
  color: string,
  style: LineBarSeriesStyle,
): BuiltLineBarSeries => ({
  name,
  type: 'line',
  triggerEvent: 'line',
  data: withChartLinkPoints(
    Array.isArray(rawData) ? rawData : [],
    points,
  ),
  smooth: LINE_SMOOTHNESS,
  smoothMonotone: 'x',
  ...linePointMark(rawData, style.scale),
  lineStyle: {
    width: style.scaleFloat(style.lineWidth),
    opacity: style.lineOpacity,
    shadowBlur: style.usesScreenChartTheme ? style.scale(style.lineShadowBlur) : 0,
    shadowColor: style.usesScreenChartTheme ? style.lineShadowColor : 'transparent',
  },
  itemStyle: {
    borderColor: style.panelBg,
    borderWidth: style.scaleFloat(1),
  },
  areaStyle: {
    color: seriesAreaColor(color),
  },
  emphasis: {
    focus: 'series',
    lineStyle: {
      width: style.scaleFloat(style.lineWidth + 0.8),
      shadowBlur: style.usesScreenChartTheme ? style.scale(style.lineShadowBlur + 4) : 0,
      shadowColor: style.usesScreenChartTheme ? style.lineShadowColor : 'transparent',
    },
  },
});

const barSeries = (
  name: string,
  rawData: unknown,
  points: LineBarChartData['points'],
  style: LineBarSeriesStyle,
): BuiltLineBarSeries => ({
  name,
  type: 'bar',
  data: withChartLinkPoints(
    Array.isArray(rawData) ? rawData : [],
    points,
  ),
  barMaxWidth: style.scale(40),
  itemStyle: {
    borderRadius: style.usesScreenChartTheme
      ? [style.scale(4), style.scale(4), 0, 0]
      : [2, 2, 0, 0],
    shadowBlur: style.usesScreenChartTheme ? style.scale(style.barShadowBlur) : 0,
    shadowColor: style.usesScreenChartTheme ? style.barShadowColor : 'transparent',
  },
  emphasis: {
    focus: 'series',
  },
});

const paletteColor = (palette: readonly string[], index: number) => (
  palette[index % Math.max(palette.length, 1)] ?? '#000000'
);

/**
 * Series geometry only. Stack and reference guides stay in applyBarLineGuides.
 * Ordinary lines assign the 20× axis after this returns.
 */
/** 同名系列用各自的 id 当 ECharts 系列名，避免图例按 name 把两条当成一条。 */
export const lineBarSeriesKeys = (
  series: ReadonlyArray<{ name: string; id?: string }>,
): string[] => {
  const counts = new Map<string, number>();
  series.forEach((item) => {
    counts.set(item.name, (counts.get(item.name) ?? 0) + 1);
  });
  return series.map((item, index) => (
    (counts.get(item.name) ?? 0) > 1
      ? (item.id || `${index}:${item.name}`)
      : item.name
  ));
};

export const lineBarSeriesTooltipLabel = (
  series: ReadonlyArray<{ name?: string; displayName?: string }> | undefined,
  seriesIndex: number | undefined,
  fallback: string,
): string => {
  if (typeof seriesIndex !== 'number' || !series) return fallback;
  const item = series[seriesIndex];
  return item?.displayName || item?.name || fallback;
};

export const buildLineBarSeries = ({
  data,
  role,
  overlayRole,
  palette,
  singleSeriesName,
  style,
}: BuildLineBarSeriesInput): BuiltLineBarSeries[] => {
  if (data.series) {
    const keys = lineBarSeriesKeys(data.series);
    return data.series.map((item, index) => {
      const painted = item.overlay && overlayRole ? overlayRole : role;
      const key = keys[index] || item.name;
      const series = painted === 'line'
        ? lineSeries(key, item.data, item.points, paletteColor(palette, index), style)
        : barSeries(key, item.data, item.points, style);
      if (key !== item.name) {
        series.id = key;
        series.displayName = item.name;
      }
      return series;
    });
  }
  const raw = data.values ?? [];
  return [
    role === 'line'
      ? lineSeries(singleSeriesName, raw, data.points, paletteColor(palette, 0), style)
      : barSeries(singleSeriesName, raw, data.points, style),
  ];
};
