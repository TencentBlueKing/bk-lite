import assert from 'node:assert/strict';
import test from 'node:test';

import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { screenContextSections } from '../screenEditContext';

const screenDocument = (screenId: string, widgetId: string) => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [{
    id: widgetId,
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
      dataSourceParams: [{ name: 'level', value: 'critical' }],
    },
  }];
  viewSets.decorations = { showTitle: false, showClock: false, title: '机房' };
  viewSets.filters = [{
    id: 'level__string',
    key: 'level',
    name: '级别',
    type: 'string',
    order: 0,
    enabled: true,
  }];
  return {
    screenId,
    name: screenId === 'a' ? '大屏 A' : '大屏 B',
    mode: 'view' as const,
    viewSets,
    filterValues: { 'level__string': 'critical' },
  };
};

test('screen context names the open screen and its canvas', () => {
  const sections = screenContextSections(screenDocument('a', 'alarm-table'));
  const edit = sections.find((section) => section.id === 'screen-edit-state');
  assert.ok(edit);
  const snapshot = JSON.parse(edit.content);
  assert.equal(snapshot.screenId, 'a');
  assert.equal(snapshot.name, '大屏 A');
  assert.equal(snapshot.items[0].id, 'alarm-table');
  assert.equal(snapshot.items[0].valueConfig.dataSource, 9);
  assert.equal(snapshot.viewport.width, 1920);
  assert.equal(snapshot.decorations.title, '机房');
  assert.equal(snapshot.filters[0].id, 'level__string');
  assert.equal(snapshot.filterValues['level__string'], 'critical');
  assert.equal('groups' in snapshot, false);
});

test('switching screens replaces the context with the newly opened screen', () => {
  const first = screenContextSections(screenDocument('a', 'alarm-table'));
  const second = screenContextSections(screenDocument('b', 'cpu-line'));
  const open = JSON.parse(second.find((section) => section.id === 'screen-edit-state')!.content);
  assert.equal(open.screenId, 'b');
  assert.equal(open.items[0].id, 'cpu-line');
  assert.equal(first[0].content.includes('cpu-line'), false);
  assert.equal(second[0].content.includes('alarm-table'), false);
});

test('share and playback publish a locked snapshot instead of hiding the refusal', () => {
  const shared = screenContextSections({ ...screenDocument('a', 'alarm-table'), mode: 'share' });
  const playback = screenContextSections({ ...screenDocument('a', 'alarm-table'), mode: 'playback' });
  assert.equal(JSON.parse(shared[0].content).mode, 'share');
  assert.equal(JSON.parse(playback[0].content).mode, 'playback');
  assert.equal(JSON.parse(shared[1].content).mode, 'share');
  assert.equal(JSON.parse(playback[1].content).mode, 'playback');
  assert.equal(JSON.parse(shared[0].content).items[0].id, 'alarm-table');
});

test('the screen reports the actual editor outcome in the compact section only', () => {
  const lastWrite = { proposalId: 'req-2', outcome: 'partial' as const };
  const [snapshot, compact] = screenContextSections({ ...screenDocument('a', 'alarm-table'), lastWrite });
  assert.deepEqual(JSON.parse(compact.content).lastWrite, lastWrite);
  assert.equal(JSON.parse(snapshot.content).lastWrite, undefined);
});

test('screen compact targets keep each item geometry baseline', () => {
  const compact = screenContextSections(screenDocument('a', 'alarm-table')).find((section) => section.id === 'screen-canvas-targets');
  assert.ok(compact);
  assert.deepEqual(JSON.parse(compact.content).items[0], {
    id: 'alarm-table',
    kind: 'widget',
    name: '告警列表',
    x: 40,
    y: 80,
    w: 560,
    h: 360,
    chartType: 'table',
    dataSource: 9,
    params: [{ name: 'level', value: 'critical' }],
  });
});
