import assert from 'node:assert/strict';
import test from 'node:test';

import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { createCanvasWrites } from '../analysisTurnNotice';
import { acceptScreenAiWrite } from '../screenAiWrite';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const landed = (
  before: { viewSets: ReturnType<typeof buildDefaultScreenViewSets>; filters: unknown[] },
  accepted: ReturnType<typeof acceptScreenAiWrite>,
  filterValues: Record<string, unknown> = {},
) => {
  if (!accepted.ok || !accepted.changed) return false;
  const afterDocument = {
    viewSets: accepted.session.document.viewSets,
    filters: accepted.session.document.filters,
  };
  const afterFilterValues = accepted.filterValues ?? filterValues;
  return JSON.stringify(afterDocument) !== JSON.stringify(before)
    || JSON.stringify(afterFilterValues) !== JSON.stringify(filterValues);
};

test('a background-only screen write is a real canvas change', () => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [];
  const before = { viewSets, filters: [] };
  const accepted = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's1',
    editing: false,
    session: null,
    document: before,
    proposal: {
      schemaVersion: '1.0',
      screenId: 's1',
      items: [],
      viewport: { background: { type: 'color', color: '#112233' } },
    },
    allocateId,
  });
  assert.equal(accepted.ok, true);
  if (!accepted.ok || !accepted.changed) return;
  assert.equal(landed(before, accepted), true);
  assert.deepEqual(accepted.session.document.viewSets.viewport.background, { type: 'color', color: '#112233' });
  assert.equal(accepted.session.canUndo, true);
});

test('a background image or canvas size change is a real screen write', () => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [];
  const before = { viewSets, filters: [] };
  const image = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's1',
    editing: false,
    session: null,
    document: before,
    proposal: {
      schemaVersion: '1.0',
      screenId: 's1',
      items: [],
      viewport: { background: { type: 'image', src: 'data:image/png;base64,AAAA' } },
    },
    allocateId,
  });
  const size = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's1',
    editing: false,
    session: null,
    document: before,
    proposal: {
      schemaVersion: '1.0',
      screenId: 's1',
      items: [],
      viewport: { width: 960, height: 1080 },
    },
    allocateId,
  });
  assert.equal(landed(before, image), true);
  assert.equal(landed(before, size), true);
});

test('an unchanged screen proposal stays a no-op after grant restore', () => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [];
  const before = { viewSets, filters: [] };
  const accepted = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's1',
    editing: true,
    session: null,
    document: before,
    proposal: { schemaVersion: '1.0', screenId: 's1', items: [] },
    allocateId,
  });
  assert.equal(accepted.ok, true);
  assert.equal(accepted.ok && accepted.changed, false);
});

test('a later proposal does not erase the previous successful receipt before it is accepted', () => {
  const writes = createCanvasWrites();
  writes.begin('7', 'p1').finish('applied', undefined, [{ submittedId: 'cpu', appliedId: 'cpu' }]);
  writes.begin('7', 'p2');
  assert.deepEqual(writes.read('7'), {
    proposalId: 'p1',
    outcome: 'applied',
    appliedIds: [{ submittedId: 'cpu', appliedId: 'cpu' }],
  });
});

test('a duplicate refused proposal does not overwrite the successful receipt', () => {
  const writes = createCanvasWrites();
  writes.begin('7', 'p1').finish('applied', undefined, [{ submittedId: 'cpu', appliedId: 'cpu' }]);
  writes.begin('7', 'p1').finish('refused');
  assert.equal(writes.read('7')?.outcome, 'applied');
});

test('partial receipts keep submitted and applied ids together', () => {
  const writes = createCanvasWrites();
  writes.begin('7', 'p1').finish('partial', undefined, [{ submittedId: 'cpu', appliedId: 'generated-1' }]);
  assert.deepEqual(writes.read('7')?.appliedIds, [{ submittedId: 'cpu', appliedId: 'generated-1' }]);
});
