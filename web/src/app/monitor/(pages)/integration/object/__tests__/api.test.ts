import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import useMonitorApi from '@/app/monitor/api';
import useObjectApi from '../api';

const get = vi.hoisted(() => vi.fn());
vi.mock('@/utils/request', () => ({ default: () => ({ get }) }));

describe('监控对象配置', () => {
  it('对象展示列与指标目录保留分页扩展字段，并对异常结果返回空页', async () => {
    const { result } = renderHook(() => ({
      ...useObjectApi(),
      ...useMonitorApi()
    }));
    const page = { items: [{ id: 1 }], count: 10, metric_groups: [{ id: 2 }] };
    const params = { monitor_object_id: 3, monitor_plugin_id: 5 };
    const signal = new AbortController().signal;
    for (const [request, policy] of [
      [() => result.current.getObjectMetrics(3, 5, { signal }), { metricRequestSlot: true }],
      [() => result.current.getMonitorMetrics(params, { signal }), { metricRequestSlot: true }],
      [() => result.current.getMetricsGroup(params, { signal }), {}]
    ] as const) {
      get.mockResolvedValueOnce(page);
      expect(await request()).toBe(page);
      expect(get.mock.lastCall?.[1]).toEqual({
        ...policy,
        signal,
        params: { ...params, page: 1, page_size: 100 }
      });
      get.mockResolvedValueOnce({ results: page.items, count: 10 });
      expect(await request()).toEqual({ items: [], count: 0 });
    }
  });

  it('只对旧数组结果补齐展示名和类型，原生分页结果保留原状', async () => {
    const { result } = renderHook(useObjectApi);
    const item = { id: 2, name: 'host', type: 'os', children_count: 3 };
    get.mockResolvedValueOnce([item]);
    expect(await result.current.getObjects()).toEqual({
      count: 1,
      results: [{ ...item, display_name: 'host', type_id: 'os' }]
    });
    const page = { count: 3, results: [item] };
    get.mockResolvedValueOnce(page);
    expect(await result.current.getObjects()).toBe(page);
  });
});
