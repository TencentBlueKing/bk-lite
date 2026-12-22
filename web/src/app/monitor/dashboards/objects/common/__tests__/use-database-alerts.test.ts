import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useDatabaseAlerts } from '../use-database-alerts';

const getMonitorAlert = vi.hoisted(() => vi.fn());
vi.mock('@/app/monitor/api', () => ({ default: () => ({ getMonitorAlert }) }));

const options = (instanceId = 'db1', tab = 'overview', offset = 0) => ({
  instanceId,
  tab,
  queryTimeRange: null,
  timeValues: { timeRange: [1000000 + offset, 1900000 + offset], originValue: 0 }
});

const sample = {
  count: 3,
  results: [{ id: 'a', created_at: '2026-07-01T09:00:00Z', status: 'new' }]
};

afterEach(() => {
  cleanup();
  getMonitorAlert.mockReset();
});

it('queries only a selected instance on the overview, dropping stale responses', async () => {
  let resolveOld!: (payload: typeof sample) => void;
  getMonitorAlert.mockImplementationOnce(() => new Promise((resolve) => { resolveOld = resolve; }));
  getMonitorAlert.mockResolvedValueOnce({ count: 0, results: [] });
  const { result, rerender } = renderHook(useDatabaseAlerts, { initialProps: options('') });
  rerender(options('db1', 'replication'));
  expect(getMonitorAlert).not.toHaveBeenCalled();
  rerender(options('db1'));
  expect(getMonitorAlert).toHaveBeenCalledWith({
    monitor_instance_id: 'db1', status_in: 'new', page: 1, page_size: 20
  });
  rerender(options('db2'));
  await waitFor(() => expect(result.current.overview.alertCount).toBe(0));
  await act(async () => resolveOld(sample));
  expect(result.current.overview.alertCount).toBe(0);
  expect(result.current.overview.alertEvents).toEqual([]);
});

it('keeps events during a rolling refresh and gives the open drawer control of the count', async () => {
  getMonitorAlert.mockResolvedValueOnce(sample);
  let rejectRefresh!: (error: Error) => void;
  getMonitorAlert.mockImplementationOnce(() => new Promise((_, reject) => { rejectRefresh = reject; }));
  const { result, rerender } = renderHook(useDatabaseAlerts, { initialProps: options() });
  await waitFor(() => expect(result.current.overview.alertCount).toBe(3));
  rerender(options('db1', 'overview', 30000));
  expect(result.current.overview.alertEvents[0].alertId).toBe('a');
  expect(result.current.eventsLoading).toBe(false);
  act(() => {
    result.current.overview.onFocusAlert('a');
    result.current.drawer.onCount(8);
  });
  await act(async () => rejectRefresh(new Error('unavailable')));
  expect(result.current.overview.alertEvents).toEqual([]);
  expect(result.current.overview.alertCount).toBe(8);
  expect(result.current.drawer).toMatchObject({ open: true, focusAlertId: 'a', refreshKey: 1 });
  act(() => result.current.overview.onOpenAlerts());
  expect(result.current.drawer).toMatchObject({ open: true, focusAlertId: '', refreshKey: 2 });
});

it.each([true, false])('preserves the instance switch policy when clearSelection is %s', async (clear) => {
  getMonitorAlert.mockResolvedValue(sample);
  const initialProps = { ...options(), clearSelectionOnInstanceChange: clear };
  const { result, rerender } = renderHook(useDatabaseAlerts, { initialProps });
  await waitFor(() => expect(result.current.overview.alertCount).toBe(3));
  act(() => result.current.overview.onFocusAlert('a'));
  rerender({ ...initialProps, instanceId: 'db2', tab: 'replication' });
  expect(result.current.drawer.focusAlertId).toBe(clear ? '' : 'a');
  expect(result.current.overview.alertCount).toBeNull();
  expect(result.current.overview.alertEvents).toEqual([]);
  expect(result.current.eventsLoading).toBe(true);
});
