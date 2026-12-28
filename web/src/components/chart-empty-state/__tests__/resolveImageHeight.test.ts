import { describe, expect, it } from 'vitest';

import {
  CHART_EMPTY_IMAGE_MAX,
  resolveChartEmptyImageHeight,
} from '../resolveImageHeight';

describe('图表空态图形高度', () => {
  it('随绘图区高度缩放，并给说明留空', () => {
    expect(resolveChartEmptyImageHeight(640, 100)).toBe(40);
    expect(resolveChartEmptyImageHeight(640, 240)).toBe(96);
    expect(resolveChartEmptyImageHeight(640, 400)).toBe(CHART_EMPTY_IMAGE_MAX);
  });

  it('绘图区太矮时去掉图形', () => {
    expect(resolveChartEmptyImageHeight(640, 40)).toBe(0);
  });
});
