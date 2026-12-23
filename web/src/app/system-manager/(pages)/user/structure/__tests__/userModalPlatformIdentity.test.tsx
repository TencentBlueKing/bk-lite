import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

const getGroupDataRule = vi.hoisted(() => vi.fn().mockResolvedValue([]));

const modalState = {
  formRef: { current: null },
  visible: true,
  loading: false,
  roleLoading: false,
  isSubmitting: false,
  type: 'edit' as const,
  roleTreeData: [],
  selectedGroups: [],
  selectedRoles: [],
  personalRoleIds: [],
  ruleAssignments: {},
  organizationRoleIds: [],
  organizationRoleSourceMap: {},
  userKind: 'normal' as const,
  isSyncedUser: false,
  currentUserId: '1',
  showModal: vi.fn(),
  handleCancel: vi.fn(),
  handleConfirm: vi.fn(),
  handleGroupChange: vi.fn(),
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

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ groups: [] }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] }),
}));

vi.mock('@/context/menus', () => ({
  useMenus: () => ({ configMenus: [] }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getRoleMenus: vi.fn().mockResolvedValue(['asset-View']),
    getAllMenus: vi.fn().mockResolvedValue([{ name: 'asset', operation: ['View', 'Add'] }]),
    addRole: vi.fn().mockResolvedValue({ id: 99, name: 'new-role' }),
    setRoleMenus: vi.fn().mockResolvedValue(undefined),
    getGroupDataRule,
    addGroupDataRule: vi.fn(),
    getAppModules: vi.fn().mockResolvedValue([]),
  }),
}));

vi.mock('@/app/system-manager/components/user/roleTransfer', () => ({
  default: ({ targetContent }: { targetContent?: React.ReactNode }) => (
    <div data-testid="role-transfer">{targetContent}</div>
  ),
}));

import UserModal from '../userModal';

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

async function openRoleTab() {
  await userEvent.click(screen.getByText('system.user.form.tabRolePermissions'));
}

describe('UserModal platform identity radios', () => {
  afterEach(() => {
    cleanup();
    modalState.canEditPlatformIdentities = false;
    modalState.userKind = 'normal';
    modalState.roleTreeData = [];
    modalState.organizationRoleIds = [];
    modalState.personalRoleIds = [];
    modalState.selectedGroups = [];
    modalState.ruleAssignments = {};
    getGroupDataRule.mockClear();
  });

  it('does not load instance rules until the instance tab is opened', async () => {
    modalState.ruleAssignments = { g1: { cmdb: [17] } };
    modalState.selectedGroups = ['g1'];
    render(<UserModal onSuccess={vi.fn()} treeData={[{ key: 'g1', title: 'Guest', children: [] }]} />);
    expect(getGroupDataRule).not.toHaveBeenCalled();
    await userEvent.click(screen.getByText('system.user.form.tabInstancePermissions'));
    await waitFor(() => {
      expect(getGroupDataRule).toHaveBeenCalledTimes(1);
    });
  });

  it('uses an 850 drawer and groups basic fields into two sections', () => {
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    const wrapper = document.querySelector('.ant-drawer-content-wrapper') as HTMLElement | null;
    expect(wrapper?.style.width).toBe('850px');
    expect(screen.getByText('system.user.detail.basic')).not.toBeNull();
    expect(screen.getByText('system.user.detail.employment')).not.toBeNull();
  });

  it('puts joined organizations in the transfer target pane', async () => {
    modalState.selectedGroups = ['g1'];
    render(<UserModal onSuccess={vi.fn()} treeData={[{ key: 'g1', title: 'Guest', children: [] }]} />);
    await userEvent.click(screen.getByText('system.user.form.tabOrganizations'));
    expect(screen.getByTestId('user-joined-orgs').textContent).toContain('Guest');
    expect(screen.getByTestId('user-joined-orgs').textContent).toContain('system.user.form.assignInstancePermissions');
  });

  it('keeps a deep joined path on one line with a tooltip', async () => {
    modalState.selectedGroups = ['leaf'];
    render(<UserModal onSuccess={vi.fn()} treeData={[{
      key: 'root',
      title: 'org-scope-load-root',
      children: [{
        key: 'd2',
        title: 'org-scope-load-d2',
        children: [{
          key: 'd3',
          title: 'org-scope-load-d3',
          children: [{ key: 'leaf', title: 'org-scope-load-leaf', children: [] }],
        }],
      }],
    }]} />);
    await userEvent.click(screen.getByText('system.user.form.tabOrganizations'));
    const pane = screen.getByTestId('user-joined-orgs');
    expect(pane.textContent).toContain('org-scope-load-root / org-scope-load-d2 / org-scope-load-d3 / org-scope-load-leaf');
    const path = pane.querySelector('.truncate');
    expect(path).not.toBeNull();
    expect(path?.nextElementSibling?.className).toContain('whitespace-nowrap');
  });

  it('hides superuser and auditor radios for ordinary operators', async () => {
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    await openRoleTab();
    expect(screen.queryByText('system.user.form.superuser')).toBeNull();
    expect(screen.queryByText('system.user.form.auditor')).toBeNull();
    expect(screen.queryByText('system.user.form.normalUser')).toBeNull();
  });

  it('shows the three identity radios for platform superusers', async () => {
    modalState.canEditPlatformIdentities = true;
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    await openRoleTab();
    expect(screen.queryByText('system.user.form.superuser')).not.toBeNull();
    expect(screen.queryByText('system.user.form.auditor')).not.toBeNull();
    expect(screen.queryByText('system.user.form.normalUser')).not.toBeNull();
  });

  it('renders roles as per-app chips and opens an in-page panel from the role name', async () => {
    modalState.roleTreeData = [
      {
        key: 'cmdb',
        title: 'CMDB',
        children: [{ key: 11, title: 'viewer' }],
      },
    ];
    modalState.organizationRoleIds = [11];
    modalState.organizationRoleSourceMap = { 11: 'Default' };
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    await openRoleTab();
    expect(screen.getByText('CMDB')).not.toBeNull();
    const roleName = screen.getByText('viewer');
    expect(roleName).not.toBeNull();
    expect(roleName.className).toContain('color-text-1');
    expect(roleName.className).not.toContain('color-warning');
    expect(roleName.getAttribute('aria-label')).toBe('system.user.form.previewRolePermission');
    const inheritedChip = document.querySelector('[data-role-source="inherited"]');
    expect(inheritedChip).not.toBeNull();
    expect(inheritedChip?.className).toContain('_12%');
    expect(inheritedChip?.className).not.toContain('border');
    expect(document.querySelector('.ant-checkbox-disabled')).not.toBeNull();
    await userEvent.click(roleName);
    expect(modalState.handleRoleChange).not.toHaveBeenCalled();
    expect(await screen.findByTestId('user-role-detail-panel')).not.toBeNull();
    expect(screen.queryByTestId('merged-role-menus')).toBeNull();
    expect(screen.getByText('system.user.form.editThisRole').closest('button')?.disabled).toBe(true);
  });

  it('keeps the merged permission overlay read-only', async () => {
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    await openRoleTab();
    await userEvent.click(screen.getByText('system.user.form.previewSelectedRolePermissions'));
    const overlay = await screen.findByTestId('merged-role-menus');
    expect(overlay.querySelector('input[type="checkbox"]:not(:disabled)')).toBeNull();
  });
});
