import React from 'react';
import { renderHook } from '@testing-library/react';
import { Form, Select, Switch } from 'antd';
import Password from '@/components/password';
import { describe, expect, it, vi } from 'vitest';
import { useFilebeatConfig as useApacheConfig } from '../apache';
import { useElasticsearchFilebeatConfig } from '../elasticsearch';
import { useKafkaFilebeatConfig } from '../kafka';
import { useMongodbFilebeatConfig } from '../mongodb';
import { useMysqlFilebeatConfig } from '../mysql';
import { useNginxFilebeatConfig } from '../nginx';
import { usePostgresqlFilebeatConfig } from '../postgresql';
import { useRabbitmqFilebeatConfig } from '../rabbitmq';
import { useRedisFilebeatConfig } from '../redis';
import { filebeatFormSections, type FilebeatSection } from '../filebeatFormSections';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/password', () => ({ default: () => null }));

function elements(node: React.ReactNode, enabled: boolean): React.ReactElement[] {
  if (Array.isArray(node)) return node.flatMap((child) => elements(child, enabled));
  if (!React.isValidElement(node)) return [];
  const props = node.props as {
    name?: string[];
    children?: React.ReactNode | ((form: { getFieldValue: () => boolean }) => React.ReactNode);
  };
  const children = typeof props.children === 'function'
    ? props.children({ getFieldValue: () => enabled })
    : props.children;
  return [node, ...elements(children, enabled)];
}

function namedFields(node: React.ReactNode, enabled: boolean): string[] {
  return elements(node, enabled)
    .filter((item) => item.type === Form.Item && (item.props as { name?: string[] }).name)
    .map((item) => (item.props as { name: string[] }).name.join('.'));
}

describe('Filebeat 配置表单', () => {
  const cases = [
    [useApacheConfig, ['access_log', 'error_log']],
    [useElasticsearchFilebeatConfig, ['server', 'gc', 'audit', 'slowlog', 'deprecation']],
    [useKafkaFilebeatConfig, ['log']],
    [useMongodbFilebeatConfig, ['log']],
    [useMysqlFilebeatConfig, ['error_log', 'slowlog']],
    [useNginxFilebeatConfig, ['access_log', 'error_log', 'ingress_controller']],
    [usePostgresqlFilebeatConfig, ['log']],
    [useRabbitmqFilebeatConfig, ['log']],
    [useRedisFilebeatConfig, ['log', 'slowlog']]
  ] as const;

  it.each(cases)('保留每种采集器的分区字段与独立默认值 %#', (useConfig, sections) => {
    const { result } = renderHook(useConfig);
    const first = result.current.getConfig({ mode: 'auto' });
    const second = result.current.getConfig({ mode: 'auto' });
    const activeFields = namedFields(first.formItems, true);
    const inactiveFields = namedFields(first.formItems, false);

    expect(Object.keys(first.defaultForm)).toEqual(sections);
    expect(first.defaultForm).not.toBe(second.defaultForm);
    for (const section of sections) {
      for (const [field, value] of Object.entries(first.defaultForm[section])) {
        if (Array.isArray(value)) expect(value).not.toBe(second.defaultForm[section][field]);
      }
      expect(activeFields).toContain(`${section}.enabled`);
      expect(activeFields).toContain(`${section}.${section === 'slowlog' && first.collect_type === 'redis' ? 'hosts' : 'paths'}`);
      if (['kafka', 'mongodb', 'postgresql', 'rabbitmq'].includes(first.collect_type)) {
        expect(inactiveFields).toContain(`${section}.paths`);
      } else {
        expect(inactiveFields).not.toContain(`${section}.paths`);
      }
    }
  });

  it.each(cases)('保留每种采集器三种模式的参数和对象隔离 %#', (useConfig) => {
    const { result } = renderHook(useConfig);
    const auto = result.current.getConfig({ mode: 'auto' });
    const edit = result.current.getConfig({ mode: 'edit' });
    const manual = result.current.getConfig({ mode: 'manual' });
    const source = [{ instance_id: 'one', node_ids: 'node', meta: { label: 'first' } }];
    const child = { instance_id: 'child', env_config: { KEEP: 'yes' } };
    const autoParams = auto.getParams(auto.defaultForm, { dataSource: source });
    const editParams = edit.getParams(auto.defaultForm, { child });

    expect(autoParams).toMatchObject({
      collector: auto.collector,
      collect_type: auto.collect_type,
      instances: [{ instance_id: 'one', node_ids: ['node'], meta: { label: 'first' } }]
    });
    expect(autoParams.configs).toEqual([editParams.child.content]);
    expect(autoParams.instances[0]).not.toBe(source[0]);
    source[0].meta.label = 'changed';
    expect(autoParams.instances[0]).toMatchObject({ meta: { label: 'first' } });
    expect(editParams.child).toMatchObject({ instance_id: 'child', env_config: { KEEP: 'yes' } });
    expect(editParams.child).not.toBe(child);
    expect(manual.defaultForm).toEqual({});
    expect(manual.getParams({ instance_name: 'name', instance_id: 'id', other: 1 })).toEqual({
      instance_name: 'name', instance_id: 'id'
    });
    expect(manual.getConfigText()).toBe('--');
  });

  it('保留 Redis 自动密码归一化和编辑态原值', () => {
    const { result } = renderHook(useRedisFilebeatConfig);
    const auto = result.current.getConfig({ mode: 'auto' });
    const edit = result.current.getConfig({ mode: 'edit' });
    const row = { log: { enabled: true, paths: ['/redis.log'] }, slowlog: { enabled: true, hosts: ['host:6379'], password: ' secret ' } };

    expect(auto.getParams(row, { dataSource: [{ node_ids: 'node' }] })).toMatchObject({
      configs: [{ log_enabled: true, slowlog_enabled: true, slowlog_password: 'secret' }],
      instances: [{ node_ids: ['node'] }]
    });
    expect(edit.getParams(row, { child: {} }).child.content).toMatchObject({
      slowlog_password: ' secret '
    });
    expect(namedFields(edit.getFormItems(), true)).toContain('slowlog.password');
    const password = elements(edit.getFormItems(), true).find((item) => item.type === Password);
    expect(password?.props).toMatchObject({ trimOuterWhitespace: true, clickToEdit: true });
  });

  it('保留禁用、隐藏、必填和开关刷新条件', () => {
    const section: FilebeatSection = {
      form: 'log', initialEnabled: true, hideable: true,
      title: 'title', description: 'description',
      fields: [{ name: 'paths', initial: [], hint: 'hint', placeholder: '/log' }]
    };
    const rendered = filebeatFormSections([section], {
      disabledFormItems: { log_enabled: true, log_paths: true }
    }, (key) => key);
    const nodes = elements(rendered, true);
    const select = nodes.find((item) => item.type === Select);
    const control = nodes.find((item) => item.type === Form.Item &&
      (item.props as { name?: string[] }).name?.join('.') === 'log.paths');
    const update = nodes.find((item) => typeof (item.props as { shouldUpdate?: unknown }).shouldUpdate === 'function');

    expect(nodes.find((item) => item.type === Switch)?.props).toMatchObject({ disabled: true });
    expect(select?.props).toMatchObject({ disabled: true, placeholder: '/log', mode: 'tags' });
    expect(control?.props).toMatchObject({ rules: [{ required: true, message: 'common.required' }] });
    expect((update?.props as { shouldUpdate: (a: unknown, b: unknown) => boolean }).shouldUpdate(
      { log: { enabled: false } }, { log: { enabled: true } }
    )).toBe(true);
    expect(namedFields(rendered, false)).not.toContain('log.paths');
    expect(namedFields(filebeatFormSections([section], { hiddenFormItems: { log: true } }, (key) => key), true))
      .toEqual([]);
  });
});
