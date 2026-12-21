import { renderHook } from '@testing-library/react';
import type { AxiosAdapter } from 'axios';
import { expect, it, vi } from 'vitest';
import useApiClient, { adoptClientAuthToken } from '../request';

vi.mock('@/context/auth', () => ({ useAuth: () => ({ token: 'initial' }) }));
vi.mock('next-auth/react', () => ({ useSession: () => ({ data: null }) }));

it('uses the renewed token for normal requests and strips authorization for screen display', async () => {
  const adapter: AxiosAdapter = async config => ({
    config, status: 200, statusText: 'OK', headers: {},
    data: { result: true, data: {
      authorization: config.headers.get('Authorization') ?? null,
      credentials: config.withCredentials,
    } },
  });
  const { result, unmount } = renderHook(() => useApiClient());
  try {
    const { get } = result.current;
    await expect(get('/profile/', { adapter })).resolves.toMatchObject({ authorization: 'Bearer initial' });
    adoptClientAuthToken('renewed');
    await expect(get('/profile/', { adapter })).resolves.toMatchObject({ authorization: 'Bearer renewed' });
    await expect(get('/operation_analysis/api/screen_display/report/', {
      adapter, headers: { Authorization: 'Bearer stale' },
    })).resolves.toEqual({ authorization: null, credentials: true });
  } finally {
    adoptClientAuthToken('');
    unmount();
  }
});
