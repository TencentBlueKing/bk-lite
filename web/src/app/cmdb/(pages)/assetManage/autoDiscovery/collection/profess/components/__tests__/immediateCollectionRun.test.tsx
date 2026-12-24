import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getCollectDetail: vi.fn(),
  getCollectRun: vi.fn(),
  getCollectModelTree: vi.fn(),
  collectNow: vi.fn(),
}));

vi.mock('antd', async () => {
  const actual = await vi.importActual<typeof import('antd')>('antd');
  return {
    ...actual,
    message: {
      error: vi.fn(),
      success: vi.fn(),
      warning: vi.fn(),
    },
  };
});

vi.mock('next/navigation', () => ({
  useParams: () => ({ id: 'task-1' }),
  useSearchParams: () =>
    new URLSearchParams(
      `from=${encodeURIComponent('/cmdb/assetManage/autoDiscovery/collection?plugin=mysql&name=prod&exec_status=3&page=2')}`,
    ),
}));

const router = vi.hoisted(() => ({ push: vi.fn() }));
const request = vi.hoisted(() => ({
  post: vi.fn(),
  get: vi.fn(),
}));

vi.mock('@/console-layout', () => ({
  useScreenAwareRouter: () => router,
}));

vi.mock('@/utils/request', () => ({
  default: () => request,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/app/cmdb/api', () => ({
  useCollectApi: () => api,
}));

import { message } from 'antd';
import ImmediateCollectionRunPage from '../immediateCollectionRun';

const detail = {
  name: '华高1完整链路测试',
  model_id: 'vmware',
  task_type: 'vm',
  params: { host: '10.10.16.254' },
  access_point: [{ id: 'node-1', name: 'fusion-collector-default' }],
};

function run(stage: string) {
  return {
    id: 'run-4',
    stage,
    round_key: 'round-a',
    operator: 'admin',
    started_at: '2026-12-03T10:00:00+08:00',
    finished_at: '',
    error_stage: '',
    error_code: '',
    logs: [],
  };
}

beforeAll(() => {
  window.matchMedia = vi.fn().mockImplementation(() => ({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  global.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

beforeEach(() => {
  api.getCollectDetail.mockResolvedValue(detail);
  api.getCollectRun.mockResolvedValue(run('collect'));
  api.getCollectModelTree.mockResolvedValue([]);
  api.collectNow.mockResolvedValue({});
  request.post.mockResolvedValue({ items: [] });
  request.get.mockResolvedValue({ services: [] });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function openPage() {
  render(<ImmediateCollectionRunPage />);
  await screen.findByRole('heading', { name: /华高1完整链路测试/ });
  await screen.findByText('Collection.immediateRun.status.running');
}

describe('immediate collection refresh', () => {
  it('does not toast on first load, then reports refresh success', async () => {
    await openPage();

    expect(message.success).not.toHaveBeenCalled();
    expect(message.error).not.toHaveBeenCalled();
    expect(api.getCollectRun).toHaveBeenCalledTimes(1);
    expect(api.getCollectRun).toHaveBeenCalledWith('task-1');

    api.getCollectRun.mockResolvedValue(run('finished'));
    fireEvent.click(screen.getByRole('button', { name: /Collection\.immediateRun\.refresh/ }));

    await waitFor(() => {
      expect(message.success).toHaveBeenCalledWith('Collection.immediateRun.refreshSuccess');
    });
    expect(message.error).not.toHaveBeenCalled();
    expect(api.getCollectDetail).toHaveBeenLastCalledWith('task-1', { suppressErrorNotification: true });
    expect(api.getCollectRun).toHaveBeenLastCalledWith('task-1', { suppressErrorNotification: true });
    expect(await screen.findByText('Collection.immediateRun.status.done')).toBeTruthy();
  });

  it('reports refresh failure and keeps the progress already on screen', async () => {
    await openPage();

    api.getCollectDetail.mockRejectedValueOnce(new Error('down'));
    api.getCollectRun.mockRejectedValueOnce(new Error('down'));
    fireEvent.click(screen.getByRole('button', { name: /Collection\.immediateRun\.refresh/ }));

    await waitFor(() => {
      expect(message.error).toHaveBeenCalledWith('Collection.immediateRun.refreshFailed');
    });
    expect(message.success).not.toHaveBeenCalled();
    expect(screen.getByRole('heading', { name: /华高1完整链路测试/ })).toBeTruthy();
    expect(screen.getByText('Collection.immediateRun.status.running')).toBeTruthy();
    expect(screen.queryByText('Collection.immediateRun.missing')).toBeNull();
  });

  it('polls an open run and stops after it finishes', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    try {
      api.getCollectRun.mockResolvedValue({
        ...run('collect'),
        logs: [
          {
            time: '2026-12-03T10:00:00+08:00',
            stage: 'dispatch',
            result: '采集器已确认接收本次执行指令',
            error_code: '',
          },
        ],
      });
      await openPage();
      expect(api.getCollectRun).toHaveBeenCalledTimes(1);
      expect(screen.getByText((text) => /\d{2}-\d{2} \d{2}:\d{2}:\d{2}/.test(text))).toBeTruthy();

      api.getCollectRun.mockResolvedValue({ ...run('finished'), finished_at: '2026-12-03T10:02:00+08:00' });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3000);
      });

      await waitFor(() => {
        expect(api.getCollectRun).toHaveBeenCalledTimes(2);
      });
      expect(await screen.findByText('Collection.immediateRun.status.done')).toBeTruthy();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(3000);
      });
      expect(api.getCollectRun).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('starts another collection from a finished run without leaving the page', async () => {
    api.getCollectRun.mockResolvedValue({ ...run('failed'), finished_at: '2026-12-03T10:02:00+08:00' });
    render(<ImmediateCollectionRunPage />);
    const rerun = await screen.findByRole('button', { name: 'Collection.immediateRun.rerun' });
    expect(rerun.hasAttribute('disabled')).toBe(false);

    api.getCollectRun.mockResolvedValue(run('dispatch'));
    fireEvent.click(rerun);

    await waitFor(() => {
      expect(api.collectNow).toHaveBeenCalledWith('task-1');
    });
    expect(api.getCollectRun).toHaveBeenLastCalledWith('task-1', { suppressErrorNotification: true });
    expect(message.success).toHaveBeenCalledWith('Collection.immediateRun.rerunSuccess');
    expect(router.push).not.toHaveBeenCalled();
    expect(await screen.findByText('Collection.immediateRun.status.running')).toBeTruthy();
  });

  it('keeps rerun disabled while a collection is still open', async () => {
    await openPage();
    expect(screen.getByRole('button', { name: 'Collection.immediateRun.rerun' }).hasAttribute('disabled')).toBe(true);
  });

  it('shows Telegraf and Stargazer with their own links after a dispatch failure', async () => {
    api.getCollectRun.mockResolvedValue({
      ...run('failed'),
      error_stage: 'dispatch',
      error_code: 'dispatch_failed',
    });
    request.post.mockResolvedValue({
      items: [{
        id: 'node-1',
        ip: '10.11.27.147',
        cloud_region: 3,
        status: { collectors: [{ collector_name: 'Telegraf', status: 2 }] },
      }],
    });
    request.get.mockResolvedValue({
      services: [{ name: 'stargazer', health_status: 'abnormal', deployment_status: 'deployed' }],
    });

    render(<ImmediateCollectionRunPage />);
    expect(await screen.findByText('node-manager.cloudregion.node.error')).toBeTruthy();
    expect(screen.getByText('node-manager.cloudregion.environment.abnormal')).toBeTruthy();
    expect(screen.queryByText('Collection.immediateRun.dependencies')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Collection.immediateRun.openNode' }));
    expect(router.push).toHaveBeenCalledWith(
      '/node-manager/cloudregion/node?cloud_region_id=3&node_id=node-1&panel=status&node_ip=10.11.27.147',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Collection.immediateRun.openEnvironment' }));
    expect(router.push).toHaveBeenLastCalledWith('/node-manager/cloudregion/environment?cloud_region_id=3');
  });

  it('returns to the original list filters from the progress page', async () => {
    await openPage();
    fireEvent.click(screen.getByRole('button', { name: 'arrow-leftCollection.immediateRun.back' }));
    expect(router.push).toHaveBeenCalledWith(
      '/cmdb/assetManage/autoDiscovery/collection?plugin=mysql&name=prod&exec_status=3&page=2',
    );
  });

  it('opens an IP discovery progress page whose instances are a subnet object', async () => {
    api.getCollectDetail.mockResolvedValue({
      name: '链路验证-IP发现',
      model_id: 'ip',
      instances: {
        subnet_uuids: ['63e4a531-b6bb-43cc-9eae-8eb8a09f795e'],
        scan_method: 'tcp',
        ports: [22, 80, 443, 3389],
      },
      params: { ip_precheck: false },
      access_point: [{ id: 'node-1', name: 'fusion-collector-default' }],
    });

    render(<ImmediateCollectionRunPage />);

    expect(await screen.findByRole('heading', { name: /链路验证-IP发现/ })).toBeTruthy();
    expect(screen.getByText('1 个子网')).toBeTruthy();
    expect(screen.getByText('Collection.immediateRun.status.running')).toBeTruthy();
  });
});
