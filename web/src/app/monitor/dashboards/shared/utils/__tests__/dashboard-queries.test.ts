import { describe, expect, it, vi } from 'vitest';
import type { BaseMetricConfig } from '../../types';
import { createDashboardQueries, METRIC_QUERY_CONCURRENCY } from '../dashboard-queries';

vi.mock('../metric-series', () => ({
  toMetricSeries: vi.fn((metric, result) => ({
    ...metric,
    viewData: result.data.result,
    loadState: 'success'
  }))
}));

const timeValues = { timeRange: [1700000000, 1700003600], originValue: null };
const metric: BaseMetricConfig = {
  name: 'cpu', display_name: 'CPU', description: 'CPU usage',
  unit: 'percent', query: 'cpu_query', color: '#fff'
};

const setup = (getInstanceQuery = vi.fn().mockResolvedValue({ data: { result: [{ value: 42 }] } })) => ({
  getInstanceQuery,
  queries: createDashboardQueries({
    getInstanceQuery, idValues: ['host-a'], instanceIdKeys: ['host'],
    currentInstanceInterval: 60, monitorObjectId: 7, instanceId: 'instance-8',
    resolvedInstanceName: 'Host A'
  })
});

describe('dashboard queries', () => {
  it('loads a metric with the dashboard query parameters and returns its named series', async () => {
    const { queries, getInstanceQuery } = setup();
    const result = await queries.loadMetric(metric, timeValues);

    expect(METRIC_QUERY_CONCURRENCY).toBe(4);
    expect(getInstanceQuery).toHaveBeenCalledTimes(1);
    expect(getInstanceQuery).toHaveBeenCalledWith(expect.objectContaining({
      capability_id: 'dashboard:v1:261e3c4e', monitor_object_id: 7, instance_ids: ['instance-8'],
      source_unit: 'percent', auto_convert_unit: false, start: 1700000000,
      end: 1700003600, time: 1700003600
    }));
    expect(result).toEqual(['cpu', { ...metric, viewData: [{ value: 42 }], loadState: 'success' }]);
  });

  it('returns an empty named series when a metric query rejects', async () => {
    const { queries } = setup(vi.fn().mockRejectedValue(new Error('query failed')));
    expect(await queries.loadMetric(metric, timeValues)).toEqual([
      'cpu', { ...metric, viewData: [], loadState: 'error' }
    ]);
  });

  it('uses fixed status fields for success and preserves the empty response', async () => {
    const { queries, getInstanceQuery } = setup(vi.fn().mockResolvedValue({ data: { result: [] } }));
    const status = { name: 'host_status', description: 'Probe status', query: 'status_query' };
    expect(await queries.loadStatus(status, timeValues)).toEqual({
      ...status, display_name: '采集状态', color: '#27c274', unit: 'counts',
      viewData: [], loadState: 'success'
    });
    expect(getInstanceQuery).toHaveBeenCalledWith(expect.objectContaining({
      capability_id: 'dashboard:v1:88d0a934', source_unit: 'counts', instance_ids: ['instance-8']
    }));
  });

  it('returns the fixed status fields and empty series when its query rejects', async () => {
    const { queries } = setup(vi.fn().mockRejectedValue(new Error('query failed')));
    expect(await queries.loadStatus({ name: 'host_status', description: 'Probe status', query: 'status_query' }, timeValues))
      .toEqual({
        name: 'host_status', description: 'Probe status', query: 'status_query',
        display_name: '采集状态', color: '#27c274', unit: 'counts',
        viewData: [], loadState: 'error'
      });
  });
});
