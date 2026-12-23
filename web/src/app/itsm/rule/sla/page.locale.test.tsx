import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../../test-utils';
import Page from './page';
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });

const api = vi.hoisted(() => ({ ready: true, listSla: vi.fn(), listWorkflows: vi.fn(), saveSla: vi.fn() }));
vi.mock('../../api/useItsmApi', () => ({ useItsmApi: () => api }));

afterEach(cleanup);

it('英文环境显示 SLA 搜索提示和空状态', async () => {
  api.listSla.mockResolvedValue({ policies: [], calendars: [], can_edit: false });
  renderItsm(<Page />, { locale: 'en' });

  expect(await screen.findByPlaceholderText('Search policies or workflows')).toBeTruthy();
  expect(screen.getByText('No SLA policies')).toBeTruthy();
});
