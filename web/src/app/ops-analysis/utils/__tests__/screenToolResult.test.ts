import assert from 'node:assert/strict';
import test from 'node:test';

import { readDashboardApplyAction } from '../dashboardToolResult';
import { readScreenApplyAction } from '../screenToolResult';

test('a screen apply action is not a dashboard apply action', () => {
  const body = JSON.stringify({
    success: true,
    data: {
      ok: true,
      pageAction: {
        name: 'screen_config_apply',
        value: {
          screenId: 'a',
          proposal: { schemaVersion: '1.0', items: [] },
        },
      },
    },
  });
  assert.equal(readDashboardApplyAction(body), null);
  const action = readScreenApplyAction(body);
  assert.equal(action?.screenId, 'a');
  assert.equal(action?.proposal.schemaVersion, '1.0');
});

test('a dashboard apply action is not written by the screen reader', () => {
  const body = JSON.stringify({
    pageAction: {
      name: 'dashboard_config_apply',
      value: {
        dashboardId: 'a',
        proposal: { schemaVersion: '1.0', layout: [] },
      },
    },
  });
  assert.equal(readScreenApplyAction(body), null);
  assert.ok(readDashboardApplyAction(body));
});
