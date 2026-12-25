import assert from 'node:assert/strict';
import test from 'node:test';

import type { DashboardWidgetLayoutItem } from '@/app/ops-analysis/types/dashBoard';
import type { ScreenViewSets, ScreenWidgetItem } from '@/app/ops-analysis/types/screen';
import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { applyDashboardProposal } from '../applyDashboardProposal';
import { applyScreenProposal } from '../applyScreenProposal';
import { diffCanvasWrite } from '../canvasWriteDiff';
import { restoreCanvasByGrant } from '../canvasWriteGrant';
import { recordDashboardEdit, undoDashboardEdit } from '../dashboardAiUndo';
import { buildWidgetRequestParams } from '../widgetDataTransform';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const grant = {
  grants: [{ target: '*', fields: ['x', 'y', 'w', 'h', 'chartType', 'name'], create: true }],
  exclude: [],
  values: {},
};

test('dashboard combo redesign keeps bindings and optional params after merge', () => {
  const host: DashboardWidgetLayoutItem = {
    i: 'host',
    x: 0,
    y: 0,
    w: 8,
    h: 6,
    name: '主机总数',
    valueConfig: {
      chartType: 'single',
      dataSource: 1,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }, { name: 'offset', alias_name: '偏移', value: 0 }],
    },
  };
  const dist: DashboardWidgetLayoutItem = {
    i: 'dist',
    x: 8,
    y: 0,
    w: 8,
    h: 6,
    name: '资源类型分布',
    valueConfig: {
      chartType: 'bar',
      dataSource: 2,
      dimensionField: 'resource_type',
      valueField: 'total',
      dataSourceParams: [{ name: 'region', alias_name: '区域', value: 'east' }],
    },
  };
  const applied = applyDashboardProposal({
    layout: [host, dist],
    filters: [],
    filterValues: {},
    proposal: {
      schemaVersion: '1.0',
      layout: [
        { i: 'host', x: 8, valueConfig: { dataSource: 99 } },
        { i: 'dist', valueConfig: { chartType: 'pie', dataSource: 99 } },
        {
          i: 'rank',
          name: '各业务资源排行',
          valueConfig: {
            chartType: 'topN',
            dataSource: 3,
            topNLabelField: 'biz',
            topNValueField: 'total',
            dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }],
          },
        },
      ],
    },
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: [host, dist],
    afterNodes: applied.layout,
    proposal: { layout: [{ i: 'host', x: 8 }, { i: 'dist', valueConfig: { chartType: 'pie' } }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [host, dist],
    afterNodes: applied.layout,
    diffs,
    grant,
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const afterHost = restored.nodes.find((item) => (item as { i?: string }).i === 'host') as typeof host;
  const afterDist = restored.nodes.find((item) => (item as { i?: string }).i === 'dist') as typeof dist;
  const afterRank = restored.nodes.find((item) => (item as { i?: string }).i === 'rank') as {
    i: string;
    valueConfig: { dataSource?: number; topNLabelField?: string; topNValueField?: string; dataSourceParams?: { name: string; value: unknown }[] };
  };
  assert.equal(afterHost.x, 8);
  assert.equal(afterHost.valueConfig.dataSource, 1);
  assert.deepEqual(buildWidgetRequestParams({ config: afterHost.valueConfig }), { limit: 10, offset: 0 });
  assert.equal(afterDist.valueConfig.chartType, 'pie');
  assert.equal(afterDist.valueConfig.dataSource, 2);
  assert.deepEqual(buildWidgetRequestParams({ config: afterDist.valueConfig }), { region: 'east' });
  assert.equal(afterRank.valueConfig.dataSource, 3);
  assert.equal(afterRank.valueConfig.topNLabelField, 'biz');
  assert.equal(afterRank.valueConfig.topNValueField, 'total');
  assert.deepEqual(buildWidgetRequestParams({ config: afterRank.valueConfig }), { limit: 10 });
  assert.equal(restored.nodes.filter((item) => (item as { i?: string }).i === 'rank').length, 1);
  const before = {
    layout: [host, dist] as DashboardWidgetLayoutItem[],
    definitions: [],
    filterValues: {},
    appliedDefinitions: [],
    appliedFilterValues: {},
  };
  const recorded = recordDashboardEdit([], before);
  const undone = undoDashboardEdit(recorded.undo, recorded.redo, {
    ...before,
    layout: restored.nodes as DashboardWidgetLayoutItem[],
  });
  assert.deepEqual(undone.entry?.layout, [host, dist]);
});

test('screen combo redesign keeps bindings and optional params after merge', () => {
  const host: ScreenWidgetItem = {
    id: 'host',
    kind: 'widget',
    type: 'widget',
    title: '主机总数',
    chartType: 'single',
    x: 0,
    y: 0,
    w: 200,
    h: 120,
    zIndex: 1,
    valueConfig: {
      chartType: 'single',
      dataSource: 1,
      dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }, { name: 'offset', alias_name: '偏移', value: 0 }],
    },
  };
  const dist: ScreenWidgetItem = {
    id: 'dist',
    kind: 'widget',
    type: 'widget',
    title: '资源类型分布',
    chartType: 'bar',
    x: 220,
    y: 0,
    w: 320,
    h: 240,
    zIndex: 2,
    valueConfig: {
      chartType: 'bar',
      dataSource: 2,
      dimensionField: 'resource_type',
      valueField: 'total',
      dataSourceParams: [{ name: 'region', alias_name: '区域', value: 'east' }],
    },
  };
  const viewSets: ScreenViewSets = buildDefaultScreenViewSets();
  viewSets.items = [host, dist];
  const applied = applyScreenProposal({
    viewSets,
    filters: [],
    filterValues: {},
    proposal: {
      schemaVersion: '1.0',
      items: [
        { id: 'host', x: 40, valueConfig: { dataSource: 99 } },
        { id: 'dist', chartType: 'pie', valueConfig: { chartType: 'pie', dataSource: 99 } },
        {
          id: 'rank',
          kind: 'widget',
          title: '各业务资源排行',
          chartType: 'topN',
          valueConfig: {
            chartType: 'topN',
            dataSource: 3,
            topNLabelField: 'biz',
            topNValueField: 'total',
            dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }],
          },
        },
      ],
    },
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: [host, dist],
    afterNodes: applied.viewSets.items,
    proposal: { items: [{ id: 'host', x: 40 }, { id: 'dist', chartType: 'pie' }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [host, dist],
    afterNodes: applied.viewSets.items,
    diffs,
    grant,
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const afterHost = restored.nodes.find((item) => (item as { id?: string }).id === 'host') as typeof host;
  const afterDist = restored.nodes.find((item) => (item as { id?: string }).id === 'dist') as typeof dist;
  assert.equal(afterHost.x, 40);
  assert.equal(afterHost.valueConfig.dataSource, 1);
  assert.deepEqual(buildWidgetRequestParams({ config: afterHost.valueConfig }), { limit: 10, offset: 0 });
  assert.equal(afterDist.valueConfig.chartType, 'pie');
  assert.equal(afterDist.valueConfig.dataSource, 2);
  assert.deepEqual(buildWidgetRequestParams({ config: afterDist.valueConfig }), { region: 'east' });
  const afterRank = restored.nodes.find((item) => (item as { id?: string }).id === 'rank') as {
    valueConfig: { dataSource?: number; topNLabelField?: string; topNValueField?: string };
  };
  assert.equal(afterRank.valueConfig.dataSource, 3);
  assert.equal(afterRank.valueConfig.topNLabelField, 'biz');
  assert.equal(afterRank.valueConfig.topNValueField, 'total');
  assert.equal(restored.nodes.filter((item) => (item as { id?: string }).id === 'rank').length, 1);
});
