import assert from 'node:assert/strict';
import test from 'node:test';

import type { DashboardWidgetLayoutItem } from '@/app/ops-analysis/types/dashBoard';
import { buildDefaultScreenViewSets } from '@/app/ops-analysis/(pages)/view/screen/utils/viewport';
import { applyDashboardProposal } from '../applyDashboardProposal';
import { createCanvasWrites, presentAnalysisTurn } from '../analysisTurnNotice';
import {
  createCanvasIdentity,
  resetAnalysisTurnForTests,
} from '../analysisWriteIdentity';
import { restoreCanvasByGrant } from '../canvasWriteGrant';
import { diffCanvasWrite } from '../canvasWriteDiff';
import { isDashboardWidgetItem } from '../dashboardGroups';
import { claimToolCall, readDashboardApplyAction } from '../dashboardToolResult';
import { acceptScreenAiWrite } from '../screenAiWrite';
import { readScreenApplyAction } from '../screenToolResult';
import { buildWidgetRequestParams } from '../widgetDataTransform';

const allocateId = (preferred: string | undefined, used: Set<string>) => (
  preferred && !used.has(preferred) ? preferred : 'allocated-1'
);

const rankWidget = (): DashboardWidgetLayoutItem => ({
  i: 'rank',
  x: 0,
  y: 0,
  w: 8,
  h: 10,
  name: '排行',
  valueConfig: {
    chartType: 'topN',
    dataSource: 9,
    selectedFields: ['count'],
    dataSourceParams: [
      { name: 'limit', alias_name: '返回条数', value: 10 },
      { name: 'model', alias_name: '排行维度', value: 'host' },
    ],
  },
});

const dashboardPayload = (overrides: Record<string, unknown> = {}) => JSON.stringify({
  success: true,
  data: {
    ok: true,
    proposal: {
      schemaVersion: '1.0',
      layout: [{
        i: 'rank',
        valueConfig: {
          dataSourceParams: [
            { name: 'limit', value: 20 },
            { name: 'model', value: 'mysql' },
          ],
        },
      }],
    },
    pageAction: {
      name: 'dashboard_config_apply',
      value: {
        dashboardId: '7',
        proposal: {
          schemaVersion: '1.0',
          layout: [{
            i: 'rank',
            valueConfig: {
              dataSourceParams: [
                { name: 'limit', value: 20 },
                { name: 'model', value: 'mysql' },
              ],
            },
          }],
        },
        grant: {
          grants: [{ target: 'rank', fields: ['dataSourceParams'] }],
          exclude: [],
          values: { rank: { limit: 20 } },
        },
        taskSeq: 1,
        proposalId: 'p-limit',
        requestTurn: 0,
        baseRevision: 0,
        sessionEpoch: 'e1',
        ...overrides,
      },
    },
    turn: { outcome: 'prepared', proposalId: 'p-limit', taskSeq: 1, surface: 'dashboard' },
  },
});

test('a prepared dashboard action merges, restores unauthorized params, and records one receipt', () => {
  resetAnalysisTurnForTests();
  const before = rankWidget();
  const content = dashboardPayload();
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
    layout: [before],
    filters: [],
    filterValues: {},
    proposal: action.proposal,
    allocateId,
  });
  assert.equal(applied.ok, true);
  if (!applied.ok) return;
  const diffs = diffCanvasWrite({
    beforeNodes: [before],
    afterNodes: applied.layout,
    beforeFilters: [],
    afterFilters: applied.filters,
    beforeFilterValues: {},
    afterFilterValues: applied.filterValues,
    proposal: action.proposal,
  });
  const restored = restoreCanvasByGrant({
    beforeNodes: [before],
    afterNodes: applied.layout,
    diffs,
    grant: action.grant!,
  });
  assert.equal(restored.ok, true);
  if (!restored.ok) return;
  const widget = restored.nodes.find((item) => isDashboardWidgetItem(item as DashboardWidgetLayoutItem));
  assert.ok(widget && isDashboardWidgetItem(widget as DashboardWidgetLayoutItem));
  if (!widget || !isDashboardWidgetItem(widget as DashboardWidgetLayoutItem)) return;
  const typed = widget as DashboardWidgetLayoutItem;
  assert.deepEqual(buildWidgetRequestParams({ config: typed.valueConfig }), { limit: 20, model: 'host' });
  const writes = createCanvasWrites();
  const ticket = writes.begin('7', action.proposalId);
  canvas.markApplied(identity);
  ticket.finish('applied', undefined, [{ submittedId: 'rank', appliedId: 'rank' }]);
  assert.deepEqual(writes.read('7'), {
    proposalId: 'p-limit',
    outcome: 'applied',
    appliedIds: [{ submittedId: 'rank', appliedId: 'rank' }],
  });
  const seen = new Set<string>();
  assert.equal(claimToolCall(seen, 'call-1'), true);
  assert.equal(canvas.accept(identity), false);
  const duplicate = writes.begin('7', action.proposalId);
  duplicate.finish('refused');
  assert.equal(writes.read('7')?.outcome, 'applied');
});

test('a missing proposal identity cannot be treated as a page write', () => {
  const content = JSON.stringify({
    success: true,
    data: {
      ok: true,
      pageAction: {
        name: 'dashboard_config_apply',
        value: {
          dashboardId: '7',
          proposal: { schemaVersion: '1.0', layout: [{ i: 'host', name: '服务器总数' }] },
        },
      },
      turn: { outcome: 'prepared', surface: 'dashboard' },
    },
  });
  const presentation = presentAnalysisTurn(content, { locked: false, surface: 'dashboard' });
  assert.equal(presentation.write, false);
});

test('a screen background action is accepted, enters edit history, and parses as a screen write', () => {
  const viewSets = buildDefaultScreenViewSets();
  viewSets.items = [];
  const content = JSON.stringify({
    success: true,
    data: {
      ok: true,
      pageAction: {
        name: 'screen_config_apply',
        value: {
          screenId: 's1',
          proposal: {
            schemaVersion: '1.0',
            screenId: 's1',
            items: [],
            viewport: { background: { type: 'color', color: '#112233' } },
          },
          grant: { grants: [{ target: '*', fields: ['viewport', 'background'] }], exclude: [], values: {} },
          taskSeq: 1,
          proposalId: 'p-bg',
          requestTurn: 0,
          baseRevision: 0,
          sessionEpoch: 'e1',
        },
      },
      turn: { outcome: 'prepared', proposalId: 'p-bg', taskSeq: 1, surface: 'screen' },
    },
  });
  const presentation = presentAnalysisTurn(content, { locked: false, surface: 'screen' });
  const action = readScreenApplyAction(content);
  assert.equal(presentation.write, true);
  assert.ok(action);
  const accepted = acceptScreenAiWrite({
    shareMode: false,
    playbackMode: false,
    screenId: 's1',
    editing: false,
    session: null,
    document: { viewSets, filters: [] },
    proposal: action.proposal,
    allocateId,
  });
  assert.equal(accepted.ok, true);
  if (!accepted.ok || !accepted.changed) return;
  assert.equal(accepted.startedEdit, true);
  assert.equal(accepted.session.canUndo, true);
  assert.deepEqual(accepted.session.document.viewSets.viewport.background, { type: 'color', color: '#112233' });
});

test('a late dashboard action with a stale revision is refused', () => {
  resetAnalysisTurnForTests();
  const canvas = createCanvasIdentity();
  canvas.armRevision();
  const identity = {
    taskSeq: 1,
    proposalId: 'p-late',
    requestTurn: canvas.snapshot().requestTurn,
    baseRevision: canvas.snapshot().canvasRevision,
    sessionEpoch: canvas.snapshot().sessionEpoch,
  };
  assert.equal(canvas.accept(identity), true);
  canvas.bumpRevision();
  assert.equal(canvas.accept(identity), false);
});
