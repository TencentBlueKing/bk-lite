import { expect, it } from 'vitest';
import { groupPortalRows } from './portal-row';

it('半宽成对，整行独占，排不下时换行', () => {
  expect(groupPortalRows([
    { type: 'stats', width: 12 },
    { type: 'services', width: 6 },
    { type: 'tickets', width: 6 },
    { type: 'todo', width: 6 },
    { type: 'trend', width: 12 },
  ]).map(row => row.map(item => item.type))).toEqual([
    ['stats'],
    ['services', 'tickets'],
    ['todo'],
    ['trend'],
  ]);
});
