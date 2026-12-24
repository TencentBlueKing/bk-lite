import { describe, expect, it } from 'vitest';
import { getChartAreaKeys, limitSparklinePoints } from '../chartSeries';

describe('chart series', () => {
  it('keeps first-seen keys across sparse series and leaves sorting to the caller', () => {
    const rows = [{ time: 1, value2: 0, value10: null }, { value2: 3, avg_value: 7 }];
    expect(getChartAreaKeys(rows)).toEqual(['value2', 'value10', 'avg_value']);
  });

  it('keeps both endpoints and rounds the interior sample positions', () => {
    const values = [0, 1, 2, 3, 4, 5, 6, 7, 8];
    expect(limitSparklinePoints(values)).toBe(values);
    expect(limitSparklinePoints(values, 4)).toEqual([0, 3, 5, 8]);
    expect(limitSparklinePoints(values, 2)).toEqual([0, 8]);
    expect(limitSparklinePoints(Array.from({ length: 46 }, (_, i) => i))).toHaveLength(24);
  });
});
