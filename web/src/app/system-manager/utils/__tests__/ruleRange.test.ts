import { describe, expect, it } from 'vitest';
import { describeRuleRange, isUnconfiguredRuleRange, moduleDisplayNames } from '../ruleRange';

const t = (key: string, _fallback?: string, values?: Record<string, string>) => {
  if (key === 'system.user.form.ruleRangeUnconfigured') {
    return 'unconfigured';
  }
  if (key === 'system.user.form.ruleRangeAll') {
    return `${values?.name}: all`;
  }
  if (key === 'system.user.form.ruleRangeCount') {
    return `${values?.name}：${values?.count} 个`;
  }
  return key;
};

describe('describeRuleRange', () => {
  it('counts specific instances per module', () => {
    expect(describeRuleRange({
      主机: [{ id: '1' }, { id: '2' }],
    }, t)).toBe('主机：2 个');
  });

  it('marks all-data rules', () => {
    expect(describeRuleRange({
      skill: [{ id: '0' }],
    }, t)).toBe('skill: all');
  });

  it('walks nested modules instead of counting the parent as zero', () => {
    expect(describeRuleRange({
      provider: {
        llm_model: [{ id: 1 }],
        ocr_model: [{ id: '0' }],
      },
    }, t)).toBe('llm_model：1 个；ocr_model: all');
  });

  it('treats an empty rules object as unconfigured range', () => {
    expect(describeRuleRange({}, t)).toBe('unconfigured');
    expect(describeRuleRange(undefined, t)).toBe('unconfigured');
    expect(isUnconfiguredRuleRange({})).toBe(true);
    expect(isUnconfiguredRuleRange({ skill: [{ id: '0' }] })).toBe(false);
    expect(isUnconfiguredRuleRange({ bot: [{ id: '-1' }] })).toBe(true);
  });

  it('omits none-placeholder modules instead of showing zero', () => {
    expect(describeRuleRange({
      bot: [{ id: '-1', name: 'specific', permission: [] }],
      skill: [{ id: 42 }],
      tools: [],
    }, t)).toBe('skill：1 个；tools: all');
  });

  it('maps storage keys to module display names', () => {
    const labels = moduleDisplayNames([
      { name: 'bot', display_name: 'Studio' },
      { name: 'skill', display_name: 'Agent' },
      { name: 'tools', display_name: 'Tool' },
      {
        name: 'provider',
        display_name: 'Model',
        children: [
          { name: 'llm_model', display_name: 'LLM Model' },
        ],
      },
    ]);
    expect(describeRuleRange({
      bot: [{ id: '-1' }],
      skill: [{ id: 42 }],
      tools: [],
      provider: {
        llm_model: [{ id: 1 }],
        ocr_model: [{ id: '-1' }],
      },
    }, t, labels)).toBe('Agent：1 个；Tool: all；LLM Model：1 个');
  });
});
