// @vitest-environment jsdom

import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const getRoleList = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const getUserDetail = vi.hoisted(() => vi.fn());
const editUser = vi.hoisted(() => vi.fn().mockResolvedValue(undefined));
const batchGetGroupDetailWithRoles = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const messageError = vi.hoisted(() => vi.fn());

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ isSuperUser: true, loading: false }),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('antd', async (importOriginal) => {
  const actual = await importOriginal<typeof import('antd')>();
  return {
    ...actual,
    message: {
      ...actual.message,
      error: messageError,
      success: vi.fn(),
    },
  };
});

vi.mock('@/app/system-manager/api/user/index', () => ({
  useUserApi: () => ({
    addUser: vi.fn(),
    editUser,
    getUserDetail,
    getRoleList,
  }),
}));

vi.mock('@/app/system-manager/api/group/index', () => ({
  useGroupApi: () => ({ batchGetGroupDetailWithRoles }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({
    clientData: [
      { id: 1, name: 'cmdb' },
      { id: 2, name: 'ops-console' },
    ],
  }),
}));

import { useUserModalData } from '../useUserModalData';

const groupTree = [{ title: 'Default', value: 1, key: 1, children: [] }];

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
  getRoleList.mockResolvedValue([]);
  editUser.mockResolvedValue(undefined);
  batchGetGroupDetailWithRoles.mockResolvedValue([]);
  getUserDetail.mockResolvedValue({
    username: 'testusername',
    email: 'a@b.com',
    display_name: '测试用户',
    is_superuser: false,
    groups: [{ id: 1 }],
    roles: [],
  });
});

describe('user role tree', () => {
  it('does not ask for console roles when the modal opens', async () => {
    const { result } = renderHook(() => useUserModalData());

    await act(async () => {
      result.current.showModal({ type: 'add' });
    });

    expect(getRoleList).not.toHaveBeenCalled();

    await act(async () => {
      await result.current.ensureRoleTabData();
    });

    expect(getRoleList).toHaveBeenCalledWith({
      client_list: [{ id: 1, name: 'cmdb' }],
    });
  });

  it('saves an edit without opening the role tab when the user only has org roles', async () => {
    batchGetGroupDetailWithRoles.mockResolvedValue([
      { group_name: 'Default', own_role_ids: [42], inherited_role_ids: [] },
    ]);
    const { result } = renderHook(() => useUserModalData());

    await act(async () => {
      result.current.showModal({
        type: 'edit',
        userId: '9',
        groupTreeData: groupTree,
      });
    });
    await waitFor(() => {
      expect(result.current.loading).toBe(false);
      expect(result.current.selectedGroups).toEqual([1]);
    });

    expect(result.current.selectedRoles).toEqual([]);
    expect(getRoleList).not.toHaveBeenCalled();

    await act(async () => {
      await result.current.handleConfirm(vi.fn());
    });

    expect(messageError).not.toHaveBeenCalledWith('system.user.form.roleSelectionRequired');
    expect(getRoleList).not.toHaveBeenCalled();
    expect(batchGetGroupDetailWithRoles).toHaveBeenCalled();
    expect(editUser).toHaveBeenCalled();
  });

  it('still requires a role on edit when the user has neither personal nor org roles', async () => {
    const { result } = renderHook(() => useUserModalData());

    await act(async () => {
      result.current.showModal({
        type: 'edit',
        userId: '9',
        groupTreeData: groupTree,
      });
    });
    await waitFor(() => {
      expect(result.current.loading).toBe(false);
      expect(result.current.selectedGroups).toEqual([1]);
    });

    await act(async () => {
      await result.current.handleConfirm(vi.fn());
    });

    expect(editUser).not.toHaveBeenCalled();
    expect(messageError).toHaveBeenCalledWith('system.user.form.roleSelectionRequired');
    expect(getRoleList).not.toHaveBeenCalled();
  });

  it('still requires a role when a synced user has neither personal nor org roles', async () => {
    getUserDetail.mockResolvedValue({
      username: 'synced-with-email',
      email: 'synced@example.com',
      display_name: '同步用户',
      is_superuser: false,
      sync_source: 3,
      groups: [{ id: 1 }],
      roles: [],
    });
    const { result } = renderHook(() => useUserModalData());

    await act(async () => {
      result.current.showModal({
        type: 'edit',
        userId: '9',
        groupTreeData: groupTree,
      });
    });
    await waitFor(() => {
      expect(result.current.isSyncedUser).toBe(true);
    });
    result.current.formRef.current = {
      validateFields: async () => ({
        username: 'synced-with-email',
        lastName: '同步用户',
        email: 'synced@example.com',
        zoneinfo: 'Asia/Shanghai',
        locale: 'zh-Hans',
      }),
      setFieldsValue: () => undefined,
    } as never;

    const onMissingRole = vi.fn();
    await act(async () => {
      await result.current.handleConfirm(vi.fn(), { onMissingRole });
    });

    expect(editUser).not.toHaveBeenCalled();
    expect(onMissingRole).toHaveBeenCalled();
    expect(messageError).toHaveBeenCalledWith('system.user.form.roleSelectionRequired');
  });
});
