import assert from 'node:assert/strict';
import test from 'node:test';

import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { undoScreenEdit } from '@/app/ops-analysis/(pages)/view/screen/utils/screenEditHistory';
import type { ScreenEditDocument } from '@/app/ops-analysis/(pages)/view/screen/utils/screenEditHistory';
import type { ScreenWidgetItem } from '@/app/ops-analysis/types/screen';
import { ROOM3D_FILTER_ID } from '@/app/ops-analysis/utils/room3DScreenFilter';
import { acceptScreenAiWrite } from '../screenAiWrite';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const alarm = (): ScreenWidgetItem => ({
  id: 'alarm',
  kind: 'widget',
  type: 'widget',
  chartType: 'table',
  title: '告警列表',
  x: 40,
  y: 80,
  w: 560,
  h: 360,
  zIndex: 1,
  valueConfig: { chartType: 'table', dataSource: 9 },
});

const documentOf = (): ScreenEditDocument => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [alarm(), {
    id: 'cpu',
    kind: 'widget',
    type: 'widget',
    chartType: 'line',
    title: 'CPU',
    x: 640,
    y: 80,
    w: 520,
    h: 300,
    zIndex: 2,
    valueConfig: { chartType: 'line', dataSource: 4 },
  }];
  return { viewSets, filters: [] };
};

const write = (
  document: ScreenEditDocument,
  proposal: Parameters<typeof acceptScreenAiWrite>[0]['proposal'],
  flags: { shareMode?: boolean; playbackMode?: boolean; screenId?: string; editing?: boolean } = {},
) => acceptScreenAiWrite({
  shareMode: flags.shareMode ?? false,
  playbackMode: flags.playbackMode ?? false,
  screenId: flags.screenId ?? 'a',
  editing: flags.editing ?? false,
  session: null,
  document,
  proposal,
  allocateId,
});

test('writing a chart enters screen edit and can be undone to the previous canvas', () => {
  const before = documentOf();
  const result = write(before, {
    schemaVersion: '1.0',
    screenId: 'a',
    items: [{ id: 'alarm', x: 180, valueConfig: { dataSource: 15 } }],
  });
  assert.equal(result.ok, true);
  if (!result.ok || !result.changed) return;
  assert.equal(result.startedEdit, true);
  assert.equal(result.session.canUndo, true);
  const alarmItem = result.session.document.viewSets.items.find((item) => item.id === 'alarm');
  assert.ok(alarmItem && 'x' in alarmItem && 'valueConfig' in alarmItem);
  assert.equal(alarmItem.x, 180);
  assert.equal(alarmItem.valueConfig.dataSource, 15);
  const undone = undoScreenEdit(result.session);
  const restored = undone.document.viewSets.items.find((item) => item.id === 'alarm');
  assert.ok(restored && 'x' in restored && 'valueConfig' in restored);
  assert.equal(restored.x, 40);
  assert.equal(restored.valueConfig.dataSource, 9);
  assert.equal(undone.document.viewSets.items.find((item) => item.id === 'cpu' && 'x' in item)?.x, 640);
});

test('share and playback refuse the write and do not open an edit session', () => {
  const before = documentOf();
  const share = write(before, {
    schemaVersion: '1.0',
    screenId: 'a',
    items: [{ id: 'alarm', x: 180 }],
  }, { shareMode: true });
  const playback = write(before, {
    schemaVersion: '1.0',
    screenId: 'a',
    items: [{ id: 'alarm', x: 180 }],
  }, { playbackMode: true });
  assert.deepEqual(share, { ok: false, reason: 'locked' });
  assert.deepEqual(playback, { ok: false, reason: 'locked' });
});

test('a proposal for another screen is not written onto the open screen', () => {
  const result = write(documentOf(), {
    schemaVersion: '1.0',
    screenId: 'b',
    items: [{ id: 'alarm', x: 180 }],
  }, { screenId: 'a' });
  assert.deepEqual(result, { ok: false, reason: 'target' });
});

test('filter values are returned for the query state and stay out of the undo document', () => {
  const before = documentOf();
  const level = { id: 'level__string', key: 'level', name: '级别', type: 'string' as const, order: 0, enabled: true };
  before.filters = [level];
  before.viewSets.filters = [level];
  const result = write(before, {
    schemaVersion: '1.0',
    screenId: 'a',
    items: [{ id: 'alarm', x: 180 }],
    filterValues: { 'level__string': 'warning' },
  });
  assert.equal(result.ok, true);
  if (!result.ok || !result.changed) return;
  assert.equal(result.filterValues?.['level__string'], 'warning');
  assert.equal('filterValues' in result.session.document, false);
  const undone = undoScreenEdit(result.session);
  assert.equal(undone.document.viewSets.items.find((item) => item.id === 'alarm' && 'x' in item)?.x, 40);
  assert.equal('filterValues' in undone.document, false);
});

test('adding a room3D widget keeps the screen room filter from the editor', () => {
  const result = write(documentOf(), {
    schemaVersion: '1.0',
    screenId: 'current',
    items: [{
      id: 'room',
      kind: 'widget',
      chartType: 'room3D',
      title: '机房',
      x: 20,
      y: 20,
      w: 640,
      h: 420,
      valueConfig: { chartType: 'room3D' },
    }],
  });
  assert.equal(result.ok, true);
  if (!result.ok || !result.changed) return;
  assert.equal(
    result.session.document.filters.some((filter) => filter.id === ROOM3D_FILTER_ID),
    true,
  );
  assert.equal(
    result.session.document.viewSets.items.some((item) => item.id === 'room' && 'chartType' in item && item.chartType === 'room3D'),
    true,
  );
});

test('a filter-only proposal changes query state once without adding a fake undo entry', () => {
  const before = documentOf();
  const level = { id: 'level__string', key: 'level', name: '级别', type: 'string' as const, order: 0, enabled: true };
  before.filters = [level];
  before.viewSets.filters = [level];
  const result = write(before, { schemaVersion: '1.0', filterValues: { level__string: 'warning' } });
  assert.ok(result.ok && result.changed);
  assert.equal(result.filterValues?.level__string, 'warning');
  assert.equal(result.session.canUndo, false);
});
