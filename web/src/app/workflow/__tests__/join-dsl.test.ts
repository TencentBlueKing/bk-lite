import { describe, expect, it } from 'vitest';

import { explicitJoinSaveIssues, joinLaneStatus, mutexJoinIssues } from '../lib/join-dsl';
import type { ConductorDefinition } from '../lib/types';

const definition: ConductorDefinition = {
  name: 'join', version: 1, schemaVersion: 2,
  tasks: [
    { name: 'condition', taskReferenceName: 'condition', type: 'SWITCH', decisionCases: { true: [], false: [] }, defaultCase: [] },
    { name: 'bklite_notification', taskReferenceName: 'archive', type: 'SIMPLE' },
    { name: 'bklite_notification', taskReferenceName: 'alert', type: 'SIMPLE' },
    { name: 'join', taskReferenceName: 'gate', type: 'JOIN', joinOn: [], timeoutSeconds: 1800, timeoutPolicy: 'TIME_OUT_WF', inputParameters: { timeoutSeconds: 1800 } },
  ],
};

describe('显式汇聚', () => {
  it('拒绝同一条件的互斥出口接入同一个汇聚', () => {
    const edges = [
      { source: 'condition', target: 'archive', sourceHandle: 'true' },
      { source: 'condition', target: 'alert', sourceHandle: 'false' },
      { source: 'archive', target: 'gate' },
      { source: 'alert', target: 'gate' },
    ];
    expect(mutexJoinIssues(definition, edges)[0]).toContain('互斥出口');
    expect(explicitJoinSaveIssues(definition, [
      { source: 'condition', target: 'gate', sourceHandle: 'true' },
      { source: 'condition', target: 'gate', sourceHandle: 'false' },
    ])[0]).toContain('互斥出口');
  });

  it('第二条出边不能保存，超时后未就绪的路显示超时', () => {
    expect(explicitJoinSaveIssues(definition, [
      { source: 'archive', target: 'gate' },
      { source: 'alert', target: 'gate' },
      { source: 'gate', target: 'left' },
      { source: 'gate', target: 'right' },
    ]).join('\n')).toContain('只能有一条出边');
    expect(joinLaneStatus('SUCCESS', 'TIMED_OUT')).toBe('ready');
    expect(joinLaneStatus('FAILED', 'TIMED_OUT')).toBe('timed_out');
    expect(joinLaneStatus(undefined, undefined)).toBe('pending');
  });
});
