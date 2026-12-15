import { describe, expect, it } from 'vitest';

import { toComposedValueConfig } from '@/app/ops-analysis/composedLineBar/config';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import type { LayoutItem } from '@/app/ops-analysis/types/dashBoard';
import { collectNamespaceIdsFromLayout } from '@/app/ops-analysis/utils/namespaceFilter';

const source = (id: number, namespaces: number[]) => ({
  id,
  namespaces,
} as DatasourceItem);

describe('collectNamespaceIdsFromLayout', () => {
  it('reads a single chart from its top-level data source', () => {
    const ids = collectNamespaceIdsFromLayout(
      [{ valueConfig: { chartType: 'line', dataSource: 1 } } as LayoutItem],
      [source(1, [4, 5])],
    );
    expect([...ids].sort()).toEqual([4, 5]);
  });

  it('reads both sources of a composed chart', () => {
    const saved = toComposedValueConfig({
      sources: [
        {
          chartType: 'line',
          dataSource: 1,
          dimensionField: 'day',
          valueField: 'n',
          mergeTitle: '甲',
          x: 0,
          y: 0,
          w: 4,
          h: 4,
          groupId: null,
        },
        {
          chartType: 'bar',
          dataSource: 2,
          dimensionField: 'day',
          valueField: 'n',
          mergeTitle: '乙',
          x: 4,
          y: 0,
          w: 4,
          h: 4,
          groupId: null,
        },
      ],
    });
    expect(saved.ok).toBe(true);
    if (!saved.ok) return;
    const ids = collectNamespaceIdsFromLayout(
      [{ valueConfig: saved.valueConfig } as LayoutItem],
      [source(1, [9, 8]), source(2, [7])],
    );
    expect([...ids].sort()).toEqual([7, 8, 9]);
  });
});
