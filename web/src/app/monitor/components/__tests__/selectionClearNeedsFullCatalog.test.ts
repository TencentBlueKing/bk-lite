import { describe, expect, it } from 'vitest';
import { selectionClearNeedsFullCatalog } from '@/app/monitor/components/metricSelectOptions';

describe('selectionClearNeedsFullCatalog', () => {
  it('reloads the full catalog when a search keyword is still active', () => {
    expect(selectionClearNeedsFullCatalog([], 'mem')).toBe(true);
    expect(selectionClearNeedsFullCatalog([], '  mem  ')).toBe(true);
  });

  it('keeps the local catalog when nothing was searched or a metric stays selected', () => {
    expect(selectionClearNeedsFullCatalog([], '')).toBe(false);
    expect(selectionClearNeedsFullCatalog([], '   ')).toBe(false);
    expect(selectionClearNeedsFullCatalog([12], 'mem')).toBe(false);
  });
});
