// @vitest-environment jsdom

import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useAlertList } from '@/hooks/useAlertList';

const deferred = <T,>() => {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
};

describe('useAlertList', () => {
  it('keeps table and chart requests independent and ignores an older table response', async () => {
    const oldTable = deferred<{ rows: string[]; total: number }>();
    const newTable = deferred<{ rows: string[]; total: number }>();
    const chart = deferred<string[]>();
    const oldSignal = vi.fn();
    let oldRun!: Promise<void>;
    let newRun!: Promise<void>;
    let chartRun!: Promise<void>;
    const { result } = renderHook(() => useAlertList<string, string>());

    act(() => {
      oldRun = result.current.runTable('refresh', () => null, (_, signal) => {
        signal.addEventListener('abort', oldSignal);
        return oldTable.promise;
      }, (response) => response);
      chartRun = result.current.runChart('refresh', () => null, () => chart.promise, (response) => response);
    });
    expect(result.current.tableLoading).toBe(true);
    expect(result.current.chartLoading).toBe(true);

    act(() => {
      newRun = result.current.runTable('timer', () => null, () => newTable.promise, (response) => response);
    });
    expect(oldSignal).toHaveBeenCalledOnce();
    expect(result.current.tableLoading).toBe(false);
    expect(result.current.chartLoading).toBe(true);

    await act(async () => {
      oldTable.resolve({ rows: ['old'], total: 1 });
      chart.resolve(['chart']);
      await Promise.all([oldRun, chartRun]);
    });
    expect(result.current.tableData).toEqual([]);
    expect(result.current.chartData).toEqual(['chart']);
    expect(result.current.tableLoading).toBe(false);

    await act(async () => {
      newTable.resolve({ rows: ['new'], total: 5 });
      await newRun;
    });
    expect(result.current.tableData).toEqual(['new']);
    expect(result.current.pagination).toEqual({ current: 1, pageSize: 20, total: 5 });
  });

  it('cancels both pending requests', () => {
    const tableAbort = vi.fn();
    const chartAbort = vi.fn();
    const { result } = renderHook(() => useAlertList<string, string>());
    act(() => {
      void result.current.runTable('refresh', () => null, (_, signal) => {
        signal.addEventListener('abort', tableAbort);
        return new Promise<{ rows: string[]; total: number }>(() => {});
      }, (response) => response);
      void result.current.runChart('refresh', () => null, (_, signal) => {
        signal.addEventListener('abort', chartAbort);
        return new Promise<string[]>(() => {});
      }, (response) => response);
    });
    result.current.cancelAllRequests();
    expect(tableAbort).toHaveBeenCalledOnce();
    expect(chartAbort).toHaveBeenCalledOnce();
  });

  it('cancels the previous request before preparing new params and preserves prepare errors', async () => {
    const pending = deferred<{ rows: string[]; total: number }>();
    const abort = vi.fn();
    const failure = new Error('invalid time');
    const { result } = renderHook(() => useAlertList<string, string>());
    let firstRun!: Promise<void>;
    act(() => {
      firstRun = result.current.runTable('refresh', () => null, (_, signal) => {
        signal.addEventListener('abort', abort);
        return pending.promise;
      }, (response) => response);
    });
    expect(result.current.tableLoading).toBe(true);

    let failedRun!: Promise<void>;
    act(() => {
      failedRun = result.current.runTable('timer', () => {
        expect(abort).toHaveBeenCalledOnce();
        throw failure;
      }, () => Promise.resolve({ rows: [], total: 0 }), (response) => response);
    });
    await expect(failedRun).rejects.toBe(failure);
    await act(async () => {
      pending.resolve({ rows: ['stale'], total: 1 });
      await firstRun;
    });
    expect(result.current.tableData).toEqual([]);
    expect(result.current.tableLoading).toBe(true);
  });

  it('keeps rows on failure and clears the error when retry succeeds', async () => {
    const { result } = renderHook(() => useAlertList<string, string>());
    const request = vi.fn<() => Promise<{ rows: string[]; total: number }>>()
      .mockResolvedValueOnce({ rows: ['old'], total: 1 })
      .mockRejectedValueOnce(new Error('offline'))
      .mockRejectedValueOnce({ code: 'ERR_CANCELED' })
      .mockResolvedValueOnce({ rows: ['new'], total: 2 });
    const refresh = () => result.current.runTable('refresh', () => null, request, (data) => data);

    await act(refresh);
    await act(refresh);
    expect(result.current.tableData).toEqual(['old']);
    expect(result.current.listLoadError).toBe(true);
    expect(result.current.tableLoading).toBe(false);
    await act(refresh);
    expect(result.current.listLoadError).toBe(false);
    await act(refresh);
    expect(result.current.tableData).toEqual(['new']);
    expect(result.current.listLoadError).toBe(false);
  });
});
