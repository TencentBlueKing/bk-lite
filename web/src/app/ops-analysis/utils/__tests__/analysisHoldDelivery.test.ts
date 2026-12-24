import assert from 'node:assert/strict';
import test from 'node:test';

import { applyDashboardProposal } from '../applyDashboardProposal';
import { createCanvasWrites, presentAnalysisTurn } from '../analysisTurnNotice';
import {
  bumpAnalysisTurn,
  createCanvasIdentity,
  resetAnalysisTurnForTests,
} from '../analysisWriteIdentity';
import { restoreCanvasByGrant } from '../canvasWriteGrant';
import { diffCanvasWrite } from '../canvasWriteDiff';
import { claimToolCall, readDashboardApplyAction } from '../dashboardToolResult';
import { proposalSkipMessageParts } from '../proposalSkipNotice';
import { buildWidgetRequestParams } from '../widgetDataTransform';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const flushed = {
  success: true,
  data: {
    ok: true,
    proposal: {
      schemaVersion: '1.0',
      layout: [
        { i: 'a', name: 'A', x: 0, y: 0, w: 8, h: 10, valueConfig: { chartType: 'single', dataSource: 9, dataSourceParams: [{ name: 'limit', value: 10 }] } },
        { i: 'b', name: 'B', x: 8, y: 0, w: 8, h: 10, valueConfig: { chartType: 'single', dataSource: 9 } },
        { i: 'c', name: 'C', x: 16, y: 0, w: 8, h: 10, valueConfig: { chartType: 'single', dataSource: 9 } },
      ],
    },
    pageAction: {
      name: 'dashboard_config_apply',
      value: {
        dashboardId: '7',
        proposal: {
          schemaVersion: '1.0',
          layout: [
            { i: 'a', name: 'A', x: 0, y: 0, w: 8, h: 10, valueConfig: { chartType: 'single', dataSource: 9, dataSourceParams: [{ name: 'limit', value: 10 }] } },
            { i: 'b', name: 'B', x: 8, y: 0, w: 8, h: 10, valueConfig: { chartType: 'single', dataSource: 9 } },
            { i: 'c', name: 'C', x: 16, y: 0, w: 8, h: 10, valueConfig: { chartType: 'single', dataSource: 9 } },
          ],
        },
        grant: { grants: [{ target: '*', fields: ['*'], create: true }], exclude: [], values: {} },
        taskSeq: 1,
        proposalId: 'flush-1',
        requestTurn: 0,
        baseRevision: 0,
        sessionEpoch: 'e1',
        skips: [{ i: 'e', reason: 'param-required' }],
      },
    },
    turn: { outcome: 'prepared', proposalId: 'flush-1', taskSeq: 1, surface: 'dashboard' },
  },
};

test('a flushed prepare result parses, merges once, and records one write', () => {
  resetAnalysisTurnForTests();
  const content = JSON.stringify(flushed);
  const presentation = presentAnalysisTurn(content, { locked: false, surface: 'dashboard' });
  const action = readDashboardApplyAction(content);
  assert.equal(presentation.write, true);
  assert.ok(action);
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const identity = {
    ...canvas.readIdentity(action as unknown as Record<string, unknown>),
    sessionEpoch: canvas.snapshot().sessionEpoch,
    baseRevision: canvas.snapshot().canvasRevision,
    requestTurn: canvas.snapshot().requestTurn,
  };
  assert.equal(canvas.accept(identity), true);
  const applied = applyDashboardProposal({
    layout: [],
    filters: [],
    filterValues: {},
    proposal: action.proposal,
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  assert.deepEqual(proposalSkipMessageParts({ i: 'e', reason: 'param-required' }), []);
  assert.deepEqual(applied.layout.map((item) => item.i), ['a', 'b', 'c']);
  const diffs = diffCanvasWrite({ beforeNodes: [], afterNodes: applied.layout, proposal: action.proposal });
  const restored = restoreCanvasByGrant({
    beforeNodes: [],
    afterNodes: applied.layout,
    diffs,
    grant: action.grant!,
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  assert.deepEqual(restored.nodes.map((item) => (item as { i?: string }).i), ['a', 'b', 'c']);
  const first = restored.nodes[0] as { valueConfig?: { dataSourceParams?: Array<{ name: string; value: number }> } };
  assert.deepEqual(buildWidgetRequestParams({ config: first.valueConfig }), { limit: 10 });
  const writes = createCanvasWrites();
  const ticket = writes.begin('7', action.proposalId);
  canvas.markApplied(identity);
  ticket.finish('partial');
  assert.deepEqual(writes.read('7'), { proposalId: 'flush-1', outcome: 'partial' });
  const seen = new Set<string>();
  assert.equal(claimToolCall(seen, 'analysis-flush-1'), true);
  assert.equal(claimToolCall(seen, 'analysis-flush-1'), false);
  assert.equal(canvas.accept(identity), false);
});

test('a user edit during async validation refuses the flushed write', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const started = bumpAnalysisTurn();
  const identity = {
    taskSeq: 1,
    proposalId: 'flush-1',
    requestTurn: started,
    baseRevision: canvas.snapshot().canvasRevision,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  assert.equal(canvas.accept(identity), true);
  canvas.bumpRevision();
  assert.equal(canvas.accept(identity), false);
});

test('a current flush result is recognized and a stale historical action is refused', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const currentTurn = bumpAnalysisTurn();
  const content = JSON.stringify({
    ...flushed,
    data: {
      ...flushed.data,
      pageAction: {
        ...flushed.data.pageAction,
        value: {
          ...flushed.data.pageAction.value,
          requestTurn: currentTurn,
          proposalId: 'flush-now',
        },
      },
      turn: { ...flushed.data.turn, proposalId: 'flush-now' },
    },
  });
  const presentation = presentAnalysisTurn(content, { locked: false, surface: 'dashboard' });
  const action = readDashboardApplyAction(content);
  assert.equal(presentation.write, true);
  assert.ok(action);
  const current = {
    ...canvas.readIdentity(action as unknown as Record<string, unknown>),
    sessionEpoch: canvas.snapshot().sessionEpoch,
    baseRevision: canvas.snapshot().canvasRevision,
    requestTurn: currentTurn,
  };
  assert.equal(canvas.accept(current), true);
  const seen = new Set<string>();
  assert.equal(claimToolCall(seen, 'analysis-flush-now'), true);
  assert.equal(claimToolCall(seen, 'analysis-flush-now'), false);
  canvas.markApplied(current);
  const stale = { ...current, proposalId: 'old-proposal', requestTurn: currentTurn - 1 };
  assert.equal(canvas.accept(stale), false);
});
