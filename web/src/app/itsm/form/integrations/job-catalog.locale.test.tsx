import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../../test-utils';
import { JobCatalog } from './job-catalog';

const api = vi.hoisted(() => ({ ready: true, integrationJobCatalog: vi.fn() }));
vi.mock('../../api/useItsmApi', () => ({ useItsmApi: () => api }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);

it('英文作业目录显示英文目标、字段表头和查看参数操作', async () => {
  api.integrationJobCatalog.mockResolvedValue({ can_execute: true, targets: [{ id: 'prod', name: 'Production' }], scripts: [{ id: 'sync', name: 'Sync', description: 'Synchronize data', params: [{ name: 'region', label: 'Region', type: 'string', is_required: true }] }] });
  renderItsm(<JobCatalog keyword="" />, { locale: 'en' });
  expect(await screen.findByText('Available execution targets (1)')).toBeTruthy();
  expect(screen.getByRole('columnheader', { name: 'Script name' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'View parameters (1)' })).toBeTruthy();
});
