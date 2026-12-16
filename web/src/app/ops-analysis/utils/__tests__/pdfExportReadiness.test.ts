import { afterEach, describe, expect, it, vi } from 'vitest';

import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';
import {
  PdfExportCancelledError,
  waitForPdfWidgetsReady,
} from '@/app/ops-analysis/utils/pdfExportReadiness';

const createResultsRef = (entries: Array<[string, DashboardWidgetRenderResult['status']]> = []) => ({
  current: new Map<string, DashboardWidgetRenderResult>(
    entries.map(([widgetId, status]) => [widgetId, { widgetId, status }]),
  ),
});

describe('waitForPdfWidgetsReady', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('resolves immediately when there are no widgets', async () => {
    const onProgress = vi.fn();
    await expect(
      waitForPdfWidgetsReady({
        widgetIds: [],
        resultsRef: createResultsRef(),
        onProgress,
      }),
    ).resolves.toEqual({ timedOut: false, pendingWidgetIds: [], failedWidgetIds: [] });
    expect(onProgress).toHaveBeenCalledWith({ settled: 0, total: 0 });
  });

  it('waits until all widgets reach terminal states and reports progress', async () => {
    vi.useFakeTimers();
    const resultsRef = createResultsRef([
      ['a', 'loading'],
      ['b', 'ready'],
    ]);
    const onProgress = vi.fn();
    const promise = waitForPdfWidgetsReady({
      widgetIds: ['a', 'b'],
      resultsRef,
      onProgress,
      pollIntervalMs: 100,
    });

    expect(onProgress).toHaveBeenLastCalledWith({ settled: 1, total: 2 });
    resultsRef.current.set('a', { widgetId: 'a', status: 'empty' });
    await vi.advanceTimersByTimeAsync(100);
    await expect(promise).resolves.toEqual({ timedOut: false, pendingWidgetIds: [], failedWidgetIds: [] });
    expect(onProgress).toHaveBeenLastCalledWith({ settled: 2, total: 2 });
  });

  it('reports failed widgets separately without delaying export', async () => {
    vi.useFakeTimers();
    const resultsRef = createResultsRef();
    const promise = waitForPdfWidgetsReady({
      widgetIds: ['a'],
      resultsRef,
      pollIntervalMs: 100,
    });
    resultsRef.current.set('a', { widgetId: 'a', status: 'failed', error: 'boom' });
    await vi.advanceTimersByTimeAsync(100);
    await expect(promise).resolves.toEqual({ timedOut: false, pendingWidgetIds: [], failedWidgetIds: ['a'] });
  });

  it('resolves with pending widgets after timeout so export can degrade', async () => {
    vi.useFakeTimers();
    const resultsRef = createResultsRef([['a', 'loading'], ['c', 'failed']]);
    const promise = waitForPdfWidgetsReady({
      widgetIds: ['a', 'b', 'c'],
      resultsRef,
      timeoutMs: 500,
      pollIntervalMs: 100,
    });
    await vi.advanceTimersByTimeAsync(500);
    await expect(promise).resolves.toEqual({
      timedOut: true,
      pendingWidgetIds: ['a', 'b'],
      failedWidgetIds: ['c'],
    });
  });

  it('ignores widgets removed from the live target list', async () => {
    vi.useFakeTimers();
    const resultsRef = createResultsRef([['a', 'loading']]);
    let liveIds = ['a', 'b'];
    const promise = waitForPdfWidgetsReady({
      widgetIds: ['a', 'b'],
      resolveWidgetIds: () => liveIds,
      resultsRef,
      pollIntervalMs: 100,
    });
    liveIds = ['a'];
    resultsRef.current.set('a', { widgetId: 'a', status: 'ready' });
    await vi.advanceTimersByTimeAsync(100);
    await expect(promise).resolves.toEqual({ timedOut: false, pendingWidgetIds: [], failedWidgetIds: [] });
  });

  it('rejects with PdfExportCancelledError when aborted', async () => {
    vi.useFakeTimers();
    const controller = new AbortController();
    const promise = waitForPdfWidgetsReady({
      widgetIds: ['a'],
      resultsRef: createResultsRef([['a', 'loading']]),
      signal: controller.signal,
      pollIntervalMs: 100,
    });
    const assertion = expect(promise).rejects.toBeInstanceOf(PdfExportCancelledError);
    controller.abort();
    await assertion;
  });
});
