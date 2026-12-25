import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { Drawer, Modal } from 'antd';
import PermissionRule from '../permissionRule';
import { convertApiDataToFormDataRecursive } from '@/app/system-manager/utils/permissionTreeUtils';
import type { ModuleItem } from '@/app/system-manager/constants/application';

const COPY: Record<string, string> = {
  'common.select': '选择',
  'common.selectAll': '全选',
  'common.edit': '编辑',
  'system.permission.grantScope': '授权范围',
  'system.permission.permissions': '权限',
  'system.permission.actions': '操作',
  'system.permission.addGrant': '添加授权',
  'system.permission.removeType': '移除',
  'system.permission.clearAdded': '清空',
  'common.cancel': '取消',
  'system.permission.viewOnly': '仅查看',
  'system.permission.viewAndOperate': '可操作',
};

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, string>) => {
      if (key === 'system.modules.bot') return '工作台';
      if (key === 'system.modules.skill') return '智能体';
      const template = fallback || COPY[key] || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    },
  }),
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => ({ get: () => 'cmdb' }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAppModules: vi.fn(),
    getAppData: vi.fn().mockResolvedValue({ items: [], count: 0 }),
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
  Modal.destroyAll();
  cleanup();
  document.querySelectorAll('.ant-modal-root, .ant-drawer').forEach((node) => node.remove());
});

const cmdbCatalog: ModuleItem[] = [
  {
    name: 'instances',
    display_name: 'Instance',
    children: [
      { name: 'host', display_name: 'Host' },
      { name: 'mysql', display_name: 'MySQL' },
      { name: 'redis', display_name: 'Redis' },
    ],
  },
  {
    name: 'model',
    display_name: 'Model',
    children: [
      { name: 'biz', display_name: '业务' },
      { name: 'set', display_name: '集群' },
    ],
  },
  {
    name: 'task',
    display_name: 'Task',
    children: [{ name: 'collect', display_name: '采集' }],
  },
];

function renderRule(options: {
  rules: Record<string, unknown>;
  preview?: boolean;
}) {
  return render(
    <PermissionRule
      clientId="cmdb"
      modules={['instances', 'model', 'task']}
      moduleConfigs={cmdbCatalog}
      preview={options.preview}
      value={convertApiDataToFormDataRecursive(options.rules)}
    />,
  );
}

function overlayZIndex(selector: string, title: string) {
  const node = Array.from(document.querySelectorAll(selector)).find((item) => (
    item.textContent?.includes(title)
  )) as HTMLElement | undefined;
  expect(node).toBeTruthy();
  return Number((node as HTMLElement).style.zIndex || getComputedStyle(node as HTMLElement).zIndex);
}

describe('PermissionRule outer grant layout', () => {
  it('distinguishes OpsPilot workspaces from agents in rule previews', async () => {
    render(
      <PermissionRule
        clientId="opspilot"
        modules={['bot', 'skill']}
        moduleConfigs={[{ name: 'bot', display_name: 'Studio' }, { name: 'skill', display_name: 'Agent' }]}
        preview
        value={convertApiDataToFormDataRecursive({
          bot: [{ id: '3', name: 'Kubernetes 助手', permission: ['View', 'Operate'] }],
          skill: [{ id: '45', name: 'Kubernetes 助手', permission: ['View'] }],
        })}
      />,
    );
    expect((await screen.findAllByText(/工作台/)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/智能体/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Studio|Agent/)).toBeNull();
  });

  it('uses one group title and one table for the grant object', async () => {
    const { getByText, queryByText, queryByRole, getAllByRole, getAllByText } = renderRule({
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View', 'Operate'] }],
          mysql: [{ id: '0', name: 'All', permission: ['View'] }],
          redis: [{ id: 'r1', name: 'redis-1', permission: ['View'] }],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(getByText('资产实例')).toBeTruthy();
    expect(queryByText('资产实例（3）')).toBeNull();
    expect(queryByText('资源类型（3）')).toBeNull();
    const table = getByText('授权范围').closest('table');
    expect(table).toBeTruthy();
    expect(within(table as HTMLElement).getByRole('checkbox', { name: '全选' })).toBeTruthy();
    expect(getAllByRole('checkbox', { name: '全选' })).toHaveLength(1);
    expect(getAllByRole('columnheader', { name: '授权范围' })).toHaveLength(1);
    expect(getAllByRole('columnheader', { name: '权限' })).toHaveLength(1);
    expect(getAllByRole('columnheader', { name: '操作' })).toHaveLength(1);
    expect(getComputedStyle(getAllByRole('columnheader', { name: '操作' })[0]).textAlign).not.toBe('right');
    expect(getComputedStyle(getAllByText('编辑')[0].closest('td') as HTMLElement).textAlign).not.toBe('right');
    expect(getAllByRole('columnheader', { name: '资源类型' })).toHaveLength(1);
    expect(queryByText('批量添加')).toBeNull();
    expect(queryByText('权限预览')).toBeNull();
    expect(queryByRole('button', { name: 'Host 权限预览' })).toBeNull();
  }, 15000);

  it('keeps group titles when more than one grant object is present', async () => {
    const user = userEvent.setup();
    const { getByText, queryByText, queryByRole, getAllByRole } = renderRule({
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View'] }],
          mysql: [{ id: '0', name: 'All', permission: ['View'] }],
          redis: [{ id: '0', name: 'All', permission: ['View'] }],
        },
        model: {
          biz: [{ id: '0', name: 'All', permission: ['View'] }],
          set: [{ id: '0', name: 'All', permission: ['View'] }],
        },
        task: {
          collect: [{ id: '0', name: 'All', permission: ['View'] }],
        },
      },
    });

    const instanceTitle = await waitFor(() => getByText('资产实例'));
    const groupStack = instanceTitle.closest('button')?.parentElement?.parentElement;
    const groupsStack = groupStack?.parentElement;
    expect(groupStack?.className).toContain('gap-2');
    expect(groupsStack?.className).toContain('gap-4');
    expect(queryByText('资产实例（3）')).toBeNull();
    expect(queryByText('资源类型（6）')).toBeNull();
    expect(getByText('资产模型')).toBeTruthy();
    expect(getByText('采集任务')).toBeTruthy();
    expect(queryByText('资产模型（2）')).toBeNull();
    expect(queryByText('采集任务（1）')).toBeNull();
    expect(queryByText('资源类型（3）')).toBeNull();
    await user.click(getByText('全部收起'));
    expect(queryByText('Host')).toBeNull();
    await user.click(getByText('全部展开'));
    expect(getAllByRole('columnheader', { name: '授权范围' })).toHaveLength(3);
    expect(getAllByRole('checkbox', { name: '全选' })).toHaveLength(3);
    expect(queryByRole('checkbox', { name: '选择 资产实例' })).toBeNull();
  });

  it('keeps collapse actions on the section title row', async () => {
    const { getByText, getByRole, getByLabelText, queryByText } = renderRule({
      preview: true,
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View'] }],
        },
        model: {
          biz: [{ id: '0', name: 'All', permission: ['View'] }],
        },
      },
    });

    const title = await waitFor(() => getByText('数据权限配置'));
    const collapse = getByRole('button', { name: '全部收起' });
    const titleRow = title.parentElement?.parentElement;
    expect(titleRow).toBeTruthy();
    expect(titleRow?.contains(collapse)).toBe(true);
    expect(getByLabelText('同一资源有多条授权时，按最高权限生效。')).toBeTruthy();
    expect(queryByText('通过添加授权选择资源类型。同一资源有多条授权时，按最高权限生效。')).toBeNull();
  });

  it('hides expand-all when only one grant object is present', async () => {
    const { getByText, queryByRole } = renderRule({
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View'] }],
          mysql: [{ id: '0', name: 'All', permission: ['View'] }],
          redis: [{ id: 'r1', name: 'redis-1', permission: ['View'] }],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(queryByRole('button', { name: '全部收起' })).toBeNull();
    expect(queryByRole('button', { name: '全部展开' })).toBeNull();
    expect(queryByRole('button', { name: 'Host 收起' })).toBeNull();
    expect(queryByRole('button', { name: 'Host 展开' })).toBeNull();
  });

  it('keeps a CMDB instance condition grant visible after hydrating saved rules', async () => {
    const { getByText, queryByText } = renderRule({
      rules: {
        instances: {
          host: [{
            id: 'condition:host-name',
            name: '按条件',
            permission: ['View'],
            scope: 'condition',
            query_list: [{ field: 'inst_name', type: 'str=', value: 'web-1' }],
          }],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(getByText('按条件：inst_name 等于 web-1')).toBeTruthy();
    expect(queryByText('暂未添加授权')).toBeNull();
  });

  it('groups flat grants by permission in one table', async () => {
    const { getByText, getAllByText, getByRole, getAllByRole } = renderRule({
      rules: {
        instances: {
          host: [
            { id: '0', name: 'All', permission: ['View'] },
            { id: 'A', name: 'A', permission: ['View', 'Operate'] },
            { id: 'B', name: 'B', permission: ['View', 'Operate'] },
            { id: 'C', name: 'C', permission: ['View'] },
          ],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(getAllByText('Host')).toHaveLength(1);
    expect(getByRole('button', { name: '全部实例' })).toBeTruthy();
    expect(getAllByRole('button', { name: '指定实例（2）' })).toHaveLength(1);
    expect(getByRole('button', { name: '指定实例（1）' })).toBeTruthy();
    expect(getAllByText('编辑')).toHaveLength(3);
    expect(getAllByText('移除')).toHaveLength(3);
  });

  it('keeps add-grant above a nested rule drawer', async () => {
    const user = userEvent.setup();
    render(
      <Drawer open title="编辑">
        <Drawer open title="新建规则">
          <PermissionRule
            clientId="cmdb"
            modules={['instances', 'model', 'task']}
            moduleConfigs={cmdbCatalog}
            value={convertApiDataToFormDataRecursive({})}
          />
        </Drawer>
      </Drawer>,
    );

    expect(await waitFor(() => document.querySelector('.ant-drawer-title'))).toBeTruthy();
    await user.click(await waitFor(() => {
      const button = Array.from(document.querySelectorAll('button')).find((item) => item.textContent === '添加授权');
      expect(button).toBeTruthy();
      return button as HTMLButtonElement;
    }));
    await waitFor(() => {
      expect(document.querySelector('.ant-modal-title')?.textContent).toBe('添加授权');
    });
    expect(overlayZIndex('.ant-modal-wrap', '添加授权')).toBeGreaterThan(overlayZIndex('.ant-drawer', '新建规则'));
  });

  it('keeps grant detail above a nested rule drawer', async () => {
    const user = userEvent.setup();
    render(
      <Drawer open title="编辑">
        <Drawer open title="新建规则">
          <PermissionRule
            clientId="cmdb"
            modules={['instances', 'model', 'task']}
            moduleConfigs={cmdbCatalog}
            value={convertApiDataToFormDataRecursive({
              instances: {
                host: [{ id: '0', name: 'All', permission: ['View'] }],
              },
            })}
          />
        </Drawer>
      </Drawer>,
    );

    await user.click(await waitFor(() => {
      const button = Array.from(document.querySelectorAll('button')).find((item) => item.textContent === '全部实例');
      expect(button).toBeTruthy();
      return button as HTMLButtonElement;
    }));
    await waitFor(() => {
      const titles = Array.from(document.querySelectorAll('.ant-modal-title')).map((node) => node.textContent);
      expect(titles).toContain('全部实例');
    });
    expect(overlayZIndex('.ant-modal-wrap', '全部实例')).toBeGreaterThan(overlayZIndex('.ant-drawer', '新建规则'));
  });

  it('opens add grant without a dropdown and waits for a type', async () => {
    const user = userEvent.setup();
    const { getByRole, queryByRole, findByRole, getAllByRole, findByText } = renderRule({
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View'] }],
        },
      },
    });

    expect(await waitFor(() => getByRole('button', { name: '添加授权' }))).toBeTruthy();
    await user.click(getByRole('button', { name: '添加授权' }));
    const dialog = await findByRole('dialog');
    expect(within(dialog).queryByRole('radio', { name: '全部实例' })).toBeNull();
    expect(queryByRole('menuitem')).toBeNull();
    await user.click(within(dialog).getAllByRole('combobox')[0]);
    await user.click(await findByText('资产实例', { selector: '.ant-select-item-option-content' }));
    await user.click(within(dialog).getAllByRole('combobox')[1]);
    await user.click(await findByText('Host', { selector: '.ant-select-item-option-content' }));
    expect(within(dialog).getByRole('radio', { name: '全部实例' })).toHaveProperty('checked', true);
    expect(within(dialog).queryByText('当前类型的全部资源已可查看，可为指定资源追加操作权限。')).toBeNull();
    expect(within(dialog).queryByText('当前类型的全部资源已可操作，无需重复授权。')).toBeNull();
    expect(within(dialog).queryByPlaceholderText('搜索实例名称或 IP')).toBeNull();
    expect(getAllByRole('combobox').length).toBeGreaterThan(0);
  });

  it('batch permission keeps existing grant scopes', async () => {
    const user = userEvent.setup();
    const { getByText, getByRole, getAllByText, queryByText } = renderRule({
      rules: {
        instances: {
          host: [
            { id: '0', name: 'All', permission: ['View', 'Operate'] },
            { id: 'h1', name: 'host-1', permission: ['View', 'Operate'] },
          ],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(getByText('全部实例')).toBeTruthy();
    expect(getByText('指定实例（1）')).toBeTruthy();
    await user.click(getByRole('checkbox', { name: '选择 资产实例 · Host' }));
    const batchButton = await waitFor(() => getByRole('button', { name: /批量操作/ }));
    expect(batchButton).toHaveProperty('disabled', false);
    await user.click(batchButton);
    expect(await screen.findByText('全部仅查看')).toBeTruthy();
    await user.click(screen.getByText('全部仅查看'));
    expect(await screen.findByText('将所选 1 个资源类型里已经配置的授权设为仅查看，授权范围保持不变。')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /确\s*定/ }));
    expect(getByText('全部实例')).toBeTruthy();
    expect(getByText('指定实例（1）')).toBeTruthy();
    expect(queryByText('可操作')).toBeNull();
    expect(getAllByText('仅查看')).toHaveLength(2);
  });

  it('shows a compact batch count after selecting a type', async () => {
    const user = userEvent.setup();
    const { getByRole, getByText } = renderRule({
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View'] }],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    await user.click(getByRole('checkbox', { name: '选择 资产实例 · Host' }));
    expect(getByRole('button', { name: /批量操作\(1\)/ })).toBeTruthy();
  });

  it('clears all added grants after confirm', async () => {
    const user = userEvent.setup();
    const { getByRole, getByText, queryByText } = renderRule({
      rules: {
        instances: {
          host: [{ id: '0', name: 'All', permission: ['View'] }],
          mysql: [{ id: '0', name: 'All', permission: ['View'] }],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(getByText('MySQL')).toBeTruthy();
    await user.click(getByRole('button', { name: '清空' }));
    const confirmDialog = await screen.findByRole('dialog');
    expect(within(confirmDialog).getByText('将移除已添加的 2 个资源类型及其全部授权记录，保存规则后生效。')).toBeTruthy();
    await user.click(within(confirmDialog).getByRole('button', { name: '清空' }));
    expect(await waitFor(() => getByText('暂未添加授权'))).toBeTruthy();
    expect(queryByText('Host')).toBeNull();
    expect(queryByText('MySQL')).toBeNull();
  });

  it('shows a compact empty state when no grants are added', async () => {
    const { getByText, queryByRole, container } = renderRule({ rules: {} });
    expect(await waitFor(() => getByText('暂未添加授权'))).toBeTruthy();
    expect(container.querySelector('.ant-empty')).toBeTruthy();
    expect(queryByRole('button', { name: '清空' })).toBeNull();
  });

  it('hides the actions column in read-only preview', async () => {
    const { getByText, queryByRole, getAllByRole } = renderRule({
      preview: true,
      rules: {
        instances: {
          host: [
            { id: '0', name: 'All', permission: ['View'] },
            { id: 'h1', name: 'host-1', permission: ['View', 'Operate'] },
          ],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(getAllByRole('columnheader', { name: '授权范围' })).toHaveLength(1);
    expect(getAllByRole('columnheader', { name: '权限' })).toHaveLength(1);
    expect(queryByRole('columnheader', { name: '操作' })).toBeNull();
    expect(queryByRole('button', { name: '添加授权' })).toBeNull();
    expect(queryByRole('button', { name: '清空' })).toBeNull();
    expect(queryByRole('button', { name: '编辑' })).toBeNull();
    expect(queryByRole('button', { name: '权限预览' })).toBeNull();
    expect(queryByRole('button', { name: 'Host 权限预览' })).toBeNull();
    const table = getByText('授权范围').closest('table');
    expect(table).toBeTruthy();
    expect(within(table as HTMLElement).getByRole('button', { name: '全部实例' })).toBeTruthy();
    expect(within(table as HTMLElement).getByRole('button', { name: '指定实例（1）' })).toBeTruthy();
  });

  it('opens grant detail from the scope cell', async () => {
    const user = userEvent.setup();
    const { getByRole, getByText, queryByRole } = renderRule({
      rules: {
        instances: {
          host: [
            { id: '0', name: 'All', permission: ['View'] },
            { id: 'A', name: 'A', permission: ['View', 'Operate'] },
            { id: 'B', name: 'B', permission: ['View', 'Operate'] },
          ],
          mysql: [{ id: '0', name: 'All', permission: ['View'] }],
        },
      },
    });

    expect(await waitFor(() => getByText('Host'))).toBeTruthy();
    expect(queryByRole('button', { name: 'Host' })).toBeNull();
    expect(getByText('可操作')).toBeTruthy();

    await user.click(getByRole('button', { name: '指定实例（2）' }));
    const specifiedTitle = await screen.findByText('已授权实例（2）');
    const specifiedDialog = specifiedTitle.closest('[role="dialog"]') as HTMLElement;
    expect(specifiedDialog).toBeTruthy();
    await user.click(within(specifiedDialog).getByRole('button', { name: /close/i }));

    await user.click(screen.getAllByRole('button', { name: '全部实例' })[0]);
    await waitFor(() => {
      const titles = Array.from(document.querySelectorAll('.ant-modal-title')).map((node) => node.textContent);
      expect(titles).toContain('全部实例');
    });
    const allDialog = Array.from(document.querySelectorAll('[role="dialog"]')).find((node) => (
      node.querySelector('.ant-modal-title')?.textContent === '全部实例'
    )) as HTMLElement;
    await user.click(within(allDialog).getByRole('button', { name: /close/i }));
    expect(queryByRole('button', { name: '权限预览' })).toBeNull();
  }, 15000);
});
