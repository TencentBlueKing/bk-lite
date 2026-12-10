// @vitest-environment jsdom

import { act, renderHook } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const addRole = vi.hoisted(() => vi.fn());
const setRoleMenus = vi.hoisted(() => vi.fn());
const deleteRole = vi.hoisted(() => vi.fn());
const getRoles = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const getAllMenus = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const updateRole = vi.hoisted(() => vi.fn());
const getRoleMenus = vi.hoisted(() => vi.fn());

vi.mock('antd', () => ({
  message: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  },
}));

vi.mock('@/context/permissions', () => ({
  invalidateAppMenus: vi.fn(),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getRoles,
    getAllMenus,
    addRole,
    updateRole,
    deleteRole,
    setRoleMenus,
    getRoleMenus,
  }),
}));

import { copyRoleWithMenus, roleDetailTabKeys, useRoleList } from '../useRolePageData';

beforeAll(() => {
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

beforeEach(() => {
  vi.clearAllMocks();
  getRoles.mockResolvedValue([]);
  getAllMenus.mockResolvedValue([]);
});

describe('roleDetailTabKeys', () => {
  it('starts with permissions for a normal role', () => {
    expect(roleDetailTabKeys('operator')).toEqual([
      'permissions',
      'users',
      'organizations',
    ]);
  });

  it('keeps permissions for admin', () => {
    expect(roleDetailTabKeys('admin')).toEqual(['permissions', 'users', 'organizations']);
  });

  it('shows a read-only permissions tab for module builtin roles', () => {
    expect(roleDetailTabKeys('module_admin')).toEqual(['permissions', 'users']);
    expect(roleDetailTabKeys('module_auditor')).toEqual(['permissions', 'users']);
  });
});

describe('copyRoleWithMenus', () => {
  const sourceMenus = ['asset-view', 'asset-edit'];

  it('creates the role then writes the source menu names', async () => {
    addRole.mockResolvedValue({ id: 9, name: 'copy-of-ops' });
    setRoleMenus.mockResolvedValue(undefined);

    const result = await copyRoleWithMenus({
      clientId: 'cmdb',
      name: 'copy-of-ops',
      description: 'from ops',
      menus: sourceMenus,
      addRole,
      setRoleMenus,
    });

    expect(addRole).toHaveBeenCalledWith({
      client_id: 'cmdb',
      name: 'copy-of-ops',
      description: 'from ops',
    });
    expect(setRoleMenus).toHaveBeenCalledWith({
      role_id: 9,
      role_name: 'copy-of-ops',
      menus: sourceMenus,
    });
    expect(addRole.mock.invocationCallOrder[0]).toBeLessThan(
      setRoleMenus.mock.invocationCallOrder[0],
    );
    expect(result.menusSaved).toBe(true);
  });

  it('keeps the created role when menu write fails', async () => {
    addRole.mockResolvedValue({ id: 9, name: 'copy-of-ops' });
    setRoleMenus.mockRejectedValue(new Error('menus failed'));

    const result = await copyRoleWithMenus({
      clientId: 'cmdb',
      name: 'copy-of-ops',
      description: '',
      menus: sourceMenus,
      addRole,
      setRoleMenus,
    });

    expect(result.created).toEqual({ id: 9, name: 'copy-of-ops' });
    expect(result.menusSaved).toBe(false);
  });
});

describe('useRoleList clientId', () => {
  it('loads roles for the selected clientId and reloads when it changes', async () => {
    getRoles
      .mockResolvedValueOnce([{ id: 1, name: 'cmdb-admin' }])
      .mockResolvedValueOnce([{ id: 2, name: 'monitor-admin' }]);
    getAllMenus
      .mockResolvedValueOnce([{ name: 'cmdb-menu' }])
      .mockResolvedValueOnce([{ name: 'monitor-menu' }]);

    const { result, rerender } = renderHook(
      ({ clientId }: { clientId: string }) => useRoleList({ clientId, t: (key) => key }),
      { initialProps: { clientId: 'cmdb' } },
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(getRoles).toHaveBeenCalledWith({ client_id: 'cmdb' });
    expect(getAllMenus).toHaveBeenCalledWith({ params: { client_id: 'cmdb' } });
    expect(result.current.selectedRole).toEqual({ id: 1, name: 'cmdb-admin' });

    rerender({ clientId: 'monitor' });
    await act(async () => {
      await Promise.resolve();
    });

    expect(getRoles).toHaveBeenLastCalledWith({ client_id: 'monitor' });
    expect(getAllMenus).toHaveBeenLastCalledWith({ params: { client_id: 'monitor' } });
    expect(result.current.selectedRole).toEqual({ id: 2, name: 'monitor-admin' });
  });
});

describe('useRoleList update', () => {
  it('refreshes the open role after its description is saved', async () => {
    getRoles
      .mockResolvedValueOnce([{ id: 7, name: 'CSCS', description: '' }])
      .mockResolvedValueOnce([{ id: 7, name: 'CSCS', description: '值班说明' }]);
    updateRole.mockResolvedValue(undefined);

    const { result } = renderHook(() => useRoleList({ clientId: 'monitor', t: (key) => key }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.selectedRole).toEqual({ id: 7, name: 'CSCS', description: '' });

    await act(async () => {
      await result.current.handleUpdateRole(7, 'CSCS', '值班说明');
    });

    expect(updateRole).toHaveBeenCalledWith({
      role_id: 7,
      role_name: 'CSCS',
      description: '值班说明',
    });
    expect(result.current.selectedRole).toEqual({ id: 7, name: 'CSCS', description: '值班说明' });
  });
});

describe('useRoleList copy confirm', () => {
  const sourceMenus = ['asset-view', 'asset-edit'];

  it('calls create then set menus with the source menu names', async () => {
    addRole.mockResolvedValue({ id: 9, name: 'copy-of-ops' });
    setRoleMenus.mockResolvedValue(undefined);
    deleteRole.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useRoleList({ clientId: 'cmdb', t: (key) => key }),
    );

    await act(async () => {
      await result.current.handleCopyRole('copy-of-ops', 'from ops', sourceMenus);
    });

    expect(addRole).toHaveBeenCalledWith({
      client_id: 'cmdb',
      name: 'copy-of-ops',
      description: 'from ops',
    });
    expect(setRoleMenus).toHaveBeenCalledWith({
      role_id: 9,
      role_name: 'copy-of-ops',
      menus: sourceMenus,
    });
    expect(addRole.mock.invocationCallOrder[0]).toBeLessThan(
      setRoleMenus.mock.invocationCallOrder[0],
    );
    expect(deleteRole).not.toHaveBeenCalled();
  });

  it('does not delete when the menu write fails', async () => {
    addRole.mockResolvedValue({ id: 9, name: 'copy-of-ops' });
    setRoleMenus.mockRejectedValue(new Error('menus failed'));
    deleteRole.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useRoleList({ clientId: 'cmdb', t: (key) => key }),
    );

    await act(async () => {
      await result.current.handleCopyRole('copy-of-ops', '', sourceMenus);
    });

    expect(addRole).toHaveBeenCalledTimes(1);
    expect(setRoleMenus).toHaveBeenCalledTimes(1);
    expect(deleteRole).not.toHaveBeenCalled();
  });
});
