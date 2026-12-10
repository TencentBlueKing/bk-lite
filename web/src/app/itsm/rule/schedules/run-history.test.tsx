import React from 'react';
import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../../test-utils';
import { ScheduleRunHistory } from './run-history';

Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation(() => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() })),
});

vi.mock('../../api/useItsmApi', () => ({
  useItsmApi: () => ({
    listScheduleRuns: vi.fn().mockResolvedValue({
      count: 1,
      items: [{ id: 1, schedule_name: 'Backup', status: 'succeeded', due_at: '2026-12-10T08:00:00Z', finished_at: '2026-12-10T08:01:00Z', message: '', ticket_id: null }],
    }),
  }),
}));

afterEach(cleanup);

it('英文环境显示调度记录标签并保留任务名称', async () => {
  renderItsm(<ScheduleRunHistory target={{ id: 1, name: 'Backup' }} onClose={vi.fn()} />, { locale: 'en' });
  expect(await screen.findByText('Backup')).toBeTruthy();
  expect(screen.getByText('Succeeded')).toBeTruthy();
  expect(screen.getByText('Scheduled time')).toBeTruthy();
});
