import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserRuleFormModal from '../userRuleFormModal';

const getAppModules = vi.hoisted(() => vi.fn());
const getAppData = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key === 'system.modules.skill' ? '智能体' : key }),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/system-manager/user/structure',
  useSearchParams: () => ({ get: () => null }),
}));

vi.mock('antd', async (importOriginal) => {
  const actual = await importOriginal<typeof import('antd')>();
  return {
    ...actual,
    Drawer: ({ children, open }: { children: React.ReactNode; open: boolean }) => (
      open ? <div data-testid="rule-form">{children}</div> : null
    ),
  };
});

vi.mock('@/components/group-tree-select', () => ({
  default: ({ disabled }: { disabled?: boolean }) => (
    <div data-testid="group-tree-select" data-disabled={disabled ? 'true' : 'false'} />
  ),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({
    groups: [{ id: 1, name: '默认' }],
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAppModules: (...args: unknown[]) => getAppModules(...args),
    getAppData: (...args: unknown[]) => getAppData(...args),
  }),
}));

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', {
    writable: true,
    value: ResizeObserverStub,
  });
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

async function clickVisibleSelectOption(
  _findAllByText: (text: string, options?: { selector?: string }) => Promise<HTMLElement[]>,
  name: string,
) {
  return waitFor(() => {
    const dropdowns = [...document.querySelectorAll('.ant-select-dropdown')].filter(
      (node) => !node.classList.contains('ant-select-dropdown-hidden'),
    );
    const dropdown = dropdowns.at(-1);
    const match = dropdown
      ? [...dropdown.querySelectorAll('.ant-select-item-option-content')].find((node) => node.textContent === name)
      : undefined;
    if (!match) {
      throw new Error(`visible select option not found: ${name}`);
    }
    return match as HTMLElement;
  });
}

async function addAllGrant(
  user: ReturnType<typeof userEvent.setup>,
  findByRole: (role: string, options?: { name?: string | RegExp }) => Promise<HTMLElement>,
  findByText: (text: string, options?: { selector?: string }) => Promise<HTMLElement>,
  findAllByText: (text: string, options?: { selector?: string }) => Promise<HTMLElement[]>,
  queryByRole: (role: string) => HTMLElement | null,
  typeName: string,
  objectName?: string,
) {
  await user.click(await findByRole('button', { name: 'system.permission.addGrant' }));
  const dialog = await findByRole('dialog');
  await user.click(within(dialog).getByRole('combobox'));
  await user.click(await clickVisibleSelectOption(findAllByText, objectName || typeName));
  if (objectName) {
    const search = within(dialog).getAllByRole('combobox')[1];
    await user.click(search);
    await user.type(search, '主机管理');
    await user.click(await findByText('主机管理', { selector: '.ant-select-tree-title' }));
    expect(dialog.querySelector('button.ant-btn-primary')).toHaveProperty('disabled', true);
    await user.click(await findByText(typeName, { selector: '.ant-select-tree-title' }));
    expect(within(dialog).getByTitle('主机管理 / Linux')).toBeTruthy();
  }
  const allInstances = within(dialog).queryByRole('radio', { name: 'system.permission.allInstances' });
  const allResources = within(dialog).queryByRole('radio', { name: 'system.permission.allResources' });
  await user.click((allInstances || allResources) as HTMLElement);
  await user.click(dialog.querySelector('button.ant-btn-primary') as HTMLButtonElement);
  await waitFor(() => {
    expect(queryByRole('dialog')).toBeNull();
  });
}

describe('UserRuleFormModal module fetch', () => {
  afterEach(() => {
    cleanup();
    document.querySelectorAll('.ant-modal-root').forEach((node) => node.remove());
    vi.clearAllMocks();
  });

  it('asks for app modules once while the add-rule modal stays open', async () => {
    getAppModules.mockImplementation(
      () => new Promise((resolve) => {
        setTimeout(() => {
          resolve([{ name: 'bot', display_name: 'Agent' }]);
        }, 20);
      }),
    );
    getAppData.mockResolvedValue({ items: [], count: 0 });

    render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="OpsPilotGuest"
      />,
    );

    await waitFor(() => {
      expect(getAppModules).toHaveBeenCalled();
    });
    await new Promise((resolve) => {
      setTimeout(resolve, 80);
    });

    expect(getAppModules).toHaveBeenCalledTimes(1);
    expect(getAppModules).toHaveBeenCalledWith({
      params: { app: 'opspilot' },
      suppressErrorNotification: true,
    });
  });

  it('does not fetch app modules until an application is chosen', async () => {
    getAppModules.mockResolvedValue([{ name: 'bot', display_name: 'Agent' }]);
    render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app=""
        orgId="1"
        orgName="OpsPilotGuest"
        appOptions={[{ value: 'opspilot', label: 'OpsPilot' }]}
      />,
    );
    await new Promise((resolve) => {
      setTimeout(resolve, 40);
    });
    expect(getAppModules).not.toHaveBeenCalled();
  });

  it('spins only the permission section until app modules return in preview', async () => {
    let resolveModules: (value: unknown) => void = () => undefined;
    getAppModules.mockImplementation(
      () => new Promise((resolve) => {
        resolveModules = resolve;
      }),
    );
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { container, getByDisplayValue } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="monitor"
        orgId="1"
        orgName="OpsPilotGuest"
        rule={{
          id: 'r1',
          name: 'OpsPilotGuest数据权限',
          description: '本地补齐的游客内置规则',
          group_id: '1',
          rules: {
            metric: [
              { id: 'cpu', name: 'CPU', permission: ['View'] },
            ],
          },
        }}
      />,
    );

    await waitFor(() => {
      expect(getByDisplayValue('OpsPilotGuest数据权限')).toBeTruthy();
      expect(container.querySelector('.ant-spin-spinning')).toBeTruthy();
    });
    expect(getAppData).not.toHaveBeenCalled();

    resolveModules([{ name: 'metric', display_name: '指标' }]);
    await waitFor(() => {
      expect(container.querySelector('.ant-spin-spinning')).toBeNull();
    });
    expect(getAppData).not.toHaveBeenCalled();
  });

  it('clears the previous app tree while the next preview loads', async () => {
    getAppModules.mockResolvedValueOnce([{ name: 'Model', display_name: 'Model' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const view = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="cmdb"
        orgId="1"
        orgName="OpsPilotGuest"
        rule={{
          id: 'cmdb-rule',
          name: 'CMDB规则',
          description: 'cmdb',
          group_id: '1',
          rules: { Model: [{ id: '0', name: 'All', permission: ['View'] }] },
        }}
      />,
    );

    await waitFor(() => {
      expect(view.getByText('Model')).toBeTruthy();
    });

    getAppModules.mockImplementation(() => new Promise(() => undefined));
    view.rerender(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="opspilot"
        orgId="1"
        orgName="OpsPilotGuest"
        rule={{
          id: 'ops-rule',
          name: 'OpsPilot内置规则',
          description: 'Guest组数据权限规则',
          group_id: '1',
          rules: { bot: [{ id: '0', name: 'All', permission: ['View'] }] },
        }}
      />,
    );

    await waitFor(() => {
      expect(view.getByDisplayValue('OpsPilot内置规则')).toBeTruthy();
      expect(view.container.querySelector('.ant-spin-spinning')).toBeTruthy();
    });
    expect(view.queryByText('Model')).toBeNull();
  });

  it('omits the app field when the surrounding page already locks the application', async () => {
    getAppModules.mockResolvedValue([]);
    getAppData.mockResolvedValue({ items: [], count: 0 });
    const { queryByDisplayValue, queryByText, findByDisplayValue } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="edit"
        app="opspilot"
        appLocked
        orgLocked={false}
        orgId="1"
        orgName="Default"
        rule={{
          id: 'r-locked',
          name: 'itsm',
          description: '',
          group_id: '1',
          rules: {},
        }}
      />,
    );

    expect(await findByDisplayValue('itsm')).toBeTruthy();
    expect(queryByDisplayValue('opspilot')).toBeNull();
    expect(queryByText('system.permission.app')).toBeNull();
  });

  it('previews an empty rules object as unconfigured instead of all data', async () => {
    getAppModules.mockResolvedValue([
      { name: 'Instance', display_name: 'Instance', children: [{ name: 'Host', display_name: 'Host' }] },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { getByText, queryByText, getByDisplayValue } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="monitor"
        appOptions={[{ value: 'monitor', label: '监控中心' }]}
        orgId="1"
        orgName="OpsPilotGuest"
        rule={{
          id: 'r2',
          name: 'OpsPilotGuest数据权限',
          description: '本地补齐的游客内置规则',
          group_id: '1',
          rules: {},
        }}
      />,
    );

    await waitFor(() => {
      expect(getByDisplayValue('OpsPilotGuest数据权限')).toBeTruthy();
      expect(getByDisplayValue('监控中心')).toBeTruthy();
    });
    expect(getByText('system.permission.noGrantScope')).toBeTruthy();
    expect(queryByText('system.permission.allData')).toBeNull();
    expect(getAppData).not.toHaveBeenCalled();
  });

  it('still shows saved grants when previewing after the catalog fails', async () => {
    getAppModules.mockRejectedValue(new Error('catalog down'));
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByText, getByText } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="opspilot"
        orgId="1"
        orgName="默认"
        rule={{
          id: 'r3',
          name: '测试2',
          description: '测试2',
          group_id: '1',
          rules: {
            skill: [
              { id: '12', name: 'Kubernetes 数据汇总', permission: ['View', 'Operate'] },
            ],
          },
        }}
      />,
    );

    expect(await findByText('智能体')).toBeTruthy();
    expect(getByText('system.permission.specifiedResources')).toBeTruthy();
    expect(getByText('system.permission.viewAndOperate')).toBeTruthy();
    expect(getByText('system.permission.catalogPreviewFallback')).toBeTruthy();
  });

  it('shows the saved grant on the type list while previewing a rule', async () => {
    getAppModules.mockResolvedValue([{ name: 'skill', display_name: 'Agent' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByText, getByText, queryByRole } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="opspilot"
        orgId="1"
        orgName="默认"
        rule={{
          id: 'r3',
          name: '测试2',
          description: '测试2',
          group_id: '1',
          rules: {
            skill: [
              { id: '12', name: 'Kubernetes 数据汇总', permission: ['View', 'Operate'] },
            ],
          },
        }}
      />,
    );

    expect(await findByText('智能体')).toBeTruthy();
    expect(queryByRole('button', { name: 'system.permission.batchAddTypes' })).toBeNull();
    expect(queryByRole('button', { name: 'system.permission.addGrant' })).toBeNull();
    expect(getByText('system.permission.specifiedResources')).toBeTruthy();
    expect(getByText('system.permission.viewAndOperate')).toBeTruthy();
  });

  it('disables the organization selector while previewing a rule', async () => {
    getAppModules.mockResolvedValue([{ name: 'skill', display_name: 'Agent' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByTestId, getByTestId } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="preview"
        app="cmdb"
        appLocked
        orgLocked={false}
        orgId="1"
        orgName="默认"
        rule={{
          id: 'r-preview-org',
          name: '预览组织',
          description: '',
          group_id: '1',
          rules: {},
        }}
      />,
    );

    expect(await findByTestId('group-tree-select')).toBeTruthy();
    expect(getByTestId('group-tree-select').getAttribute('data-disabled')).toBe('true');
  });

  it('selects a single flat object automatically and saves its grant', async () => {
    getAppModules.mockResolvedValue([{ name: 'skill', display_name: 'Agent' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByRole, getByRole, getByText, queryByRole, queryByText } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="默认"
      />,
    );

    const user = userEvent.setup();
    expect(queryByRole('button', { name: 'system.permission.batchAddTypes' })).toBeNull();
    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    expect(queryByText('智能体')).toBeNull();
    expect(getByText('system.permission.noResourceType')).toBeTruthy();
    await user.click(await findByRole('button', { name: 'system.permission.addGrant' }));
    const dialog = await findByRole('dialog');
    expect(within(dialog).queryByRole('combobox')).toBeNull();
    expect(within(dialog).getByRole('radio', { name: 'system.permission.allResources' })).toHaveProperty('checked', true);
    await user.click(dialog.querySelector('button.ant-btn-primary') as HTMLButtonElement);
    await waitFor(() => {
      expect(queryByRole('dialog')).toBeNull();
    });
    expect(getByRole('button', { name: '智能体 system.permission.removeType' })).toBeTruthy();
    expect(getByText('system.permission.allResources')).toBeTruthy();
    expect(getByText('system.permission.viewOnly')).toBeTruthy();

    await user.click(getByRole('button', { name: '智能体 system.permission.removeType' }));
    await waitFor(() => {
      expect(queryByRole('button', { name: '智能体 system.permission.removeType' })).toBeNull();
    });
    expect(getByText('system.permission.noResourceType')).toBeTruthy();
  }, 20000);

  it('adds another type from the grant dialog and keeps existing grants', async () => {
    getAppModules.mockResolvedValue([
      { name: 'skill', display_name: 'Agent' },
      { name: 'tool', display_name: 'Tool' },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByRole, findByText, findAllByText, getByRole, getByText, queryByRole } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="默认"
      />,
    );

    const user = userEvent.setup();
    expect(queryByRole('button', { name: 'system.permission.batchAddTypes' })).toBeNull();
    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    expect(getByText('system.permission.noResourceType')).toBeTruthy();

    await addAllGrant(user, findByRole, findByText, findAllByText, queryByRole, '智能体');
    expect(await findByRole('button', { name: '智能体 system.permission.removeType' })).toBeTruthy();

    await addAllGrant(user, findByRole, findByText, findAllByText, queryByRole, 'Tool');
    expect(await findByRole('button', { name: 'Tool system.permission.removeType' })).toBeTruthy();
    expect(getByRole('button', { name: '智能体 system.permission.removeType' })).toBeTruthy();

    await user.click(getByRole('button', { name: 'Tool system.permission.removeType' }));
    await waitFor(() => {
      expect(queryByRole('button', { name: 'Tool system.permission.removeType' })).toBeNull();
    });
    expect(getByRole('button', { name: '智能体 system.permission.removeType' })).toBeTruthy();

    await user.click(getByRole('button', { name: '智能体 system.permission.removeType' }));
    await waitFor(() => {
      expect(getByText('system.permission.noResourceType')).toBeTruthy();
    });
    expect(getByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
  }, 20000);

  it('keeps parent groups when searching a nested catalog type', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'model',
        display_name: 'Model',
        children: [{ name: 'host', display_name: 'Host' }],
      },
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{
          name: 'host_cls',
          display_name: '主机管理',
          children: [{ name: 'linux', display_name: 'Linux' }],
        }],
      },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByRole, findByText, findAllByText, getByRole, queryByRole, queryByText } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app="cmdb"
        orgId="1"
        orgName="默认"
      />,
    );

    const user = userEvent.setup();
    await addAllGrant(
      user,
      findByRole,
      findByText,
      findAllByText,
      queryByRole,
      'Linux',
      'system.user.form.objectTypeAssetInstance',
    );
    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    expect(getByRole('button', { name: /Linux system.permission.removeType/ })).toBeTruthy();
    expect(queryByText('Instance / 主机管理 / Linux')).toBeNull();
  }, 20000);

  it('does not loop when the create-rule permission tree mounts', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    getAppModules.mockResolvedValue([
      { name: 'bot', display_name: 'Agent' },
      { name: 'knowledge', display_name: '知识库' },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="OpsPilotGuest"
      />,
    );

    await waitFor(() => {
      expect(getAppModules).toHaveBeenCalled();
    });
    await new Promise((resolve) => {
      setTimeout(resolve, 80);
    });

    const depthErrors = errorSpy.mock.calls.filter((args) =>
      args.some((arg) => String(arg).includes('Maximum update depth exceeded')),
    );
    errorSpy.mockRestore();
    expect(depthErrors).toHaveLength(0);
  });
});
