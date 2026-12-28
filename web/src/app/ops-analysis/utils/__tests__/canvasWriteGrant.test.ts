import assert from 'node:assert/strict';
import test from 'node:test';

import type { DashboardWidgetLayoutItem } from '@/app/ops-analysis/types/dashBoard';
import { applyDashboardProposal } from '../applyDashboardProposal';
import { changedAppliedIds, diffCanvasWrite } from '../canvasWriteDiff';
import { restoreCanvasByGrant } from '../canvasWriteGrant';
import { buildWidgetRequestParams } from '../widgetDataTransform';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const widget: DashboardWidgetLayoutItem = {
  i: 'host',
  x: 0,
  y: 0,
  w: 8,
  h: 10,
  name: '主机总数',
  valueConfig: {
    chartType: 'single',
    dataSource: 9,
    dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }],
  },
};

test('title-only grant restores an unauthorized height change after merge', () => {
  const applied = applyDashboardProposal({
    layout: [widget],
    filters: [],
    filterValues: {},
    proposal: { schemaVersion: '1.0', layout: [{ i: 'host', name: '服务器总数', h: 14 }] },
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: applied.layout,
    proposal: { layout: [{ i: 'host', name: '服务器总数', h: 14 }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: applied.layout,
    diffs,
    grant: { grants: [{ target: 'host', fields: ['name'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const after = restored.nodes.find((item) => (item as { i?: string }).i === 'host') as typeof widget;
  assert.equal(after.name, '服务器总数');
  assert.equal(after.h, 10);
  assert.deepEqual(buildWidgetRequestParams({ config: after.valueConfig }), { limit: 10 });
});

test('legal display change stays when the same proposal also changes a binding', () => {
  const applied = applyDashboardProposal({
    layout: [widget],
    filters: [],
    filterValues: {},
    proposal: {
      schemaVersion: '1.0',
      layout: [{ i: 'host', name: '服务器总数', valueConfig: { dataSource: 3 } }],
    },
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: applied.layout,
    proposal: { layout: [{ i: 'host', name: '服务器总数' }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: applied.layout,
    diffs,
    grant: { grants: [{ target: 'host', fields: ['name'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const after = restored.nodes.find((item) => (item as { i?: string }).i === 'host') as typeof widget;
  assert.equal(after.name, '服务器总数');
  assert.equal(after.valueConfig.dataSource, 9);
});

test('keep restores a deleted widget but still allows a granted color change', () => {
  const cpu = { ...widget, i: 'cpu', name: 'CPU', valueConfig: { ...widget.valueConfig, color: 'red' } };
  const after = { ...cpu, valueConfig: { ...cpu.valueConfig, color: 'blue' } };
  const diffs = diffCanvasWrite({
    beforeNodes: [cpu],
    afterNodes: [after],
    proposal: { layout: [{ i: 'cpu', valueConfig: { color: 'blue' } }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [cpu],
    afterNodes: [after],
    diffs,
    grant: {
      grants: [{ target: 'cpu', fields: ['color'] }],
      exclude: [],
      keep: ['cpu'],
      values: {},
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof cpu;
  assert.equal(node.valueConfig.color, 'blue');
});

test('switching datasource does not restore the previous source params', () => {
  const before = widget;
  const after = {
    ...widget,
    valueConfig: {
      ...widget.valueConfig,
      dataSource: 3,
      dataSourceParams: [{ name: 'region', alias_name: '区域', value: 'cn' }],
    },
  };
  const diffs = diffCanvasWrite({
    beforeNodes: [before],
    afterNodes: [after],
    proposal: { layout: [{ i: 'host', valueConfig: after.valueConfig }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: [after],
    diffs,
    grant: { grants: [{ target: 'host', fields: ['dataSource'] }], exclude: [], values: { host: { limit: 10 } } },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof widget;
  assert.equal(node.valueConfig.dataSource, 3);
  assert.deepEqual(buildWidgetRequestParams({ config: node.valueConfig }), { region: 'cn' });
});

test('background-only grant still restores an unauthorized height change', () => {
  const after = { ...widget, h: 16 };
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: [after],
    beforeOtherConfig: { background: 'white' },
    afterOtherConfig: { background: 'navy' },
    proposal: { layout: [{ i: 'host', h: 16 }], otherConfig: { background: 'navy' } },
  });
  assert.equal(diffs.some((item) => item.field === 'otherConfig'), true);
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [after],
    diffs,
    grant: { grants: [{ target: '*', fields: ['otherConfig'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof widget;
  assert.equal(node.h, 10);
});

test('explicit keep restores a deleted widget even when the grant also allows delete', () => {
  const cpu = { ...widget, i: 'cpu', name: 'CPU' };
  const mem = { ...widget, i: 'mem', name: '内存' };
  const restored = restoreCanvasByGrant({
    beforeNodes: [cpu, mem],
    afterNodes: [mem],
    diffs: [{ i: 'cpu', field: 'removed', kind: 'submitted', before: cpu, after: undefined }],
    grant: {
      grants: [{ target: 'cpu', fields: ['removed'], delete: true }, { target: 'mem', fields: ['name'] }],
      exclude: [],
      keep: ['CPU'],
      values: {},
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  assert.equal(restored.nodes.some((item) => (item as { i?: string }).i === 'cpu'), true);
});

test('named grant target still restores an unauthorized height change', () => {
  const applied = applyDashboardProposal({
    layout: [widget],
    filters: [],
    filterValues: {},
    proposal: { schemaVersion: '1.0', layout: [{ i: 'host', name: '服务器总数', h: 14 }] },
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: applied.layout,
    proposal: { layout: [{ i: 'host', name: '服务器总数', h: 14 }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: applied.layout,
    diffs,
    grant: { grants: [{ target: '主机总数', fields: ['name'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const after = restored.nodes.find((item) => (item as { i?: string }).i === 'host') as typeof widget;
  assert.equal(after.name, '服务器总数');
  assert.equal(after.h, 10);
});

test('title-only grant removes an unauthorized new widget after merge', () => {
  const extra = { ...widget, i: 'extra', name: '额外组件' };
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: [widget, extra],
    proposal: { layout: [{ i: 'host', name: '服务器总数' }, { i: 'extra', name: '额外组件' }] },
  });
  assert.equal(diffs.some((item) => item.i === 'extra' && item.field === 'created' && item.kind === 'submitted'), true);
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [{ ...widget, name: '服务器总数' }, extra],
    diffs,
    grant: { grants: [{ target: 'host', fields: ['name'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  assert.equal(restored.nodes.some((item) => (item as { i?: string }).i === 'extra'), false);
});

test('limit grant restores an unauthorized model param in the query body', () => {
  const before = {
    ...widget,
    i: 'rank',
    valueConfig: {
      chartType: 'topN',
      dataSource: 9,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }, { name: 'model', alias_name: '模型', value: 'host' }],
    },
  };
  const after = {
    ...before,
    valueConfig: {
      ...before.valueConfig,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 20 }, { name: 'model', alias_name: '模型', value: 'mysql' }],
    },
  };
  const diffs = diffCanvasWrite({
    beforeNodes: [before],
    afterNodes: [after],
    proposal: { layout: [{ i: 'rank', valueConfig: after.valueConfig }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: [after],
    diffs,
    grant: { grants: [{ target: 'rank', fields: ['dataSourceParams'] }], exclude: [], values: { rank: { limit: 20 } } },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof before;
  assert.deepEqual(buildWidgetRequestParams({ config: node.valueConfig }), { limit: 20, model: 'host' });
});

test('create grant does not keep an edit of an existing widget', () => {
  const after = { ...widget, valueConfig: { ...widget.valueConfig, dataSource: 3 } };
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: [after],
    proposal: { layout: [{ i: 'host', valueConfig: { dataSource: 3 } }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [after],
    diffs,
    grant: { grants: [{ target: '*', fields: ['*'], create: true }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof widget;
  assert.equal(node.valueConfig.dataSource, 9);
});

test('clearing a granted param keeps the empty value', () => {
  const after = {
    ...widget,
    valueConfig: {
      ...widget.valueConfig,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: '' }],
    },
  };
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: [after],
    proposal: { layout: [{ i: 'host', valueConfig: after.valueConfig }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [after],
    diffs,
    grant: { grants: [{ target: 'host', fields: ['dataSourceParams'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof widget;
  assert.equal(node.valueConfig.dataSourceParams?.[0]?.value, '');
});

test('relative growth keeps a larger height and restores a smaller one', () => {
  const larger = { ...widget, h: 14 };
  const smaller = { ...widget, h: 6 };
  const grant = { grants: [{ target: 'host', fields: ['h'] }], exclude: [], values: { host: { h: { compare: 'gt' } } } };
  const grown = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [larger],
    diffs: diffCanvasWrite({ beforeNodes: [widget], afterNodes: [larger], proposal: { layout: [{ i: 'host', h: 14 }] } }),
    grant,
  });
  const shrunk = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [smaller],
    diffs: diffCanvasWrite({ beforeNodes: [widget], afterNodes: [smaller], proposal: { layout: [{ i: 'host', h: 6 }] } }),
    grant,
  });
  assert.equal(grown.ok, true);
  assert.equal(shrunk.ok, true);
  if (!grown.ok || !shrunk.ok) return;
  assert.equal((grown.nodes[0] as typeof widget).h, 14);
  assert.equal((shrunk.nodes[0] as typeof widget).h, 10);
});

test('widget star grant restores an unauthorized background change', () => {
  const diffs = diffCanvasWrite({
    beforeNodes: [widget],
    afterNodes: [widget],
    beforeOtherConfig: { background: 'white' },
    afterOtherConfig: { background: 'navy' },
    proposal: { layout: [{ i: 'host' }], otherConfig: { background: 'navy' } },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [widget],
    afterNodes: [widget],
    diffs,
    grant: { grants: [{ target: 'host', fields: ['*'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  assert.deepEqual(restored.top?.otherConfig, { background: 'white' });
});

test('legal autoScroll and shorthand limit stay when both are granted', () => {
  const before = {
    ...widget,
    i: 'rank-topn',
    name: '各模型实例数 TopN',
    valueConfig: {
      chartType: 'topN',
      dataSource: 24,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 5 }, { name: 'classification_id', alias_name: '模型分类', value: 'all' }],
      autoScroll: false,
    },
  };
  const after = {
    ...before,
    valueConfig: {
      ...before.valueConfig,
      autoScroll: true,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }, { name: 'classification_id', alias_name: '模型分类', value: 'all' }],
    },
  };
  const diffs = diffCanvasWrite({
    beforeNodes: [before],
    afterNodes: [after],
    proposal: { layout: [{ i: 'rank-topn', valueConfig: { autoScroll: true, dataSourceParams: [{ name: 'limit', value: 10 }] } }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: [after],
    diffs,
    grant: {
      grants: [{ target: 'rank-topn', fields: ['autoScroll', 'limit'] }],
      exclude: [],
      values: { 'rank-topn': { limit: 10, autoScroll: true } },
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof before;
  assert.equal(node.valueConfig.autoScroll, true);
  assert.deepEqual(buildWidgetRequestParams({ config: node.valueConfig }), { limit: 10, classification_id: 'all' });
});

test('authorized array and object values stay when contents match a new reference', () => {
  const before = {
    ...widget,
    i: 'rank',
    valueConfig: {
      chartType: 'topN',
      dataSource: 9,
      dataSourceParams: [
        { name: 'models', alias_name: '模型', value: ['host'] },
        { name: 'filter', alias_name: '过滤', value: { env: 'prod' } },
      ],
    },
  };
  const afterModels = ['mysql', 'redis'];
  const afterFilter = { env: 'prod', region: 'east' };
  const expectedModels = ['mysql', 'redis'];
  const expectedFilter = { env: 'prod', region: 'east' };
  const after = {
    ...before,
    valueConfig: {
      ...before.valueConfig,
      dataSourceParams: [
        { name: 'models', alias_name: '模型', value: afterModels },
        { name: 'filter', alias_name: '过滤', value: afterFilter },
      ],
    },
  };
  const diffs = diffCanvasWrite({
    beforeNodes: [before],
    afterNodes: [after],
    proposal: { layout: [{ i: 'rank', valueConfig: after.valueConfig }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: [after],
    diffs,
    grant: {
      grants: [{ target: 'rank', fields: ['dataSourceParams'] }],
      exclude: [],
      values: { rank: { models: expectedModels, filter: expectedFilter } },
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof before;
  const params = node.valueConfig.dataSourceParams || [];
  assert.deepEqual(params.find((item) => item.name === 'models')?.value, ['mysql', 'redis']);
  assert.deepEqual(params.find((item) => item.name === 'filter')?.value, { env: 'prod', region: 'east' });
  assert.equal(restored.restored.some((item) => item.field.includes('models') || item.field.includes('filter')), false);
});

test('authorized array values restore when contents differ from the grant', () => {
  const before = {
    ...widget,
    i: 'rank',
    valueConfig: {
      chartType: 'topN',
      dataSource: 9,
      dataSourceParams: [{ name: 'models', alias_name: '模型', value: ['host'] }],
    },
  };
  const after = {
    ...before,
    valueConfig: {
      ...before.valueConfig,
      dataSourceParams: [{ name: 'models', alias_name: '模型', value: ['oracle'] }],
    },
  };
  const diffs = diffCanvasWrite({
    beforeNodes: [before],
    afterNodes: [after],
    proposal: { layout: [{ i: 'rank', valueConfig: after.valueConfig }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: [after],
    diffs,
    grant: {
      grants: [{ target: 'rank', fields: ['dataSourceParams'] }],
      exclude: [],
      values: { rank: { models: ['mysql', 'redis'] } },
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof before;
  assert.deepEqual(node.valueConfig.dataSourceParams?.[0]?.value, ['host']);
});

test('granted close stays closed when a trueOnly field is deleted', () => {
  const cases = [
    {
      id: 'rank-topn',
      chartType: 'topN' as const,
      field: 'autoScroll',
      beforeConfig: { chartType: 'topN' as const, dataSource: 24, autoScroll: true },
    },
    {
      id: 'bar-1',
      chartType: 'bar' as const,
      field: 'sortByValue',
      beforeConfig: { chartType: 'bar' as const, dataSource: 1, dimensionField: 'name', valueField: 'count', sortByValue: true },
    },
    {
      id: 'bar-1',
      chartType: 'bar' as const,
      field: 'stackBars',
      beforeConfig: { chartType: 'bar' as const, dataSource: 1, dimensionField: 'name', valueField: 'count', stackBars: true },
    },
  ];
  cases.forEach((item) => {
    const before = {
      ...widget,
      i: item.id,
      valueConfig: item.beforeConfig,
    };
    const afterConfig = { ...item.beforeConfig };
    delete afterConfig[item.field as keyof typeof afterConfig];
    const after = { ...before, valueConfig: afterConfig };
    const diffs = diffCanvasWrite({
      beforeNodes: [before],
      afterNodes: [after],
      proposal: { layout: [{ i: item.id, valueConfig: { [item.field]: false } }] },
    });
    const restored = restoreCanvasByGrant({
      beforeNodes: [before],
      afterNodes: [after],
      diffs,
      grant: {
        grants: [{ target: item.id, fields: [item.field] }],
        exclude: [],
        values: { [item.id]: { [item.field]: false } },
      },
    });
    assert.equal(restored.ok, true, item.field);
    if (!restored.ok) return;
    const node = restored.nodes[0] as typeof before;
    assert.equal(item.field in (node.valueConfig || {}), false, item.field);
    assert.equal(restored.restored.some((diff) => diff.field === `valueConfig.${item.field}`), false, item.field);
  });
});

test('granted open still restores when the trueOnly field was not turned on', () => {
  const before = {
    ...widget,
    i: 'rank-topn',
    valueConfig: { chartType: 'topN' as const, dataSource: 24 },
  };
  const after = {
    ...before,
    valueConfig: { chartType: 'topN' as const, dataSource: 24 },
  };
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: [{ ...after, valueConfig: { ...after.valueConfig, autoScroll: false } }],
    diffs: [{ i: 'rank-topn', field: 'valueConfig.autoScroll', kind: 'submitted', before: undefined, after: false }],
    grant: {
      grants: [{ target: 'rank-topn', fields: ['autoScroll'] }],
      exclude: [],
      values: { 'rank-topn': { autoScroll: true } },
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const node = restored.nodes[0] as typeof before;
  assert.equal('autoScroll' in (node.valueConfig || {}), false);
  assert.equal(restored.restored.some((diff) => diff.field === 'valueConfig.autoScroll'), true);
});

test('appliedIds only include widgets that actually changed', () => {
  const other = { ...widget, i: 'cpu', name: 'CPU' };
  const after = [{ ...widget, name: '服务器总数' }, other];
  assert.deepEqual(changedAppliedIds([widget, other], after), [{ submittedId: 'host', appliedId: 'host' }]);
});
