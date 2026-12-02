/**
 * 合成图折线的空心圆点。
 * 直径不超过 8px（再乘大屏倍数），同时不超过相邻类目间距的 28%，
 * 也不超过绘图区宽度的 2.2%。小于 4px 就会叠住趋势线，这时不常驻，
 * 但保留 emptyCircle 和可点的尺寸，轴悬停仍会画出这个点。
 */
export const COMPOSED_LINE_SYMBOL_MAX_PX = 8;
export const COMPOSED_LINE_SYMBOL_MIN_PX = 4;
const SPACING_RATIO = 0.28;
const WIDTH_RATIO = 0.022;
const PLOT_CHROME_PX = 16 + 40 + 48;

export interface ComposedLinePointMark {
  showSymbol: boolean;
  showAllSymbol: boolean;
  symbol: 'emptyCircle';
  symbolSize: number;
}

const roundTenth = (value: number) => Math.round(value * 10) / 10;

export const resolveComposedLinePointMark = ({
  plotWidth,
  categoryCount,
  screenScale = 1,
}: {
  plotWidth: number;
  categoryCount: number;
  screenScale?: number;
}): ComposedLinePointMark => {
  const scale = Number.isFinite(screenScale) && screenScale > 0 ? screenScale : 1;
  const maxSize = COMPOSED_LINE_SYMBOL_MAX_PX * scale;
  const minSize = COMPOSED_LINE_SYMBOL_MIN_PX * scale;
  const count = Number.isFinite(categoryCount) ? categoryCount : 0;
  if (!Number.isFinite(plotWidth)) {
    return {
      showSymbol: count > 0,
      showAllSymbol: count > 0,
      symbol: 'emptyCircle',
      symbolSize: maxSize,
    };
  }
  const width = plotWidth;
  const gaps = Math.max(count - 1, 1);
  const spacing = count <= 1 ? width : width / gaps;
  const fitted = Math.min(maxSize, spacing * SPACING_RATIO, width * WIDTH_RATIO);
  if (!(width > 0) || count <= 0 || fitted < minSize) {
    return {
      showSymbol: false,
      showAllSymbol: false,
      symbol: 'emptyCircle',
      symbolSize: maxSize,
    };
  }
  return {
    showSymbol: true,
    showAllSymbol: true,
    symbol: 'emptyCircle',
    symbolSize: roundTenth(fitted),
  };
};

/** 容器宽度扣掉坐标轴占位，得到还没布局完成时的绘图区估计。 */
export const estimateComposedPlotWidth = (containerWidth: number, screenScale = 1) => {
  const scale = Number.isFinite(screenScale) && screenScale > 0 ? screenScale : 1;
  const width = Number.isFinite(containerWidth) ? containerWidth : 0;
  return Math.max(0, Math.round(width - PLOT_CHROME_PX * scale));
};

export const readComposedPlotWidth = (chart: unknown): number | null => {
  if (!chart || typeof chart !== 'object') return null;
  const getModel = (chart as { getModel?: () => unknown }).getModel;
  if (typeof getModel !== 'function') return null;
  const model = getModel.call(chart) as {
    getComponent?: (name: string, index: number) => {
      coordinateSystem?: { getRect?: () => { width?: number } };
    };
  } | null;
  const rect = model?.getComponent?.('grid', 0)?.coordinateSystem?.getRect?.();
  const width = rect?.width;
  return typeof width === 'number' && Number.isFinite(width) && width > 0 ? Math.round(width) : null;
};
