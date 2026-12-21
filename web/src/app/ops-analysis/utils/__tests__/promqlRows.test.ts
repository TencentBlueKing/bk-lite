import assert from 'node:assert/strict';
import { describe, it } from 'vitest';

import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import { processDataSourceParams } from '@/app/ops-analysis/utils/widgetDataTransform';
import { appendPromqlQuery, promqlRequestValue } from '@/app/ops-analysis/utils/promqlRows';

const queryParam = (value: ParamItem['value']): ParamItem => ({
  name: 'query',
  alias_name: 'PromQL',
  type: 'string',
  filterType: 'params',
  value,
});

describe('promql query array', () => {
  it('keeps one statement as a string and two statements as an array', () => {
    assert.equal(promqlRequestValue('up'), 'up');
    assert.equal(promqlRequestValue([{ query: 'up' }, { query: '  ' }]), 'up');
    assert.deepEqual(promqlRequestValue([
      { legend: ' 已用 ', query: ' used ' },
      { query: 'total' },
    ]), [
      { legend: '已用', query: 'used' },
      { legend: '', query: 'total' },
    ]);
  });

  it('sends the array on the declared query parameter', () => {
    const rows = [
      { legend: '已用', query: 'used' },
      { legend: '总量', query: 'total' },
    ];
    const params = processDataSourceParams({
      sourceParams: [queryParam(rows)],
      userParams: { query: rows },
    });
    assert.deepEqual(params.query, rows);
  });

  it('appends a blank row and keeps the current statement', () => {
    assert.deepEqual(appendPromqlQuery('up'), [
      { legend: '', query: 'up' },
      { legend: '', query: '' },
    ]);
    assert.equal(appendPromqlQuery([
      { legend: '已用', query: 'used' },
      { legend: '总量', query: 'total' },
    ]).length, 3);
  });

  it('sends a single statement as a string', () => {
    const params = processDataSourceParams({
      sourceParams: [queryParam('up')],
      userParams: { query: 'up' },
    });
    assert.equal(params.query, 'up');
  });

  it('keeps a legend on a single statement', () => {
    const rows = [{ legend: '在线', query: 'up' }];
    const params = processDataSourceParams({
      sourceParams: [queryParam(rows)],
      userParams: { query: rows },
    });
    assert.deepEqual(params.query, rows);
    assert.deepEqual(appendPromqlQuery(rows), [
      { legend: '在线', query: 'up' },
      { legend: '', query: '' },
    ]);
  });
});
