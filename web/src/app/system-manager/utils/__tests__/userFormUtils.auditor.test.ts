import { describe, expect, it } from 'vitest';
import { fromDetail, replaceApp } from '../ruleAssignments';
import { buildUserPayload } from '../userFormUtils';

const baseForm = { lastName: 'A', locale: 'zh-Hans', zoneinfo: 'Asia/Shanghai' };

describe('buildUserPayload auditor appointment', () => {
  it('auditor payload sets is_auditor and clears roles', () => {
    const payload = buildUserPayload(baseForm, [1, 2], { '1': { cmdb: [9] } }, false, true);
    expect(payload.is_auditor).toBe(true);
    expect(payload.is_superuser).toBe(false);
    expect(payload.roles).toEqual([]);
    expect(payload.rules).toBeUndefined();
  });

  it('superuser wins when both flags are set', () => {
    const payload = buildUserPayload(baseForm, [1], { '1': { cmdb: [9] } }, true, true);
    expect(payload.is_superuser).toBe(true);
    expect(payload.is_auditor).toBe(false);
    expect(payload.roles).toEqual([]);
    expect(payload.rules).toBeUndefined();
  });

  it('normal user keeps personal roles', () => {
    const payload = buildUserPayload(baseForm, [9], {}, false, false);
    expect(payload.is_superuser).toBe(false);
    expect(payload.is_auditor).toBe(false);
    expect(payload.roles).toEqual([9]);
  });

  it('keeps unsaved personal roles and another org rule ids after a replaced app', () => {
    const assignments = replaceApp(
      fromDetail([
        { id: 10, rules: { cmdb: [11, 12], monitor: [21] } },
        { id: 20, rules: { log: [31] } },
      ]),
      '10',
      'cmdb',
      99,
    );
    const payload = buildUserPayload(baseForm, [5, 6], assignments, false, false);
    expect(payload.roles).toEqual([5, 6]);
    expect(payload.rules).toEqual([99, 21, 31]);
    expect(payload.rules).not.toContain(11);
    expect(payload.rules).not.toContain(12);
  });
});
