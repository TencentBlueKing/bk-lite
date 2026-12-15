import { describe, expect, it } from 'vitest';

import { chartRows, latestPoint, rangeKpiText, readRangeSeries } from '../layered/model';
import { formatCount, formatDecimal } from '../layered/format';

describe('nginx null range points', () => {
  const series = (values: unknown[][]) => readRangeSeries({
    data: { result: [{ metric: { __name__: 'nginx_requests' }, values }] }
  })[0];

  it('keeps a trailing null and uses the previous finite point for the KPI', () => {
    const points = series([[100, '0.13'], [200, null]]).points;
    expect(points.map((point) => point.value)).toEqual([0.13, null]);
    expect(latestPoint(points)).toBe(0.13);
    expect(rangeKpiText(points, formatDecimal)).toBe('0.13');
    expect(rangeKpiText(
      [{ time: 1, value: 3 }, { time: 2, value: null }],
      (value) => formatCount(value, '')
    )).toBe('3');
  });

  it('keeps a middle null so the line can break instead of drawing zero', () => {
    const points = series([[100, '2'], [200, null], [300, '4']]).points;
    expect(points.map((point) => point.value)).toEqual([2, null, 4]);
    const rows = chartRows([{ points }]);
    expect(rows.map((row) => row.value01)).toEqual([2, null, 4]);
    expect(rows.some((row) => row.value01 === 0)).toBe(false);
  });

  it('shows -- when every point is null', () => {
    const points = series([[100, null], [200, null]]).points;
    expect(points).toHaveLength(2);
    expect(latestPoint(points)).toBeNull();
    expect(rangeKpiText(points, formatDecimal)).toBe('--');
    expect(rangeKpiText([], formatDecimal)).toBe('暂无数据');
  });
});
