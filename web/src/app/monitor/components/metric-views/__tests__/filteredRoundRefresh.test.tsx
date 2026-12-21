import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { IndexViewItem, MetricItem } from '@/app/monitor/types';
import {
  acquireMetricRequestSlot,
  getActiveSiteMetricSlotLimit,
  getSiteMetricRequestSlotStats,
  SITE_METRIC_REQUEST_SLOT_LIMIT,
} from '@/app/monitor/utils/metricRequestSlot';
import {
  acquireRoundGate,
  buildFilteredRoundKey,
  closeRoundGate,
  createRoundGate,
  FILTERED_METRIC_ROUND_CONCURRENCY,
  releaseRoundGate,
} from '../filteredPageRound';
import {
  shouldRecordCancelledMetric,
  shouldShowMetricQueryFailure,
} from '../metricQueryState';
import {
  useFilteredMetricRound,
  type FilteredQueryResult,
} from '../useFilteredMetricRound';

function metric(id: number): MetricItem {
  return {
    id,
    metric_group: 1,
    metric_object: 1,
    name: `metric-${id}`,
    type: 'gauge',
    dimensions: [],
  };
}

function groupOf(ids: number[]): IndexViewItem[] {
  return [{ id: 1, display_name: 'group', child: ids.map(metric) }];
}

function deferred<T>() {
  let resolve: (value: T) => void = () => undefined;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

async function flushMicrotasks() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe('shouldShowMetricQueryFailure', () => {
  it('keeps a loaded curve when a later refresh fails', () => {
    expect(shouldShowMetricQueryFailure({
      failed: true,
      loading: false,
      loaded: true,
      hasViewData: true,
    })).toBe(false);
  });

  it('still shows the failure placeholder the first time a metric fails', () => {
    expect(shouldShowMetricQueryFailure({
      failed: true,
      loading: false,
      loaded: false,
      hasViewData: false,
    })).toBe(true);
  });

  it('does not cover the chart while the request is still loading', () => {
    expect(shouldShowMetricQueryFailure({
      failed: true,
      loading: true,
      loaded: false,
      hasViewData: false,
    })).toBe(false);
  });

  it('shows failure when the metric is marked loaded but has no curve left', () => {
    expect(shouldShowMetricQueryFailure({
      failed: true,
      loading: false,
      loaded: true,
      hasViewData: false,
    })).toBe(true);
  });
});

describe('shouldRecordCancelledMetric', () => {
  it('ignores a cancellation that belongs to an older refresh generation', () => {
    expect(shouldRecordCancelledMetric(1, 2)).toBe(false);
    expect(shouldRecordCancelledMetric(2, 2)).toBe(true);
  });
});

describe('buildFilteredRoundKey', () => {
  const base = {
    activeTab: 'host',
    favoritePluginId: 'plugin',
    metricPage: 1,
    metricIds: [3, 4],
    processFilterNames: ['nginx'],
    favoritesOn: true,
    resetCounter: 2,
    instanceId: 'inst-1',
  };

  it('changes when resetCounter changes and ignores anything that is not a round input', () => {
    const first = buildFilteredRoundKey(base);
    const second = buildFilteredRoundKey({ ...base, resetCounter: 3 });
    expect(second).not.toBe(first);
    expect(first).toBe(buildFilteredRoundKey({ ...base }));
    expect(first).not.toContain('timeRange');
  });

  it('keeps the monitor object only for the view that has one', () => {
    expect(buildFilteredRoundKey({ ...base, monitorObjectId: 'obj' })).toBe(
      `${buildFilteredRoundKey(base)}|obj`,
    );
  });
});

describe('filtered round gate', () => {
  it('lets only the filtered concurrency through and skips stale waiters', async () => {
    const gate = createRoundGate();
    const grants: boolean[] = [];
    for (let index = 0; index < FILTERED_METRIC_ROUND_CONCURRENCY; index += 1) {
      grants.push(await acquireRoundGate(gate, () => true));
    }
    let waiting = false;
    const stalled = acquireRoundGate(gate, () => false).then((granted) => {
      waiting = true;
      return granted;
    });
    const next = acquireRoundGate(gate, () => true);
    expect(grants.every(Boolean)).toBe(true);
    expect(gate.inFlight).toBe(FILTERED_METRIC_ROUND_CONCURRENCY);
    releaseRoundGate(gate);
    await expect(stalled).resolves.toBe(false);
    await expect(next).resolves.toBe(true);
    expect(waiting).toBe(true);
    expect(gate.inFlight).toBe(FILTERED_METRIC_ROUND_CONCURRENCY);
    closeRoundGate(gate);
    await expect(acquireRoundGate(gate, () => true)).resolves.toBe(false);
  });
});

describe('useFilteredMetricRound refresh', () => {
  it('keeps the painted page and swaps the shadow results once', async () => {
    const resolvers: Array<(result: FilteredQueryResult) => void> = [];
    const onPaint = vi.fn();
    const query = vi.fn(() => new Promise<FilteredQueryResult>((resolve) => {
      resolvers.push(resolve);
    }));
    const { result } = renderHook(() => useFilteredMetricRound({
      enabled: true,
      favoritesOn: false,
      favoriteKeys: [],
      pluginId: 'plugin',
      groups: groupOf([1, 2]),
      metricIds: [],
      instanceReady: true,
      catalogVersion: 1,
      favoritesReady: true,
      catalogLoading: false,
      roundKey: 'round-1',
      query,
      onPaint,
    }));

    await flushMicrotasks();
    expect(query).toHaveBeenCalledTimes(2);
    expect(result.current.painted).toBe(false);
    expect(result.current.pageLoading).toBe(true);
    expect(result.current.refreshSilently()).toBe(false);
    expect(query).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolvers[0]({ hasPoints: true, payload: { viewData: [], displayUnit: 'old-1' } });
      resolvers[1]({ hasPoints: true, payload: { viewData: [], displayUnit: 'old-2' } });
    });
    await flushMicrotasks();

    expect(result.current.painted).toBe(true);
    expect(result.current.pageLoading).toBe(false);
    expect(result.current.outcomes.get(1)).toBe('data');
    expect(onPaint).toHaveBeenCalledTimes(1);
    const paintedOutcomes = result.current.outcomes;

    expect(result.current.refreshSilently()).toBe(true);
    await flushMicrotasks();
    expect(query).toHaveBeenCalledTimes(4);
    expect(result.current.refreshSilently()).toBe(false);
    expect(query).toHaveBeenCalledTimes(4);
    expect(result.current.painted).toBe(true);
    expect(result.current.pageLoading).toBe(false);
    expect(result.current.outcomes).toBe(paintedOutcomes);
    expect(onPaint).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolvers[2]({ hasPoints: true, payload: { viewData: [], displayUnit: 'new-1' } });
    });
    await flushMicrotasks();
    expect(onPaint).toHaveBeenCalledTimes(1);
    expect(result.current.outcomes).toBe(paintedOutcomes);

    await act(async () => {
      resolvers[3]({ hasPoints: false });
    });
    await flushMicrotasks();

    expect(onPaint).toHaveBeenCalledTimes(2);
    expect(onPaint.mock.calls[1][0].get(1)?.displayUnit).toBe('new-1');
    expect(onPaint.mock.calls[1][0].has(2)).toBe(false);
    expect(result.current.pageLoading).toBe(false);
    expect(result.current.painted).toBe(true);
    expect(result.current.outcomes.get(1)).toBe('data');
    expect(result.current.outcomes.get(2)).toBeUndefined();
    expect(result.current.hiddenCount).toBe(1);
  });

  it('does not publish a new view when filtering stays off', () => {
    let renders = 0;
    const { result, rerender } = renderHook((props: { roundKey: string }) => {
      renders += 1;
      return useFilteredMetricRound({
        enabled: false,
        favoritesOn: false,
        favoriteKeys: [],
        pluginId: 'plugin',
        groups: groupOf([1]),
        metricIds: [],
        instanceReady: true,
        catalogVersion: 1,
        favoritesReady: true,
        catalogLoading: false,
        roundKey: props.roundKey,
        query: vi.fn(async () => ({ hasPoints: false })),
        onPaint: vi.fn(),
      });
    }, { initialProps: { roundKey: 'a' } });
    const afterMount = renders;
    const outcomes = result.current.outcomes;
    act(() => {
      result.current.invalidate();
      result.current.stop();
    });
    expect(result.current.outcomes).toBe(outcomes);
    expect(renders).toBe(afterMount);
    rerender({ roundKey: 'b' });
    expect(renders).toBe(afterMount + 1);
    expect(result.current.outcomes).toBe(outcomes);
    expect(result.current.pageLoading).toBe(false);
  });

  it('caps a filtered round at its own concurrency and does not raise the site slot limit', async () => {
    const releases: Array<() => void> = [];
    const resolvers: Array<(result: FilteredQueryResult) => void> = [];
    const ids = Array.from({ length: FILTERED_METRIC_ROUND_CONCURRENCY + 4 }, (_, index) => index + 1);
    const query = vi.fn(async () => {
      const release = await acquireMetricRequestSlot();
      releases.push(release);
      const { promise, resolve } = deferred<FilteredQueryResult>();
      resolvers.push(resolve);
      return promise;
    });
    renderHook(() => useFilteredMetricRound({
      enabled: true,
      favoritesOn: false,
      favoriteKeys: [],
      pluginId: 'plugin',
      groups: groupOf(ids),
      metricIds: [],
      instanceReady: true,
      catalogVersion: 1,
      favoritesReady: true,
      catalogLoading: false,
      roundKey: 'capped',
      query,
      onPaint: vi.fn(),
    }));

    await flushMicrotasks();
    await flushMicrotasks();

    expect(query).toHaveBeenCalledTimes(FILTERED_METRIC_ROUND_CONCURRENCY);
    expect(getSiteMetricRequestSlotStats().inFlight).toBe(FILTERED_METRIC_ROUND_CONCURRENCY);
    expect(getSiteMetricRequestSlotStats().queued).toBe(0);
    expect(getActiveSiteMetricSlotLimit()).toBe(SITE_METRIC_REQUEST_SLOT_LIMIT);

    resolvers.splice(0).forEach((resolve) => resolve({ hasPoints: false }));
    releases.splice(0).forEach((release) => release());
    await flushMicrotasks();
    await flushMicrotasks();
    resolvers.splice(0).forEach((resolve) => resolve({ hasPoints: false }));
    releases.splice(0).forEach((release) => release());
    await flushMicrotasks();
    expect(getSiteMetricRequestSlotStats().inFlight).toBe(0);
  });
});
