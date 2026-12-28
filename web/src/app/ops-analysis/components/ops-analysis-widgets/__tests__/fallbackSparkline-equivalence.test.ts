import { expect, it } from 'vitest';
import { buildFallbackSparkline as buildWidgetSparkline } from '../runtime';
import { buildFallbackSparkline as buildRawSparkline } from '@/app/ops-analysis/utils/singleValueSparkline';

it('keeps the widget sparkline rounded to two decimals', () => {
  for (const [base, baseline, seed] of [
    [null, null, 'empty'],
    [0, 0, 'zero'],
    [12.345, 10.123, 'rising'],
    [-50, -10, 'falling'],
  ] as const) {
    const raw = buildRawSparkline(base, baseline, seed);
    const widget = buildWidgetSparkline(base, baseline, seed);
    expect(raw).toHaveLength(24);
    expect(widget).toEqual(raw.map((value) => Number(value.toFixed(2))));
  }
});
