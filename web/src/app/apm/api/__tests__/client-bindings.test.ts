import { renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import useApmApi from '../index';

const transport = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  isLoading: false,
}));

vi.mock('@/utils/request', () => ({ default: () => ({ ...transport }) }));

it('keeps query callbacks stable when loading changes and rebinds only the replaced method', () => {
  const hook = renderHook(() => useApmApi());
  const initial = hook.result.current;
  transport.isLoading = true;
  hook.rerender();
  expect(hook.result.current.isLoading).toBe(true);
  for (const [key, value] of Object.entries(initial)) {
    if (typeof value === 'function') {
      expect(hook.result.current[key as keyof typeof initial], key).toBe(value);
    }
  }

  const original = transport.post;
  transport.post = vi.fn();
  try {
    hook.rerender();
    const next = hook.result.current;
    expect(next.getServiceRed).toBe(initial.getServiceRed);
    expect(next.updateApplication).toBe(initial.updateApplication);
    expect(next.updateSlo).toBe(initial.updateSlo);
    expect(next.deletePolicy).toBe(initial.deletePolicy);
    expect(next.retryNotificationDelivery).not.toBe(initial.retryNotificationDelivery);
    next.retryNotificationDelivery('d1');
    next.retryNotificationDelivery('d1', []);
    expect(transport.post.mock.calls).toEqual([
      ['/apm/notification-deliveries/d1/retry/', {}],
      ['/apm/notification-deliveries/d1/retry/', { recipients: [] }],
    ]);
    expect(original).not.toHaveBeenCalled();
  } finally {
    transport.isLoading = false;
    transport.post = original;
    hook.unmount();
  }
});
