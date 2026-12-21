import assert from 'node:assert/strict';
import test from 'node:test';

import {
  composedSourcesHardRefuse,
  listComposedProposalRefusals,
  withoutRefusedComposedWidgets,
} from '@/app/ops-analysis/composedLineBar/merge';
import { applyDashboardProposal } from '@/app/ops-analysis/utils/applyDashboardProposal';

const source = (chartType: 'line' | 'bar') => ({
  chartType,
  dataSource: 1,
  dimensionField: 'day',
  valueField: 'n',
});

const rows = (days: string[]) => days.map((day, index) => ({ day, n: index }));

test('a composed proposal is refused when the categories do not overlap or a query fails', () => {
  assert.equal(
    composedSourcesHardRefuse([source('line'), source('bar')], {
      initiator: { rows: rows(['d1']) },
      partner: { rows: rows(['z9']) },
    }),
    'no-overlap',
  );
  assert.equal(
    composedSourcesHardRefuse([source('line'), source('bar')], {
      initiator: { failed: true },
      partner: { rows: rows(['d1']) },
    }),
    'query-failed',
  );
  assert.equal(
    composedSourcesHardRefuse([source('line'), source('bar')], {
      initiator: { rows: rows(['d1', 'd2']) },
      partner: { rows: rows(['d2', 'd3']) },
    }),
    null,
  );
  assert.equal(
    composedSourcesHardRefuse(
      [{ ...source('line'), unit: '次' }, { ...source('bar'), unit: '毫秒' }],
      {
        initiator: { rows: rows(['d1', 'd2']) },
        partner: { rows: rows(['d1', 'd2']) },
      },
    ),
    null,
  );
});

test('a hard refusal skips only that composed chart and still writes the rest', async () => {
  const layout = [
    { i: 'keep-line', name: '保留', valueConfig: { chartType: 'line' as const, dataSource: 1 } },
    {
      i: 'mix',
      name: '合成',
      valueConfig: {
        chartType: 'composedLineBar' as const,
        sources: [
          { ...source('line'), valueField: 'bad' },
          { ...source('bar'), valueField: 'bad' },
        ],
      },
    },
    {
      i: 'partial',
      name: '部分重叠',
      valueConfig: {
        chartType: 'composedLineBar' as const,
        sources: [source('line'), { ...source('bar'), unit: '毫秒' }],
      },
    },
  ];
  const refusals = await listComposedProposalRefusals(layout, async (item) => (
    item.valueField === 'bad' ? { failed: true } : { rows: rows(['d1', 'd2']) }
  ));
  assert.deepEqual(refusals.map((item) => [item.i, item.reason]), [['mix', 'query-failed']]);

  const proposal = withoutRefusedComposedWidgets({ schemaVersion: '1.0', layout }, refusals);
  const stored = [{
    i: 'mix',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '合成',
    valueConfig: { chartType: 'line' as const, dataSource: 9, dimensionField: 'day', valueField: 'requests' },
  }];
  const applied = applyDashboardProposal({
    layout: stored,
    filters: [],
    filterValues: {},
    allocateId: (preferred, used) => (preferred && !used.has(preferred) ? preferred : 'new'),
    proposal,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const kept = applied.layout.find((item) => item.i === 'mix');
  assert.equal(kept && 'valueConfig' in kept && kept.valueConfig?.chartType, 'line');
  assert.equal(applied.layout.some((item) => item.i === 'partial'), true);
  assert.equal(applied.layout.some((item) => item.i === 'keep-line'), true);
});
