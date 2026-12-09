import { describe, expect, it } from 'vitest';

import {
  conditionExitCoverageWarnings,
  conditionExitPreview,
  conditionSaveIssues,
  configureConditionTask,
  normalizeConditionConfiguration,
  persistConditionConfiguration,
  presentCondition,
  type ConditionConfiguration,
} from '../lib/condition-dsl';
import type { ConductorDefinition } from '../lib/types';

function evaluateCondition(expression: string, values: Record<string, unknown>) {
  const source = expression.replace(/\$\.([A-Za-z0-9_]+)/g, (_, name) => `values[${JSON.stringify(name)}]`);
  return Function('values', `return (${source});`)(values);
}

const definition: ConductorDefinition = {
  name: 'condition', version: 1, schemaVersion: 2,
  tasks: [{ name: 'condition', taskReferenceName: 'condition', type: 'SWITCH', decisionCases: { true: [], false: [] } }],
};

describe('结构化条件节点', () => {
  it('生成 Conductor 原生 SWITCH 定义而不保存自由表达式', () => {
    const configured = configureConditionTask(definition, 'condition', {
      logic: 'ALL',
      rules: [
        { left: '${scan.output.cpu}', operator: 'GTE', rightKind: 'literal', right: 80 },
        { left: '${workflow.input.region}', operator: 'EQ', rightKind: 'reference', right: '${target.output.region}' },
      ],
    });
    expect(configured.tasks[0]).toMatchObject({
      evaluatorType: 'javascript',
      inputParameters: { left_0: '${scan.output.cpu}', right_0: 80, left_1: '${workflow.input.region}', right_1: '${target.output.region}' },
      decisionCases: { true: [], false: [] },
    });
    expect(configured.tasks[0].expression).toBe("($.left_0 >= $.right_0 && $.left_1 == $.right_1) ? 'true' : 'false'");
  });

  it('拒绝非结构化引用', () => {
    expect(() => configureConditionTask(definition, 'condition', {
      logic: 'ANY', rules: [{ left: 'scan.cpu', operator: 'EQ', rightKind: 'literal', right: 80 }],
    })).toThrow('结构化');
  });

  it('允许字段引用在用户选择右值前保持空草稿', () => {
    const configured = configureConditionTask(definition, 'condition', {
      logic: 'ANY', rules: [{ left: '${system.execution_id}', operator: 'EQ', rightKind: 'reference', right: '' }],
    });

    expect(configured.tasks[0].inputParameters).toEqual({ left_0: '${system.execution_id}', right_0: '' });
  });

  it('仍然拒绝非空的非结构化右值引用', () => {
    expect(() => configureConditionTask(definition, 'condition', {
      logic: 'ANY', rules: [{ left: '${system.execution_id}', operator: 'EQ', rightKind: 'reference', right: 'scan.output.id' }],
    })).toThrow('结构化');
  });

  it('包含操作不引入隐式字符串转换', () => {
    const configured = configureConditionTask(definition, 'condition', {
      logic: 'ALL', rules: [{ left: '${scan.output.message}', operator: 'CONTAINS', rightKind: 'literal', right: 'error' }],
    });

    expect(configured.tasks[0].expression).toBe("($.left_0.indexOf($.right_0) >= 0) ? 'true' : 'false'");
  });

  it.each([
    ['NOT_CONTAINS', "($.left_0.indexOf($.right_0) < 0) ? 'true' : 'false'"],
    ['STARTS_WITH', "($.left_0.indexOf($.right_0) == 0) ? 'true' : 'false'"],
    ['ENDS_WITH', "($.left_0.slice($.left_0.length - $.right_0.length) == $.right_0) ? 'true' : 'false'"],
  ] as const)('支持 %s 字符串操作', (operator, expression) => {
    const configured = configureConditionTask(definition, 'condition', {
      logic: 'ALL', rules: [{ left: '${workflow.input.message}', operator, rightKind: 'literal', right: 'error' }],
    });

    expect(configured.tasks[0].expression).toBe(expression);
  });

  it('组间 OR 生成带组括号的表达式，预览与执行同一套括号', () => {
    const config: ConditionConfiguration = {
      presentation: 'grouped',
      exits: [{
        id: 'publish',
        name: '发布',
        order: 0,
        groupsRelation: 'OR',
        groups: [
          {
            id: 'group_1',
            logic: 'AND',
            rules: [
              { left: '${workflow.input.cpu}', operator: 'EQ', rightKind: 'literal', right: 80 },
              { left: '${workflow.input.region}', operator: 'EQ', rightKind: 'literal', right: 'cn' },
            ],
          },
          {
            id: 'group_2',
            logic: 'AND',
            rules: [{ left: '${workflow.input.force}', operator: 'EQ', rightKind: 'literal', right: true }],
          },
        ],
      }],
    };
    const configured = configureConditionTask(definition, 'condition', config);
    expect(configured.tasks[0].expression).toBe(
      "((($.left_0 != null && $.right_0 != null && $.left_0 == $.right_0) && ($.left_1 != null && $.right_1 != null && $.left_1 == $.right_1)) || (($.left_2 != null && $.right_2 != null && $.left_2 == $.right_2))) ? 'publish' : 'false'",
    );
    expect(configured.tasks[0].inputParameters).toEqual({
      left_0: '${workflow.input.cpu}',
      right_0: 80,
      left_1: '${workflow.input.region}',
      right_1: 'cn',
      left_2: '${workflow.input.force}',
      right_2: true,
    });
    expect(configured.tasks[0].decisionCases).toEqual({ publish: [] });
    expect(configured.tasks[0].defaultCase).toEqual([]);
    const preview = conditionExitPreview(config.exits![0]);
    expect(preview).toContain('(组1:');
    expect(preview).toContain(') OR (组2:');
  });

  it('旧 ALL/ANY 只迁成单个规则组，表达式和 true/false 键保持原样', () => {
    const all = {
      logic: 'ALL' as const,
      rules: [
        { left: '${scan.output.cpu}', operator: 'GTE' as const, rightKind: 'literal' as const, right: 80 },
        { left: '${workflow.input.region}', operator: 'EQ' as const, rightKind: 'reference' as const, right: '${target.output.region}' },
      ],
    };
    const normalizedAll = normalizeConditionConfiguration(all);
    expect(normalizedAll.exits).toHaveLength(1);
    expect(normalizedAll.exits[0].groups).toHaveLength(1);
    expect(normalizedAll.exits[0].groups[0].logic).toBe('AND');
    const configuredAll = configureConditionTask(definition, 'condition', all);
    expect(configuredAll.tasks[0].expression).toBe("($.left_0 >= $.right_0 && $.left_1 == $.right_1) ? 'true' : 'false'");
    expect(configuredAll.tasks[0].decisionCases).toEqual({ true: [], false: [] });
    expect(configuredAll.tasks[0].defaultCase).toEqual([]);

    const any = {
      logic: 'ANY' as const,
      rules: [
        { left: '${scan.output.cpu}', operator: 'GTE' as const, rightKind: 'literal' as const, right: 80 },
        { left: '${workflow.input.region}', operator: 'EQ' as const, rightKind: 'literal' as const, right: 'cn' },
      ],
    };
    expect(normalizeConditionConfiguration(any).exits[0].groups).toEqual([
      expect.objectContaining({ logic: 'OR', rules: any.rules }),
    ]);
    expect(configureConditionTask(definition, 'condition', any).tasks[0].expression).toBe(
      "($.left_0 >= $.right_0 || $.left_1 == $.right_1) ? 'true' : 'false'",
    );
    const persisted = persistConditionConfiguration(any, {
      presentation: 'grouped',
      exits: normalizeConditionConfiguration(any).exits,
    });
    expect(persisted).toEqual({ logic: 'ANY', rules: any.rules, presentation: 'grouped' });
    expect(persisted).not.toHaveProperty('exits');
  });

  it('简单模式只折叠同一套 DSL，往返不丢出口和表达式', () => {
    const grouped: ConditionConfiguration = {
      presentation: 'grouped',
      exits: [{
        id: 'publish',
        name: '发布',
        order: 0,
        groupsRelation: 'OR',
        groups: [
          { id: 'group_1', logic: 'AND', rules: [{ left: '${workflow.input.cpu}', operator: 'EQ', rightKind: 'literal', right: 80 }] },
          { id: 'group_2', logic: 'OR', rules: [{ left: '${workflow.input.region}', operator: 'EQ', rightKind: 'literal', right: 'cn' }] },
        ],
      }],
    };
    const simple = presentCondition(grouped, 'simple');
    expect(simple.presentation).toBe('simple');
    expect(simple.exits).toEqual(grouped.exits);
    expect(configureConditionTask(definition, 'condition', simple).tasks[0].expression).toBe(
      configureConditionTask(definition, 'condition', grouped).tasks[0].expression,
    );
    const restored = presentCondition(simple, 'grouped');
    expect(restored.exits).toEqual(grouped.exits);
    expect(restored.presentation).toBe('grouped');
    const persisted = persistConditionConfiguration(grouped, simple);
    expect(persisted.presentation).toBe('simple');
    expect(persisted.exits).toEqual(grouped.exits);
    expect(configureConditionTask(definition, 'condition', persisted).tasks[0].expression).toBe(
      configureConditionTask(definition, 'condition', grouped).tasks[0].expression,
    );
  });

  it('多个命名出口按配置顺序首条命中，调序后外层条件跟着换', () => {
    const success = {
      id: 'success',
      name: '成功',
      order: 0,
      groupsRelation: 'AND' as const,
      groups: [{ id: 'group_1', logic: 'AND' as const, rules: [{ left: '${workflow.input.code}', operator: 'EQ' as const, rightKind: 'literal' as const, right: 0 }] }],
    };
    const fail = {
      id: 'fail',
      name: '失败',
      order: 1,
      groupsRelation: 'AND' as const,
      groups: [{ id: 'group_2', logic: 'AND' as const, rules: [{ left: '${workflow.input.code}', operator: 'NEQ' as const, rightKind: 'literal' as const, right: 0 }] }],
    };
    const config: ConditionConfiguration = { presentation: 'grouped', exits: [success, fail] };
    expect(configureConditionTask(definition, 'condition', config).tasks[0].expression).toBe(
      "(($.left_0 != null && $.right_0 != null && $.left_0 == $.right_0)) ? 'success' : (($.left_1 != null && $.right_1 != null && $.left_1 != $.right_1)) ? 'fail' : 'false'",
    );
    expect(configureConditionTask(definition, 'condition', config).tasks[0].decisionCases).toEqual({ success: [], fail: [] });
    const moved = persistConditionConfiguration(config, { presentation: 'grouped', exits: [fail, success] });
    expect(configureConditionTask(definition, 'condition', moved).tasks[0].expression).toBe(
      "(($.left_0 != null && $.right_0 != null && $.left_0 != $.right_0)) ? 'fail' : (($.left_1 != null && $.right_1 != null && $.left_1 == $.right_1)) ? 'success' : 'false'",
    );
  });

  it('旧 ALL/ANY 的不等于和包含保持原表达式，true/false 键不变', () => {
    const neq = configureConditionTask(definition, 'condition', {
      logic: 'ANY', rules: [{ left: '${workflow.input.result_code}', operator: 'NEQ', rightKind: 'literal', right: 0 }],
    });
    expect(neq.tasks[0].expression).toBe("($.left_0 != $.right_0) ? 'true' : 'false'");
    expect(neq.tasks[0].decisionCases).toEqual({ true: [], false: [] });
    const contains = configureConditionTask(definition, 'condition', {
      logic: 'ALL', rules: [{ left: '${workflow.input.error_message}', operator: 'CONTAINS', rightKind: 'literal', right: 'failed' }],
    });
    expect(contains.tasks[0].expression).toBe("($.left_0.indexOf($.right_0) >= 0) ? 'true' : 'false'");
    const unchanged = [
      ['NOT_CONTAINS', "($.left_0.indexOf($.right_0) < 0) ? 'true' : 'false'"],
      ['STARTS_WITH', "($.left_0.indexOf($.right_0) == 0) ? 'true' : 'false'"],
      ['ENDS_WITH', "($.left_0.slice($.left_0.length - $.right_0.length) == $.right_0) ? 'true' : 'false'"],
    ] as const;
    for (const [operator, expression] of unchanged) {
      const configured = configureConditionTask(definition, 'condition', {
        logic: 'ALL', rules: [{ left: '${workflow.input.error_message}', operator, rightKind: 'literal', right: 'failed' }],
      });
      expect(configured.tasks[0].expression).toBe(expression);
      expect(configured.tasks[0].decisionCases).toEqual({ true: [], false: [] });
    }
  });

  it('新的多出口包含在左值为空时不调用 indexOf', () => {
    const configured = configureConditionTask(definition, 'condition', {
      presentation: 'grouped',
      exits: [{
        id: 'fail',
        name: '失败',
        order: 0,
        groupsRelation: 'AND',
        groups: [{ id: 'group_1', logic: 'OR', rules: [{ left: '${workflow.input.error_message}', operator: 'CONTAINS', rightKind: 'literal', right: 'failed' }] }],
      }],
    });
    expect(configured.tasks[0].expression).toBe(
      "(($.left_0 != null && $.right_0 != null && $.left_0.indexOf($.right_0) >= 0)) ? 'fail' : 'false'",
    );
  });

  it('新的多出口不包含、开头是、结尾是在左值为空时为假且不抛错', () => {
    const cases = [
      ['NOT_CONTAINS', '(($.left_0 != null && $.right_0 != null && $.left_0.indexOf($.right_0) < 0))', 'hello'],
      ['STARTS_WITH', '(($.left_0 != null && $.right_0 != null && $.left_0.indexOf($.right_0) == 0))', 'failed probe'],
      ['ENDS_WITH', '(($.left_0 != null && $.right_0 != null && $.left_0.slice($.left_0.length - $.right_0.length) == $.right_0))', 'probe failed'],
    ] as const;
    for (const [operator, rule, sample] of cases) {
      const configured = configureConditionTask(definition, 'condition', {
        presentation: 'grouped',
        exits: [{
          id: 'fail',
          name: '失败',
          order: 0,
          groupsRelation: 'AND',
          groups: [{ id: 'group_1', logic: 'AND', rules: [{ left: '${workflow.input.error_message}', operator, rightKind: 'literal', right: 'failed' }] }],
        }],
      });
      const expression = String(configured.tasks[0].expression);
      expect(expression).toBe(`${rule} ? 'fail' : 'false'`);
      expect(configured.tasks[0].decisionCases).toEqual({ fail: [] });
      expect(evaluateCondition(expression, { left_0: null, right_0: 'failed' })).toBe('false');
      expect(evaluateCondition(expression, { left_0: sample, right_0: 'failed' })).toBe('fail');
    }
  });

  it('出口覆盖只警告，不挡住保存；旧双出口没有这条警告', () => {
    const rule = (operator: 'EQ' | 'NEQ' | 'GT' | 'LT', right: number) => ({
      left: '${workflow.input.cpu}', operator, rightKind: 'literal' as const, right,
    });
    const exit = (id: string, name: string, operator: 'EQ' | 'NEQ' | 'GT' | 'LT', right: number, order: number) => ({
      id, name, order, groupsRelation: 'AND' as const,
      groups: [{ id: `${id}_group`, logic: 'AND' as const, rules: [rule(operator, right)] }],
    });
    const covered = {
      presentation: 'grouped' as const,
      exits: [exit('wide', '宽松', 'NEQ', 0, 0), exit('narrow', '严格', 'EQ', 1, 1)],
    };
    expect(conditionExitCoverageWarnings(covered)).toEqual([{ earlierName: '宽松', laterName: '严格' }]);
    expect(conditionSaveIssues(covered)).toEqual([]);
    const same = {
      presentation: 'grouped' as const,
      exits: [exit('a', '甲', 'EQ', 1, 0), exit('b', '乙', 'EQ', 1, 1)],
    };
    expect(conditionExitCoverageWarnings(same)).toEqual([{ earlierName: '甲', laterName: '乙' }]);
    const disjoint = {
      presentation: 'grouped' as const,
      exits: [exit('low', '低', 'LT', 0, 0), exit('high', '高', 'GT', 10, 1)],
    };
    expect(conditionExitCoverageWarnings(disjoint)).toEqual([]);
    expect(conditionExitCoverageWarnings({
      logic: 'ANY', rules: [{ left: '${workflow.input.cpu}', operator: 'NEQ', rightKind: 'literal', right: 0 }],
    })).toEqual([]);
  });

  it('空组、空规则、无兜底和重名都不能保存', () => {
    const exit = {
      id: 'success',
      name: '成功',
      order: 0,
      groupsRelation: 'AND' as const,
      groups: [{ id: 'group_1', logic: 'AND' as const, rules: [{ left: '${workflow.input.code}', operator: 'EQ' as const, rightKind: 'literal' as const, right: 0 }] }],
    };
    expect(conditionSaveIssues({ fallback: false, exits: [exit] }).join('\n')).toContain('不匹配');
    expect(conditionSaveIssues({ exits: [{ ...exit, groups: [] }] }).join('\n')).toContain('空规则组');
    expect(conditionSaveIssues({
      exits: [{ ...exit, groups: [{ id: 'group_1', logic: 'AND', rules: [{ left: '', operator: 'EQ', rightKind: 'literal', right: 0 }] }] }],
    }).join('\n')).toContain('不能为空');
    expect(conditionSaveIssues({ exits: [exit, { ...exit, id: 'other', name: '成功' }] }).join('\n')).toContain('重复');
  });
});
