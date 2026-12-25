import { renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import useViewApi from '../view';

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('@/utils/request', () => ({ default: () => ({ ...client }) }));

it('保持看板查询引用稳定，并且只为指标接口默认关闭错误提示', async () => {
  const hook = renderHook(useViewApi);
  const first = hook.result.current;
  hook.rerender();
  for (const key of Object.keys(first) as Array<keyof typeof first>) {
    expect(hook.result.current[key], key).toBe(first[key]);
  }
  const previous = client.post;
  client.post = vi.fn();
  try {
    hook.rerender();
    const api = hook.result.current;
    expect(api.getInstanceChain).toBe(first.getInstanceChain);
    expect(api.saveViewColumnPreference).toBe(first.saveViewColumnPreference);
    expect(api.getInstanceQuery).not.toBe(first.getInstanceQuery);
    const params = {} as Parameters<typeof api.getInstanceQuery>[0];
    const signal = new AbortController().signal;
    await api.getInstanceQuery(params, { signal });
    await api.getInstanceInstantQuery(params, { suppressErrorNotification: false });
    await api.queryFlowConversations(params);
    await api.getInstanceSearch(3, {} as Parameters<typeof api.getInstanceSearch>[1]);
    expect(previous).not.toHaveBeenCalled();
    expect(client.post.mock.calls).toEqual([
      ['/monitor/api/metrics_instance/query_by_metric_range/', params, { suppressErrorNotification: true, signal, metricRequestSlot: true }],
      ['/monitor/api/metrics_instance/query_by_metric/', params, { suppressErrorNotification: false, metricRequestSlot: true }],
      ['/monitor/api/metrics_instance/query_flow_conversations/', params, { suppressErrorNotification: true }],
      ['/monitor/api/monitor_instance/3/search/', {}, { metricRequestSlot: true }],
    ]);
    const failure = new Error('failed');
    client.post.mockRejectedValueOnce(failure);
    await expect(api.diagnoseInstanceChain(3, 'host')).rejects.toBe(failure);
  } finally {
    client.post = previous;
    hook.unmount();
  }
});
