import { describe, expect, it, vi } from 'vitest';
import { runWithLoading } from '../runWithLoading';

describe('runWithLoading', () => {
  it('applies the result and clears loading in the original await turn', async () => {
    const events: unknown[] = [];
    const request = Promise.withResolvers<number>();
    const task = runWithLoading(
      (value) => events.push(value),
      () => {
        events.push('start');
        return request.promise;
      },
      (value) => events.push(value),
    );
    expect(events).toEqual([true, 'start']);
    request.resolve(42);
    queueMicrotask(() => events.push('tick'));
    await task;
    expect(events).toEqual([true, 'start', 42, false, 'tick']);
  });

  it('propagates the original rejection after clearing loading', async () => {
    const failure = new Error('unavailable');
    const setLoading = vi.fn();
    await expect(runWithLoading(setLoading, () => Promise.reject(failure))).rejects.toBe(failure);
    expect(setLoading.mock.calls).toEqual([[true], [false]]);
  });

  it('keeps local error handling for synchronous failures in either step', async () => {
    const failure = new Error('invalid');
    const fail = () => { throw failure; };
    const events: unknown[] = [];
    const record = (value: unknown) => events.push(value);
    await runWithLoading(record, fail, record, record);
    await runWithLoading(record, () => Promise.resolve(1), fail, record);
    expect(events).toEqual([true, failure, false, true, failure, false]);
  });

  it('clears loading even when the local error handler throws', async () => {
    const failure = new Error('handler');
    const setLoading = vi.fn();
    const task = runWithLoading(setLoading, () => Promise.reject(new Error()), undefined, () => {
      throw failure;
    });
    await expect(task).rejects.toBe(failure);
    expect(setLoading.mock.calls).toEqual([[true], [false]]);
  });

  it('clears the flag on each completion even when requests overlap', async () => {
    const first = Promise.withResolvers<void>();
    const second = Promise.withResolvers<void>();
    const setLoading = vi.fn();
    const a = runWithLoading(setLoading, () => first.promise);
    const b = runWithLoading(setLoading, () => second.promise);
    second.resolve();
    await b;
    expect(setLoading.mock.calls).toEqual([[true], [true], [false]]);
    first.resolve();
    await a;
    expect(setLoading.mock.calls).toEqual([[true], [true], [false], [false]]);
  });
});
