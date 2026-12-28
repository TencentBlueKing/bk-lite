import React from 'react';
import { cleanup, render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import TypePickerModal from '../typePickerModal';
import { buildPermissionCatalog } from '@/app/system-manager/utils/permissionTreeUtils';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, string>) => {
      const template = fallback || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    },
  }),
}));

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(() => {
  cleanup();
});

const catalog = buildPermissionCatalog(['instances', 'model', 'task'], {
  instances: {
    name: 'instances',
    display_name: '资产实例',
    children: [{
      name: 'host_cls',
      display_name: '主机',
      children: [
        { name: 'physical', display_name: '物理服务器' },
        { name: 'vm', display_name: '虚拟机' },
      ],
    }, {
      name: 'db_cls',
      display_name: '数据库',
      children: [
        { name: 'mysql', display_name: 'MySQL' },
      ],
    }],
  },
  model: {
    name: 'model',
    display_name: '资产模型',
    children: [{ name: 'host', display_name: '主机' }],
  },
  task: {
    name: 'task',
    display_name: '采集任务',
    children: [{
      name: 'k8s',
      display_name: '容器',
      children: [{ name: 'docker', display_name: 'Docker' }],
    }],
  },
}).map((node) => ({
  ...node,
  title: node.module === 'instances' ? '资产实例' : node.module === 'model' ? '资产模型' : '采集任务',
}));

describe('type picker modal', () => {
  it('keeps cross-category draft selections and groups them on the right', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const { getByRole, getByText, queryByText } = render(
      <TypePickerModal
        open
        catalog={catalog}
        addedKeys={new Set()}
        labels={{
          'instances:physical': { objectType: '资产实例', resourceName: '物理服务器', full: '资产实例 · 主机 · 物理服务器' },
          'model:host': { objectType: '资产模型', resourceName: '主机', full: '资产模型 · 主机' },
        }}
        onCancel={() => undefined}
        onConfirm={onConfirm}
      />,
    );

    expect(getByText('添加资源类型')).toBeTruthy();
    expect(getByRole('button', { name: '资产实例' })).toBeTruthy();
    expect(queryByText('SNMP采集')).toBeNull();
    await user.click(getByRole('checkbox', { name: '资产实例 · 主机 · 物理服务器' }));
    await user.click(getByRole('button', { name: '资产模型' }));
    expect(getByText('主机')).toBeTruthy();
    await user.click(getByRole('checkbox', { name: '资产模型 · 主机' }));
    expect(getByText('已选（2）')).toBeTruthy();
    expect(getByText('资产实例（1）', { selector: 'div' })).toBeTruthy();
    expect(getByText('资产模型（1）', { selector: 'div' })).toBeTruthy();
    await user.click(getByRole('button', { name: /添\s*加/ }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onConfirm.mock.calls[0][0].map((leaf: { subModule?: string }) => leaf.subModule)).toEqual(['physical', 'host']);
  });

  it('expands only the first selectable group and keeps search results scoped', async () => {
    const user = userEvent.setup();
    const { getAllByText, getByPlaceholderText, getByText, queryByText } = render(
      <TypePickerModal
        open
        catalog={catalog}
        addedKeys={new Set(['instances:physical', 'instances:vm'])}
        labels={{
          'instances:physical': { objectType: '资产实例', resourceName: '物理服务器', full: '资产实例 · 主机 · 物理服务器' },
          'instances:vm': { objectType: '资产实例', resourceName: '虚拟机', full: '资产实例 · 主机 · 虚拟机' },
          'instances:mysql': { objectType: '资产实例', resourceName: 'MySQL', full: '资产实例 · 数据库 · MySQL' },
        }}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    expect(getByText('主机（2）')).toBeTruthy();
    expect(getByText('数据库（1）')).toBeTruthy();
    expect(queryByText('物理服务器')).toBeNull();
    expect(getByText('MySQL')).toBeTruthy();

    await user.click(getByText('主机（2）'));
    expect(getByText('物理服务器')).toBeTruthy();
    expect(getAllByText('已添加').length).toBeGreaterThan(0);

    await user.type(getByPlaceholderText('搜索模型名称或分组'), 'mysql');
    expect(getByText('MySQL')).toBeTruthy();
    expect(queryByText('物理服务器')).toBeNull();
    expect(getByText('全选搜索结果')).toBeTruthy();
  });

  it('hides already added types without clearing the current draft', async () => {
    const user = userEvent.setup();
    const { getAllByText, getByRole, getByText, queryByText } = render(
      <TypePickerModal
        open
        catalog={catalog}
        addedKeys={new Set(['instances:physical'])}
        labels={{
          'instances:physical': { objectType: '资产实例', resourceName: '物理服务器', full: '资产实例 · 主机 · 物理服务器' },
          'instances:vm': { objectType: '资产实例', resourceName: '虚拟机', full: '资产实例 · 主机 · 虚拟机' },
        }}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    await user.click(getByRole('checkbox', { name: '资产实例 · 主机 · 虚拟机' }));
    expect(getByText('已选（1）')).toBeTruthy();
    await user.click(getByRole('checkbox', { name: '隐藏已添加' }));
    expect(queryByText('物理服务器')).toBeNull();
    expect(getAllByText('虚拟机').length).toBeGreaterThan(0);
    expect(getByText('已选（1）')).toBeTruthy();
  });
});
