import { describe, expect, it } from 'vitest';
import { describeRuleRange, isUnconfiguredRuleRange, moduleDisplayNames } from '../ruleRange';

const t = (key: string, fallback?: string, values?: Record<string, string>) => {
  if (key === 'system.user.form.ruleRangeUnconfigured') {
    return 'unconfigured';
  }
  if (key === 'system.user.form.ruleRangeViewOnly') {
    return `${values?.count} 台仅查看`;
  }
  if (key === 'system.user.form.ruleRangeOperate') {
    return `${values?.count} 台可操作`;
  }
  if (key === 'system.user.form.ruleRangeAllView') {
    return `${values?.name} 全部仅查看`;
  }
  if (key === 'system.user.form.ruleRangeAllOperate') {
    return `${values?.name} 全部可操作`;
  }
  return fallback || key;
};

describe('describeRuleRange', () => {
  it('counts a view-all grant and two operate instances from the population', () => {
    const population = [
      { id: 'uuid-1', name: 'web-1' },
      { id: 'uuid-2', name: 'web-2' },
      { id: 'uuid-3', name: 'web-3' },
      { id: 'uuid-4', name: 'web-4' },
      { id: 'uuid-5', name: 'web-5' },
      { id: 'uuid-6', name: 'web-6' },
    ];
    expect(describeRuleRange({
      主机: [
        { id: '0', name: 'All', permission: ['View'] },
        { id: 'uuid-1', name: 'web-1', permission: ['View', 'Operate'] },
        { id: 'uuid-2', name: 'web-2', permission: ['Operate'] },
      ],
    }, t, undefined, { 主机: population })).toBe('主机 4 台仅查看，2 台可操作');
  });

  it('does not let a specific view grant lower an operate-all grant', () => {
    expect(describeRuleRange({
      主机: [
        { id: '0', permission: ['View', 'Operate'] },
        { id: 'uuid-1', permission: ['View'] },
      ],
    }, t, undefined, {
      主机: [{ id: 'uuid-1' }, { id: 'uuid-2' }],
    })).toBe('主机 2 台可操作');
  });

  it('omits unadded, empty, and no-instance types', () => {
    expect(describeRuleRange({
      bot: [{ id: '-1', name: 'specific', permission: [] }],
      skill: [{ id: '42', name: 'Agent', permission: ['View'] }],
      tools: [],
    }, t)).toBe('skill 1 台仅查看');
    expect(describeRuleRange({}, t)).toBe('unconfigured');
    expect(describeRuleRange(undefined, t)).toBe('unconfigured');
    expect(isUnconfiguredRuleRange({})).toBe(true);
    expect(isUnconfiguredRuleRange({ bot: [{ id: '-1' }] })).toBe(true);
    expect(isUnconfiguredRuleRange({ skill: [{ id: '0', permission: ['View'] }] })).toBe(false);
  });

  it('counts specific grants by permission when no population is loaded', () => {
    expect(describeRuleRange({
      skill: [
        { id: '1', permission: ['View'] },
        { id: '2', permission: ['View', 'Operate'] },
      ],
    }, t)).toBe('skill 1 台仅查看，1 台可操作');
  });

  it('walks nested modules and uses display names', () => {
    const labels = moduleDisplayNames([
      { name: 'bot', display_name: 'Studio' },
      { name: 'skill', display_name: 'Agent' },
      {
        name: 'provider',
        display_name: 'Model',
        children: [{ name: 'llm_model', display_name: 'LLM Model' }],
      },
    ]);
    expect(describeRuleRange({
      bot: [{ id: '-1' }],
      skill: [{ id: 42, permission: ['View', 'Operate'] }],
      provider: {
        llm_model: [{ id: 1, permission: ['View'] }],
        ocr_model: [{ id: '-1' }],
      },
    }, t, labels)).toBe('Agent 1 台可操作；LLM Model 1 台仅查看');
  });
});
