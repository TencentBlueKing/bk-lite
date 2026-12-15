import React from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { IntlProvider } from 'react-intl';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import zh from '@/app/node-manager/locales/zh.json';

const request = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  del: vi.fn(),
  patch: vi.fn(),
}));

vi.mock('@/utils/request', () => ({
  default: () => request,
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (time: string, format?: string) =>
      format === 'HH:mm' ? `hm:${time}` : `full:${time}`,
  }),
}));

import ProbeLogPanel from '../ProbeLogPanel';

type LocaleJson = Record<string, unknown>;

const flatten = (obj: LocaleJson, prefix = '', out: Record<string, string> = {}) => {
  Object.keys(obj).forEach((key) => {
    const value = obj[key];
    const messageKey = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      flatten(value as LocaleJson, messageKey, out);
    } else {
      out[messageKey] = String(value);
    }
  });
  return out;
};

const messages = flatten(zh as LocaleJson);

const ready = (overrides: Record<string, unknown> = {}) => ({
  status: 'ready',
  read_at: '2026-12-02T08:00:00Z',
  window_start: '2026-12-02T07:00:00Z',
  covered_from: '2026-12-02T07:00:00Z',
  truncated: false,
  groups: [
    {
      level: 'E',
      plugin: 'outputs.nats',
      message: 'write failed',
      count: 2,
      first_at: '2026-12-02T07:40:00Z',
      last_at: '2026-12-02T07:50:00Z',
    },
  ],
  ...overrides,
});

function renderPanel(props: Partial<React.ComponentProps<typeof ProbeLogPanel>> = {}) {
  return render(
    <IntlProvider locale="zh" messages={messages}>
      <ProbeLogPanel
        nodeId="node-1"
        collectorId="telegraf_linux"
        collectorName="Telegraf"
        active
        {...props}
      />
    </IntlProvider>
  );
}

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
  vi.clearAllMocks();
});

describe('ProbeLogPanel', () => {
  it('maps each status to its copy and requests the probe log url', async () => {
    const cases: Array<[Record<string, unknown>, string]> = [
      [{ status: 'offline' }, '节点离线，读不到本机日志'],
      [{ status: 'executor_stopped' }, '执行器未运行'],
      [{ status: 'not_configured' }, '该探针没有绑定配置'],
      [{ status: 'executor_no_response' }, '执行器未响应：可能还没升级到支持日志读取的版本，或没有连上 NATS'],
      [{ status: 'timeout' }, '读取超时，可重试'],
      [{ status: 'no_file' }, '还没有该探针的 stderr 文件'],
      [{ status: 'read_failed' }, '读取失败'],
      [ready({ groups: [] }), '这段时间没有错误或警告'],
    ];

    for (const [payload, copy] of cases) {
      request.get.mockResolvedValueOnce(payload);
      const view = renderPanel();
      expect(await screen.findByText(copy)).toBeTruthy();
      view.unmount();
    }

    expect(request.get).toHaveBeenCalledWith(
      '/node_mgmt/api/node/node-1/probe_log/?collector_id=telegraf_linux&minutes=15'
    );
  });

  it('does not request while the log tab is closed', async () => {
    renderPanel({ active: false });
    await act(async () => {
      await Promise.resolve();
    });
    expect(request.get).not.toHaveBeenCalled();
  });

  it('requests logs for the extended collectors', async () => {
    const names = [
      'Filebeat',
      'Auditbeat',
      'Packetbeat',
      'Winlogbeat',
      'Vector',
      'Ansible-Executor',
      'NATS-Executor',
      'OTel-Collector',
      'Snmptrapd',
    ];
    for (const name of names) {
      request.get.mockResolvedValueOnce(ready());
      const view = renderPanel({ collectorName: name, collectorId: 'collector-1' });
      expect(await screen.findByText('write failed')).toBeTruthy();
      view.unmount();
    }
    expect(request.get).toHaveBeenCalledTimes(names.length);
    for (const call of request.get.mock.calls) {
      expect(String(call[0])).toBe('/node_mgmt/api/node/node-1/probe_log/?collector_id=collector-1&minutes=15');
    }
  });

  it('shows unsupported locally for a collector outside the supported set', async () => {
    renderPanel({ collectorName: 'NodeExporter' });
    expect(screen.getByText('暂不支持该探针')).toBeTruthy();
    await act(async () => {
      await Promise.resolve();
    });
    expect(request.get).not.toHaveBeenCalled();
  });

  it('drops a stale response after the collector changes', async () => {
    const resolvers: Array<(value: unknown) => void> = [];
    request.get.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolvers.push(resolve);
        })
    );

    const view = renderPanel({ collectorId: 'collector-a' });
    await waitFor(() => expect(request.get.mock.calls.length).toBeGreaterThan(0));
    view.rerender(
      <IntlProvider locale="zh" messages={messages}>
        <ProbeLogPanel
          nodeId="node-1"
          collectorId="collector-b"
          collectorName="Telegraf"
          active
        />
      </IntlProvider>
    );
    await waitFor(() =>
      expect(request.get.mock.calls.some((call) => String(call[0]).includes('collector_id=collector-b'))).toBe(true)
    );

    await act(async () => {
      resolvers.slice(0, -1).forEach((resolve) =>
        resolve(ready({ groups: [{ ...ready().groups[0], message: 'stale-message' }] }))
      );
    });
    expect(screen.queryByText('stale-message')).toBeNull();

    await act(async () => {
      resolvers[resolvers.length - 1](ready({ groups: [{ ...ready().groups[0], message: 'fresh-message' }] }));
    });
    expect(await screen.findByText('fresh-message')).toBeTruthy();
    expect(screen.queryByText('stale-message')).toBeNull();
  });

  it('does not show partial coverage when covered_from equals window_start', async () => {
    request.get.mockResolvedValueOnce(
      ready({
        window_start: '2026-12-02T07:45:00Z',
        covered_from: '2026-12-02T07:45:00Z',
      })
    );
    renderPanel({ collectorName: 'Filebeat', collectorId: 'filebeat_linux' });
    expect(await screen.findByText('write failed')).toBeTruthy();
    expect(screen.queryByText(/只覆盖/)).toBeNull();
  });

  it('shows partial coverage and truncation hints', async () => {
    request.get.mockResolvedValueOnce(
      ready({
        covered_from: '2026-12-02T07:30:00Z',
        truncated: true,
      })
    );
    renderPanel();
    expect(
      await screen.findByText('只覆盖 hm:2026-12-02T07:30:00Z 之后。探针重启过，或日志较多没有读完。')
    ).toBeTruthy();
    expect(screen.getByText('只列出最近 50 种')).toBeTruthy();
  });

  it('hides coverage and truncation hints when the window is fully covered', async () => {
    request.get.mockResolvedValueOnce(ready());
    renderPanel();
    expect(await screen.findByText('write failed')).toBeTruthy();
    expect(screen.queryByText(/只覆盖/)).toBeNull();
    expect(screen.queryByText('只列出最近 50 种')).toBeNull();
  });

  it('treats a minute value above 60 as 60', async () => {
    request.get.mockResolvedValue(ready());
    renderPanel();
    expect(await screen.findByText('write failed')).toBeTruthy();
    const input = screen.getByRole('spinbutton', { name: '分钟' });
    const user = userEvent.setup();
    await user.clear(input);
    await user.type(input, '99{Enter}');
    await waitFor(() => {
      expect(request.get).toHaveBeenCalledWith(
        '/node_mgmt/api/node/node-1/probe_log/?collector_id=telegraf_linux&minutes=60'
      );
    });
    expect((input as HTMLInputElement).value).toBe('60');
  });

  it('disables refresh while a read is in flight', async () => {
    let resolveRequest: (value: unknown) => void = () => undefined;
    request.get.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        })
    );
    renderPanel();
    const button = await screen.findByRole('button', { name: /刷新/ });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    await act(async () => {
      resolveRequest(ready());
    });
    expect((screen.getByRole('button', { name: /刷新/ }) as HTMLButtonElement).disabled).toBe(false);
  });
});
