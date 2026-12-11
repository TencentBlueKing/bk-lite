import React from 'react';
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { UserInfoProvider } from '@/context/userInfo';

const nowMs = 1_700_000_000_000;
const deadlineSeconds = nowMs / 1000 + 10;

const mocks = vi.hoisted(() => ({
  token: 'credential-a',
  getLoginInfo: vi.fn(),
  post: vi.fn(),
}));

vi.mock('next/navigation', () => ({ usePathname: () => '/system-manager/user/structure' }));

vi.mock('next-auth/react', () => ({
  useSession: () => ({
    status: 'authenticated',
    data: { user: { id: 'admin', username: 'admin' } },
  }),
}));

vi.mock('@/context/auth', () => ({
  useAuth: () => ({ isCheckingAuth: false, token: mocks.token }),
}));

vi.mock('@/utils/request', () => ({
  default: () => ({ get: mocks.getLoginInfo, post: mocks.post }),
}));

const loginInfo = (idleDeadline: number) => ({
  group_list: [{ id: '1', name: 'Default' }],
  group_tree: [{ id: '1', name: 'Default' }],
  roles: [],
  is_superuser: true,
  is_first_login: false,
  user_id: 'admin',
  display_name: 'admin',
  username: 'admin',
  idle_deadline: idleDeadline,
});

const Harness = ({ nonce }: { nonce: number }) => (
  <UserInfoProvider>
    <span>{nonce}</span>
  </UserInfoProvider>
);

const wheel = async () => {
  await act(async () => {
    window.dispatchEvent(new Event('wheel'));
    await Promise.resolve();
  });
};

describe('console idle clock after re-login', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(nowMs);
    mocks.token = 'credential-a';
    mocks.getLoginInfo.mockReset();
    mocks.post.mockReset();
    mocks.getLoginInfo.mockResolvedValue(loginInfo(deadlineSeconds));
    mocks.post.mockResolvedValue({ idle_deadline: deadlineSeconds });
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('sends a heartbeat again after the same user gets a new credential', async () => {
    const view = render(<Harness nonce={0} />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    await wheel();
    expect(mocks.post).toHaveBeenCalledTimes(1);
    expect(mocks.post).toHaveBeenCalledWith('/core/api/login_session_heartbeat/', {});

    mocks.getLoginInfo.mockRejectedValueOnce(new Error('unauthorized'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    await wheel();
    expect(mocks.post).toHaveBeenCalledTimes(1);

    mocks.getLoginInfo.mockReset();
    mocks.getLoginInfo.mockResolvedValue(loginInfo(deadlineSeconds + 360));
    mocks.token = 'credential-b';
    await act(async () => {
      view.rerender(<Harness nonce={1} />);
    });
    await wheel();

    expect(mocks.post).toHaveBeenCalledTimes(2);
  });
});
