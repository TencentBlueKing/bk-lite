import { describe, expect, it } from 'vitest';
import {
  applyOrgSelections,
  flatten,
  fromDetail,
  removeApp,
  replaceApp,
} from '@/app/system-manager/utils/ruleAssignments';

describe('fromDetail', () => {
  it('turns a single number and an array on the same org into lists, and keeps a second org separate', () => {
    expect(
      fromDetail([
        { id: 10, rules: { monitor: 5, cmdb: [6, 7] } },
        { id: 20, rules: { log: [8] } },
      ]),
    ).toEqual({
      '10': { monitor: [5], cmdb: [6, 7] },
      '20': { log: [8] },
    });
  });

  it('skips a symbol org id and keeps a numeric org', () => {
    expect(
      fromDetail([
        { id: Symbol('optimistic'), rules: { cmdb: [1] } },
        { id: 10, rules: { monitor: [5] } },
      ]),
    ).toEqual({
      '10': { monitor: [5] },
    });
  });
});

describe('replaceApp', () => {
  it('replaces one app list with a single id and leaves another app list unchanged', () => {
    const current = {
      '10': { monitor: [11, 12], cmdb: [21, 22] },
    };
    expect(replaceApp(current, '10', 'monitor', 99)).toEqual({
      '10': { monitor: [99], cmdb: [21, 22] },
    });
    expect(current).toEqual({
      '10': { monitor: [11, 12], cmdb: [21, 22] },
    });
  });
});

describe('applyOrgSelections', () => {
  it('keeps one rule per app, drops full-permission apps, and leaves other orgs', () => {
    const current = {
      '10': { monitor: [11, 12], cmdb: [21] },
      '20': { log: [8] },
    };
    expect(
      applyOrgSelections(current, '10', {
        monitor: 99,
        cmdb: 0,
        opspilot: 7,
      }),
    ).toEqual({
      '10': { monitor: [99], opspilot: [7] },
      '20': { log: [8] },
    });
    expect(current).toEqual({
      '10': { monitor: [11, 12], cmdb: [21] },
      '20': { log: [8] },
    });
  });

  it('clears the current org when selections are empty and leaves other orgs', () => {
    const current = {
      '10': { monitor: [11], cmdb: [21] },
      '20': { log: [8] },
    };
    expect(applyOrgSelections(current, '10', {})).toEqual({
      '20': { log: [8] },
    });
  });
});

describe('removeApp', () => {
  it('deletes one app and leaves the other app ids', () => {
    const current = {
      '10': { monitor: [11, 12], cmdb: [21, 22] },
    };
    expect(removeApp(current, '10', 'monitor')).toEqual({
      '10': { cmdb: [21, 22] },
    });
  });
});

describe('flatten', () => {
  it('after replace contains the new id and the untouched app ids, not the replaced ones', () => {
    const replaced = replaceApp(
      { '10': { monitor: [11, 12], cmdb: [21, 22] } },
      '10',
      'monitor',
      99,
    );
    expect(flatten(replaced)).toEqual([99, 21, 22]);
    expect(flatten(replaced)).not.toContain(11);
    expect(flatten(replaced)).not.toContain(12);
  });
});
