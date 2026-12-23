import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserRuleFormModal from '../userRuleFormModal';
import { buildRuleFields, type RuleFormSubmitValues } from '@/app/system-manager/hooks/useDataManagement';

const getAppModules = vi.hoisted(() => vi.fn());
const getAppData = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/system-manager/application/manage/data',
  useSearchParams: () => ({ get: () => null }),
}));

vi.mock('@/components/group-tree-select', () => ({
  default: function GroupTreeSelectMock({ value, onChange }: { value?: string | number; onChange?: (next: number) => void }) {
    React.useEffect(() => {
      if (value !== undefined && value !== null && value !== '') {
        onChange?.(Number(value));
      }
    }, [onChange, value]);
    return <div data-testid="group-tree-select">{value || 'org'}</div>;
  },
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

describe('UserRuleFormModal dirty close', () => {
  afterEach(() => {
    cleanup();
    document.querySelectorAll('.ant-modal-root, .ant-drawer').forEach((node) => node.remove());
    vi.clearAllMocks();
  });

  it('closes an unchanged create drawer without asking to discard', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{ name: 'host', display_name: 'Host', children: [{ name: 'host', display_name: 'Host' }] }],
      },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });
    const onCancel = vi.fn();
    const user = userEvent.setup();
    const { findByRole, queryByText } = render(
      <UserRuleFormModal
        open
        mode="create"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        onCancel={onCancel}
      />,
    );

    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    await user.click(await findByRole('button', { name: 'common.cancel' }));
    await waitFor(() => {
      expect(onCancel).toHaveBeenCalledTimes(1);
    });
    expect(queryByText('system.permission.discardChangesTitle')).toBeNull();
  });

  it('closes an unchanged edit drawer without asking to discard', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{ name: 'host', display_name: 'Host', children: [{ name: 'host', display_name: 'Host' }] }],
      },
    ]);
    getAppData.mockResolvedValue({
      items: [{ id: 'h1', name: 'host-1', ip: '10.0.0.1' }],
      count: 1,
    });
    const onCancel = vi.fn();
    const user = userEvent.setup();
    const { findByRole, queryByText } = render(
      <UserRuleFormModal
        open
        mode="edit"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        onCancel={onCancel}
        rule={{
          id: 'r1',
          name: '已有规则',
          description: '',
          group_id: '1',
          rules: {
            instances: {
              host: {
                host: [{ id: 'h1', name: 'host-1', permission: ['View'] }],
              },
            },
          },
        }}
      />,
    );

    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    await user.click(await findByRole('button', { name: 'common.cancel' }));
    await waitFor(() => {
      expect(onCancel).toHaveBeenCalledTimes(1);
    });
    expect(queryByText('system.permission.discardChangesTitle')).toBeNull();
  });

  it('closes an unchanged edit drawer after live instance names refresh', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{ name: 'host', display_name: 'Host', children: [{ name: 'host', display_name: 'Host' }] }],
      },
    ]);
    getAppData.mockResolvedValue({
      items: [{ id: 'h1', name: 'host-renamed', ip: '10.0.0.1' }],
      count: 1,
    });
    const onCancel = vi.fn();
    const user = userEvent.setup();
    const { findByRole, findAllByText, findByText, queryByText } = render(
      <UserRuleFormModal
        open
        mode="edit"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        onCancel={onCancel}
        rule={{
          id: 'r1',
          name: '已有规则',
          description: '',
          group_id: '1',
          rules: {
            instances: {
              host: {
                host: [{ id: 'h1', name: 'host-1', permission: ['View'] }],
              },
            },
          },
        }}
      />,
    );

    await user.click(await findByRole('button', { name: 'common.edit' }));
    expect((await findAllByText('host-renamed')).length).toBeGreaterThan(0);
    const grantDialog = (await findByText('system.permission.editGrantTitle')).closest('[role="dialog"]') as HTMLElement;
    await user.click(within(grantDialog).getByRole('button', { name: 'common.cancel' }));
    await waitFor(() => {
      expect(queryByText('system.permission.editGrantTitle')).toBeNull();
    });
    await user.click(await findByRole('button', { name: 'common.cancel' }));
    await waitFor(() => {
      expect(onCancel).toHaveBeenCalledTimes(1);
    });
    expect(queryByText('system.permission.discardChangesTitle')).toBeNull();
  });

  it('preserves missing historical types when only metadata changes', async () => {
    getAppModules.mockResolvedValue([
      { name: 'instances', display_name: 'Instance', children: [{ name: 'host', display_name: 'Host' }] },
      { name: 'task', display_name: 'Task' },
    ]);
    const rule = {
      id: 'r1', name: 'Old', group_id: '1', description: '',
      rules: { instances: { host: [{ id: 'uuid-1', name: 'host-1', permission: ['View'] }] } },
    };
    const user = userEvent.setup();
    const submit = vi.fn();
    const { findByText, getByRole } = render(
      <UserRuleFormModal open mode="edit" app="cmdb" orgId="1" orgName="Default"
        rule={rule} onCancel={() => undefined} onCreate={submit} />,
    );
    await findByText('Host');
    await user.type(getByRole('textbox', { name: 'system.data.ruleName' }), ' renamed');
    await user.click(getByRole('button', { name: 'common.save' }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    const values: RuleFormSubmitValues = submit.mock.calls[0][0];
    expect(values.name).toBe('Old renamed');
    const load = vi.fn().mockResolvedValue([{ name: 'instances' }]);
    expect(await buildRuleFields(values, 'cmdb', '1', rule, load)).toEqual({});
    expect(load).not.toHaveBeenCalled();
    const changed = { ...values, permissionsUnchanged: false };
    expect(await buildRuleFields(changed, 'cmdb', '1', rule, load)).toEqual({ rules: rule.rules });
    expect(await buildRuleFields(values, 'cmdb', '2', rule, load)).toHaveProperty('rules');
    expect(await buildRuleFields(values, 'cmdb', '1', null, load)).toHaveProperty('rules');
  }, 20000);

  it('shows saved grants again after closing and reopening edit', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{ name: 'host', display_name: 'Host', children: [{ name: 'host', display_name: 'Host' }] }],
      },
    ]);
    getAppData.mockResolvedValue({
      items: [{ id: 'h1', name: 'host-1', ip: '10.0.0.1' }],
      count: 1,
    });
    const rule = {
      id: 'r1',
      name: '已有规则',
      description: '',
      group_id: '1',
      rules: {
        instances: {
          host: {
            host: [{ id: 'h1', name: 'host-1', permission: ['View'] }],
          },
        },
      },
    };
    const { findByText, queryByText, rerender } = render(
      <UserRuleFormModal
        open
        mode="edit"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        rule={rule}
        onCancel={() => undefined}
      />,
    );

    expect(await findByText('Host', {}, { timeout: 8000 })).toBeTruthy();
    rerender(
      <UserRuleFormModal
        open={false}
        mode="edit"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        rule={rule}
        onCancel={() => undefined}
      />,
    );
    rerender(
      <UserRuleFormModal
        open
        mode="edit"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        rule={rule}
        onCancel={() => undefined}
      />,
    );

    expect(await findByText('Host', {}, { timeout: 8000 })).toBeTruthy();
    expect(queryByText('system.permission.noResourceType')).toBeNull();
  }, 20000);

  it('keeps saved grants after the edit drawer fully closes and opens again', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{ name: 'host', display_name: 'Host', children: [{ name: 'host', display_name: 'Host' }] }],
      },
    ]);
    getAppData.mockResolvedValue({
      items: [{ id: 'h1', name: 'host-1', ip: '10.0.0.1' }],
      count: 1,
    });
    const rule = {
      id: 'r1',
      name: '已有规则',
      description: '',
      group_id: '1',
      rules: {
        instances: {
          host: {
            host: [{ id: 'h1', name: 'host-1', permission: ['View'] }],
          },
        },
      },
    };
    const user = userEvent.setup();
    function PageLikeHarness() {
      const [open, setOpen] = React.useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>open-edit</button>
          <UserRuleFormModal
            open={open}
            mode="edit"
            app="cmdb"
            appLocked
            orgId="1"
            orgName="默认"
            orgLocked={false}
            defaultGroupId="1"
            rule={rule}
            onCancel={() => setOpen(false)}
          />
        </>
      );
    }
    const { findByRole, findByText, queryByText } = render(
      <React.StrictMode>
        <PageLikeHarness />
      </React.StrictMode>,
    );

    await user.click(await findByRole('button', { name: 'open-edit' }));
    expect(await findByText('Host', {}, { timeout: 8000 })).toBeTruthy();
    await user.click(await findByRole('button', { name: 'common.cancel' }));
    await waitFor(() => {
      expect(queryByText('Host')).toBeNull();
      expect(queryByText('system.permission.addGrant')).toBeNull();
    });

    await user.click(await findByRole('button', { name: 'open-edit' }));
    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    await waitFor(() => {
      expect(queryByText('system.permission.noResourceType')).toBeNull();
    }, { timeout: 8000 });
    expect(await findByText('Host', {}, { timeout: 8000 })).toBeTruthy();
  }, 20000);

  it('asks to discard after the rule name is edited', async () => {
    getAppModules.mockResolvedValue([
      {
        name: 'instances',
        display_name: 'Instance',
        children: [{ name: 'host', display_name: 'Host', children: [{ name: 'host', display_name: 'Host' }] }],
      },
    ]);
    getAppData.mockResolvedValue({ items: [], count: 0 });
    const onCancel = vi.fn();
    const user = userEvent.setup();
    const { findByRole, getByRole } = render(
      <UserRuleFormModal
        open
        mode="create"
        app="cmdb"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
        onCancel={onCancel}
      />,
    );

    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    const nameInput = getByRole('textbox', { name: 'system.data.ruleName' }) as HTMLInputElement;
    await user.type(nameInput, 'rule');
    expect(nameInput.value).toBe('rule');
    await user.click(await findByRole('button', { name: 'common.cancel' }));
    expect(await findByRole('button', { name: 'system.permission.discardChangesAction' })).toBeTruthy();
    expect(onCancel).not.toHaveBeenCalled();
    await user.click(getByRole('button', { name: 'system.permission.discardChangesAction' }));
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
