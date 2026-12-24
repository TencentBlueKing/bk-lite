import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../../test-utils';
import Page from './page';
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });

const api = vi.hoisted(() => ({ ready: true, listDictionaries: vi.fn() }));
vi.mock('../../api/useItsmApi', () => ({ useItsmApi: () => api }));

afterEach(cleanup);

it('英文数据字典列表显示搜索和新建文案', async () => {
  api.listDictionaries.mockResolvedValue({ items: [], can_edit: true, can_add: true });
  renderItsm(<Page />, { locale: 'en' });

  expect(await screen.findByRole('searchbox', { name: 'Search dictionaries' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'New' })).toBeTruthy();
});
