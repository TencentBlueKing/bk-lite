import assert from 'node:assert/strict';
import test from 'node:test';

import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import {
  createScreenClockItem,
  createScreenDecorationItem,
  createScreenShapeItem,
  createScreenTextItem,
  createScreenTitleFrameItem,
} from '@/app/ops-analysis/(pages)/view/screen/utils/screenItems';
import type { ScreenTitleFrameItem, ScreenViewSets, ScreenWidgetItem } from '@/app/ops-analysis/types/screen';
import { applyScreenProposal } from '../applyScreenProposal';
import { diffCanvasWrite } from '../canvasWriteDiff';
import { restoreCanvasByGrant } from '../canvasWriteGrant';
import { acceptScreenAiWrite } from '../screenAiWrite';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const OLD = 'CMDB 模型概览';
const NEW = 'CMDB 模型概览大屏';

const widget = (): ScreenWidgetItem => ({
  id: 'rank-chart',
  kind: 'widget',
  type: 'widget',
  chartType: 'bar',
  title: '模型实例数分布',
  x: 40,
  y: 120,
  w: 480,
  h: 280,
  zIndex: 2,
  valueConfig: { chartType: 'bar', dataSource: 9 },
});

const canvas = (): ScreenViewSets => {
  const viewSets = buildDefaultScreenViewSets();
  const title = createScreenTitleFrameItem([], {
    id: 'hero-title',
    content: OLD,
    preset: 'hero-1',
    textStyle: { fontSize: 28, fontWeight: 600, color: 'canvas', align: 'center' },
    x: 40,
    y: 16,
    w: 750,
    h: 70,
    zIndex: 1,
  });
  viewSets.items = [
    title,
    widget(),
    createScreenTextItem([], {
      id: 'caption',
      content: '旧说明',
      textStyle: { fontSize: 20, fontWeight: 600, color: 'canvas', align: 'left' },
    }),
    createScreenClockItem([], { id: 'clock-main', format: 'YYYY-MM-DD HH:mm:ss' }),
    createScreenDecorationItem([], 'divider', 'line-1', { id: 'deco-line' }),
    createScreenShapeItem([], 'rect', { id: 'shape-box' }),
  ];
  return viewSets;
};

const apply = (proposal: Parameters<typeof applyScreenProposal>[0]['proposal']) => applyScreenProposal({
  viewSets: canvas(),
  filters: [],
  filterValues: {},
  proposal,
  allocateId,
});

const titleOf = (viewSets: ScreenViewSets) => (
  viewSets.items.find((item) => item.id === 'hero-title') as ScreenTitleFrameItem
);

test('titleFrame content proposal changes the visible title and title proposal does not', () => {
  const changed = apply({
    schemaVersion: '1.0',
    items: [{ id: 'hero-title', kind: 'titleFrame', content: NEW }],
  });
  const ignored = apply({
    schemaVersion: '1.0',
    items: [{ id: 'hero-title', kind: 'titleFrame', title: NEW }],
  });
  assert.equal(changed.ok, true);
  assert.equal(ignored.ok, true);
  if (!changed.ok || !ignored.ok) return;
  assert.equal(titleOf(changed.viewSets).content, NEW);
  assert.equal(titleOf(ignored.viewSets).content, OLD);
});

test('content grant keeps the titleFrame change and restores unauthorized style', () => {
  const before = canvas();
  const applied = apply({
    schemaVersion: '1.0',
    items: [{
      id: 'hero-title',
      kind: 'titleFrame',
      content: NEW,
      textStyle: { align: 'left', color: 'accent' },
    }],
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: before.items,
    afterNodes: applied.viewSets.items,
    proposal: { items: [{ id: 'hero-title', kind: 'titleFrame', content: NEW }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: before.items,
    afterNodes: applied.viewSets.items,
    diffs,
    grant: {
      grants: [{ target: 'hero-title', fields: ['content'] }],
      exclude: [],
      values: { 'hero-title': { content: NEW } },
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const title = restored.nodes.find((item) => (item as { id?: string }).id === 'hero-title') as ScreenTitleFrameItem;
  assert.equal(title.content, NEW);
  assert.equal(title.textStyle?.align, 'center');
  assert.equal(title.textStyle?.color, 'canvas');
  const other = restored.nodes.find((item) => (item as { id?: string }).id === 'rank-chart') as ScreenWidgetItem;
  assert.equal(other.title, '模型实例数分布');
});

test('one style subfield grant keeps the other style keys', () => {
  const before = canvas();
  const applied = apply({
    schemaVersion: '1.0',
    items: [{
      id: 'hero-title',
      kind: 'titleFrame',
      textStyle: { align: 'left', color: 'accent' },
    }],
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: before.items,
    afterNodes: applied.viewSets.items,
    proposal: { items: [{ id: 'hero-title', textStyle: { align: 'left', color: 'accent' } }] },
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: before.items,
    afterNodes: applied.viewSets.items,
    diffs,
    grant: {
      grants: [{ target: 'hero-title', fields: ['textStyle.align'] }],
      exclude: [],
      values: { 'hero-title': { 'textStyle.align': 'left' } },
    },
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const title = restored.nodes.find((item) => (item as { id?: string }).id === 'hero-title') as ScreenTitleFrameItem;
  assert.equal(title.textStyle?.align, 'left');
  assert.equal(title.textStyle?.color, 'canvas');
  assert.equal(title.textStyle?.fontSize, 28);
  assert.equal(title.content, OLD);
});

test('text content, clock format, decoration preset and shape apply on the page contract', () => {
  const text = apply({ schemaVersion: '1.0', items: [{ id: 'caption', kind: 'text', content: '新说明' }] });
  const clock = apply({ schemaVersion: '1.0', items: [{ id: 'clock-main', kind: 'clock', format: 'HH:mm:ss' }] });
  const deco = apply({ schemaVersion: '1.0', items: [{ id: 'deco-line', kind: 'decoration', preset: 'line-2' }] });
  const shape = apply({ schemaVersion: '1.0', items: [{ id: 'shape-box', kind: 'shape', shape: 'circle' }] });
  const widgetTitle = apply({ schemaVersion: '1.0', items: [{ id: 'rank-chart', kind: 'widget', title: '实例分布' }] });
  assert.equal(text.ok && clock.ok && deco.ok && shape.ok && widgetTitle.ok, true);
  if (!text.ok || !clock.ok || !deco.ok || !shape.ok || !widgetTitle.ok) return;
  assert.equal(text.viewSets.items.find((item) => item.id === 'caption' && item.kind === 'text')?.content, '新说明');
  assert.equal(clock.viewSets.items.find((item) => item.id === 'clock-main' && item.kind === 'clock')?.format, 'HH:mm:ss');
  assert.equal(deco.viewSets.items.find((item) => item.id === 'deco-line' && item.kind === 'decoration')?.preset, 'line-2');
  assert.equal(shape.viewSets.items.find((item) => item.id === 'shape-box' && item.kind === 'shape')?.shape, 'circle');
  assert.equal(widgetTitle.viewSets.items.find((item) => item.id === 'rank-chart' && 'title' in item)?.title, '实例分布');
});

test('acceptScreenAiWrite reports no change for titleFrame title and a change for content', () => {
  const document = { viewSets: canvas(), filters: [] };
  const ignored = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's-kind',
    editing: true,
    session: null,
    document,
    proposal: { schemaVersion: '1.0', screenId: 's-kind', items: [{ id: 'hero-title', kind: 'titleFrame', title: NEW }] },
    allocateId,
  });
  const changed = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's-kind',
    editing: true,
    session: null,
    document,
    proposal: { schemaVersion: '1.0', screenId: 's-kind', items: [{ id: 'hero-title', kind: 'titleFrame', content: NEW }] },
    allocateId,
  });
  assert.equal(ignored.ok, true);
  assert.equal(changed.ok, true);
  if (!ignored.ok || !changed.ok) return;
  assert.equal(ignored.changed, false);
  assert.equal(changed.changed, true);
  if (!changed.changed) return;
  assert.equal(titleOf(changed.session.document.viewSets).content, NEW);
});
