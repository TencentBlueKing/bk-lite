import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserRuleFormModal from '../userRuleFormModal';

const getAppModules = vi.hoisted(() => vi.fn());
const getAppData = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key === 'system.modules.skill' ? '智能体' : key }),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/system-manager/application/manage/data',
  useSearchParams: () => ({ get: () => null }),
}));

vi.mock('antd', async (importOriginal) => {
  const actual = await importOriginal<typeof import('antd')>();
  return {
    ...actual,
    Drawer: ({ children, open }: { children: React.ReactNode; open: boolean }) => (
      open ? <div data-testid="rule-form">{children}</div> : null
    ),
  };
});

vi.mock('@/components/group-tree-select', () => ({
  default: ({ value, onChange }: { value?: string; onChange?: (next: string) => void }) => (
    <button type="button" data-testid="switch-org" onClick={() => onChange?.('2')}>
      {value || 'org'}
    </button>
  ),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({
    groups: [{ id: 1, name: '默认' }, { id: 2, name: '测试' }],
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAppModules: (...args: unknown[]) => getAppModules(...args),
    getAppData: (...args: unknown[]) => getAppData(...args),
  }),
}));

async function clickVisibleSelectOption(name: string) {
  return waitFor(() => {
    const dropdowns = [...document.querySelectorAll('.ant-select-dropdown')].filter(
      (node) => !node.classList.contains('ant-select-dropdown-hidden'),
    );
    const dropdown = dropdowns.at(-1);
    const match = dropdown
      ? [...dropdown.querySelectorAll('.ant-select-item-option-content')].find((node) => node.textContent === name)
      : undefined;
    if (!match) {
      throw new Error(`visible select option not found: ${name}`);
    }
    return match as HTMLElement;
  });
}

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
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

describe('UserRuleFormModal organization switch', () => {
  afterEach(() => {
    cleanup();
    document.querySelectorAll('.ant-modal-root').forEach((node) => node.remove());
    vi.clearAllMocks();
  });

  it('asks before clearing grants and restores the original organization on cancel', async () => {
    getAppModules.mockResolvedValue([{ name: 'skill', display_name: 'Agent' }]);
    getAppData.mockResolvedValue({ items: [], count: 0 });
    const user = userEvent.setup();
    const { findByRole, findByText, getByRole, getByTestId, getByText, queryByRole, queryByText } = render(
      <UserRuleFormModal
        onCancel={vi.fn()}
        open
        mode="create"
        app="opspilot"
        orgId="1"
        orgName="默认"
        orgLocked={false}
        defaultGroupId="1"
      />,
    );

    expect(await findByRole('button', { name: 'system.permission.addGrant' })).toBeTruthy();
    await user.click(getByRole('button', { name: 'system.permission.addGrant' }));
    const grantDialog = await findByRole('dialog');
    await user.click(within(grantDialog).getByRole('combobox'));
    await user.click(await clickVisibleSelectOption('智能体'));
    await user.click(await within(grantDialog).findByRole('radio', { name: 'system.permission.allResources' }));
    await user.click(grantDialog.querySelector('button.ant-btn-primary') as HTMLButtonElement);
    await waitFor(() => {
      expect(queryByRole('dialog')).toBeNull();
    });
    expect(getByText('system.permission.allResources')).toBeTruthy();

    await user.click(getByTestId('switch-org'));
    const confirmTitle = await findByText('system.permission.switchOrgConfirm');
    const confirmModal = confirmTitle.closest('.ant-modal') as HTMLElement;
    await user.click(within(confirmModal).getByRole('button', { name: 'common.cancel' }));
    await waitFor(() => {
      expect(getByTestId('switch-org').textContent).toBe('1');
    });
    expect(getByText('system.permission.allResources')).toBeTruthy();

    await user.click(getByTestId('switch-org'));
    const confirmAgain = await findByText('system.permission.switchOrgConfirm');
    await user.click(within(confirmAgain.closest('.ant-modal') as HTMLElement).getByRole('button', { name: 'system.permission.switchOrgAction' }));
    await waitFor(() => {
      expect(getByTestId('switch-org').textContent).toBe('2');
    });
    await waitFor(() => {
      expect(queryByText('system.permission.allResources')).toBeNull();
      expect(getByText('system.permission.noResourceType')).toBeTruthy();
    });
  }, 20000);
});
