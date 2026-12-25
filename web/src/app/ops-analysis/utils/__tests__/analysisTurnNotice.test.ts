import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

import { createCanvasWrites, presentAnalysisTurn } from '../analysisTurnNotice';
import {
  bumpAnalysisTurn,
  createCanvasIdentity,
  resetAnalysisTurnForTests,
} from '../analysisWriteIdentity';

const zh = JSON.parse(readFileSync(new URL('../../locales/zh.json', import.meta.url), 'utf8'));
const en = JSON.parse(readFileSync(new URL('../../locales/en.json', import.meta.url), 'utf8'));

const payload = (turn: Record<string, unknown>, extra: Record<string, unknown> = {}) => JSON.stringify({
  success: extra.ok === false ? false : true,
  data: { ...extra, turn },
});

test('locked dashboard and screen pages refuse the write without a page prompt', () => {
  const dashboard = presentAnalysisTurn(payload({ outcome: 'applied', review: 'checked', entries: [] }), {
    locked: true,
    surface: 'dashboard',
  });
  const screen = presentAnalysisTurn('not-json', { locked: true, surface: 'screen' });
  assert.equal(dashboard.write, false);
  assert.equal(screen.write, false);
  assert.deepEqual(dashboard.messages, []);
  assert.deepEqual(screen.messages, []);
  assert.equal(zh.dashboard.aiWriteLocked.includes('dashboard_locked'), false);
  assert.equal(en.dashboard.aiWriteLocked.includes('dashboard_locked'), false);
});

test('prepared proposals wait for the editor and omit internal sampling details', () => {
  const shown = presentAnalysisTurn(payload({
    outcome: 'prepared',
    proposalId: 'request-1',
    review: 'unchecked',
    temperature: 'unchanged',
    entries: [],
  }, { ok: true }), { locked: false, surface: 'dashboard' });
  assert.equal(shown.write, true);
  assert.deepEqual(shown.messages, []);
  assert.equal(zh.dashboard.aiTurnUnchecked.includes('unchecked'), false);
  assert.equal(shown.proposalId, 'request-1');
});

test('an unknown reason code is not copied into the user message', () => {
  const shown = presentAnalysisTurn(payload({
    outcome: 'refused',
    review: 'checked',
    entries: [{ reason: 'made_up_code', action: 'retry' }],
  }, { ok: false, reason: 'made_up_code' }), { locked: false, surface: 'screen' });
  assert.equal(shown.write, false);
  assert.deepEqual(shown.messages, []);
  assert.equal(shown.messages.some((item) => item.key.includes('made_up_code')), false);
  assert.equal(zh.dashboard.aiTurnGeneric.includes('made_up_code'), false);
});

test('a refused schema does not toast and an advisory write still proceeds', () => {
  const refused = presentAnalysisTurn(payload({
    outcome: 'refused',
    review: 'checked',
    entries: [{ reason: 'schema', action: 'retry' }],
  }, { ok: false, reason: 'schema' }), { locked: false, surface: 'dashboard' });
  const advisory = presentAnalysisTurn(payload({
    outcome: 'applied',
    review: 'advisory',
    entries: [],
  }, { ok: true }), { locked: false, surface: 'screen' });
  assert.equal(refused.write, false);
  assert.deepEqual(refused.messages, []);
  assert.equal(advisory.write, true);
  assert.doesNotMatch(zh.dashboard.aiTurnAdvisory, /已写入/);
  assert.doesNotMatch(en.dashboard.aiTurnAdvisory, /was written/);
  assert.deepEqual(advisory.messages, []);
  const prepared = presentAnalysisTurn(payload({
    outcome: 'prepared',
    proposalId: 'p',
    review: 'checked',
    entries: [{ reason: 'param-required', action: 'ask_user' }],
  }, { ok: true }), { locked: false, surface: 'dashboard' });
  assert.equal(prepared.write, true);
  assert.deepEqual(prepared.messages, []);
});

test('only the latest write can finish, and only the original canvas reports its result', () => {
  const writes = createCanvasWrites();
  const earlier = writes.begin('a', 'req1');
  earlier.finish('applied');
  const latest = writes.begin('a', 'req2');
  assert.equal(earlier.isCurrent(), false);
  assert.deepEqual(writes.read('a'), { proposalId: 'req1', outcome: 'applied' });
  latest.finish('partial');
  earlier.finish('applied');
  assert.deepEqual(writes.read('a'), { proposalId: 'req2', outcome: 'partial' });
  assert.equal(writes.read('b'), undefined);
  const pending = writes.begin('b', 'req3');
  writes.clear();
  assert.equal(pending.isCurrent(), false);
  pending.finish('applied');
  assert.equal(writes.read('b'), undefined);
  writes.begin('b', 'req4').finish('noop');
  assert.deepEqual(writes.read('b'), { proposalId: 'req4', outcome: 'noop' });
  writes.begin('b', 'req5').finish('refused');
  assert.deepEqual(writes.read('b'), { proposalId: 'req5', outcome: 'refused' });
  writes.begin('b', undefined).finish('applied');
  assert.deepEqual(writes.read('b'), { proposalId: 'req5', outcome: 'refused' });
});

test('screen and dashboard pages do not toast a refused or locked write', () => {
  const screen = readFileSync(new URL('../../(pages)/view/screen/index.tsx', import.meta.url), 'utf8');
  const dashboard = readFileSync(new URL('../../(pages)/view/dashBoard/index.tsx', import.meta.url), 'utf8');
  const hidden = [
    'opsAnalysis.screen.aiApplyLocked',
    'opsAnalysis.screen.aiApplyRejected',
    'opsAnalysis.screen.aiApplyTarget',
    'dashboard.aiWriteLocked',
    'dashboard.aiTurnSchema',
    'dashboard.aiTurnGap',
    'dashboard.aiTurnAskUser',
    'dashboard.aiTurnRefused',
    'dashboard.aiTurnGeneric',
    'dashboard.aiTurnTarget',
  ];
  for (const key of hidden) {
    assert.equal(screen.includes(`t("${key}")`) || screen.includes(`t('${key}')`), false, key);
    assert.equal(dashboard.includes(`t("${key}")`) || dashboard.includes(`t('${key}')`), false, key);
  }
  assert.match(screen, /message\.success\(t\("opsAnalysis\.screen\.aiApplySuccess"\)\)/);
  assert.match(dashboard, /message\.success\(t\('dashboard\.aiApplySuccess'\)\)/);
  for (const source of [screen, dashboard]) {
    assert.equal(source.includes('dashboard.aiTurnPartial'), false);
    assert.equal(source.includes('dashboard.aiTurnAdvisory'), false);
    assert.equal(source.includes('dashboard.aiTurnUnchecked'), false);
    assert.equal(source.includes('proposalQueryIgnored'), false);
    assert.equal(source.includes('presentation.messages.forEach'), false);
  }
});

test('dashboard and screen accept identity before opening a write ticket', () => {
  const screen = readFileSync(new URL('../../(pages)/view/screen/index.tsx', import.meta.url), 'utf8');
  const dashboard = readFileSync(new URL('../../(pages)/view/dashBoard/index.tsx', import.meta.url), 'utf8');
  const screenAccept = screen.indexOf('if (!canvasIdentityRef.current.accept(identity))');
  const screenBegin = screen.indexOf('canvasWrites.begin(current.screenId, presentation.proposalId)');
  const dashboardAccept = dashboard.indexOf('if (!canvasIdentityRef.current.accept(identity))');
  const dashboardBegin = dashboard.indexOf('canvasWrites.begin(id, presentation.proposalId)');
  assert.ok(screenAccept >= 0 && screenBegin > screenAccept);
  assert.ok(dashboardAccept >= 0 && dashboardBegin > dashboardAccept);
});

test('a stale action during current write validation does not rewrite the current receipt', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const currentTurn = bumpAnalysisTurn();
  const writes = createCanvasWrites();
  const current = {
    taskSeq: 1,
    proposalId: 'flush-now',
    requestTurn: currentTurn,
    baseRevision: canvas.snapshot().canvasRevision,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  assert.equal(canvas.accept(current), true);
  const ticket = writes.begin('7', current.proposalId);
  const stale = { ...current, proposalId: 'old-proposal', requestTurn: currentTurn - 1 };
  if (canvas.accept(stale)) {
    writes.begin('7', stale.proposalId).finish('refused');
  }
  assert.equal(ticket.isCurrent(), true);
  ticket.finish('applied');
  assert.deepEqual(writes.read('7'), { proposalId: 'flush-now', outcome: 'applied' });
});

test('an unsuccessful or unknown turn cannot trigger a canvas change', () => {
  for (const content of [
    'not-json',
    JSON.stringify({ success: false, data: { ok: true, turn: { outcome: 'prepared' } } }),
    payload({ outcome: 'prepared', proposalId: 'p', surface: 'screen' }),
    payload({ outcome: 'unknown' }),
  ]) {
    assert.equal(presentAnalysisTurn(content, { surface: 'dashboard', locked: false }).write, false);
  }
});
