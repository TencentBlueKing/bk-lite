import React from 'react';
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Forward from '../cmdb-monitor/tasks/[id]/page';
import Reverse from '../monitor-cmdb/tasks/[id]/page';

const api = vi.hoisted(() => ({
  getCmdbMonitorTask: vi.fn(), cancelCmdbMonitorTask: vi.fn(),
  getMonitorCmdbTask: vi.fn(), cancelMonitorCmdbTask: vi.fn(),
}));
const t = (key: string) => key;
const getObjects = async () => [];
vi.mock('@/app/module-link/api', () => ({ useModuleLinkApi: () => api }));
vi.mock('@/utils/request', () => ({ default: () => ({}) }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t }) }));
vi.mock('@/console-layout', () => ({ applySameOriginNavigation: vi.fn() }));
vi.mock('next/navigation', () => ({ useParams: () => ({ id: 'task-7' }) }));
vi.mock('@/app/module-link/useMonitorObjects', () => ({ useMonitorObjects: () => getObjects }));
vi.mock('@/app/module-link/MonitorCmdbBindModal', () => ({ default: () => null }));
vi.mock('@/utils/confirmCentered', () => ({
  confirmCentered: (_: unknown, options: { onOk: () => void }) => options.onOk(),
}));
vi.mock('antd', async (importOriginal) => ({
  ...await importOriginal<typeof import('antd')>(),
  message: { success: vi.fn(), error: vi.fn() },
  Modal: () => null,
  Table: ({ dataSource }: { dataSource: { id: string }[] }) => (
    <div>{dataSource.map(row => row.id).join(',')}</div>
  ),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe.each([
  ['CMDB', Forward, api.getCmdbMonitorTask, api.cancelCmdbMonitorTask, 'statusNotFound', 'configureHint'],
  ['monitor', Reverse, api.getMonitorCmdbTask, api.cancelMonitorCmdbTask, 'reverseNotFound', 'reverseNotFoundHint'],
] as const)('%s link task', (_, Page, load, cancel, missingLabel, hint) => {
  it('keeps status order, summary-only groups, explicit zero and direction-specific actions', async () => {
    const task = {
      status: 'active',
      summary: { not_found: 0, ok: 12 },
      items: [{ id: 'ignored', status: 'other' }, { id: 'missing', status: 'not_found' }],
    };
    load.mockResolvedValue(task);
    cancel.mockResolvedValue({ ...task, status: 'cancelled' });
    const view = render(<Page />);
    await view.findByText('missing');
    expect(load).toHaveBeenCalledWith('task-7');
    expect(view.queryByText('ignored')).toBeNull();
    expect(view.getByText('ModuleLink.' + hint)).toBeTruthy();
    const summary = view.container.querySelector('.grid');
    expect(summary?.textContent).toBe('ModuleLink.' + missingLabel + '0ModuleLink.statusOk12');
    const refresh = view.getByText('ModuleLink.refresh').closest('button')!;
    await waitFor(() => expect(refresh.classList.contains('ant-btn-loading')).toBe(false));
    fireEvent.click(refresh);
    await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
    fireEvent.click(view.getByText('ModuleLink.cancel'));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith('task-7'));
    await waitFor(() => expect(view.getByText('ModuleLink.cancel').closest('button')?.disabled).toBe(true));
  });
});
