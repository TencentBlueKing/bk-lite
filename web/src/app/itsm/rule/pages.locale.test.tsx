import { cleanup, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../test-utils';
import CalendarsPage from './calendars/page';
import DecisionsPage from './decisions/page';
import SchedulesPage from './schedules/page';
import StatusPage from './status/page';

const api = vi.hoisted(() => ({
  ready: true,
  listSla: vi.fn(), saveSla: vi.fn(), listResources: vi.fn(), listTicketWorkflows: vi.fn(),
  createResource: vi.fn(), updateResource: vi.fn(), deleteResource: vi.fn(),
  listStatusAdmin: vi.fn(), listTransitions: vi.fn(), postStatus: vi.fn(), deleteStatus: vi.fn(), createTransition: vi.fn(), deleteTransition: vi.fn(),
}));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => api }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);
beforeEach(() => {
  vi.clearAllMocks();
  api.listSla.mockResolvedValue({ calendars: [], policies: [], can_edit: false });
  api.listResources.mockResolvedValue({ items: [], can_add: false, can_edit: false, can_delete: false });
  api.listStatusAdmin.mockResolvedValue({ items: [] });
  api.listTransitions.mockResolvedValue({ items: [] });
});

it('英文服务窗口页显示英文搜索入口', async () => {
  renderItsm(<CalendarsPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search service windows' })).toBeTruthy();
});

it('英文决策表页显示英文搜索入口', async () => {
  renderItsm(<DecisionsPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search decision tables' })).toBeTruthy();
});

it('英文定时任务页显示英文搜索与运行记录操作', async () => {
  api.listResources.mockResolvedValue({ items: [], can_add: true, can_edit: true, can_delete: true });
  renderItsm(<SchedulesPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search scheduled tasks' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Run history' })).toBeTruthy();
});

it('英文状态流转页显示英文搜索入口', async () => {
  renderItsm(<StatusPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search ticket statuses' })).toBeTruthy();
});
