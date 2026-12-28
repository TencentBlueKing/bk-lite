import { renderHook } from '@testing-library/react';
import { AxiosError, type AxiosAdapter } from 'axios';
import { expect, it, vi } from 'vitest';
import { acquireMetricRequestSlot, getActiveSiteMetricSlotLimit, getSiteMetricRequestSlotStats } from '../metricRequestSlot';
import useApiClient from '../request';

vi.mock('@/context/auth', () => ({ useAuth: () => ({ token: 'test-token' }) }));
vi.mock('next-auth/react', () => ({ useSession: () => ({ data: null }) }));

it('holds a metric slot on first request and 429 retry, but leaves other requests outside the queue', async () => {
  const before = getSiteMetricRequestSlotStats();
  const calls: string[] = [];
  const adapter: AxiosAdapter = async (config) => {
    calls.push(config.url || '');
    if (calls.length === 1) {
      throw new AxiosError('busy', 'ERR_BAD_RESPONSE', config, undefined, {
        config,
        data: { message: 'busy' },
        headers: { 'retry-after': '0.001' },
        status: 429,
        statusText: 'Too Many Requests',
      });
    }
    return { config, data: { result: true, data: 'ok' }, headers: {}, status: 200, statusText: 'OK' };
  };
  const { result, unmount } = renderHook(useApiClient);
  try {
    await expect(result.current.post('/monitor/api/metrics_instance/query_by_metric/', {}, { adapter, metricRequestSlot: true }))
      .resolves.toBe('ok');
    expect(calls).toEqual([
      '/monitor/api/metrics_instance/query_by_metric',
      '/monitor/api/metrics_instance/query_by_metric',
    ]);
    expect(getSiteMetricRequestSlotStats().acquiredTotal - before.acquiredTotal).toBe(2);
    expect(getSiteMetricRequestSlotStats().inFlight).toBe(before.inFlight);

    await expect(result.current.get('/unrelated', { adapter })).resolves.toBe('ok');
    expect(getSiteMetricRequestSlotStats().acquiredTotal - before.acquiredTotal).toBe(2);
  } finally {
    unmount();
  }
});

it('does not acquire or retry from a URL alone', async () => {
  const before = getSiteMetricRequestSlotStats();
  const calls: string[] = [];
  const adapter: AxiosAdapter = async (config) => {
    calls.push(config.url || '');
    throw new AxiosError('busy', 'ERR_BAD_RESPONSE', config, undefined, {
      config,
      data: { message: 'busy' },
      headers: { 'retry-after': '0.001' },
      status: 429,
      statusText: 'Too Many Requests',
    });
  };
  const { result, unmount } = renderHook(useApiClient);
  try {
    await expect(result.current.get('/monitor/api/metrics/', { adapter })).rejects.toMatchObject({ status: 429 });
    await expect(result.current.get('/unrelated', { adapter })).rejects.toMatchObject({ status: 429 });
    expect(calls).toEqual(['/monitor/api/metrics', '/unrelated']);
    expect(getSiteMetricRequestSlotStats().acquiredTotal).toBe(before.acquiredTotal);
  } finally {
    unmount();
  }
});

it('removes an aborted monitored request from the queue without sending it', async () => {
  const before = getSiteMetricRequestSlotStats();
  const releases: Array<() => void> = [];
  const controller = new AbortController();
  const adapter = vi.fn<AxiosAdapter>();
  const { result, unmount } = renderHook(useApiClient);
  try {
    for (let index = 0; index < getActiveSiteMetricSlotLimit(); index += 1) {
      releases.push(await acquireMetricRequestSlot());
    }
    const pending = result.current.get('/monitor/api/metrics/', {
      adapter,
      metricRequestSlot: true,
      signal: controller.signal,
    });
    await vi.waitFor(() => expect(getSiteMetricRequestSlotStats().queued).toBe(before.queued + 1));
    controller.abort();
    await expect(pending).rejects.toBeDefined();
    expect(adapter).not.toHaveBeenCalled();
    expect(getSiteMetricRequestSlotStats().queued).toBe(before.queued);
  } finally {
    releases.forEach((release) => release());
    unmount();
  }
  expect(getSiteMetricRequestSlotStats().inFlight).toBe(before.inFlight);
});
