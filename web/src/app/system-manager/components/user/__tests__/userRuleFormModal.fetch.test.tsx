import React from 'react';
import { cleanup, render, waitFor, within } from '@testing-library/react';
import { message } from 'antd';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserRuleFormModal from '../userRuleFormModal';

const getAppModules = vi.hoisted(() => vi.fn());
const getAppData = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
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
  default: () => <div data-testid="group-tree-select" />,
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

describe('UserRuleFormModal module fetch', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('asks for app modules once while the add-rule modal stays open', async () => {
    getAppModules.mockImplementation(
      () => new Promise((resolve) => {
        setTimeout(() => {
          resolve([{ name: 'bot', display_name: '智能体' }]);
        }, 20);
      }),
    );
    getAppData.mockResolvedValue({ items: [], count: 0 });

    render(
      <UserRuleFormModal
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
    expect(getAppModules).toHaveBeenCalledWith({ params: { app: 'opspilot' } });
  });

  it('does not fetch app modules until an application is chosen', async () => {
    getAppModules.mockResolvedValue([{ name: 'bot', display_name: '智能体' }]);
    render(
      <UserRuleFormModal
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
    expect(getByText('system.user.form.ruleRangeUnconfigured')).toBeTruthy();
    expect(queryByText('system.permission.allData')).toBeNull();
    expect(getAppData).not.toHaveBeenCalled();
  });

  it('shows the saved grant on the type list while previewing a rule', async () => {
    getAppModules.mockResolvedValue([{ name: 'skill', display_name: 'Agent' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByRole, getByText, queryByRole } = render(
      <UserRuleFormModal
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

    expect(await findByRole('tab', { name: 'Agent' })).toBeTruthy();
    expect(queryByRole('button', { name: 'system.permission.addInstanceType' })).toBeNull();
    expect(queryByRole('button', { name: 'system.permission.addGrant' })).toBeNull();
    expect(getByText('Kubernetes 数据汇总')).toBeTruthy();
    expect(getByText('system.permission.viewAndOperate')).toBeTruthy();
  });

  it('adds a type from search and saves one all-instances grant from the dialog', async () => {
    getAppModules.mockResolvedValue([{ name: 'skill', display_name: 'Agent' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByRole, findByPlaceholderText, getByRole, getByText, queryByRole } = render(
      <UserRuleFormModal
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="默认"
      />,
    );

    const user = userEvent.setup();
    expect(await findByRole('tab', { name: /Agent/, selected: true })).toBeTruthy();
    await user.click(await findByRole('button', { name: 'system.permission.addInstanceType' }));
    const search = await findByPlaceholderText('system.permission.searchInstanceType');
    await user.type(search, 'Ag');
    expect((await findByRole('checkbox', { name: 'Agent' }) as HTMLInputElement).checked).toBe(true);
    await user.click(await findByRole('button', { name: 'system.permission.addGrant' }));
    const dialog = getByRole('dialog');
    await user.click(within(dialog).getByRole('tab', { name: 'system.permission.specificInstances' }));
    await user.click(dialog.querySelector('button.ant-btn-primary') as HTMLButtonElement);
    expect(getByRole('dialog').textContent).toContain('system.permission.pickInstancesRequired');

    await user.click(within(getByRole('dialog')).getByRole('tab', { name: 'system.permission.allInstances' }));
    await user.click(getByRole('dialog').querySelector('button.ant-btn-primary') as HTMLButtonElement);
    await waitFor(() => {
      expect(queryByRole('dialog')).toBeNull();
    });
    expect(getByRole('tab', { name: /Agent/, selected: true })).toBeTruthy();
    expect(getByText('system.permission.allInstances')).toBeTruthy();
    expect(getByText('system.permission.viewOnly')).toBeTruthy();
    if (!queryByRole('checkbox', { name: 'Agent' })) {
      await user.click(getByRole('button', { name: 'system.permission.addInstanceType' }));
    }
    expect((getByRole('checkbox', { name: 'Agent' }) as HTMLInputElement).checked).toBe(true);

    const warn = vi.spyOn(message, 'warning').mockImplementation(() => undefined as never);
    await user.click(getByRole('button', { name: 'Agent system.permission.removeType' }));
    expect(warn).toHaveBeenCalledWith('system.permission.keepOneInstanceType');
    expect(getByRole('tab', { name: /Agent/, selected: true })).toBeTruthy();
    expect((getByRole('checkbox', { name: 'Agent' }) as HTMLInputElement).checked).toBe(true);
    warn.mockRestore();
  });

  it('keeps the current tab selected when another type is added', async () => {
    getAppModules.mockResolvedValue([
      { name: 'skill', display_name: 'Agent' },
      { name: 'tool', display_name: 'Tool' },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    const { findByRole, getByRole, queryByRole } = render(
      <UserRuleFormModal
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="默认"
      />,
    );

    const user = userEvent.setup();
    expect(await findByRole('tab', { name: /Agent/, selected: true })).toBeTruthy();
    await user.click(getByRole('button', { name: 'system.permission.addInstanceType' }));
    expect((await findByRole('checkbox', { name: 'Agent' }) as HTMLInputElement).checked).toBe(true);
    await user.click(await findByRole('checkbox', { name: 'Tool' }));
    expect(getByRole('tab', { name: /Agent/, selected: true })).toBeTruthy();
    expect(getByRole('tab', { name: /Tool/, selected: false })).toBeTruthy();

    await user.click(getByRole('checkbox', { name: 'Tool' }));
    expect(queryByRole('tab', { name: /Tool/ })).toBeNull();
    const warn = vi.spyOn(message, 'warning').mockImplementation(() => undefined as never);
    await user.click(getByRole('checkbox', { name: 'Agent' }));
    expect(warn).toHaveBeenCalledWith('system.permission.keepOneInstanceType');
    expect((getByRole('checkbox', { name: 'Agent' }) as HTMLInputElement).checked).toBe(true);
    expect(getByRole('tab', { name: /Agent/, selected: true })).toBeTruthy();
    warn.mockRestore();
  });

  it('does not loop when the create-rule permission tree mounts', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    getAppModules.mockResolvedValue([
      { name: 'bot', display_name: '智能体' },
      { name: 'knowledge', display_name: '知识库' },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });

    render(
      <UserRuleFormModal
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
