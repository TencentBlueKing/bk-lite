import React from 'react';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserBatchEditDrawer from '../UserBatchEditDrawer';

const batchUpdateUsers = vi.hoisted(() => vi.fn());
const getRoleList = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const batchGetGroupDetailWithRoles = vi.hoisted(() => vi.fn().mockResolvedValue([]));
const messageSuccess = vi.hoisted(() => vi.fn());
const messageError = vi.hoisted(() => vi.fn());

vi.mock('antd', async (importOriginal) => {
  const actual = await importOriginal<typeof import('antd')>();
  return {
    ...actual,
    message: {
      ...actual.message,
      success: messageSuccess,
      error: messageError,
    },
  };
});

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
  {
    key: '21',
    username: 'bob',
    email: 'bob@example.com',
    display_name: 'Bob',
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
  messageSuccess.mockClear();
  messageError.mockClear();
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
        onRemoveUser={vi.fn()}
      />,
    );

    expect(screen.getByTestId('batch-edit-org-tab')).toBeTruthy();
    await user.click(screen.getByRole('tab', { name: 'system.user.form.tabRolePermissions' }));
    expect(screen.getByTestId('batch-edit-role-tab')).toBeTruthy();
    await user.click(screen.getByRole('tab', { name: 'system.user.form.tabInstancePermissions' }));
    expect(screen.getByTestId('batch-edit-instance-tab')).toBeTruthy();
  });

  it('lists every selected user, including users from other pages', () => {
    render(
      <UserBatchEditDrawer
        open
        userIds={['1', '21']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={vi.fn()}
        onSuccess={vi.fn()}
        onRemoveUser={vi.fn()}
      />,
    );

    expect(screen.getByTestId('batch-edit-selected-users').textContent).toContain('system.user.batchEdit.selectedUsers:2');
    expect(screen.queryByText('alice')).toBeNull();
    expect(screen.queryByText('bob')).toBeNull();
  });

  it('opens the selected user list from view', async () => {
    const user = userEvent.setup();
    render(
      <UserBatchEditDrawer
        open
        userIds={['1', '21']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={vi.fn()}
        onSuccess={vi.fn()}
        onRemoveUser={vi.fn()}
      />,
    );

    await user.click(screen.getByTestId('batch-edit-view-selected-users'));
    const dialog = screen.getByTestId('batch-edit-selected-users-dialog');
    expect(within(dialog).getAllByText('system.user.table.username').length).toBeGreaterThan(0);
    expect(within(dialog).getAllByText('system.user.table.lastName').length).toBeGreaterThan(0);
    expect(within(dialog).getAllByText('system.permission.actions').length).toBeGreaterThan(0);
    expect(within(dialog).getByText('alice')).toBeTruthy();
    expect(within(dialog).getByText('Alice')).toBeTruthy();
    expect(within(dialog).getByText('bob')).toBeTruthy();
    expect(within(dialog).getByText('Bob')).toBeTruthy();
    expect(screen.getByTestId('batch-edit-selected-users-cancel')).toBeTruthy();
  });

  it('removes a user from the current batch selection', async () => {
    const user = userEvent.setup();
    const onRemoveUser = vi.fn();
    render(
      <UserBatchEditDrawer
        open
        userIds={['1', '21']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={vi.fn()}
        onSuccess={vi.fn()}
        onRemoveUser={onRemoveUser}
      />,
    );

    await user.click(screen.getByTestId('batch-edit-view-selected-users'));
    const aliceRow = screen.getByText('alice').closest('tr');
    expect(aliceRow).toBeTruthy();
    await user.click(within(aliceRow as HTMLElement).getByRole('button', { name: 'system.user.batchEdit.removeUser' }));
    expect(onRemoveUser).toHaveBeenCalledWith('1');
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
        onRemoveUser={vi.fn()}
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
        onRemoveUser={vi.fn()}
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

  it('shows a success message and closes without a result dialog', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onSuccess = vi.fn();
    batchUpdateUsers.mockResolvedValue({
      total: 1,
      success_ids: [1],
      failed: [],
      conflicts: [],
      pending_user_ids: [],
      overwrite_required: false,
    });

    render(
      <UserBatchEditDrawer
        open
        userIds={['1']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={onClose}
        onSuccess={onSuccess}
        onRemoveUser={vi.fn()}
      />,
    );

    await user.click(screen.getByText('select-org'));
    expect(await screen.findByText('selected-orgs:10')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(onSuccess).toHaveBeenCalledTimes(1);
      expect(onClose).toHaveBeenCalledTimes(1);
    });
    expect(screen.queryByTestId('batch-edit-result')).toBeNull();
    expect(screen.queryByText('system.user.batchEdit.resultTitle')).toBeNull();
    expect(messageSuccess).toHaveBeenCalledWith('common.updateSuccess');
  });

  it('shows username and translated hard-fail reasons without closing the drawer', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onSuccess = vi.fn();
    batchUpdateUsers.mockResolvedValue({
      total: 2,
      success_ids: [1],
      failed: [{ id: 21, username: 'bob', reason: 'no_permission' }],
      conflicts: [],
      pending_user_ids: [],
      overwrite_required: false,
    });

    render(
      <UserBatchEditDrawer
        open
        userIds={['1', '21']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={onClose}
        onSuccess={onSuccess}
        onRemoveUser={vi.fn()}
      />,
    );

    await user.click(screen.getByText('select-org'));
    expect(await screen.findByText('selected-orgs:10')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(messageError).toHaveBeenCalledWith(
        'system.user.batchEdit.resultSummary:1,1,2 system.user.batchEdit.failedItem:bob,21,system.user.batchEdit.failedReasons.noPermission',
      );
    });
    expect(onSuccess).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByTestId('batch-edit-selected-users').textContent).toContain('system.user.batchEdit.selectedUsers:2');
    expect(screen.queryByTestId('batch-edit-result')).toBeNull();
  });

  it('lists same-batch hard fails in the conflict dialog', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onSuccess = vi.fn();
    batchUpdateUsers.mockResolvedValue({
      total: 2,
      success_ids: [],
      failed: [{ id: 21, username: 'bob', reason: 'grant_scope_insufficient' }],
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
        userIds={['1', '21']}
        selectedUsers={selectedUsers}
        treeData={[{ key: '10', title: 'Org A' }]}
        onClose={onClose}
        onSuccess={onSuccess}
        onRemoveUser={vi.fn()}
      />,
    );

    await user.click(screen.getByText('select-org'));
    expect(await screen.findByText('selected-orgs:10')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(screen.getByTestId('batch-edit-conflict-dialog')).toBeTruthy();
    });
    expect(screen.getByText('system.user.batchEdit.conflictItem:alice,cmdb,old-rule,new-rule')).toBeTruthy();
    expect(screen.getByTestId('batch-edit-conflict-failed').textContent).toContain(
      'system.user.batchEdit.failedItem:bob,21,system.user.batchEdit.failedReasons.grantScopeInsufficient',
    );
    expect(onSuccess).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });
});
