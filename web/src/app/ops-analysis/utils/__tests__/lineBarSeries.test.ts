import { describe, expect, it } from 'vitest';

import { buildLineBarSeries, type LineBarSeriesStyle } from '@/app/ops-analysis/utils/lineBarSeries';

const style: LineBarSeriesStyle = {
  scale: (value) => value,
  scaleFloat: (value) => value,
  usesScreenChartTheme: false,
  lineWidth: 2,
  lineOpacity: 0.92,
  lineShadowBlur: 0,
  lineShadowColor: 'transparent',
  panelBg: '#ffffff',
  barShadowBlur: 0,
  barShadowColor: 'transparent',
};

describe('buildLineBarSeries', () => {
  it('builds line and bar geometry without stack, guides, or a value axis', () => {
    const lines = buildLineBarSeries({
      data: {
        categories: ['a'],
        series: [
          { name: 'cpu', data: [0] },
          { name: 'mem', data: [2] },
        ],
      },
      role: 'line',
      palette: ['#111111', '#222222'],
      singleSeriesName: 'value',
      style,
    });
    expect(lines.map((series) => series.type)).toEqual(['line', 'line']);
    expect(lines.map((series) => series.name)).toEqual(['cpu', 'mem']);
    expect(lines[0]?.data).toEqual([0]);
    expect(lines.every((series) => series.yAxisIndex === undefined)).toBe(true);
    expect(lines.every((series) => !('stack' in series) && !('markLine' in series))).toBe(true);

    const bars = buildLineBarSeries({
      data: { categories: ['a'], values: [0] },
      role: 'bar',
      palette: ['#111111'],
      singleSeriesName: 'value',
      style,
    });
    expect(bars).toHaveLength(1);
    expect(bars[0]?.type).toBe('bar');
    expect(bars[0]?.name).toBe('value');
    expect(bars[0]?.data).toEqual([0]);
    expect(bars[0]?.yAxisIndex).toBeUndefined();
    expect(bars.every((series) => !('stack' in series) && !('markLine' in series))).toBe(true);
  });
});
