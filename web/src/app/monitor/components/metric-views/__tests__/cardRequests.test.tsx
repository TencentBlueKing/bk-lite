import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useCardRequests } from '../useCardRequests';
import { executeMetricViewRequest } from '../metricRequestSlot';

function setup() {
  const { result } = renderHook(useCardRequests);
  function start(force = false) {
    let request: ReturnType<typeof result.current.begin>;
    act(() => {
      request = result.current.begin(7, force);
    });
    if (!request) throw new Error('expected a request');
    return request;
  }
  return { result, start };
}

describe('metric directory card requests', () => {
  it('requires an explicit retry after failure and retains a painted chart on refresh failure', () => {
    const { result, start } = setup();
    const first = start();
    expect(result.current.begin(7)).toBeUndefined();
    act(() => {
      first.onFailed();
      first.finish();
    });
    expect(result.current.failedMetricIds.has(7)).toBe(true);
    expect(result.current.begin(7)).toBeUndefined();
    const retry = start(true);
    act(() => {
      retry.onLoaded();
      retry.finish();
    });
    expect(result.current.failedMetricIds.has(7)).toBe(false);
    expect(result.current.begin(7)).toBeUndefined();
    const refresh = start(true);
    act(() => {
      refresh.onFailed();
      refresh.finish();
    });
    expect(result.current.loadedMetricIds.has(7)).toBe(true);
    expect(result.current.failedMetricIds.has(7)).toBe(true);
  });

  it('discards failure and cancellation callbacks from the previous directory', () => {
    const { result, start } = setup();
    const previous = start();
    const controller = new AbortController();
    previous.slots.set(7, controller);
    act(() => {
      result.current.cancelAllRequests();
      result.current.reset();
    });
    expect(controller.signal.aborted).toBe(true);
    expect(previous.isCurrent()).toBe(false);
    const next = start();
    act(() => {
      previous.onCancelled();
      previous.onFailed();
    });
    expect(next.isCurrent()).toBe(true);
    expect(result.current.failedMetricIds.size).toBe(0);
    expect(result.current.cancelledMetricIds.size).toBe(0);
    expect(result.current.loadingMetricIds.has(7)).toBe(true);
  });

  it('prevents a late response from painting over a replacement in the same directory', async () => {
    const { result, start } = setup();
    const first = start();
    let complete!: () => void;
    const late = executeMetricViewRequest({
      metricId: 7,
      slots: first.slots,
      controller: new AbortController(),
      post: () => new Promise<void>(resolve => { complete = resolve; }),
      handleResponse: first.onLoaded,
      onCurrentSettled: first.finish,
    });
    const replacement = start(true);
    const controller = new AbortController();
    replacement.slots.set(7, controller);
    await act(async () => {
      complete();
      await late;
    });
    expect(replacement.slots.get(7)).toBe(controller);
    expect(result.current.loadingMetricIds.has(7)).toBe(true);
    expect(result.current.loadedMetricIds.has(7)).toBe(false);
  });
});
