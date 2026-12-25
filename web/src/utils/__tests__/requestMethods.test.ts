import { renderHook } from '@testing-library/react';
import type { AxiosAdapter } from 'axios';
import { expect, it, vi } from 'vitest';
import useApiClient from '../request';

vi.mock('@/context/auth', () => ({ useAuth: () => ({ token: 'test-token' }) }));
vi.mock('next-auth/react', () => ({ useSession: () => ({ data: null }) }));

it('preserves response envelopes and raw blobs for every method', async () => {
  const calls: Array<{ method?: string; data?: unknown; authorization: unknown }> = [];
  const payload = { id: 12 };
  const blob = new Blob(['report']);
  const adapter: AxiosAdapter = async config => {
    calls.push({
      method: config.method,
      data: config.data,
      authorization: config.headers.get('Authorization'),
    });
    return {
      config,
      status: 200,
      statusText: 'OK',
      headers: { 'content-disposition': 'attachment; filename="report.csv"' },
      data: config.responseType === 'blob' ? blob : { result: true, data: payload },
    };
  };
  const { result, unmount } = renderHook(() => useApiClient());
  try {
    const { get, post, put, del, patch } = result.current;
    const methods = [
      () => get('/items', { adapter }),
      () => post('/items', { value: 1 }, { adapter }),
      () => put('/items', { value: 1 }, { adapter }),
      () => del('/items', { adapter }),
      () => patch('/items', { value: 1 }, { adapter }),
    ];
    for (const request of methods) {
      await expect(request()).resolves.toBe(payload);
    }
    expect(calls.map(call => call.method)).toEqual(['get', 'post', 'put', 'delete', 'patch']);
    expect(calls.map(call => call.authorization)).toEqual(Array(5).fill('Bearer test-token'));
    expect(calls.filter(call => call.data !== undefined).map(call => call.method))
      .toEqual(['post', 'put', 'patch']);

    const blobMethods = [
      () => get('/items', { adapter, responseType: 'blob', blobMeta: true }),
      () => post('/items', undefined, { adapter, responseType: 'blob' }),
      () => put('/items', undefined, { adapter, responseType: 'blob', blobMeta: true }),
      () => del('/items', { adapter, responseType: 'blob', blobMeta: true }),
      () => patch('/items', undefined, { adapter, responseType: 'blob', blobMeta: true }),
    ];
    for (const request of blobMethods) {
      await expect(request()).resolves.toBe(blob);
    }
    await expect(post('/items', undefined, { adapter, responseType: 'blob', blobMeta: true }))
      .resolves.toEqual({ data: blob, headers: expect.objectContaining({
        'content-disposition': 'attachment; filename="report.csv"',
      }) });
  } finally {
    unmount();
  }
});

it('rejects business failures and transport failures for every method', async () => {
  const failure = new Error('adapter failed');
  const businessAdapter: AxiosAdapter = async config => ({
    config, status: 200, statusText: 'OK', headers: {},
    data: { result: false, message: 'business failed' },
  });
  const transportAdapter: AxiosAdapter = async () => { throw failure; };
  const { result, unmount } = renderHook(() => useApiClient());
  try {
    const { get, post, put, del, patch } = result.current;
    const methods = [
      (adapter: AxiosAdapter) => get('/items', { adapter }),
      (adapter: AxiosAdapter) => post('/items', undefined, { adapter }),
      (adapter: AxiosAdapter) => put('/items', undefined, { adapter }),
      (adapter: AxiosAdapter) => del('/items', { adapter }),
      (adapter: AxiosAdapter) => patch('/items', undefined, { adapter }),
    ];
    for (const request of methods) {
      await expect(request(businessAdapter)).rejects.toThrow('business failed');
      await expect(request(transportAdapter)).rejects.toBe(failure);
    }
  } finally {
    unmount();
  }
});
