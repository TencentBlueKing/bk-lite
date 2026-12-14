import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

const handleGroupChange = vi.hoisted(() => vi.fn());

const modalState = {
  formRef: { current: null },
  visible: true,
  loading: false,
  roleLoading: false,
  isSubmitting: false,
  type: 'edit' as const,
  roleTreeData: [],
  selectedGroups: ['10', '20'] as React.Key[],
  selectedRoles: [],
  personalRoleIds: [],
  ruleAssignments: {},
  organizationRoleIds: [],
  organizationRoleSourceMap: {},
  userKind: 'normal' as const,
  isSyncedUser: true,
  currentUserId: '1',
  showModal: vi.fn(),
  handleCancel: vi.fn(),
  handleConfirm: vi.fn(),
  handleGroupChange,
  handleRoleChange: vi.fn(),
  handleUserKindChange: vi.fn(),
  handleReplaceApp: vi.fn(),
  handleRemoveApp: vi.fn(),
  handleApplyOrgRules: vi.fn(),
  refreshRoleTree: vi.fn(),
  ensureRoleTabData: vi.fn(),
  canEditPlatformIdentities: false,
  sensitiveBehavior: {
    fieldsState: {},
    initField: vi.fn(),
    isAnyFieldEditing: () => false,
    cleanPayload: (payload: unknown) => payload,
  },
};

vi.mock('@/app/system-manager/hooks/useUserModalData', () => ({
  useUserModalData: () => modalState,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/utils/request', () => ({
  default: () => ({
    get: vi.fn().mockResolvedValue([]),
  }),
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({
    hasPermission: () => true,
  }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] }),
}));

vi.mock('@/context/menus', () => ({
  useMenus: () => ({ configMenus: [] }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getRoleMenus: vi.fn().mockResolvedValue([]),
    getAllMenus: vi.fn().mockResolvedValue([]),
    addRole: vi.fn(),
    setRoleMenus: vi.fn(),
    getGroupDataRule: vi.fn().mockResolvedValue([]),
    addGroupDataRule: vi.fn(),
    getAppModules: vi.fn().mockResolvedValue([]),
  }),
}));

vi.mock('@/app/system-manager/components/user/roleTransfer', () => ({
  default: ({
    disabled,
    onChange,
    targetContent,
    treeData,
  }: {
    disabled?: boolean;
    onChange: (keys: React.Key[]) => void;
    targetContent?: React.ReactNode;
    treeData?: Array<{ key: React.Key; disabled?: boolean; children?: Array<{ key: React.Key; disabled?: boolean; children?: never[] }> }>;
  }) => {
    const disabledKeys: string[] = [];
    const walk = (nodes: typeof treeData = []) => {
      nodes?.forEach((node) => {
        if (node.disabled) {
          disabledKeys.push(String(node.key));
        }
        walk(node.children);
      });
    };
    walk(treeData);
    return (
      <div>
        <div data-testid="org-transfer-disabled">{String(Boolean(disabled))}</div>
        <div data-testid="disabled-org-keys">{disabledKeys.join(',')}</div>
        <button type="button" onClick={() => onChange(['20'])}>
          drop-source
        </button>
        <button type="button" onClick={() => onChange(['10', '20', '30'])}>
          add-other-source
        </button>
        {targetContent}
      </div>
    );
  },
}));

import UserModal from '../userModal';

const treeData = [
  { key: '10', title: '广州分公司', syncSource: 7, children: [] },
  { key: '20', title: '生产值班组', syncSource: null, children: [] },
  { key: '30', title: '其他部门', syncSource: 7, children: [] },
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

describe('synced user organization tab', () => {
  afterEach(() => {
    cleanup();
    handleGroupChange.mockClear();
  });

  it('keeps source organizations selected and shows the access warning', async () => {
    render(<UserModal onSuccess={vi.fn()} treeData={treeData} />);
    await userEvent.click(screen.getByText('system.user.form.tabOrganizations'));

    expect(screen.getByTestId('org-transfer-disabled').textContent).toBe('false');
    expect(screen.getByTestId('disabled-org-keys').textContent).toBe('10');
    expect(screen.getByTestId('synced-user-org-access-warning').textContent).toBe(
      'system.user.form.appendedOrgAccessWarning',
    );
    expect(screen.getByTestId('user-joined-orgs').textContent).toContain('system.user.detail.normalGroup');
    expect(screen.getByTestId('user-joined-orgs').textContent).toContain('system.user.detail.syncedGroup');

    await userEvent.click(screen.getByRole('button', { name: 'drop-source' }));
    expect(handleGroupChange).toHaveBeenCalledWith(['10', '20']);

    await userEvent.click(screen.getByRole('button', { name: 'add-other-source' }));
    expect(handleGroupChange).toHaveBeenLastCalledWith(['10', '20']);
  });
});
