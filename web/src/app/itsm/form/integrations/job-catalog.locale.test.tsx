import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../../test-utils';
import { JobCatalog } from './job-catalog';

const api = vi.hoisted(() => ({ ready: true, integrationJobCatalog: vi.fn() }));
vi.mock('../../api/useItsmApi', () => ({ useItsmApi: () => api }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);

it('英文作业目录显示英文目标、字段表头和查看参数操作', async () => {
  api.integrationJobCatalog.mockResolvedValue({ can_execute: true, targets: [{ id: 'prod', name: 'Production' }], scripts: [{ id: 109, name: 'Sync', description: 'Synchronize data', params: [{ name: 'region', label: 'Region', type: 'string', is_required: true }] }] });
  renderItsm(<JobCatalog keyword="" />, { locale: 'en' });
  expect(await screen.findByText('Available execution targets (1)')).toBeTruthy();
  expect(screen.getByRole('columnheader', { name: 'Script name' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'View parameters (1)' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Test job' }).getAttribute('href')).toBe('/job/execution/quick-exec?script_id=109&mode=test');
});

it('只读账号可以查看脚本，但没有测试作业入口', async () => {
  api.integrationJobCatalog.mockResolvedValue({ can_execute: false, targets: [], scripts: [{ id: 109, name: 'Sync', params: [] }] });
  renderItsm(<JobCatalog keyword="" />, { locale: 'en' });
  expect(await screen.findByText('Sync')).toBeTruthy();
  expect(screen.queryByRole('link', { name: 'Test job' })).toBeNull();
});
