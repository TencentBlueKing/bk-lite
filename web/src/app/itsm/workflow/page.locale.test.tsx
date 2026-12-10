import React from 'react';
import { cleanup, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderItsm } from '../test-utils';
import Page from './page';

const api = vi.hoisted(() => ({ ready: true, listWorkflows: vi.fn() }));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });

afterEach(cleanup);
beforeEach(() => {
  vi.clearAllMocks();
  api.listWorkflows.mockResolvedValue({ items: [], can_add: true, can_edit: true });
});

it('工作流列表在英文环境显示英文创建操作', async () => {
  renderItsm(<Page />, { locale: 'en' });

  expect(await screen.findByRole('button', { name: 'New workflow' })).toBeTruthy();
});
