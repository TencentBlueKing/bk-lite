import assert from 'node:assert/strict';
import test from 'node:test';

import { untouchedNodesChanged } from '../untouchedCanvasWrite';

test('a merge may change named widgets and drop a deleted group, but not rewrite anything else', () => {
  const before = [
    { i: 'c1', name: '主机', groupId: 'g' },
    { i: 'c2', name: '告警', groupId: 'g' },
  ];
  const named = [
    { i: 'c1', name: '主机', groupId: 'g', h: 8 },
    { i: 'c2', name: '告警' },
    { i: 'new', name: '工单' },
  ];
  assert.equal(untouchedNodesChanged(before, named, new Set(['c1', 'new']), new Set(['g'])), false);
  const spilled = [
    { i: 'c1', name: '主机', groupId: 'g' },
    { i: 'c2', name: '告警改名', groupId: 'g' },
  ];
  assert.equal(untouchedNodesChanged(before, spilled, new Set(['c1'])), true);
  const removed = [{ i: 'c1', name: '主机', groupId: 'g' }];
  assert.equal(untouchedNodesChanged(before, removed, new Set(['c1'])), true);
  const avoided = [
    { i: 'c1', name: '主机', groupId: 'g' },
    { i: 'c2', name: '告警', groupId: 'g', y: 8 },
  ];
  assert.equal(untouchedNodesChanged(before, avoided, new Set(['c1'])), false);
});
