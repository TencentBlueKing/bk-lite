import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import Cookies from 'js-cookie';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import UserInfo from '@/app/(core)/components/top-menu/user-info';
import { UserInfoProvider, useUserInfoContext } from '@/context/userInfo';

const nav = vi.hoisted(() => ({
  pathname: '/cmdb/assetData',
  push: vi.fn(),
}));

const mocks = vi.hoisted(() => ({
  getLoginInfo: vi.fn(),
  post: vi.fn(),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push: nav.push, replace: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock('next-auth/react', () => ({
  useSession: () => ({
    status: 'authenticated',
    data: { user: { id: 'admin', username: 'admin' } },
  }),
  signOut: vi.fn(),
}));

vi.mock('@/context/auth', () => ({
  useAuth: () => ({ isCheckingAuth: false }),
}));

vi.mock('@/utils/request', () => ({
  default: () => ({ get: mocks.getLoginInfo, post: mocks.post }),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) =>
      ({
        'common.includeSubgroups': '包含子组数据',
        'common.organization': '组织',
        'common.version': '版本',
        'common.userInfo': '用户信息',
        'common.logout': '退出',
        'common.search': '搜索',
      })[key] ?? key,
  }),
}));

vi.mock('@/app/(core)/components/top-menu/user-info/versionModal', () => ({
  default: () => null,
}));

vi.mock('@/app/(core)/components/top-menu/user-info/themeSwitcher', () => ({
  default: () => null,
}));

vi.mock('@/app/(core)/components/top-menu/user-info/layoutSwitcher', () => ({
  default: () => null,
  LayoutSwitcherPanel: () => null,
  getLayoutPanelPosition: () => ({ top: 50, right: 200 }),
}));

vi.mock('@/app/(core)/components/top-menu/user-info/homepageSwitcher', () => ({
  HomepageSwitcherPanel: () => null,
  HomepageSwitcherRow: () => null,
  useHomepageMenu: () => ({ personalMode: 'default', personalDashboardCaption: '' }),
}));

vi.mock('@/app/(core)/components/top-menu/user-info/userInformation', () => ({
  default: () => null,
}));

vi.mock('antd', async () => {
  const actual = await vi.importActual<typeof import('antd')>('antd');
  return {
    ...actual,
    Tree: ({
      treeData,
      onSelect,
    }: {
      treeData?: { key: string; title: string }[];
      onSelect?: (keys: string[]) => void;
    }) => (
      <div>
        {(treeData ?? []).map((node) => (
          <button key={node.key} type="button" onClick={() => onSelect?.([node.key])}>
            {node.title}
          </button>
        ))}
      </div>
    ),
  };
});

const loginInfo = {
  group_list: [
    { id: '9', name: 'PerfRoot' },
    { id: '10', name: 'Guest' },
  ],
  group_tree: [
    { id: '9', name: 'PerfRoot' },
    { id: '10', name: 'Guest' },
  ],
  roles: [],
  is_superuser: true,
  is_first_login: false,
  user_id: 'admin',
  display_name: 'admin',
  username: 'admin',
};

function ScopeProbe() {
  const { scopeKey } = useUserInfoContext();
  return <span data-testid="scope-key">{scopeKey}</span>;
}

function renderMenu() {
  return render(
    <UserInfoProvider>
      <ScopeProbe />
      <UserInfo />
    </UserInfoProvider>,
  );
}

async function openOrgPanel() {
  fireEvent.click(screen.getByText('admin'));
  fireEvent.click(await screen.findByText('组织'));
  await screen.findByRole('checkbox', { name: '包含子组数据' });
}

beforeEach(() => {
  nav.pathname = '/cmdb/assetData';
  nav.push.mockReset();
  Cookies.remove('current_team');
  Cookies.remove('current_team_owner');
  Cookies.remove('include_children');
  mocks.getLoginInfo.mockReset();
  mocks.getLoginInfo.mockResolvedValue(loginInfo);
  mocks.post.mockReset();
  mocks.post.mockResolvedValue({ result: true });
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ json: async () => ({}) }));
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: false,
    media: query,
    addListener() {},
    removeListener() {},
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() {
      return false;
    },
  }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe('include-children switch', () => {
  it('writes scopeKey and the include_children cookie', async () => {
    renderMenu();
    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    });

    await openOrgPanel();
    fireEvent.click(screen.getByRole('checkbox', { name: '包含子组数据' }));

    expect(Cookies.get('include_children')).toBe('1');
    expect(screen.getByTestId('scope-key').textContent).toBe('9:1');
    expect(nav.push).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('checkbox', { name: '包含子组数据' }));

    expect(Cookies.get('include_children')).toBe('0');
    expect(screen.getByTestId('scope-key').textContent).toBe('9:0');
  });
});

describe('deep route org switch', () => {
  it('pushes to the module root before applying the new scopeKey', async () => {
    nav.pathname = '/system-manager/user/structure';
    const view = renderMenu();
    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    });

    await openOrgPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Guest' }));

    await waitFor(() => {
      expect(nav.push).toHaveBeenCalledWith('/system-manager/user');
    });
    expect(mocks.post).toHaveBeenCalledWith('/console_mgmt/user_preferences/active_group/', {
      group_id: '10',
    });
    expect(screen.getByTestId('scope-key').textContent).toBe('stable');

    nav.pathname = '/system-manager/user';
    view.rerender(
      <UserInfoProvider>
        <ScopeProbe />
        <UserInfo />
      </UserInfoProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('10:0');
    });
  });

  it('keeps the current org when the server rejects the selection', async () => {
    nav.pathname = '/system-manager/user/structure';
    mocks.post.mockRejectedValue(Object.assign(new Error('group_not_selectable'), { status: 400 }));
    renderMenu();
    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    });

    await openOrgPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Guest' }));

    await waitFor(() => {
      expect(mocks.post).toHaveBeenCalled();
    });
    expect(nav.push).not.toHaveBeenCalled();
    expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    expect(screen.getAllByText('PerfRoot').length).toBeGreaterThan(0);
    expect(screen.queryByText('Guest')).toBeNull();
  });

  it('switches the session when saving the new org fails in transit', async () => {
    nav.pathname = '/system-manager/user/structure';
    mocks.post.mockRejectedValue(new Error('网络异常'));
    const view = renderMenu();
    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    });

    await openOrgPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Guest' }));

    await waitFor(() => {
      expect(nav.push).toHaveBeenCalledWith('/system-manager/user');
    });
    expect(screen.getByTestId('scope-key').textContent).toBe('stable');

    nav.pathname = '/system-manager/user';
    view.rerender(
      <UserInfoProvider>
        <ScopeProbe />
        <UserInfo />
      </UserInfoProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('10:0');
    });
  });
});
