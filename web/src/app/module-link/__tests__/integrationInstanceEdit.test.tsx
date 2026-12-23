import React, { createRef } from 'react';
import { message } from 'antd';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import MonitorEditInstance from '@/app/monitor/(pages)/integration/asset/editInstance';
import LogEditInstance from '@/app/log/(pages)/integration/receive/editInstance';
import type { ModalRef } from '@/app/monitor/types';

const requests = vi.hoisted(() => ({
  monitorUpdate: vi.fn(),
  monitorBatch: vi.fn(),
  logUpdate: vi.fn(),
  logBatch: vi.fn(),
}));

vi.mock('@/app/monitor/api/integration', () => ({
  default: () => ({
    updateMonitorInstance: requests.monitorUpdate,
    setInstancesGroup: requests.monitorBatch,
  }),
}));

vi.mock('@/app/log/api/integration', () => ({
  default: () => ({
    updateMonitorInstance: requests.logUpdate,
    setInstancesGroup: requests.logBatch,
  }),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/components/operate-modal', () => ({
  default: ({ visible, title, children, footer }: React.PropsWithChildren<{
    visible: boolean;
    title: string;
    footer: React.ReactNode;
  }>) => visible ? <section aria-label={title}>{children}{footer}</section> : null,
}));

vi.mock('@/components/group-tree-select', () => ({
  default: ({ value = [], onChange }: {
    value?: number[];
    onChange?: (value: number[]) => void;
  }) => (
    <div>
      <output aria-label="已选组织">{value.join(',')}</output>
      <button type="button" onClick={() => onChange?.([31, 32])}>选择组织</button>
    </div>
  ),
}));

const apps = [
  {
    name: '监控',
    render: (ref: React.Ref<ModalRef>, onSuccess: () => void) => (
      <MonitorEditInstance ref={ref} onSuccess={onSuccess} organizationList={[]} />
    ),
    form: { instance_name: '监控实例', instance_id: 'monitor-1', organization: ['11', '12'] },
    expectedName: '监控实例',
    expectedId: 'monitor-1',
    update: requests.monitorUpdate,
    batch: requests.monitorBatch,
  },
  {
    name: '日志',
    render: (ref: React.Ref<ModalRef>, onSuccess: () => void) => (
      <LogEditInstance ref={ref} onSuccess={onSuccess} organizationList={[]} />
    ),
    form: { name: '日志实例', id: 'log-1', organization: ['21', '22'] },
    expectedName: '日志实例',
    expectedId: 'log-1',
    update: requests.logUpdate,
    batch: requests.logBatch,
  },
] as const;

beforeEach(() => {
  for (const request of Object.values(requests)) request.mockResolvedValue({});
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe.each(apps)('$name实例编辑入口', (app) => {
  it('编辑时预填名称与数字组织，并提交对应实例 ID', async () => {
    const success = vi.spyOn(message, 'success').mockImplementation(vi.fn());
    const onSuccess = vi.fn();
    const ref = createRef<ModalRef>();
    render(app.render(ref, onSuccess));

    act(() => ref.current?.showModal({ type: 'edit', title: '编辑实例', form: app.form }));

    const name = await screen.findByRole('textbox');
    await waitFor(() => {
      expect((name as HTMLInputElement).value).toBe(app.expectedName);
      expect(screen.getByLabelText('已选组织').textContent).toBe(
        app.form.organization.map(Number).join(',')
      );
    });
    fireEvent.change(name, { target: { value: '修改后实例' } });
    fireEvent.click(screen.getByRole('button', { name: '选择组织' }));
    fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(app.update).toHaveBeenCalledWith({
        name: '修改后实例',
        organizations: [31, 32],
        instance_id: app.expectedId,
      });
      expect(success).toHaveBeenCalledWith('common.successfullyModified');
      expect(onSuccess).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('region', { name: '编辑实例' })).toBeNull();
    });
    expect(app.batch).not.toHaveBeenCalled();
  });

  it('批量模式只提交选中 ID 与组织，并在成功后通知刷新', async () => {
    const success = vi.spyOn(message, 'success').mockImplementation(vi.fn());
    const onSuccess = vi.fn();
    const ref = createRef<ModalRef>();
    render(app.render(ref, onSuccess));

    act(() => ref.current?.showModal({
      type: 'batch',
      title: '批量修改组织',
      form: { ...app.form, keys: ['first', 'second'] },
    }));

    await waitFor(() => {
      expect(screen.getByLabelText('已选组织').textContent).toBe(
        app.form.organization.map(Number).join(',')
      );
    });
    expect(screen.queryByRole('textbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '选择组织' }));
    fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));

    await waitFor(() => {
      expect(app.batch).toHaveBeenCalledWith({
        instance_ids: ['first', 'second'],
        organizations: [31, 32],
      });
      expect(success).toHaveBeenCalledWith('common.successfullyModified');
      expect(onSuccess).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('region', { name: '批量修改组织' })).toBeNull();
    });
    expect(app.update).not.toHaveBeenCalled();
  });
});
