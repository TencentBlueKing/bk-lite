import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HandledRequestError } from '@/utils/request';
import MonitorPolicyWidget from '../MonitorPolicyWidget';

const { resolveContext, t } = vi.hoisted(() => ({
  resolveContext: vi.fn(),
  t: (key: string) => key,
}));

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t }) }));
vi.mock('@/app/monitor/api', () => ({ default: () => ({}) }));
vi.mock('../resolveMonitorPublicContext', () => ({ resolveMonitorPublicContext: resolveContext }));
vi.mock('@/app/monitor/(pages)/view/monitorPolicy', () => ({
  default: ({ monitorName }: { monitorName: string }) => <div>{monitorName}</div>,
}));

afterEach(() => {
  cleanup();
  resolveContext.mockReset();
});

describe('monitor policy request feedback', () => {
  it.each([
    [new HandledRequestError('denied', { status: 403 }), 'common.noAuth'],
    [new HandledRequestError('missing', { status: 404 }), 'monitor.views.publicWidgetNotFound'],
    [{ status: 403 }, 'common.loadFailed'],
  ] as const)('retries after %s with a fresh lookup', async (failure, message) => {
    resolveContext.mockRejectedValueOnce(failure).mockResolvedValueOnce({
      monitorName: 'demo-host',
      form: { instance_id: 'host-1' },
    });
    render(<MonitorPolicyWidget monitorId="host-1" />);
    await screen.findByText(message);
    fireEvent.click(screen.getByRole('button', { name: 'common.retry' }));
    await screen.findByText('demo-host');
    expect(resolveContext.mock.calls.map(([id, , options]) => [id, options.refresh]))
      .toEqual([['host-1', false], ['host-1', true]]);
    expect(screen.queryByText(message)).toBeNull();
  });
});
