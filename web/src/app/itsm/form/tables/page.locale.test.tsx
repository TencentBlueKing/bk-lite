import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../../test-utils';
import Workspace from './workspace';
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });

const api = vi.hoisted(() => ({ ready: true, listDataTables: vi.fn() }));
vi.mock('../../api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(cleanup);

it('英文数据表列表显示搜索和新建文案', async () => {
  api.listDataTables.mockResolvedValue({ items: [], can_add: true, can_edit: false });
  renderItsm(<Workspace />, { locale: 'en' });

  expect(await screen.findByRole('searchbox', { name: 'Search data tables' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'New' })).toBeTruthy();
});
