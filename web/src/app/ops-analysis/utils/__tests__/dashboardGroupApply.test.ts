import assert from 'node:assert/strict';
import test from 'node:test';

import type { DashboardLayoutItem, DashboardWidgetLayoutItem } from '@/app/ops-analysis/types/dashBoard';
import { applyDashboardProposal } from '../applyDashboardProposal';
import { createCanvasWrites } from '../analysisTurnNotice';
import { changedAppliedIds, diffCanvasWrite } from '../canvasWriteDiff';
import { restoreCanvasByGrant, type CanvasWriteGrant } from '../canvasWriteGrant';
import { isDashboardGroupItem, isDashboardWidgetItem } from '../dashboardGroups';
import { untouchedNodesChanged } from '../untouchedCanvasWrite';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const widget = (
  i: string,
  name: string,
  chartType: string,
  x: number,
  y: number,
  w: number,
  h: number,
): DashboardWidgetLayoutItem => ({
  i,
  name,
  x,
  y,
  w,
  h,
  valueConfig: {
    chartType,
    dataSource: 11,
    selectedFields: ['total'],
    dataSourceParams: [{ name: 'limit', alias_name: '返回条数', value: 10 }],
  },
});

const canvas = (): DashboardLayoutItem[] => [
  widget('w1', '主机总数', 'single', 0, 0, 8, 4),
  widget('w2', '实例总数', 'single', 8, 0, 8, 4),
  widget('w3', '插件总数', 'single', 16, 0, 8, 4),
  widget('w4', '告警排行', 'bar', 0, 4, 12, 8),
  widget('w5', '告警分布', 'pie', 12, 4, 12, 8),
  widget('w6', '趋势', 'line', 0, 12, 12, 8),
  widget('w7', '明细', 'table', 12, 12, 12, 8),
];

const groupingProposal = {
  schemaVersion: '1.0' as const,
  groups: [
    { i: 'g-kpi', name: '核心指标' },
    { i: 'g-alert', name: '告警分析' },
    { i: 'g-detail', name: '明细趋势' },
  ],
  layout: [
    { i: 'w1', groupId: 'g-kpi' },
    { i: 'w2', groupId: 'g-kpi' },
    { i: 'w3', groupId: 'g-kpi' },
    { i: 'w4', groupId: 'g-alert' },
    { i: 'w5', groupId: 'g-alert' },
    { i: 'w6', groupId: 'g-detail' },
    { i: 'w7', groupId: 'g-detail' },
  ],
};

const groupAllGrant: CanvasWriteGrant = {
  grants: [{ target: '*', fields: ['groupId'] }],
  exclude: [],
  values: {},
};

const applyPageWrite = (
  layout: DashboardLayoutItem[],
  proposal: Parameters<typeof applyDashboardProposal>[0]['proposal'],
  grant: CanvasWriteGrant,
) => {
  const applied = applyDashboardProposal({
    layout,
    filters: [],
    filterValues: {},
    proposal,
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) throw new Error('apply failed');
  const mentioned = new Set(
    [...(proposal.layout || []), ...(proposal.groups || [])]
      .map((item) => item.i || item.id)
      .filter((id): id is string => typeof id === 'string' && id.length > 0),
  );
  assert.equal(untouchedNodesChanged(layout, applied.layout, mentioned), false);
  const diffs = diffCanvasWrite({
    beforeNodes: layout,
    afterNodes: applied.layout,
    proposal,
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: layout,
    afterNodes: applied.layout,
    diffs,
    grant,
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) throw new Error('restore failed');
  return { applied, layout: restored.nodes as DashboardLayoutItem[] };
};

const groupsOf = (layout: DashboardLayoutItem[]) => layout.filter(isDashboardGroupItem);
const widgetsOf = (layout: DashboardLayoutItem[]) => layout.filter(isDashboardWidgetItem);

test('grouping seven widgets keeps groups, membership and editor layout', () => {
  const before = canvas();
  const { applied, layout } = applyPageWrite(before, groupingProposal, groupAllGrant);
  assert.deepEqual(groupsOf(layout).map((item) => item.i).sort(), ['g-alert', 'g-detail', 'g-kpi']);
  const membership = Object.fromEntries(widgetsOf(layout).map((item) => [item.i, item.groupId]));
  assert.deepEqual(membership, {
    w1: 'g-kpi',
    w2: 'g-kpi',
    w3: 'g-kpi',
    w4: 'g-alert',
    w5: 'g-alert',
    w6: 'g-detail',
    w7: 'g-detail',
  });
  const appliedY = Object.fromEntries(applied.layout.map((item) => [item.i, item.y]));
  layout.forEach((item) => {
    assert.equal(item.y, appliedY[item.i], `${item.i} lost grouping layout`);
  });
  widgetsOf(layout).forEach((item) => {
    const stored = before.find((node) => node.i === item.i) as DashboardWidgetLayoutItem;
    assert.equal(item.valueConfig?.dataSource, stored.valueConfig?.dataSource);
    assert.equal(item.valueConfig?.chartType, stored.valueConfig?.chartType);
    assert.deepEqual(item.valueConfig?.dataSourceParams, stored.valueConfig?.dataSourceParams);
    assert.equal(groupsOf(layout).some((group) => group.i === item.groupId), true);
  });
});

test('partial grouping leaves out-of-scope widgets ungrouped', () => {
  const { layout } = applyPageWrite(canvas(), {
    schemaVersion: '1.0',
    groups: [{ i: 'g-kpi', name: '核心指标' }],
    layout: [
      { i: 'w1', groupId: 'g-kpi' },
      { i: 'w2', groupId: 'g-kpi' },
    ],
  }, {
    grants: [
      { target: 'w1', fields: ['groupId'] },
      { target: 'w2', fields: ['groupId'] },
    ],
    exclude: [],
    values: {},
  });
  assert.deepEqual(groupsOf(layout).map((item) => item.i), ['g-kpi']);
  const membership = Object.fromEntries(widgetsOf(layout).map((item) => [item.i, item.groupId ?? null]));
  assert.equal(membership.w1, 'g-kpi');
  assert.equal(membership.w2, 'g-kpi');
  assert.equal(membership.w3, null);
  assert.equal(membership.w7, null);
});

test('moving into an existing group does not create another group', () => {
  const before: DashboardLayoutItem[] = [
    { i: 'g-alert', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '告警分析' },
    { ...widget('w4', '告警排行', 'bar', 0, 2, 12, 8), groupId: 'g-alert' },
    widget('w7', '明细', 'table', 0, 10, 12, 8),
  ];
  const { layout } = applyPageWrite(before, {
    schemaVersion: '1.0',
    layout: [{ i: 'w7', groupId: 'g-alert' }],
  }, { grants: [{ target: 'w7', fields: ['groupId'] }], exclude: [], values: {} });
  assert.deepEqual(groupsOf(layout).map((item) => item.i), ['g-alert']);
  assert.equal(widgetsOf(layout).find((item) => item.i === 'w7')?.groupId, 'g-alert');
});

test('moving into an existing group keeps necessary layout avoidance', () => {
  const before: DashboardLayoutItem[] = [
    { i: 'g-alert', itemType: 'group', x: 0, y: 0, w: 24, h: 2, name: '告警分析' },
    { ...widget('w4', '告警排行', 'bar', 0, 2, 12, 8), groupId: 'g-alert' },
    widget('w5', '告警分布', 'pie', 12, 2, 12, 8),
    widget('w7', '明细', 'table', 0, 10, 12, 8),
  ];
  const proposal = {
    schemaVersion: '1.0' as const,
    layout: [{ i: 'w7', groupId: 'g-alert' }],
  };
  const applied = applyDashboardProposal({
    layout: before,
    filters: [],
    filterValues: {},
    proposal,
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const avoided = applied.layout.find((item) => item.i === 'w5');
  assert.notEqual(avoided?.y, 2);
  const { layout } = applyPageWrite(before, proposal, {
    grants: [{ target: 'w7', fields: ['groupId'] }],
    exclude: [],
    values: {},
  });
  assert.equal(widgetsOf(layout).find((item) => item.i === 'w7')?.groupId, 'g-alert');
  assert.equal(layout.find((item) => item.i === 'w5')?.y, avoided?.y);
  assert.equal(widgetsOf(layout).find((item) => item.i === 'w5')?.valueConfig?.dataSource, 11);
});

test('grouping grant does not create an unrelated chart or keep unauthorized config', () => {
  const before = canvas();
  const { layout } = applyPageWrite(before, {
    ...groupingProposal,
    layout: [
      ...groupingProposal.layout.map((item) => (
        item.i === 'w1'
          ? { ...item, name: '新标题', x: 12, w: 24, h: 16, valueConfig: { dataSource: 99, dataSourceParams: [{ name: 'limit', value: 3 }] } }
          : item
      )),
      { i: 'extra', name: '额外图表', valueConfig: { chartType: 'bar', dataSource: 11, selectedFields: ['total'] } },
    ],
  }, groupAllGrant);
  assert.equal(layout.some((item) => item.i === 'extra'), false);
  const first = widgetsOf(layout).find((item) => item.i === 'w1');
  const stored = before.find((item) => item.i === 'w1') as DashboardWidgetLayoutItem;
  assert.equal(groupsOf(layout).length, 3);
  assert.equal(first?.name, '主机总数');
  assert.equal(first?.valueConfig?.dataSource, 11);
  assert.equal(first?.valueConfig?.dataSourceParams?.[0]?.value, 10);
  assert.equal(first?.x, stored.x);
  assert.equal(first?.w, stored.w);
  assert.equal(first?.h, stored.h);
  assert.equal(first?.groupId, 'g-kpi');
});

test('out-of-scope membership does not change', () => {
  const { layout } = applyPageWrite(canvas(), {
    schemaVersion: '1.0',
    groups: [{ i: 'g-kpi', name: '核心指标' }],
    layout: [{ i: 'w1', groupId: 'g-kpi' }, { i: 'w7', groupId: 'g-kpi' }],
  }, { grants: [{ target: 'w1', fields: ['groupId'] }], exclude: [], values: {} });
  assert.equal(widgetsOf(layout).find((item) => item.i === 'w1')?.groupId, 'g-kpi');
  assert.equal(widgetsOf(layout).find((item) => item.i === 'w7')?.groupId ?? null, null);
});

test('title-only write ignores a sneaked existing group move after grant delivery', () => {
  const before: DashboardLayoutItem[] = [
    widget('w1', '主机总数', 'single', 0, 0, 8, 4),
    { i: 'g-alert', itemType: 'group', x: 0, y: 10, w: 24, h: 2, name: '告警分析' },
    { ...widget('w4', '告警排行', 'bar', 0, 12, 12, 8), groupId: 'g-alert' },
  ];
  const delivered = {
    schemaVersion: '1.0' as const,
    layout: [{ i: 'w1', name: '服务器总数' }],
  };
  const { layout } = applyPageWrite(before, delivered, {
    grants: [{ target: 'w1', fields: ['name'] }],
    exclude: [],
    values: {},
  });
  assert.equal(widgetsOf(layout).find((item) => item.i === 'w1')?.name, '服务器总数');
  assert.equal(layout.find((item) => item.i === 'g-alert')?.y, 10);
  assert.equal(layout.find((item) => item.i === 'w4')?.y, 12);
  const leaked = applyDashboardProposal({
    layout: before,
    filters: [],
    filterValues: {},
    proposal: {
      schemaVersion: '1.0',
      groups: [{ i: 'g-alert', y: 1 }],
      layout: [{ i: 'w1', name: '服务器总数' }],
    },
    allocateId,
  });
  assert.equal(leaked.ok, true);
  if (!leaked.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: before,
    afterNodes: leaked.layout,
    proposal: {
      groups: [{ i: 'g-alert', y: 1 }],
      layout: [{ i: 'w1', name: '服务器总数' }],
    },
  });
  const groupY = diffs.find((item) => item.i === 'g-alert' && item.field === 'y');
  assert.equal(groupY?.kind, 'submitted');
  const restored = restoreCanvasByGrant({
    beforeNodes: before,
    afterNodes: leaked.layout,
    diffs,
    grant: { grants: [{ target: 'w1', fields: ['name'] }], exclude: [], values: {} },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  assert.equal((restored.nodes.find((item) => (item as { i?: string }).i === 'g-alert') as { y?: number }).y, 10);
});

test('title-only grant does not create groups or leave dangling membership', () => {
  const before = canvas();
  const { layout } = applyPageWrite(before, {
    schemaVersion: '1.0',
    groups: [{ i: 'g-new', name: '新分组' }],
    layout: [{ i: 'w1', name: '服务器总数', groupId: 'g-new' }],
  }, { grants: [{ target: 'w1', fields: ['name'] }], exclude: [], values: {} });
  assert.equal(groupsOf(layout).length, 0);
  const first = widgetsOf(layout).find((item) => item.i === 'w1');
  assert.equal(first?.name, '服务器总数');
  assert.equal(first?.groupId ?? null, null);
  assert.equal(first?.y, 0);
  const writes = createCanvasWrites();
  const ticket = writes.begin('7', 'p-title-group');
  ticket.finish('applied', undefined, changedAppliedIds(before, layout));
  assert.equal(writes.read('7')?.outcome, 'applied');
});

test('repeating the same dashboard write ticket stays refused', () => {
  const writes = createCanvasWrites();
  const first = writes.begin('7', 'p-group-once');
  first.finish('applied', undefined, [{ submittedId: 'w1', appliedId: 'w1' }]);
  const second = writes.begin('7', 'p-group-once');
  second.finish('refused');
  assert.equal(writes.read('7')?.outcome, 'applied');
});
