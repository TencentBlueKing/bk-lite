import { describe, expect, it } from 'vitest';
import { DataMapper } from '../useDataMapper';

function create(value: unknown, rule: Record<string, unknown>) {
  const result = DataMapper.transformAutoRequest(
    { value, untouched: false },
    [],
    {
      collector: 'Telegraf',
      config_type: 'test',
      collect_type: 'host',
      instance_type: 'test',
      formFields: [{ name: 'value', transform_on_create: rule }]
    }
  );
  return result.configs[0];
}

function edit(value: unknown, rule: Record<string, unknown>) {
  return DataMapper.transformValue(value, { to_api: rule }, 'toApi');
}

describe('采集插件字段的回填与提交', () => {
  it('读取旧路径和动态路径，按首个匹配项恢复布尔或数值', () => {
    const data = { child: { id: 'demo', env: { MODE__DEMO: 'off' } } };
    const path = 'child.env.MODE__{{config_id}}';
    const read = (mapping: Record<string, unknown>) => DataMapper.transformValue(
      null,
      { origin_path: path, to_form: { mapping } },
      'toForm',
      data
    );
    expect(DataMapper.transformValue(null, 'child.id', 'toForm', data)).toBe('demo');
    expect(read({ false: ['off', 'disabled'], true: 'off' })).toBe(false);
    expect(read({ 0: 'off' })).toBe(0);
    expect(edit(false, { mapping: { false: 0 } })).toBe(0);
    expect(edit('false', { mapping: { false: 0 } })).toBe('false');
  });

  it('创建先拆分再加后缀，编辑先加后缀再拆分', () => {
    const rule = { split: '|', suffix: 's' };
    expect(create('a | | b', { ...rule, target_path: 'items[0].periods' })).toEqual({
      items: [{ periods: 'a,bs' }],
      type: 'test',
      untouched: false
    });
    expect(edit('a | | b', rule)).toEqual(['a', 'bs']);
    expect(create(null, { split: true }).value).toBeNull();
    expect(edit(null, { split: true })).toEqual([]);
  });

  it('空开关与数值零分开处理，编辑模板按要求包装数组', () => {
    const rule = { flag: '--period' };
    expect(create(undefined, rule).value).toBe('');
    expect(create(0, rule).value).toBe('--period 0');
    expect(edit('  ', rule)).toBe('');
    expect(DataMapper.transformValue(null, {
      to_api: { template: '{{host}}:{{port}}', array: true }
    }, 'toApi', undefined, { ip: '192.0.2.42', port: 80 })).toEqual(['192.0.2.42:80']);
  });

  it('回填保留等号，环境变量保留重复项，映射保留同名末项', () => {
    const rows = DataMapper.transformValue(
      ['a=x=y', 'a=0', 'b', '=ignored'],
      { to_form: { type: 'key_value_list' } },
      'toForm',
      {}
    );
    const rule = { type: 'key_value_env_array' };
    expect(edit(rows, rule)).toEqual(['a=x=y', 'a=0', 'b=']);
    expect(create(rows, rule).value).toEqual(edit(rows, rule));
    expect(edit(rows, { type: 'key_value_map' })).toEqual({ a: '0', b: '' });
  });

  it('编辑解析 JSON 时拒绝保留头部且透传语法错误，创建不执行编辑专用解析', () => {
    const rule = { type: 'json_parse' };
    expect(() => edit('{"X-BK-Auth-Type":"fixture"}', rule)).toThrow('不能包含保留字段');
    expect(() => edit('{', rule)).toThrow(SyntaxError);
    expect(create('{', rule).value).toBe('{');
  });
});
