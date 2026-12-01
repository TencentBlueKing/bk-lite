import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import Cookies from 'js-cookie';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { UserInfoProvider, useUserInfoContext } from '@/context/userInfo';

const mocks = vi.hoisted(() => ({
  getLoginInfo: vi.fn(),
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/alarm/alarms',
}));

vi.mock('next-auth/react', () => ({
  useSession: () => ({
    status: 'authenticated',
    data: { user: { id: 'admin', username: 'admin' } },
  }),
}));

vi.mock('@/context/auth', () => ({
  useAuth: () => ({ isCheckingAuth: false }),
}));

vi.mock('@/utils/request', () => ({
  default: () => ({ get: mocks.getLoginInfo }),
}));

const loginInfo = {
  group_list: [{ id: '1', name: 'Default' }],
  group_tree: [{ id: '1', name: 'Default' }],
  roles: [],
  is_superuser: true,
  is_first_login: false,
  user_id: 'admin',
  display_name: 'admin',
  username: 'admin',
};

const Probe = () => {
  const { scopeKey, beginOrgSwitch } = useUserInfoContext();
  return (
    <>
      <span data-testid="scope-key">{scopeKey}</span>
      <button type="button" onClick={() => beginOrgSwitch('2:1')}>switch</button>
    </>
  );
};

beforeEach(() => {
  Cookies.remove('current_team');
  Cookies.remove('current_team_owner');
  Cookies.remove('include_children');
  mocks.getLoginInfo.mockReset();
  mocks.getLoginInfo.mockResolvedValue(loginInfo);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('UserInfoProvider org switch', () => {
  it('keeps scopeKey stable until the user switches', async () => {
    render(
      <UserInfoProvider>
        <Probe />
      </UserInfoProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    });
  });

  it('changes scopeKey when the user switches on a shallow route', async () => {
    render(
      <UserInfoProvider>
        <Probe />
      </UserInfoProvider>,
    );
    await waitFor(() => {
      expect(screen.getByTestId('scope-key').textContent).toBe('stable');
    });

    fireEvent.click(screen.getByRole('button', { name: 'switch' }));
    expect(screen.getByTestId('scope-key').textContent).toBe('2:1');
  });
});
