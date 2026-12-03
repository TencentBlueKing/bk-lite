import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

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
  groupRules: {},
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
  handleChangeRule: vi.fn(),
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

vi.mock('@/components/operate-modal', () => ({
  default: ({ children, title }: { children: React.ReactNode; title?: string }) => (
    <div>
      <div>{title}</div>
      {children}
    </div>
  ),
}));

vi.mock('@/app/system-manager/components/user/roleTransfer', () => ({
  default: () => <div data-testid="role-transfer" />,
}));

import UserModal from '../userModal';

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

describe('UserModal platform identity radios', () => {
  afterEach(() => {
    cleanup();
    modalState.canEditPlatformIdentities = false;
    modalState.userKind = 'normal';
  });

  it('hides superuser and auditor radios for ordinary operators', () => {
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    expect(screen.queryByText('system.user.form.superuser')).toBeNull();
    expect(screen.queryByText('system.user.form.auditor')).toBeNull();
    expect(screen.queryByText('system.user.form.normalUser')).toBeNull();
  });

  it('shows the three identity radios for platform superusers', () => {
    modalState.canEditPlatformIdentities = true;
    render(<UserModal onSuccess={vi.fn()} treeData={[]} />);
    expect(screen.queryByText('system.user.form.superuser')).not.toBeNull();
    expect(screen.queryByText('system.user.form.auditor')).not.toBeNull();
    expect(screen.queryByText('system.user.form.normalUser')).not.toBeNull();
  });
});
