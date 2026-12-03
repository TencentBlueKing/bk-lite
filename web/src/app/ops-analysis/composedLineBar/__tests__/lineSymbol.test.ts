import { describe, expect, it } from 'vitest';

import {
  COMPOSED_LINE_SYMBOL_MAX_PX,
  estimateComposedPlotWidth,
  readComposedPlotWidth,
  resolveComposedLinePointMark,
} from '@/app/ops-analysis/composedLineBar/lineSymbol';

describe('resolveComposedLinePointMark', () => {
  it('keeps a full hollow circle for two points on a wide plot', () => {
    const mark = resolveComposedLinePointMark({ plotWidth: 640, categoryCount: 2 });
    expect(mark).toEqual({
      showSymbol: true,
      showAllSymbol: true,
      symbol: 'emptyCircle',
      symbolSize: COMPOSED_LINE_SYMBOL_MAX_PX,
    });
  });

  it('shrinks when the plot is narrower and when points sit closer together', () => {
    const wide = resolveComposedLinePointMark({ plotWidth: 640, categoryCount: 8 });
    const narrow = resolveComposedLinePointMark({ plotWidth: 280, categoryCount: 8 });
    const dense = resolveComposedLinePointMark({ plotWidth: 640, categoryCount: 40 });
    expect(wide.showSymbol).toBe(true);
    expect(narrow.showSymbol).toBe(true);
    expect(dense.showSymbol).toBe(true);
    expect(narrow.symbolSize).toBeLessThan(wide.symbolSize);
    expect(dense.symbolSize).toBeLessThan(wide.symbolSize);
    expect(narrow.symbol).toBe('emptyCircle');
    expect(dense.symbol).toBe('emptyCircle');
  });

  it('stops drawing resident dots when they would cover the line, and keeps a hover size', () => {
    const mark = resolveComposedLinePointMark({ plotWidth: 80, categoryCount: 30 });
    expect(mark.showSymbol).toBe(false);
    expect(mark.showAllSymbol).toBe(false);
    expect(mark.symbol).toBe('emptyCircle');
    expect(mark.symbolSize).toBe(COMPOSED_LINE_SYMBOL_MAX_PX);
  });

  it('raises the ceiling with the screen scale', () => {
    const mark = resolveComposedLinePointMark({
      plotWidth: 2000,
      categoryCount: 2,
      screenScale: 2,
    });
    expect(mark.showSymbol).toBe(true);
    expect(mark.symbolSize).toBe(COMPOSED_LINE_SYMBOL_MAX_PX * 2);
  });
});

describe('composed plot width', () => {
  it('reserves axis chrome and reads the grid rect when the chart has one', () => {
    expect(estimateComposedPlotWidth(400)).toBe(400 - (16 + 40 + 48));
    expect(estimateComposedPlotWidth(80)).toBe(0);
    const chart = {
      getModel: () => ({
        getComponent: () => ({
          coordinateSystem: { getRect: () => ({ width: 276.4 }) },
        }),
      }),
    };
    expect(readComposedPlotWidth(chart)).toBe(276);
    expect(readComposedPlotWidth(null)).toBeNull();
  });
});
