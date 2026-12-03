// @vitest-environment jsdom

import { act, renderHook } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';

const getRoleList = vi.hoisted(() => vi.fn().mockResolvedValue([]));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ isSuperUser: true, loading: false }),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/app/system-manager/api/user/index', () => ({
  useUserApi: () => ({
    addUser: vi.fn(),
    editUser: vi.fn(),
    getUserDetail: vi.fn(),
    getRoleList,
  }),
}));

vi.mock('@/app/system-manager/api/group/index', () => ({
  useGroupApi: () => ({ batchGetGroupDetailWithRoles: vi.fn() }),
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

describe('user role tree', () => {
  it('does not ask for console roles when the modal opens', async () => {
    const { result } = renderHook(() => useUserModalData());

    await act(async () => {
      result.current.showModal({ type: 'add' });
    });

    expect(getRoleList).toHaveBeenCalledWith({
      client_list: [{ id: 1, name: 'cmdb' }],
    });
  });
});
