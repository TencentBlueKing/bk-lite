import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

const { apis, defaultLookup } = vi.hoisted(() => {
  const defaultLookup = {
    monitor_object: {
      id: 11,
      name: 'Host',
      display_name: '主机',
      instance_id_keys: ['instance_id'],
    },
    instance: {
      instance_id: 'mon-1',
      instance_name: 'web-1',
      instance_id_values: ['web-1'],
      instance_id_keys: ['instance_id'],
    },
  };
  return {
    defaultLookup,
    apis: {
      lookupInstance: vi.fn(async () => defaultLookup),
      getInstanceList: vi.fn(async () => ({
        count: 0,
        results: [],
      })),
      getEffectivePlugins: vi.fn(async () => [
        { id: 7, name: 'Host', display_name: '主机' },
      ]),
      getMonitorMetrics: vi.fn(async () => ({
        count: 0,
        items: [],
      })),
    },
  };
});

const { translate } = vi.hoisted(() => ({
  translate: (key: string) => key,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: translate }),
}));

vi.mock('@/app/monitor/api', () => ({
  default: () => ({
    lookupInstance: async (...args: unknown[]) => apis.lookupInstance(...args),
    getInstanceList: async (...args: unknown[]) => apis.getInstanceList(...args),
    getEffectivePlugins: async (...args: unknown[]) =>
      apis.getEffectivePlugins(...args),
    getMonitorMetrics: async (...args: unknown[]) => apis.getMonitorMetrics(...args),
  }),
}));

vi.mock('@/app/monitor/(pages)/view/monitorView', () => ({
  default: () => <div data-testid="monitor-view" />,
}));

vi.mock('@/app/monitor/(pages)/view/monitorAlarm', () => ({
  default: ({ objects }: { objects?: Array<{ id?: number; display_name?: string }> }) => (
    <div
      data-testid="monitor-alarm"
      data-objects={JSON.stringify(objects || [])}
    />
  ),
}));

vi.mock('@/app/monitor/(pages)/view/monitorPolicy', () => ({
  default: () => <div data-testid="monitor-policy" />,
}));

import MonitorViewWidget from '../MonitorViewWidget';
import AlertListWidget from '../AlertListWidget';
import MonitorPolicyWidget from '../MonitorPolicyWidget';
import { resetMonitorPublicContextCache } from '../resolveMonitorPublicContext';

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(() => {
  cleanup();
  resetMonitorPublicContextCache();
  vi.clearAllMocks();
  apis.lookupInstance.mockReset();
  apis.lookupInstance.mockImplementation(async () => defaultLookup);
});

async function assertNoRetrigger(getCount: () => number) {
  const settled = getCount();
  await new Promise((resolve) => setTimeout(resolve, 80));
  expect(getCount()).toBe(settled);
}

describe('monitor public widgets fetch once', () => {
  it('does not retrigger monitor view bootstrap when API identities change each render', async () => {
    render(<MonitorViewWidget monitorId="mon-1" />);
    await waitFor(() => {
      expect(screen.getByTestId('monitor-view')).toBeTruthy();
    });
    expect(apis.lookupInstance).toHaveBeenCalledTimes(1);
    expect(apis.getInstanceList).not.toHaveBeenCalled();
    await assertNoRetrigger(() => apis.lookupInstance.mock.calls.length);
  });

  it('does not retrigger alert list bootstrap when API identities change each render', async () => {
    render(<AlertListWidget monitorId="mon-1" />);
    await waitFor(() => {
      expect(screen.getByTestId('monitor-alarm')).toBeTruthy();
    });
    expect(apis.lookupInstance).toHaveBeenCalledTimes(1);
    expect(apis.getMonitorMetrics).toHaveBeenCalledTimes(1);
    expect(apis.getInstanceList).not.toHaveBeenCalled();
    expect(JSON.parse(screen.getByTestId('monitor-alarm').getAttribute('data-objects') || '[]')).toEqual([
      {
        id: 11,
        name: 'Host',
        display_name: '主机',
        type: '',
        description: '',
      },
    ]);
    await assertNoRetrigger(() => apis.lookupInstance.mock.calls.length);
  });

  it('does not rescan monitor objects after remounting the same monitorId', async () => {
    const { unmount } = render(<MonitorViewWidget monitorId="mon-1" />);
    await waitFor(() => {
      expect(screen.getByTestId('monitor-view')).toBeTruthy();
    });
    expect(apis.lookupInstance).toHaveBeenCalledTimes(1);
    unmount();

    render(<MonitorViewWidget monitorId="mon-1" />);
    await waitFor(() => {
      expect(screen.getByTestId('monitor-view')).toBeTruthy();
    });
    expect(apis.lookupInstance).toHaveBeenCalledTimes(1);
    expect(apis.getInstanceList).not.toHaveBeenCalled();
  });

  it('shows a disabled monitor entry until the href can locate the instance', async () => {
    render(<MonitorViewWidget monitorId="mon-1" />);
    const pending = screen.getByRole('button', { name: 'monitor.views.openInMonitor' });
    expect(pending.hasAttribute('disabled')).toBe(true);
    expect(pending.getAttribute('href')).toBeNull();
    const link = await screen.findByRole('link', { name: 'monitor.views.openInMonitor' });
    const href = link.getAttribute('href') || '';
    expect(href).toContain('monitorObjId=11');
    expect(href).toContain('instance_id=mon-1');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    expect(href).not.toContain('screen');
  });

  it('keeps the monitor entry visible but disabled when lookup cannot locate the instance', async () => {
    apis.lookupInstance.mockResolvedValue(null);
    render(<MonitorViewWidget monitorId="missing-1" />);
    const pending = await screen.findByRole('button', { name: 'monitor.views.openInMonitor' });
    await waitFor(() => {
      expect(screen.getByText('monitor.views.publicWidgetNotFound')).toBeTruthy();
    });
    expect(screen.queryByText('common.loadFailed')).toBeNull();
    expect(screen.queryByRole('button', { name: 'common.retry' })).toBeNull();
    expect(pending.hasAttribute('disabled')).toBe(true);
    expect(pending.getAttribute('href')).toBeNull();
    expect(screen.queryByRole('link', { name: 'monitor.views.openInMonitor' })).toBeNull();
  });

  it('keeps retry when monitor view lookup fails for a reason other than a missing instance', async () => {
    apis.lookupInstance.mockRejectedValue(new Error('network'));
    render(<MonitorViewWidget monitorId="broken-1" />);
    await waitFor(() => {
      expect(screen.getByText('common.loadFailed')).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: 'common.retry' })).toBeTruthy();
    expect(screen.queryByText('monitor.views.publicWidgetNotFound')).toBeNull();
  });

  it('keeps a new-tab alert link when instance lookup finds no instance', async () => {
    apis.lookupInstance.mockResolvedValue(null);
    render(<AlertListWidget monitorId="missing-2" />);
    const link = await screen.findByRole('link', { name: 'monitor.views.openInAlerts' });
    await waitFor(() => {
      expect(screen.getByText('monitor.views.publicWidgetNotFound')).toBeTruthy();
    });
    expect(screen.queryByRole('button', { name: 'common.retry' })).toBeNull();
    expect(link.getAttribute('href')).toBe('/monitor/event/alert?instanceId=missing-2');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    expect(link.getAttribute('href')).not.toContain('/alarm/');
  });

  it('shows missing-instance copy without retry on the policy widget', async () => {
    apis.lookupInstance.mockResolvedValue(null);
    render(<MonitorPolicyWidget monitorId="missing-3" />);
    await waitFor(() => {
      expect(screen.getByText('monitor.views.publicWidgetNotFound')).toBeTruthy();
    });
    expect(screen.queryByRole('button', { name: 'common.retry' })).toBeNull();
    expect(screen.queryByTestId('monitor-policy')).toBeNull();
  });

  it('does not render an open link when the host already owns one', async () => {
    render(<MonitorViewWidget monitorId="mon-1" hideOpenLink />);
    await waitFor(() => {
      expect(screen.getByTestId('monitor-view')).toBeTruthy();
    });
    expect(screen.queryByRole('link', { name: 'monitor.views.openInMonitor' })).toBeNull();
  });
});
