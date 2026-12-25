import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DASHBOARD_INSTANCE_SELECTOR_PAGE_SIZE } from '../../../shared/utils/constants';
import { dashboardInstanceHref, useDashboardInstances } from '../use-dashboard-instances';

afterEach(cleanup);

describe('监控看板实例选择器', () => {
  it('跨页按实例 ID 保留首条记录，复合身份只搜索子实例', async () => {
    const size = DASHBOARD_INSTANCE_SELECTOR_PAGE_SIZE;
    const first = {
      instance_id: 'id-1',
      instance_id_values: ['host-a', 'worker,1'],
      ip: '192.0.2.1',
      interval: '60'
    };
    const list = vi.fn()
      .mockResolvedValueOnce({ count: size + 3, results: Array(size).fill(first) })
      .mockResolvedValueOnce({
        count: size + 3,
        results: [{ instance_id: '' }, { instance_id: 'id-1' }, { instance_id: 'id-2' }]
      });
    const readFacts = (row: { ip?: string }) => ({ ip: row.ip });
    const { result } = renderHook(() => useDashboardInstances('12', list, readFacts));
    await waitFor(() => expect(result.current.instanceListSettled).toBe(true));
    expect(list).toHaveBeenNthCalledWith(2, '12', { page: 2, page_size: size });
    expect(result.current.instanceOptions).toMatchObject([
      {
        label: 'worker,1',
        value: 'id-1',
        ip: '192.0.2.1',
        searchTokens: ['worker,1'],
        instanceIdValues: ['host-a', 'worker,1'],
        interval: 60
      },
      { label: 'id-2', value: 'id-2' }
    ]);
    const href = dashboardInstanceHref('process', 'screen=1', result.current.instanceOptions, 'id-1');
    const url = new URL(href, 'https://example.invalid');
    expect(url.pathname).toBe('/monitor/view/dashboard/process');
    expect(Object.fromEntries(url.searchParams)).toEqual({
      screen: '1',
      instance_name: 'worker,1',
      instance_id: 'id-1',
      instance_id_values: '["host-a","worker,1"]'
    });
  });

  it('列表外的旧元组保留名称和包含逗号的维度', () => {
    const value = "('node-a', 'a,b')";
    const href = dashboardInstanceHref('process', 'instance_name=old', [], value, '预设名称');
    const params = new URL(href, 'https://example.invalid').searchParams;
    expect(params.get('instance_id')).toBe(value);
    expect(params.get('instance_name')).toBe('预设名称');
    expect(params.get('instance_id_values')).toBe('["node-a","a,b"]');
  });

  it('切换对象后忽略旧响应，失败时结束加载且清空列表', async () => {
    let complete!: (value: unknown) => void;
    const pending = new Promise((resolve) => { complete = resolve; });
    const list = vi.fn()
      .mockResolvedValueOnce({ results: [{ instance_id: 'first' }] })
      .mockReturnValueOnce(pending)
      .mockRejectedValueOnce(new Error('unavailable'));
    const { result, rerender } = renderHook((id) => useDashboardInstances(id, list), {
      initialProps: ''
    });
    expect(list).not.toHaveBeenCalled();
    rerender('first');
    await waitFor(() => expect(result.current.instanceOptions).toHaveLength(1));
    rerender('second');
    expect(result.current.instanceLoading).toBe(true);
    expect(result.current.instanceListSettled).toBe(false);
    rerender('third');
    await waitFor(() => expect(result.current.instanceListSettled).toBe(true));
    await act(async () => complete({ results: [{ instance_id: 'stale' }] }));
    expect(result.current.instanceOptions).toEqual([]);
    expect(result.current.instanceLoading).toBe(false);
  });
});
