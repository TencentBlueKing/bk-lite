import { describe, expect, it, vi } from 'vitest';

import { readChartDisplay } from '@/app/ops-analysis/utils/chartDisplay';
import * as chartDisplay from '@/app/ops-analysis/utils/chartDisplay';
import type { LineBarChartData } from '@/app/ops-analysis/utils/chartDataTransform';

import { alignComposedCategories } from '@/app/ops-analysis/composedLineBar/alignment';

const chart = (
  categories: string[],
  values: Array<number | null>,
): LineBarChartData => ({ categories, values });

const barDisplay = (fields: { displayLimit?: number; sortByValue?: boolean }) =>
  readChartDisplay({ chartType: 'bar', ...fields });

describe('alignComposedCategories', () => {
  it('keeps an exact category match and a numeric zero', () => {
    const aligned = alignComposedCategories({
      initiator: { role: 'line', data: chart(['a', 'b'], [0, 2]) },
      partner: { role: 'bar', data: chart(['a', 'b'], [3, 0]) },
    });
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['a', 'b']);
    expect(aligned.initiator.values).toEqual([0, 2]);
    expect(aligned.partner.values).toEqual([3, 0]);
  });

  it('unions a partial overlap and leaves gaps null', () => {
    const aligned = alignComposedCategories({
      initiator: { role: 'line', data: chart(['a', 'b'], [1, 0]) },
      partner: { role: 'bar', data: chart(['b', 'c'], [4, 5]) },
    });
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['a', 'b', 'c']);
    expect(aligned.initiator.values).toEqual([1, 0, null]);
    expect(aligned.partner.values).toEqual([null, 4, 5]);
  });

  it('refuses a zero overlap', () => {
    expect(alignComposedCategories({
      initiator: { role: 'line', data: chart(['a'], [1]) },
      partner: { role: 'bar', data: chart(['b'], [2]) },
    })).toEqual({ kind: 'no-overlap' });
    expect(alignComposedCategories({
      initiator: { role: 'line', data: chart([], []) },
      partner: { role: 'bar', data: chart(['a'], [1]) },
    })).toEqual({ kind: 'no-overlap' });
  });

  it('sorts the union by time when every label is a date', () => {
    const aligned = alignComposedCategories({
      initiator: {
        role: 'line',
        data: chart(['2024-03-01', '2024-01-01'], [3, 1]),
      },
      partner: {
        role: 'bar',
        data: chart(['2024-02-01', '2024-01-01'], [2, 0]),
      },
    });
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['2024-01-01', '2024-02-01', '2024-03-01']);
    expect(aligned.initiator.values).toEqual([1, null, 3]);
    expect(aligned.partner.values).toEqual([0, 2, null]);
  });

  it('keeps initiator order and appends labels that exist only on the other source', () => {
    const aligned = alignComposedCategories({
      initiator: { role: 'bar', data: chart(['b', 'a'], [1, 2]) },
      partner: { role: 'line', data: chart(['a', 'c'], [3, 4]) },
    });
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['b', 'a', 'c']);
    expect(aligned.initiator.values).toEqual([1, 2, null]);
    expect(aligned.partner.values).toEqual([null, 3, 4]);
  });

  it('does not reorder the shared axis when sortByValue is set', () => {
    const aligned = alignComposedCategories({
      initiator: {
        role: 'bar',
        display: barDisplay({ sortByValue: true }),
        data: chart(['low', 'high'], [1, 100]),
      },
      partner: { role: 'line', data: chart(['low', 'mid'], [5, 6]) },
    });
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['low', 'high', 'mid']);
    expect(aligned.initiator.values).toEqual([1, 100, null]);
  });

  it('nulls only that bar source outside its display limit and keeps the other ticks', () => {
    const presentBar = vi.spyOn(chartDisplay, 'presentBar');
    const aligned = alignComposedCategories({
      initiator: {
        role: 'bar',
        display: barDisplay({ displayLimit: 1, sortByValue: true }),
        data: {
          categories: ['a', 'b', 'c'],
          series: [
            { name: 'in', data: [1, 40, 2] },
            { name: 'out', data: [1, 60, 2] },
          ],
        },
      },
      partner: {
        role: 'line',
        data: chart(['a', 'c', 'd'], [7, 8, 9]),
      },
    });
    expect(presentBar).not.toHaveBeenCalled();
    presentBar.mockRestore();
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['a', 'b', 'c', 'd']);
    expect(aligned.categories).not.toContain('其他');
    expect(aligned.initiator.series?.map((series) => series.data)).toEqual([
      [null, 40, null, null],
      [null, 60, null, null],
    ]);
    expect(aligned.partner.values).toEqual([7, null, 8, 9]);

    const firstKept = alignComposedCategories({
      initiator: {
        role: 'bar',
        display: barDisplay({ displayLimit: 1 }),
        data: chart(['a', 'b', 'c'], [1, 100, 2]),
      },
      partner: { role: 'line', data: chart(['a', 'c', 'd'], [7, 8, 9]) },
    });
    expect(firstKept.kind).toBe('aligned');
    if (firstKept.kind !== 'aligned') return;
    expect(firstKept.categories).toEqual(['a', 'b', 'c', 'd']);
    expect(firstKept.initiator.values).toEqual([1, null, null, null]);
    expect(firstKept.partner.values).toEqual([7, null, 8, 9]);
  });

  it('skips the bar limit when that source is a time axis', () => {
    const aligned = alignComposedCategories({
      initiator: {
        role: 'bar',
        display: barDisplay({ displayLimit: 1, sortByValue: true }),
        data: chart(['2024-02-01', '2024-01-01'], [9, 1]),
      },
      partner: { role: 'line', data: chart(['2024-01-01', '2024-03-01'], [4, 5]) },
    });
    expect(aligned.kind).toBe('aligned');
    if (aligned.kind !== 'aligned') return;
    expect(aligned.categories).toEqual(['2024-01-01', '2024-02-01', '2024-03-01']);
    expect(aligned.initiator.values).toEqual([1, 9, null]);
    expect(aligned.partner.values).toEqual([4, null, 5]);
  });
});
