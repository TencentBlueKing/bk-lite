import { describe, expect, it } from 'vitest';

import { buildNodeTestInputContract, materializeNodeTestInputs } from '../lib/node-test-input-contract';
import type { ConductorTask, JsonSchema } from '../lib/types';

const jobSchema: JsonSchema = {
  type: 'object',
  properties: {
    targets: { type: 'array', title: '目标主机', minItems: 1, maxItems: 100 },
    script_type: { type: 'string' },
    script_content: { type: 'string' },
  },
  required: ['targets', 'script_type', 'script_content'],
};

const triggerSchema: JsonSchema = {
  type: 'object',
  properties: {
    targets: {
      type: 'array',
      title: '目标主机',
      'x-widget': 'target-selector',
      'x-target-binding': {
        mode: 'runtime',
        allowedSources: ['job_mgmt', 'node_mgmt'],
        allowedOperatingSystems: ['linux', 'windows'],
        minCount: 1,
        maxCount: 100,
      },
    },
    report_template: { type: 'object', title: '报告模板', 'x-widget': 'file-upload' },
  },
  required: ['targets', 'report_template'],
};

function task(inputParameters: Record<string, unknown>): ConductorTask {
  return { name: 'bklite_job_execute', taskReferenceName: 'job_execute', type: 'SIMPLE', inputParameters };
}

describe('作业节点测试输入契约', () => {
  it('引用触发器目标时复用触发器字段并保留其来源声明', () => {
    const contract = buildNodeTestInputContract(task({ targets: '${workflow.input.targets}' }), jobSchema, triggerSchema);

    expect(contract.schema.properties?.targets?.['x-target-binding']?.allowedSources).toEqual(['job_mgmt', 'node_mgmt']);
    expect(materializeNodeTestInputs(contract, { targets: '${workflow.input.targets}' }, {
      targets: ['manual:7'],
    }, {})).toEqual({
      workflowInputs: {
        targets: ['manual:7'],
      },
      nodeInputs: {
        targets: ['manual:7'],
      },
      unresolved: [],
    });
  });

  it('作业节点未配置目标时生成可二选一的测试选择器', () => {
    const contract = buildNodeTestInputContract(task({ targets: [] }), jobSchema, triggerSchema);
    const [field] = Object.keys(contract.schema.properties || {});

    expect(field).toBe('__node_input__targets');
    expect(contract.nodeOverrides[field]).toBe('targets');
    expect(contract.schema.properties?.[field]['x-target-binding']?.allowedSources).toEqual(['node_mgmt', 'job_mgmt']);

    expect(materializeNodeTestInputs(contract, { targets: [] }, { [field]: ['manual:7'] }, {})).toEqual({
      workflowInputs: {},
      nodeInputs: { targets: ['manual:7'] },
      unresolved: [],
    });
  });

  it('已配置固定目标时仍提供确认用目标字段', () => {
    const contract = buildNodeTestInputContract(task({ targets: ['manual:8'] }), jobSchema, triggerSchema);
    const [field] = Object.keys(contract.schema.properties || {});

    expect(field).toBe('__node_input__targets');
    expect(contract.nodeOverrides[field]).toBe('targets');
    expect(contract.schema.properties?.[field]['x-target-binding']?.allowedSources).toEqual(['node_mgmt', 'job_mgmt']);
    expect(materializeNodeTestInputs(contract, { targets: ['manual:8'] }, { [field]: ['manual:8', 'manual:9'] }, {})).toEqual({
      workflowInputs: {},
      nodeInputs: { targets: ['manual:8', 'manual:9'] },
      unresolved: [],
    });
  });

  it('只取明确绑定的触发输入和上游输出，并保留参数位置和值类型', () => {
    const inputParameters = {
      targets: ['manual:8'],
      script_type: 'shell',
      script_content: 'echo "${HOME} ${workflow.input.ignored}"',
      execution_params: '${workflow.input.ignored}',
      execution_param_bindings: [
        { kind: 'literal', value: { message: '${workflow.input.ignored}' } },
        { kind: 'reference', expression: '${workflow.input.message}' },
        { kind: 'reference', expression: '${scan.output.items}' },
        { kind: 'reference', expression: '${scan.output.available}' },
        { kind: 'reference', expression: '${scan.output.empty}' },
        { kind: 'reference', expression: '${scan.output.exact}' },
        { kind: 'reference', expression: '${workflow.input.message}' },
        { kind: 'reference', expression: '${system.execution_id}' },
      ],
    };
    const contract = buildNodeTestInputContract(task(inputParameters), jobSchema, {
      properties: { message: { type: 'string' }, ignored: { type: 'string' } },
    });

    expect(Object.keys(contract.schema.properties || {})).toEqual(['message', '__node_input__targets']);
    expect(materializeNodeTestInputs(contract, inputParameters, {
      message: '第一行\n${scan.output.ignored}',
      ignored: 'ignore',
      __node_input__targets: ['manual:8'],
    }, {
      scan: { items: [], available: false, empty: '', exact: '${scan.output.exact}' },
    }, jobSchema)).toEqual({
      workflowInputs: { message: '第一行\n${scan.output.ignored}' },
      nodeInputs: {
        ...inputParameters,
        execution_param_bindings: [
          { kind: 'literal', value: { message: '${workflow.input.ignored}' } },
          { kind: 'reference', expression: '${workflow.input.message}' },
          { kind: 'literal', value: [] },
          { kind: 'literal', value: false },
          { kind: 'literal', value: '' },
          { kind: 'literal', value: '${scan.output.exact}' },
          { kind: 'reference', expression: '${workflow.input.message}' },
          { kind: 'reference', expression: '${system.execution_id}' },
        ],
      },
      unresolved: [],
    });
  });

  it('作业绑定直接使用引擎提供的团队、执行人和执行 ID', () => {
    const inputParameters = {
      targets: ['manual:8'],
      script_type: 'shell',
      script_content: 'echo "$1" "$2" "$3"',
      execution_param_bindings: [
        { kind: 'reference', expression: '${workflow.input.team}' },
        { kind: 'reference', expression: '${workflow.input.actor.username}' },
        { kind: 'reference', expression: '${workflow.input.execution_id}' },
      ],
    };
    const contract = buildNodeTestInputContract(task(inputParameters), jobSchema, {
      properties: {
        team: { type: 'integer' },
        actor: { type: 'object', properties: { username: { type: 'string' } } },
        execution_id: { type: 'string' },
      },
    });

    expect(Object.keys(contract.schema.properties || {})).toEqual(['__node_input__targets']);
    expect(materializeNodeTestInputs(contract, inputParameters, {
      team: 100,
      actor: { username: 'sample-user' },
      execution_id: 'sample-execution',
      __node_input__targets: ['manual:8'],
    }, {}, jobSchema)).toEqual({
      workflowInputs: {},
      nodeInputs: inputParameters,
      unresolved: [],
    });
  });

  it('将缺失、null 和敏感的作业参数引用标为未解析', () => {
    const inputParameters = {
      execution_param_bindings: [
        { kind: 'reference', expression: '${scan.output.missing}' },
        { kind: 'reference', expression: '${scan.output.null_value}' },
        { kind: 'reference', expression: '${workflow.input.null_value}' },
        { kind: 'reference', expression: '${workflow.input.secret}' },
      ],
    };
    const contract = buildNodeTestInputContract(task(inputParameters), jobSchema, {
      properties: { secret: { type: 'string', sensitive: true }, null_value: { type: ['string', 'null'] } },
    });
    expect(contract.schema.properties).not.toHaveProperty('secret');
    const materialized = materializeNodeTestInputs(contract, inputParameters, { secret: 'sensitive', null_value: null }, {
      scan: { null_value: null },
    }, jobSchema);
    expect(materialized.unresolved).toEqual([
      '${scan.output.missing}', '${scan.output.null_value}', '${workflow.input.null_value}', '${workflow.input.secret}',
    ]);
    expect(materialized.nodeInputs.execution_param_bindings).toEqual(inputParameters.execution_param_bindings);
    expect(materialized.workflowInputs).toEqual({ null_value: null });
  });
});
