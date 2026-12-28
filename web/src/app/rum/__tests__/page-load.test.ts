import { act, renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { useRumApplicationNames, useRumPageLoad } from '../lib/use-authed-effect';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  return { promise, resolve, reject };
}

it('waits for auth and ignores both late success and late failure after a filter change', async () => {
  const requests = [deferred<string>(), deferred<string>(), deferred<string>()];
  const onSuccess = vi.fn();
  const onFailure = vi.fn();
  const request = vi.fn((index: number) => requests[index].promise);
  const { result, rerender } = renderHook(({ ready, index }) =>
    useRumPageLoad(ready, { request: () => request(index), onSuccess, onFailure }, [index]),
  { initialProps: { ready: false, index: 0 } },
  );

  expect(request).not.toHaveBeenCalled();
  rerender({ ready: true, index: 0 });
  rerender({ ready: true, index: 1 });
  rerender({ ready: true, index: 2 });
  expect(request.mock.calls).toEqual([[0], [1], [2]]);
  await act(async () => {
    requests[0].resolve('stale');
    requests[1].reject(new Error('stale'));
  });
  expect(result.current.pending).toBe(true);
  expect(onSuccess).not.toHaveBeenCalled();
  expect(onFailure).not.toHaveBeenCalled();
  await act(async () => requests[2].resolve('current'));
  expect(onSuccess).toHaveBeenCalledWith('current');
  expect(result.current.pending).toBe(false);
});

it('skips a missing application, applies the failure fallback, then awaits manual refresh', async () => {
  const refresh = deferred<string>();
  const request = vi.fn().mockRejectedValueOnce(new Error('initial')).mockReturnValueOnce(refresh.promise);
  const onSuccess = vi.fn();
  const onFailure = vi.fn();
  const { result, rerender } = renderHook((enabled: boolean) =>
    useRumPageLoad(true, { enabled, request, onSuccess, onFailure }, [enabled]),
  { initialProps: false },
  );

  await act(async () => result.current.load());
  expect(request).not.toHaveBeenCalled();
  await act(async () => rerender(true));
  expect(onFailure).toHaveBeenCalledTimes(1);
  expect(result.current.pending).toBe(false);
  let completion!: Promise<void>;
  act(() => { completion = result.current.load(); });
  expect(result.current.pending).toBe(true);
  await act(async () => {
    refresh.resolve('refreshed');
    await completion;
    expect(onSuccess).toHaveBeenCalledWith('refreshed');
  });
  expect(result.current.pending).toBe(false);
});

it('uses the brief catalog and preserves the order and duplicates of nonempty names', async () => {
  const list = vi.fn().mockResolvedValue([{ application: 'a' }, { application: '' }, { application: 'a' }]);
  const { result, rerender } = renderHook((ready: boolean) => useRumApplicationNames(ready, list), { initialProps: false });
  expect(list).not.toHaveBeenCalled();
  await act(async () => rerender(true));
  expect(list).toHaveBeenCalledWith(true);
  expect(result.current).toEqual(['a', 'a']);
});
