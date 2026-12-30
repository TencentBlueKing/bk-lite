import assert from 'node:assert/strict';
import test from 'node:test';

import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { createScreenTextItem } from '@/app/ops-analysis/(pages)/view/screen/utils/screenItems';
import type { ScreenViewSets, ScreenWidgetItem } from '@/app/ops-analysis/types/screen';
import type { UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import { applyScreenProposal } from '../applyScreenProposal';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const table = (id: string, overrides: Partial<ScreenWidgetItem> = {}): ScreenWidgetItem => ({
  id,
  kind: 'widget',
  type: 'widget',
  chartType: 'table',
  title: '告警列表',
  x: 40,
  y: 80,
  w: 560,
  h: 360,
  zIndex: 1,
  valueConfig: {
    chartType: 'table',
    dataSource: 9,
    tableConfig: { columns: [{ key: 'title', title: '标题', visible: true, order: 0 }] },
  },
  ...overrides,
});

const clock = (): ScreenWidgetItem => ({
  id: 'cpu',
  kind: 'widget',
  type: 'widget',
  chartType: 'line',
  title: 'CPU',
  x: 100,
  y: 200,
  w: 520,
  h: 300,
  zIndex: 2,
  valueConfig: { chartType: 'line', dataSource: 4, dimensionField: 'time', valueField: 'value' },
});

const canvas = (): ScreenViewSets => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.viewport = {
    ...viewSets.viewport,
    background: { type: 'preset', key: 'dark-glow' },
  };
  viewSets.items = [table('alarm'), clock()];
  viewSets.decorations = { showTitle: true, showClock: false, title: '原标题' };
  viewSets.filters = [
    { id: 'level__string', key: 'level', name: '级别', type: 'string', order: 0, enabled: true },
    { id: 'host__string', key: 'host', name: '主机', type: 'string', order: 1, enabled: true },
  ];
  return viewSets;
};

const apply = (
  viewSets: ScreenViewSets,
  proposal: Parameters<typeof applyScreenProposal>[0]['proposal'],
  filters?: UnifiedFilterDefinition[],
) => applyScreenProposal({
  viewSets,
  filters: filters || viewSets.filters || [],
  filterValues: { 'level__string': 'critical', 'host__string': 'web-1' },
  proposal,
  allocateId,
});

test('a named chart change leaves the other chart and the canvas settings alone', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    items: [{
      id: 'alarm',
      x: 120,
      valueConfig: { dataSource: 11 },
    }],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const alarm = result.viewSets.items.find((item) => item.id === 'alarm');
  const cpu = result.viewSets.items.find((item) => item.id === 'cpu');
  assert.ok(alarm && 'valueConfig' in alarm);
  assert.equal(alarm.x, 120);
  assert.equal(alarm.y, 80);
  assert.equal(alarm.w, 560);
  assert.equal(alarm.h, 360);
  assert.equal(alarm.valueConfig.dataSource, 11);
  assert.equal(alarm.valueConfig.chartType, 'table');
  assert.equal(cpu && 'x' in cpu && cpu.x, 100);
  assert.equal(result.viewSets.viewport.width, 1920);
  assert.equal(result.viewSets.viewport.background?.type, 'preset');
  assert.equal(result.viewSets.decorations.title, '原标题');
  assert.equal(result.filters[1].name, '主机');
  assert.equal(result.filters[1].enabled, true);
});

test('list auto scroll and canvas background and design size land on the screen', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    items: [{
      id: 'alarm',
      valueConfig: { autoScroll: true, scrollSeconds: 3 },
    }],
    viewport: {
      width: 960,
      background: { type: 'color', color: '#112233' },
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const alarm = result.viewSets.items.find((item) => item.id === 'alarm');
  const cpu = result.viewSets.items.find((item) => item.id === 'cpu');
  assert.ok(alarm && 'valueConfig' in alarm);
  assert.equal(alarm.valueConfig.autoScroll, true);
  assert.equal(alarm.valueConfig.scrollSeconds, 3);
  assert.equal(alarm.valueConfig.dataSource, 9);
  assert.equal(result.viewSets.viewport.width, 960);
  assert.equal(result.viewSets.viewport.height, 1080);
  assert.deepEqual(result.viewSets.viewport.background, { type: 'color', color: '#112233' });
  assert.equal(cpu && 'x' in cpu && cpu.x, 50);
  assert.equal(result.viewSets.decorations.title, '原标题');
});

test('a chart the screen editor does not offer is skipped and the named change stays', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    items: [
      { id: 'cpu', x: 30 },
      {
        id: 'mix',
        kind: 'widget',
        chartType: 'composedLineBar',
        title: '合成',
        x: 10,
        y: 10,
        w: 400,
        h: 300,
        valueConfig: { chartType: 'composedLineBar' },
      },
    ],
    groups: [{ i: 'g1', name: '一组' }],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.viewSets.items.some((item) => item.id === 'mix'), false);
  assert.equal(result.viewSets.items.find((item) => item.id === 'cpu' && 'x' in item)?.x, 30);
  assert.equal(result.skips.some((skip) => skip.reason === 'screen-chart-unsupported'), true);
  assert.equal(result.skips.some((skip) => skip.reason === 'screen-no-groups'), true);
  assert.equal(result.viewSets.items.every((item) => !('groupId' in item)), true);
});

test('room3D and application3D are written as screen widgets', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    items: [
      {
        id: 'room',
        kind: 'widget',
        chartType: 'room3D',
        title: '机房',
        x: 12,
        y: 24,
        w: 640,
        h: 420,
        valueConfig: { chartType: 'room3D' },
      },
      {
        id: 'app',
        kind: 'widget',
        chartType: 'application3D',
        title: '应用',
        x: 700,
        y: 24,
        w: 720,
        h: 460,
        valueConfig: { chartType: 'application3D' },
      },
    ],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const room = result.viewSets.items.find((item) => item.id === 'room');
  const app = result.viewSets.items.find((item) => item.id === 'app');
  assert.ok(room && 'chartType' in room && 'valueConfig' in room);
  assert.equal(room.chartType, 'room3D');
  assert.equal(room.valueConfig.sceneWidgetType, 'room3D');
  assert.equal(room.x, 12);
  assert.ok(app && 'chartType' in app && 'valueConfig' in app);
  assert.equal(app.chartType, 'application3D');
  assert.equal(app.valueConfig.sceneWidgetType, 'application3D');
  assert.equal(app.valueConfig.application3DWall?.pageSize, 25);
  assert.equal(app.valueConfig.application3DWall?.alarmPageSize, 25);
  assert.equal(result.viewSets.items.some((item) => item.id === 'alarm'), true);
});

test('auto scroll on a chart that cannot scroll is skipped and the chart stays', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    items: [{
      id: 'cpu',
      valueConfig: { autoScroll: true, scrollSeconds: 4 },
    }],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const cpu = result.viewSets.items.find((item) => item.id === 'cpu');
  assert.ok(cpu && 'valueConfig' in cpu);
  assert.equal('autoScroll' in cpu.valueConfig, false);
  assert.equal(cpu.valueConfig.dataSource, 4);
  assert.equal(result.skips.some((skip) => skip.reason === 'screen-scroll-unsupported' && skip.kept === true), true);
});

test('a named text move leaves the charts in place', () => {
  const viewSets = canvas();
  viewSets.items = [...viewSets.items, createScreenTextItem(viewSets.items, {
    id: 'caption',
    content: '标题',
    x: 8,
    y: 8,
    w: 200,
    h: 40,
    zIndex: 3,
  })];
  const result = apply(viewSets, {
    schemaVersion: '1.0',
    items: [{ id: 'caption', kind: 'text', x: 80 }],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const caption = result.viewSets.items.find((item) => item.id === 'caption');
  assert.ok(caption && caption.kind === 'text');
  assert.equal(caption.x, 80);
  assert.equal(caption.content, '标题');
  assert.equal(result.viewSets.items.find((item) => item.id === 'alarm' && 'x' in item)?.x, 40);
});

test('removing a filter definition is ignored and the other filter stays', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    filters: [
      { id: 'level__string', removed: true },
      { id: 'host__string', enabled: false },
    ],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.filters.find((item) => item.id === 'level__string')?.enabled, true);
  assert.equal(result.filters.find((item) => item.id === 'host__string')?.enabled, false);
  assert.equal(result.skips.some((skip) => skip.reason === 'filter-remove-ignored'), true);
  assert.equal(result.filterValues['level__string'], 'critical');
});

test('an empty filter list does not clear the filters', () => {
  const result = apply(canvas(), { schemaVersion: '1.0', filters: [] });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.filters.length, 2);
});

test('a named position is applied after the design size scales the other items', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    items: [{ id: 'alarm', x: 120 }],
    viewport: { width: 960 },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.viewSets.items.find((item) => item.id === 'alarm' && 'x' in item)?.x, 120);
  assert.equal(result.viewSets.items.find((item) => item.id === 'cpu' && 'x' in item)?.x, 50);
});

test('an illegal decoration is skipped without changing the title', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    decorations: { title: 12 as unknown as string },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.viewSets.decorations.title, '原标题');
  assert.equal(result.skips.some((skip) => skip.reason === 'screen-chrome-invalid'), true);
});

test('an illegal design size is skipped and a legal background still applies', () => {
  const result = apply(canvas(), {
    schemaVersion: '1.0',
    viewport: {
      width: 0,
      background: { type: 'color', color: '#abcdef' },
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  assert.equal(result.viewSets.viewport.width, 1920);
  assert.deepEqual(result.viewSets.viewport.background, { type: 'color', color: '#abcdef' });
  assert.equal(result.viewSets.items.find((item) => item.id === 'cpu' && 'x' in item)?.x, 100);
  assert.equal(result.skips.some((skip) => skip.reason === 'screen-viewport-invalid'), true);
});

test('a title and height delta keeps valueConfig and the other geometry', () => {
  const source = canvas();
  const alarm = source.items.find((item) => item.id === 'alarm');
  assert.ok(alarm && 'valueConfig' in alarm);
  const result = apply(source, {
    schemaVersion: '1.0',
    items: [{ id: 'alarm', title: '故障列表', h: 480 }],
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const next = result.viewSets.items.find((item) => item.id === 'alarm');
  assert.equal(next && 'title' in next ? next.title : '', '故障列表');
  assert.equal(next && 'h' in next ? next.h : 0, 480);
  assert.equal(next && 'x' in next ? next.x : -1, alarm && 'x' in alarm ? alarm.x : -1);
  assert.equal(next && 'y' in next ? next.y : -1, alarm && 'y' in alarm ? alarm.y : -1);
  assert.equal(next && 'w' in next ? next.w : 0, alarm && 'w' in alarm ? alarm.w : 0);
  assert.deepEqual(next && 'valueConfig' in next ? next.valueConfig : {}, alarm && 'valueConfig' in alarm ? alarm.valueConfig : {});
});

test('new data widgets without coordinates do not stack, and an explicit coordinate stays', () => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [];
  let sequence = 0;
  const result = applyScreenProposal({
    viewSets,
    filters: [],
    proposal: {
      schemaVersion: '1.0',
      items: [
        { chartType: 'single', title: '主机总数', valueConfig: { chartType: 'single', dataSource: 1, selectedFields: ['value'] } },
        { chartType: 'pie', title: '资源类型分布', valueConfig: { chartType: 'pie', dataSource: 2, dimensionField: 'type', valueField: 'value' } },
        { chartType: 'bar', title: '各业务资源数量', valueConfig: { chartType: 'bar', dataSource: 3, dimensionField: 'biz', valueField: 'value' } },
        { chartType: 'line', title: '资源增长趋势', x: 1200, y: 640, valueConfig: { chartType: 'line', dataSource: 4, dimensionField: 'day', valueField: 'value' } },
      ],
    },
    allocateId: (preferred, used) => {
      const next = preferred && !used.has(preferred) ? preferred : `widget-${sequence}`;
      sequence += 1;
      return next;
    },
  });
  assert.equal(result.ok, true);
  if (!result.ok) return;
  const widgets = result.viewSets.items.filter((item) => item.kind === 'widget');
  const spots = widgets.map((item) => `${item.x},${item.y}`);
  assert.equal(new Set(spots).size, widgets.length);
  const pinned = widgets.find((item) => 'title' in item && item.title === '资源增长趋势');
  assert.equal(pinned && 'x' in pinned ? pinned.x : 0, 1200);
  assert.equal(pinned && 'y' in pinned ? pinned.y : 0, 640);
  const width = viewSets.viewport.width;
  const height = viewSets.viewport.height;
  widgets.forEach((item) => {
    assert.ok(item.x >= 0 && item.y >= 0);
    assert.ok(item.x + item.w <= width);
    assert.ok(item.y + item.h <= height);
  });
});
