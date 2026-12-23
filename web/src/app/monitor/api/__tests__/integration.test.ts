import { renderHook } from '@testing-library/react';
import { expect, expectTypeOf, it, vi } from 'vitest';
import type { FlowAccessGuideDoc } from '@/app/monitor/types/integration';
import useIntegrationApi from '../integration';

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
}));
vi.mock('@/utils/request', () => ({ default: () => ({ ...client }) }));

it('采集接入保留指南类型、原始请求体和异常，替换请求方法后重新绑定', async () => {
  const hook = renderHook(useIntegrationApi);
  const previous = client.post;
  try {
    const first = hook.result.current.getFlowGuide;
    expectTypeOf(first).returns.toEqualTypeOf<Promise<FlowAccessGuideDoc>>();
    hook.rerender();
    expect(hook.result.current.getFlowGuide).toBe(first);

    client.post = vi.fn();
    hook.rerender();
    const api = hook.result.current;
    const params = { protocol: 'netflow' as const, cloud_region_id: 2, monitor_object_id: 3 };
    const doc = { content: 'guide' };
    client.post.mockResolvedValueOnce(doc);
    await expect(api.getFlowGuide(params)).resolves.toBe(doc);
    expect(client.post.mock.calls[0]).toEqual(['/monitor/api/manual_collect/flow_access_guide/', params]);
    expect(client.post.mock.calls[0][1]).toBe(params);
    expect(previous).not.toHaveBeenCalled();

    const failure = new Error('failed');
    client.post.mockImplementationOnce(() => { throw failure; });
    await expect(api.createCollectDetectTask({})).rejects.toBe(failure);
    client.post.mockRejectedValueOnce(failure);
    await expect(api.updateMetricsGroup([])).rejects.toBe(failure);
  } finally {
    client.post = previous;
    hook.unmount();
  }
});
