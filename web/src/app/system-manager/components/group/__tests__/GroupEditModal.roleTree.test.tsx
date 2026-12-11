// @vitest-environment jsdom

import React, { useEffect, useRef } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeAll, describe, expect, it, vi } from 'vitest';

const fetchRoleListAction = vi.fn().mockResolvedValue([]);

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] }),
}));

vi.mock('@/app/system-manager/api/group', () => ({
  useGroupApi: () => ({
    updateGroup: vi.fn(),
    getGroupDetailWithRoles: vi.fn(),
  }),
}));

vi.mock('@/app/system-manager/api/user', () => ({
  useUserApi: () => ({ getRoleList: vi.fn() }),
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({ hasPermission: () => true }),
}));

vi.mock('@/context/menus', () => ({
  useMenus: () => ({ configMenus: [] }),
}));

vi.mock('@/context/permissions', () => ({
  invalidateAppMenus: vi.fn(),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getRoleMenus: vi.fn().mockResolvedValue([]),
    getAllMenus: vi.fn().mockResolvedValue([]),
    getRoles: vi.fn().mockResolvedValue([]),
    addRole: vi.fn(),
    updateRole: vi.fn(),
    setRoleMenus: vi.fn(),
  }),
}));

import GroupEditModal, { type GroupModalRef } from '../GroupEditModal';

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

describe('organization role tree', () => {
  it('does not ask for console roles', async () => {
    const Host = () => {
      const ref = useRef<GroupModalRef>(null);
      useEffect(() => {
        ref.current?.showModal({ type: 'edit', groupId: 1, groupName: 'org' });
      }, []);
      return (
        <GroupEditModal
          ref={ref}
          onSuccess={() => undefined}
          clientDataOverride={[{ name: 'cmdb' }, { name: 'ops-console' }]}
          fetchRoleListAction={fetchRoleListAction}
          fetchGroupDetailWithRolesAction={async () => ({
            own_role_ids: [],
            inherited_role_ids: [],
            inherited_role_source_map: {},
          })}
        />
      );
    };

    render(<Host />);

    await waitFor(() => {
      expect(fetchRoleListAction).toHaveBeenCalledWith({
        client_list: [{ name: 'cmdb' }],
      });
    });
  });

  it('keeps child inherit and inherited roles when saving a locked name', async () => {
    const updateGroupAction = vi.fn().mockResolvedValue({ success: true });
    const user = userEvent.setup();
    const Host = () => {
      const ref = useRef<GroupModalRef>(null);
      useEffect(() => {
        ref.current?.showModal({
          type: 'edit',
          groupId: 11,
          groupName: '运维部',
          canRename: false,
          parentPath: '集团总部 / 广州分公司',
          isVirtual: false,
          syncSource: 4,
        });
      }, []);
      return (
        <GroupEditModal
          ref={ref}
          onSuccess={() => undefined}
          clientDataOverride={[{ name: 'cmdb' }]}
          fetchRoleListAction={async () => ([
            {
              id: 102,
              name: 'cmdb',
              display_name: 'CMDB',
              is_build_in: true,
              children: [
                { id: 2001, name: '资产操作员' },
                { id: 2002, name: '资产查看员' },
              ],
            },
          ])}
          fetchGroupDetailWithRolesAction={async () => ({
            allow_inherit_roles: true,
            own_role_ids: [2002],
            inherited_role_ids: [2001],
            inherited_role_source_map: { '2001': '广州分公司' },
          })}
          updateGroupAction={updateGroupAction}
        />
      );
    };

    render(<Host />);

    const nameInput = await screen.findByDisplayValue('运维部') as HTMLInputElement;
    expect(nameInput.disabled).toBe(true);
    expect(screen.getByText('集团总部 / 广州分公司')).toBeTruthy();
    expect(screen.getByText('system.user.detail.syncedGroup')).toBeTruthy();

    const inheritBox = await screen.findByRole('checkbox', { name: 'system.group.allowInheritRoles' });
    await waitFor(() => {
      expect((inheritBox as HTMLInputElement).checked).toBe(true);
    });

    const inherited = document.body.querySelector('[data-role-source="inherited"] input') as HTMLInputElement | null;
    expect(inherited?.disabled).toBe(true);
    expect(inherited?.checked).toBe(true);
    expect(screen.getByText('system.user.form.previewSelectedRolePermissions')).toBeTruthy();
    expect(screen.getAllByTestId('create-app-role').length).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(updateGroupAction).toHaveBeenCalledWith({
        group_id: 11,
        group_name: '运维部',
        role_ids: [2002],
        allow_inherit_roles: true,
      });
    });
  });
});
