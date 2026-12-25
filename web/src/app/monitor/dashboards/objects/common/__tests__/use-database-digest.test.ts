import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useDatabaseDigest } from '../use-database-digest';

const api = vi.hoisted(() => ({ getInstanceQuery: vi.fn(), getInstanceInstantQuery: vi.fn() }));
vi.mock('@/app/monitor/api/view', () => ({ default: () => api }));
vi.mock('@/app/monitor/utils/common', () => ({
  getRecentTimeRange: () => [1000, 1900],
  renderChart: (rows: { values: number[][] }[]) => rows.flatMap(({ values }) =>
    values.map(([time, value1]) => ({ time, value1 }))
  )
}));

const metric = { name: 'calls', query: 'total', unit: 'counts' as const, display_name: '', color: '', description: '' };
const metrics = [
  metric,
  { ...metric, name: 'rate', query: 'rate(total[__$window__])' },
  { ...metric, name: 'duration', query: 'duration', range: true }
];
const props = {
  instanceId: 'db1', monitorObjectId: 7, instanceName: 'first', reloadKey: 0,
  idValues: ['host'], instanceIdKeys: ['ip'], timeValues: { timeRange: [1000, 1900], originValue: 0 }
};
const sample = (value: number) => ({ data: { result: [{ value: [1900, value] }] } });

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it('normalizes instant points and keeps successful rows when one range query fails', async () => {
  api.getInstanceInstantQuery.mockResolvedValue(sample(0));
  api.getInstanceQuery.mockRejectedValueOnce(new Error('unavailable')).mockResolvedValue({
    data: { result: [{ values: [[1000, 3], [1900, 4]] }] }
  });
  const { result, rerender } = renderHook((input) => useDatabaseDigest(metrics, input), { initialProps: props });
  await waitFor(() => expect(result.current?.calls.viewData).toEqual([{ time: 1900, value1: 0 }]));
  expect(result.current?.rate.loadState).toBe('error');
  expect(result.current?.duration.viewData).toHaveLength(2);
  expect(api.getInstanceInstantQuery).toHaveBeenCalledWith(expect.objectContaining({
    instance_ids: ['db1'], monitor_object_id: '7', auto_convert_unit: false
  }));
  rerender({ ...props, idValues: ['host'] });
  expect(api.getInstanceQuery).toHaveBeenCalledTimes(2);
  rerender({ ...props, reloadKey: 1 });
  expect(result.current).toBeNull();
  await waitFor(() => expect(result.current?.rate.loadState).toBe('success'));
  expect(api.getInstanceQuery).toHaveBeenCalledTimes(4);
});

it('ignores late results after switching instances and clears an empty selection', async () => {
  let finish!: (data: ReturnType<typeof sample>) => void;
  api.getInstanceInstantQuery.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }))
    .mockResolvedValue(sample(2));
  api.getInstanceQuery.mockResolvedValue({});
  const { result, rerender } = renderHook((input) => useDatabaseDigest(metrics, input), { initialProps: props });
  rerender({ ...props, instanceId: 'db2' });
  await waitFor(() => expect(result.current?.calls.viewData[0].value1).toBe(2));
  await act(async () => finish(sample(1)));
  expect(result.current?.calls.viewData[0].value1).toBe(2);
  rerender({ ...props, idValues: [] });
  expect(result.current).toEqual({});
  expect(api.getInstanceInstantQuery).toHaveBeenCalledTimes(2);
});
