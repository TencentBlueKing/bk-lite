import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { HomepagePreferenceState } from '../api';
import { HomepagePreferenceProvider, useHomepagePreference } from '../preference';

const api = vi.hoisted(() => ({
  getState: vi.fn(),
  applyPersonal: vi.fn(),
  applyGlobal: vi.fn(),
  refresh: vi.fn(),
}));

vi.mock('next-auth/react', () => ({ useSession: () => ({ status: 'authenticated' }) }));
vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ selectedGroup: { id: 1 }, userId: '42', loading: false }),
}));
vi.mock('../api', () => ({ useHomepageApi: () => api }));
vi.mock('../effective', () => ({ useEffectiveHomepage: () => ({ refresh: api.refresh }) }));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const initial: HomepagePreferenceState = {
  is_platform_admin: true,
  personal_mode: 'follow',
  personal_dashboard_id: null,
  global_mode: 'workbench',
  global_dashboard_id: null,
};

describe('homepage preference save', () => {
  it.each(['applyPersonal', 'applyGlobal'] as const)('%s supersedes pending reads even when logo refresh fails', async (apply) => {
    let resolve!: (value: HomepagePreferenceState) => void;
    const read = new Promise<HomepagePreferenceState>((done) => { resolve = done; });
    api.getState.mockReturnValue(read);
    const saved = apply === 'applyPersonal'
      ? { ...initial, personal_mode: 'dashboard', personal_dashboard_id: 9 }
      : { ...initial, global_mode: 'dashboard', global_dashboard_id: 9 };
    api[apply].mockResolvedValue(saved);
    api.refresh.mockRejectedValue(new Error('unavailable'));
    const { result } = renderHook(useHomepagePreference, { wrapper: HomepagePreferenceProvider });
    expect(api.getState).toHaveBeenCalledTimes(1);
    expect(result.current.isLoading).toBe(true);
    await act(async () => {
      expect(await result.current[apply]({ action: 'set', dashboard_id: 9 })).toBe(saved);
    });
    expect(api[apply]).toHaveBeenCalledWith({ action: 'set', dashboard_id: 9 });
    expect(api.refresh).toHaveBeenCalledTimes(1);
    await act(async () => { resolve(initial); await read; });
    expect(result.current.state).toBe(saved);
    expect(result.current.status).toBe('ready');
  });
});
