import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserBatchEditDrawer from '../UserBatchEditDrawer';

const batchUpdateUsers = vi.hoisted(() => vi.fn());
const getRoleList = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const batchGetGroupDetailWithRoles = vi.hoisted(() => vi.fn().mockResolvedValue([]));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, _fallback?: string, values?: Record<string, string>) => {
      if (!values) {
        return key;
      }
      return `${key}:${Object.values(values).join(',')}`;
    },
  }),
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({ hasPermission: () => true }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ isSuperUser: true }),
}));

vi.mock('@/app/system-manager/api/user/index', () => ({
  useUserApi: () => ({
    getRoleList,
    batchUpdateUsers,
  }),
}));

vi.mock('@/app/system-manager/api/group/index', () => ({
  useGroupApi: () => ({
    batchGetGroupDetailWithRoles,
  }),
}));

vi.mock('@/app/system-manager/components/user/roleTransfer', () => ({
  default: ({
    onChange,
    selectedKeys,
  }: {
    onChange: (keys: React.Key[]) => void;
    selectedKeys: React.Key[];
  }) => (
    <div>
      <button type="button" onClick={() => onChange(['10'])}>select-org</button>
      <div>selected-orgs:{selectedKeys.join(',')}</div>
    </div>
  ),
}));

vi.mock('@/app/system-manager/components/user/userRolePermissionTab', () => ({
  default: () => <div>role-tab</div>,
}));

vi.mock('@/app/system-manager/components/user/userInstancePermissionTab', () => ({
  default: ({ selectedGroups }: { selectedGroups: React.Key[] }) => (
    <div>instance-orgs:{selectedGroups.join(',')}</div>
  ),
}));

vi.mock('@/components/compact-empty-state', () => ({
  default: () => <div>empty</div>,
}));

const selectedUsers = [
  {
    key: '1',
    username: 'alice',
    email: 'alice@example.com',
    display_name: 'Alice',
    roles: [],
    groups: [],
    sync_source: null,
  },
];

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

afterEach(() => {
  cleanup();
  batchUpdateUsers.mockClear();
});

describe('UserBatchEditDrawer', () => {
  it('shows organization, role, and instance tabs', async () => {
    const user = userEvent.setup();
    render(
      <UserBatchEditDrawer
        open
        userIds={['1']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    expect(screen.getByTestId('batch-edit-org-tab')).toBeTruthy();
    await user.click(screen.getByRole('tab', { name: 'system.user.form.tabRolePermissions' }));
    expect(screen.getByTestId('batch-edit-role-tab')).toBeTruthy();
    await user.click(screen.getByRole('tab', { name: 'system.user.form.tabInstancePermissions' }));
    expect(screen.getByTestId('batch-edit-instance-tab')).toBeTruthy();
  });

  it('uses organizations selected in this batch on the instance tab', async () => {
    const user = userEvent.setup();
    render(
      <UserBatchEditDrawer
        open
        userIds={['1']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    await user.click(screen.getByText('select-org'));
    await user.click(screen.getByRole('tab', { name: 'system.user.form.tabInstancePermissions' }));
    expect(screen.getByText('instance-orgs:10')).toBeTruthy();
  });

  it('asks to overwrite or abort when submit returns conflicts', async () => {
    const user = userEvent.setup();
    batchUpdateUsers.mockResolvedValue({
      total: 1,
      success_ids: [],
      failed: [],
      conflicts: [{
        user_id: 1,
        username: 'alice',
        group_id: 10,
        app: 'cmdb',
        current_rule_id: 1,
        current_rule_name: 'old-rule',
        submitted_rule_id: 2,
        submitted_rule_name: 'new-rule',
      }],
      pending_user_ids: [1],
      overwrite_required: true,
    });

    render(
      <UserBatchEditDrawer
        open
        userIds={['1']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    await user.click(screen.getByText('select-org'));
    expect(await screen.findByText('selected-orgs:10')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(batchUpdateUsers).toHaveBeenCalledWith({
        user_ids: ['1'],
        group_ids: ['10'],
        role_ids: [],
        rule_ids: [],
        overwrite_conflicts: false,
      });
    });
    await waitFor(() => {
      expect(screen.getByTestId('batch-edit-conflict-dialog')).toBeTruthy();
    });
    expect(screen.getByTestId('batch-edit-overwrite')).toBeTruthy();
    expect(screen.getByTestId('batch-edit-abort')).toBeTruthy();
    expect(screen.getByText('system.user.batchEdit.conflictItem:alice,cmdb,old-rule,new-rule')).toBeTruthy();

    await user.click(screen.getByTestId('batch-edit-abort'));
    expect(batchUpdateUsers).toHaveBeenCalledTimes(1);
  });
});
