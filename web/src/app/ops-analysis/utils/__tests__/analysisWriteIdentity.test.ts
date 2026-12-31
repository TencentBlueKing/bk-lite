import assert from 'node:assert/strict';
import test from 'node:test';

import {
  bumpAnalysisTurn,
  createCanvasIdentity,
  resetAnalysisTurnForTests,
} from '../analysisWriteIdentity';

const identity = {
  taskSeq: 1,
  proposalId: 'proposal-1',
  requestTurn: 0,
  baseRevision: 0,
  sessionEpoch: '',
};

test('missing identity fields refuse the write', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  assert.equal(canvas.accept({ proposalId: 'proposal-1' }), false);
});

test('a matching identity writes once even if the tool call id changes', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const current = {
    ...identity,
    requestTurn: canvas.snapshot().requestTurn,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  assert.equal(canvas.accept(current), true);
  canvas.markApplied(current);
  assert.equal(canvas.accept(current), false);
});

test('a later user edit refuses the old base revision', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const current = {
    ...identity,
    requestTurn: canvas.snapshot().requestTurn,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  canvas.bumpRevision();
  assert.equal(canvas.accept(current), false);
});

test('stopping generation after the result entered validation refuses the late write', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const started = bumpAnalysisTurn();
  const current = {
    ...identity,
    requestTurn: started,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  assert.equal(canvas.accept(current), true);
  bumpAnalysisTurn();
  assert.equal(canvas.accept(current), false);
});

test('a previous request result cannot overwrite the canvas after a new request starts', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const firstTurn = bumpAnalysisTurn();
  const first = {
    ...identity,
    requestTurn: firstTurn,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  bumpAnalysisTurn();
  assert.equal(canvas.accept(first), false);
});

test('a remounted editor refuses the previous session epoch', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const current = {
    ...identity,
    requestTurn: canvas.snapshot().requestTurn,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  canvas.remount();
  canvas.armRevision();
  assert.equal(canvas.accept(current), false);
});

test('the next request on the same task can apply a new proposal', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const first = {
    ...identity,
    requestTurn: canvas.snapshot().requestTurn,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  canvas.markApplied(first);
  canvas.bumpRevision();
  const nextTurn = bumpAnalysisTurn();
  const second = {
    taskSeq: 1,
    proposalId: 'proposal-2',
    requestTurn: nextTurn,
    baseRevision: canvas.snapshot().canvasRevision,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  assert.equal(canvas.accept(second), true);
});

test('a new conversation can restart task numbering without accepting delayed or duplicate writes', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const first = { ...identity, taskSeq: 3, sessionEpoch: canvas.snapshot().sessionEpoch };
  canvas.markApplied(first);
  assert.equal(canvas.accept({ ...first, taskSeq: 1, proposalId: 'older' }), false);

  const second = { ...first, requestTurn: bumpAnalysisTurn(), taskSeq: 1, proposalId: 'second' };
  assert.equal(canvas.accept(second), true);
  assert.equal(canvas.accept(first), false);
  assert.equal(canvas.accept({ ...second, proposalId: first.proposalId }), false);
  canvas.markApplied(second);
  assert.equal(canvas.snapshot().acceptedTaskSeq, 1);
  assert.equal(canvas.accept(second), false);
});
