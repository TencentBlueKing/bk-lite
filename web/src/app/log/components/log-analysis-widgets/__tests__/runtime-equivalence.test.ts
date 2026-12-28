import { describe, expect, it } from 'vitest';
import { ChartDataTransformer } from '@/app/log/utils/chartDataTransform';
import { formatNumericValue } from '@/app/log/utils/common';

const rows = [
  { _time: '2025-06-01 10:05', host: 'b', count: '2.345', latency: 3 },
  { _time: '2025-06-01 10:00', host: 'a', count: '1.2', latency: null },
  { _time: '2025-06-01 10:00', host: 'b', count: null, latency: 4 },
];

describe('log widget data', () => {
  it('aligns category series, fills missing points and uses the first series for pie charts', () => {
    const input = [
      { namespace_id: 'one', data: [['alpha', 2], ['beta', 0]] },
      { namespace_id: 'two', data: [['beta', 3]] },
    ];
    expect(ChartDataTransformer.transformToLineBarData(input)).toEqual({
      categories: ['alpha', 'beta'],
      series: [{ name: 'one', data: [2, 0] }, { name: 'two', data: [0, 3] }],
    });
    expect(ChartDataTransformer.transformToPieData(input)).toEqual([
      { name: 'alpha', value: 2 }, { name: 'beta', value: 0 },
    ]);
  });

  it('preserves time order, null gaps and the first appearance of each series', () => {
    const fields = { key: 'host', value: 'count', lineField: 'latency' };
    const transform = (type: 'single' | 'dual' | 'multiple') =>
      ChartDataTransformer.transformToLineBarData(rows, { type, ...fields });
    expect(transform('single').values).toEqual([1.2, null, 2.35]);
    expect(transform('dual').series).toEqual([
      { name: 'count', data: [1.2, null, 2.35] },
      { name: 'latency', data: [null, 4, 3] },
    ]);
    expect(transform('multiple')).toEqual({
      categories: ['06-01 10:00:00', '06-01 10:05:00'],
      series: [{ name: 'b', data: [null, 2.35] }, { name: 'a', data: [1.2, null] }],
    });
  });

  it('distinguishes missing values from whitespace and zero', () => {
    expect([null, undefined, '', ' ', '2.345', 'alpha', 0, Infinity].map(formatNumericValue))
      .toEqual(['--', '--', '--', ' ', 2.35, 'alpha', 0, Infinity]);
  });
});
