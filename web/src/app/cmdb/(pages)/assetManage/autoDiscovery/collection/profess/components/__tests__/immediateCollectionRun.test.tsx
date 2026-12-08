import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getCollectDetail: vi.fn(),
  getCollectRun: vi.fn(),
  getCollectModelTree: vi.fn(),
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
}));

vi.mock('@/console-layout', () => ({
  useScreenAwareRouter: () => ({ push: vi.fn() }),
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
});
