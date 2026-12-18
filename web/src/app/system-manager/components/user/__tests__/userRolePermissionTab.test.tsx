import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserRolePermissionTab from '../userRolePermissionTab';

const addRole = vi.fn().mockResolvedValue({ id: 99, name: 'ops-copy' });
const updateRole = vi.fn().mockResolvedValue(undefined);
const setRoleMenus = vi.fn().mockResolvedValue(undefined);
const getRoleMenus = vi.fn().mockResolvedValue(['asset-View']);
const getAllMenus = vi.fn().mockResolvedValue([{ name: 'asset', display_name: '资产', operation: ['View', 'Add'] }]);
const getRoles = vi.fn().mockResolvedValue([{ id: 12, name: 'ops', description: 'ops role' }]);
const invalidateAppMenus = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/context/menus', () => ({
  useMenus: () => ({ configMenus: [] }),
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({
    hasPermission: () => true,
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getRoleMenus,
    getAllMenus,
    getRoles,
    addRole,
    updateRole,
    setRoleMenus,
  }),
}));

vi.mock('@/context/permissions', () => ({
  invalidateAppMenus,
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

const tree = [
  {
    key: 'cmdb',
    title: 'CMDB',
    children: [
      { key: 11, title: 'guest' },
      { key: 12, title: 'ops' },
    ],
  },
];

function renderTab(overrides: Partial<React.ComponentProps<typeof UserRolePermissionTab>> = {}) {
  const onRoleChange = vi.fn();
  const onRefreshRoleTree = vi.fn().mockResolvedValue(undefined);
  render(
    <UserRolePermissionTab
      userKind="normal"
      canEditPlatformIdentities={false}
      roleTreeData={tree}
      personalRoleIds={[12]}
      organizationRoleIds={[11]}
      organizationRoleSourceMap={{ 11: 'Default' }}
      roleLoading={false}
      onUserKindChange={vi.fn()}
      onRoleChange={onRoleChange}
      onRefreshRoleTree={onRefreshRoleTree}
      {...overrides}
    />,
  );
  return { onRoleChange, onRefreshRoleTree };
}

describe('UserRolePermissionTab', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('does not show a resident required hint when an existing user has no roles yet', () => {
    renderTab({ personalRoleIds: [], organizationRoleIds: [], organizationRoleSourceMap: {} });
    expect(screen.queryByText('common.inputRequired')).toBeNull();
  });

  it('hides the merged-permission link for superuser and auditor', () => {
    renderTab({ userKind: 'superuser', canEditPlatformIdentities: true });
    expect(screen.getByText('system.user.form.superuserTip')).not.toBeNull();
    expect(screen.queryByText('system.user.form.previewSelectedRolePermissions')).toBeNull();
  });

  it('shows every menu checked for an app admin instead of an access tip', async () => {
    renderTab({
      roleTreeData: [{
        key: 'cmdb',
        title: 'CMDB',
        children: [
          { key: 12, title: 'ops' },
          { key: 13, title: 'admin' },
        ],
      }],
    });
    await userEvent.click(screen.getByText('admin'));
    expect(await screen.findByTestId('user-role-detail-panel')).not.toBeNull();
    expect(screen.queryByText('system.user.form.appAdminTip')).toBeNull();
    expect(await screen.findByText('资产')).not.toBeNull();
    expect(getAllMenus).toHaveBeenCalled();
    expect(getRoleMenus).not.toHaveBeenCalled();
  });

  it('clears personal role assignment from the toolbar after the merged-permission link', async () => {
    const { onRoleChange } = renderTab();
    const viewLink = screen.getByText('system.user.form.previewSelectedRolePermissions');
    const clearLink = screen.getByText('system.user.form.clearSelectedRoles');
    expect(viewLink.compareDocumentPosition(clearLink) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await userEvent.click(clearLink);
    expect(onRoleChange).toHaveBeenCalledWith([]);
  });

  it('keeps the detail panel open when the same role name is clicked again', async () => {
    renderTab();
    await userEvent.click(screen.getByText('ops'));
    expect(await screen.findByTestId('user-role-detail-panel')).not.toBeNull();
    await userEvent.click(screen.getByText('ops'));
    expect(screen.queryByTestId('user-role-detail-panel')).not.toBeNull();
  });

  it('opens an idle role preview from the name without selecting it', async () => {
    const { onRoleChange } = renderTab({
      roleTreeData: [{
        key: 'cmdb',
        title: 'CMDB',
        children: [
          { key: 12, title: 'ops' },
          { key: 21, title: 'viewer' },
        ],
      }],
      personalRoleIds: [12],
      organizationRoleIds: [],
      organizationRoleSourceMap: {},
    });
    await userEvent.click(screen.getByText('viewer'));
    expect(onRoleChange).not.toHaveBeenCalled();
    expect(await screen.findByTestId('user-role-detail-panel')).not.toBeNull();
  });

  it('selects an idle role from the checkbox without opening the preview', async () => {
    const { onRoleChange } = renderTab({
      roleTreeData: [{
        key: 'cmdb',
        title: 'CMDB',
        children: [
          { key: 12, title: 'ops' },
          { key: 21, title: 'viewer' },
        ],
      }],
      personalRoleIds: [12],
      organizationRoleIds: [],
      organizationRoleSourceMap: {},
    });
    const checkbox = screen.getByText('viewer').parentElement?.querySelector('input[type="checkbox"]');
    expect(checkbox).not.toBeNull();
    await userEvent.click(checkbox!);
    expect(onRoleChange).toHaveBeenCalledWith([12, 21]);
    expect(screen.queryByTestId('user-role-detail-panel')).toBeNull();
  });

  it('closes the detail panel when the open role is unchecked', async () => {
    const { onRoleChange } = renderTab();
    await userEvent.click(screen.getByText('ops'));
    expect(await screen.findByTestId('user-role-detail-panel')).not.toBeNull();
    const checkbox = screen.getByText('ops').parentElement?.querySelector('input[type="checkbox"]');
    expect(checkbox).not.toBeNull();
    await userEvent.click(checkbox!);
    expect(onRoleChange).toHaveBeenCalledWith([]);
    expect(screen.queryByTestId('user-role-detail-panel')).toBeNull();
  });

  it('opens the detail panel from the role name without toggling assignment', async () => {
    const { onRoleChange } = renderTab();
    await userEvent.click(screen.getByText('ops'));
    expect(onRoleChange).not.toHaveBeenCalled();
    expect(await screen.findByTestId('user-role-detail-panel')).not.toBeNull();
    expect(screen.getByText('CMDB · ops')).not.toBeNull();
    expect(await screen.findByText('资产')).not.toBeNull();
    expect(screen.queryByText('system.role.permission.ops.Add')).toBeNull();
    await waitFor(() => {
      expect(getAllMenus).toHaveBeenCalled();
      expect(getRoleMenus).toHaveBeenCalled();
    });
    const menuCalls = getAllMenus.mock.calls.length;
    const roleCalls = getRoleMenus.mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(getAllMenus).toHaveBeenCalledTimes(menuCalls);
    expect(getRoleMenus).toHaveBeenCalledTimes(roleCalls);
    expect(menuCalls).toBeLessThanOrEqual(2);
    expect(roleCalls).toBeLessThanOrEqual(2);
  });

  it('keeps inherited roles read-only', async () => {
    renderTab();
    await userEvent.click(screen.getByText('guest'));
    const panel = await screen.findByTestId('user-role-detail-panel');
    expect(panel.querySelector('button[disabled]')).not.toBeNull();
    expect(screen.queryByText('system.user.form.createFromRoleTemplate')).toBeNull();
  });

  it('opens the create drawer from the per-app new action', async () => {
    renderTab();
    await userEvent.click(screen.getByTestId('create-app-role'));
    expect(await screen.findByText('system.user.form.createAndGrantUser')).not.toBeNull();
  });

  it('opens the create drawer in edit mode from edit this role', async () => {
    renderTab();
    await userEvent.click(screen.getByText('ops'));
    await screen.findByTestId('user-role-detail-panel');
    await userEvent.click(screen.getByText('system.user.form.editThisRole'));
    expect(await screen.findByText('system.role.updateRole')).not.toBeNull();
    expect(screen.queryByText('system.user.form.createAndGrantUser')).toBeNull();
    expect(screen.getByText('common.save')).not.toBeNull();
    await waitFor(() => {
      expect(getRoles).toHaveBeenCalled();
    });
    await userEvent.click(screen.getByText('common.save'));
    await waitFor(() => {
      expect(updateRole).toHaveBeenCalled();
      expect(setRoleMenus).toHaveBeenCalled();
    });
    expect(invalidateAppMenus).toHaveBeenCalled();
  });

  it('creates a role and grants it to the current user after save', async () => {
    const { onRoleChange, onRefreshRoleTree } = renderTab();
    await userEvent.click(screen.getByTestId('create-app-role'));
    await screen.findByText('system.user.form.createAndGrantUser');
    const nameInput = screen.getByRole('textbox', { name: 'common.name' });
    await userEvent.type(nameInput, 'ops-copy');
    await userEvent.click(screen.getByText('system.user.form.createAndGrantUser'));
    await waitFor(() => {
      expect(addRole).toHaveBeenCalled();
      expect(onRefreshRoleTree).toHaveBeenCalled();
      expect(onRoleChange).toHaveBeenCalledWith([12, 99]);
    });
    expect(invalidateAppMenus).toHaveBeenCalled();
  });
});
