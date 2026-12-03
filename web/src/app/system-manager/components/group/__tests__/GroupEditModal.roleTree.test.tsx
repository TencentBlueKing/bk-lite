// @vitest-environment jsdom

import React, { useEffect, useRef } from 'react';
import { render, waitFor } from '@testing-library/react';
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

vi.mock('@/components/operate-modal', () => ({
  default: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

vi.mock('@/app/system-manager/components/user/roleTransfer', () => ({
  default: () => <div />,
}));

import GroupEditModal, { type GroupModalRef } from '../GroupEditModal';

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
});
