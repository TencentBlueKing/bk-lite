import { describe, expect, it } from 'vitest';
import zh from '../../locales/zh.json';
import en from '../../locales/en.json';
import { describeRuleRange, describeRuleRangeEntries, formatGrantScopeCell, isUnconfiguredRuleRange, moduleDisplayNames, moduleDisplayParts, summarizeRuleRange } from '../ruleRange';

const t = (key: string, fallback?: string, values?: Record<string, string>) => {
  if (key === 'system.user.form.ruleRangeUnconfigured') {
    return 'unconfigured';
  }
  if (key === 'system.user.form.ruleRangeViewOnlyCount') {
    return `仅查看·${values?.count}`;
  }
  if (key === 'system.user.form.ruleRangeOperateCount') {
    return `可操作·${values?.count}`;
  }
  if (key === 'system.user.form.ruleRangeAllView') {
    return '全部仅查看';
  }
  if (key === 'system.user.form.ruleRangeAllOperate') {
    return '全部可操作';
  }
  if (key === 'system.user.form.ruleRangeAllViewAmongOperate') {
    return `全部可查看，其中 ${values?.count} 个可操作`;
  }
  if (key === 'system.user.form.objectTypeModel') {
    return '模型';
  }
  if (key === 'system.user.form.objectTypeInstance') {
    return fallback || '实例';
  }
  if (key === 'system.user.form.objectTypeAssetInstance') {
    return '资产实例';
  }
  if (key === 'system.user.form.objectTypeAssetModel') {
    return '资产模型';
  }
  if (key === 'system.user.form.objectTypeTask') {
    return '采集任务';
  }
  if (key === 'system.permission.allModels') {
    return '全部模型';
  }
  if (key === 'system.permission.allInstances') {
    return '全部实例';
  }
  if (key === 'system.permission.allTasks') {
    return '全部任务';
  }
  if (key === 'system.permission.allResources') {
    return '全部资源';
  }
  if (key === 'system.permission.specifiedInstances') {
    return `指定实例（${values?.count}）`;
  }
  return fallback || key;
};

describe('describeRuleRange', () => {
  it('keeps all-view grants as 全部 and names the extra operate instances', () => {
    expect(describeRuleRange({
      主机: [
        { id: '0', name: 'All', permission: ['View'] },
        { id: 'uuid-1', name: 'web-1', permission: ['View', 'Operate'] },
        { id: 'uuid-2', name: 'web-2', permission: ['Operate'] },
      ],
    }, t)).toBe('主机 · 全部可查看，其中 2 个可操作');
  });

  it('does not let a specific view grant lower an operate-all grant', () => {
    expect(describeRuleRange({
      主机: [
        { id: '0', permission: ['View', 'Operate'] },
        { id: 'uuid-1', permission: ['View'] },
      ],
    }, t)).toBe('主机 · 全部可操作');
  });

  it('omits unadded, empty, and no-instance types', () => {
    expect(describeRuleRange({
      bot: [{ id: '-1', name: 'specific', permission: [] }],
      skill: [{ id: '42', name: 'Agent', permission: ['View'] }],
      tools: [],
    }, t)).toBe('skill · 仅查看·1');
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
        { id: '3', permission: ['View', 'Operate'] },
      ],
    }, t)).toBe('skill · 仅查看·1，可操作·2');
  });

  it('does not count the same resource twice', () => {
    expect(describeRuleRange({
      skill: [
        { id: '1', permission: ['View'] },
        { id: '1', permission: ['View', 'Operate'] },
      ],
    }, t)).toBe('skill · 可操作·1');
  });

  it('localizes only OpsPilot labels without changing resource keys or source data', () => {
    const catalog = [
      { name: 'bot', display_name: 'Studio' },
      { name: 'skill', display_name: 'Agent' },
      { name: 'tools', display_name: 'Tool' },
      { name: 'provider', display_name: 'Model', children: [{ name: 'llm_model', display_name: 'LLM Model' }] },
      { name: 'custom', display_name: 'Custom' },
    ];
    const translate = (locale: typeof zh | typeof en) => (key: string) => {
      const keys: Record<string, string> = {
        ...Object.fromEntries(Object.entries(locale.system.modules).map(([k, v]) => [`system.modules.${k}`, v])),
        'system.user.form.objectTypeModel': locale.system.user.form.objectTypeModel,
      };
      return keys[key];
    };
    const labels = moduleDisplayNames(catalog, { app: 'opspilot', t: translate(zh) });
    expect(labels).toMatchObject({
      bot: '工作台', skill: '智能体', tools: '工具', provider: '模型',
      'provider.llm_model': '模型 · LLM 模型', custom: 'Custom',
    });
    expect(moduleDisplayNames(catalog, { app: 'opspilot', t: translate(en) }).bot).toBe('Studio');
    expect(moduleDisplayNames(catalog, { app: 'other', t: translate(zh) }).bot).toBe('Studio');
    expect(catalog[0].display_name).toBe('Studio');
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
    ], { t });
    expect(describeRuleRange({
      bot: [{ id: '-1' }],
      skill: [{ id: 42, permission: ['View', 'Operate'] }],
      provider: {
        llm_model: [{ id: 1, permission: ['View'] }],
        ocr_model: [{ id: '-1' }],
      },
    }, t, labels)).toBe('Agent · 可操作·1；Model · LLM Model · 仅查看·1');
  });

  it('distinguishes CMDB model, instance, and task labels', () => {
    const labels = moduleDisplayParts([
      {
        name: 'model',
        display_name: 'Model',
        children: [{ name: 'host', display_name: '主机管理' }],
      },
      {
        name: 'instance',
        display_name: 'Instance',
        children: [{
          name: 'host',
          display_name: '主机管理',
          children: [{ name: 'linux', display_name: 'Linux服务器' }],
        }],
      },
      {
        name: 'task',
        display_name: 'Task',
        children: [{
          name: 'host_manage',
          display_name: '主机逻辑主机',
          children: [{ name: 'host', display_name: '主机' }],
        }],
      },
    ], { app: 'cmdb', t });
    expect(describeRuleRangeEntries({
      model: { host: [{ id: '1', permission: ['View'] }, { id: '2', permission: ['View'] }, { id: '3', permission: ['View'] }] },
      instance: { host: { linux: [{ id: '0', permission: ['View'] }] } },
      task: { host_manage: { host: [{ id: '9', permission: ['View', 'Operate'] }] } },
    }, t, labels)).toEqual([
      { objectType: '资产模型', resourceName: '主机管理', scope: '仅查看·3', text: '资产模型 · 主机管理 · 仅查看·3' },
      { objectType: '资产实例', resourceName: 'Linux服务器', scope: '全部仅查看', text: '资产实例 · Linux服务器 · 全部仅查看' },
      { objectType: '采集任务', resourceName: '主机', scope: '可操作·1', text: '采集任务 · 主机 · 可操作·1' },
    ]);
  });

  it('labels the live CMDB instances module as 资产实例', () => {
    const labels = moduleDisplayParts([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{
          name: 'host_manage',
          display_name: 'Host',
          children: [{ name: 'host', display_name: 'Host' }],
        }],
      },
    ], { app: 'cmdb', t });
    expect(describeRuleRangeEntries({
      instances: { host_manage: { host: [{ id: '0', permission: ['View', 'Operate'] }] } },
    }, t, labels)).toEqual([
      { objectType: '资产实例', resourceName: 'Host', scope: '全部可操作', text: '资产实例 · Host · 全部可操作' },
    ]);
  });
});

describe('summarizeRuleRange', () => {
  const summaryT = (key: string, fallback?: string, values?: Record<string, string>) => {
    const template = fallback || key;
    if (!values) {
      return template;
    }
    return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
  };

  it('counts unique types and specified instances, and marks mixed all grants', () => {
    expect(summarizeRuleRange({
      instances: {
        host_manage: {
          host: [
            { id: 'a', permission: ['View'] },
            { id: 'b', permission: ['View', 'Operate'] },
          ],
        },
      },
    }, summaryT).text).toBe('1 个类型，2 个实例');
    expect(summarizeRuleRange({
      instances: {
        host_manage: {
          host: [{ id: '0', permission: ['View'] }],
          vm: [{ id: 'a', permission: ['Operate'] }],
        },
      },
    }, summaryT).text).toBe('2 个类型，含全部授权');
    expect(summarizeRuleRange({
      host: [{ id: '-1', permission: [] }],
    }, summaryT).text).toBe('无权限');
  });
});

describe('formatGrantScopeCell', () => {
  it('shows all-scope labels by object kind and specified counts without repeating ids', () => {
    expect(formatGrantScopeCell({ scope: 'all', instances: [] }, 'model', t).label).toBe('全部模型');
    expect(formatGrantScopeCell({ scope: 'all', instances: [] }, 'instances', t).label).toBe('全部实例');
    expect(formatGrantScopeCell({ scope: 'all', instances: [] }, 'task', t).label).toBe('全部任务');
    expect(formatGrantScopeCell({ scope: 'all', instances: [] }, 'skill', t).label).toBe('全部资源');
    expect(formatGrantScopeCell({
      scope: 'specific',
      instances: [
        { id: '1', name: 'web-01' },
        { id: '1', name: 'web-01' },
        { id: '2', name: 'web-02' },
      ],
    }, 'instances', t)).toEqual({
      label: '指定实例（2）',
      names: ['web-01', 'web-02'],
      count: 2,
      specific: true,
    });
    expect(formatGrantScopeCell({
      scope: 'condition',
      instances: [],
      query_list: [{ field: 'os_type', type: 'str=', value: 'Linux' }],
    }, 'instances', t).label).toContain('os_type');
  });
});
