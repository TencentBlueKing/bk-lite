import React from 'react';
import { cleanup, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderItsm } from './test-utils';
import WorkflowVariablesPage from './workflow/variables/page';
import FormListPage from './form/page';
import ViewTemplatesPage from './form/view-templates/page';
import FormDesignerPage from './form/designer/[id]/page';

const router = vi.hoisted(() => ({ push: vi.fn() }));
const params = vi.hoisted(() => ({ id: '1' }));
const api = vi.hoisted(() => ({
  ready: true,
  listWorkflows: vi.fn(), listVariables: vi.fn(), listForms: vi.fn(), listViewTemplates: vi.fn(),
  createForm: vi.fn(), getForm: vi.fn(), saveForm: vi.fn(), publishForm: vi.fn(), renameForm: vi.fn(),
}));
vi.mock('./api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('next/navigation', () => ({ useRouter: () => router, useParams: () => params }));
vi.mock('./components/form-designer', () => ({ FormDesigner: () => <div /> }));
vi.mock('./components/form-renderer', () => ({ FormRenderer: () => <div /> }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);
beforeEach(() => {
  vi.clearAllMocks();
  api.listWorkflows.mockResolvedValue({ items: [{ id: 1, name: 'Flow' }] });
  api.listVariables.mockResolvedValue({ items: [] });
  api.listForms.mockResolvedValue({ items: [] });
  api.listViewTemplates.mockResolvedValue({ items: [] });
  api.getForm.mockResolvedValue({ name: 'Form', can_edit: false, can_publish: false, schema: { version: 1, fields: [] }, versions: [] });
});

it('英文工作流变量页显示英文筛选和测试入口', async () => {
  renderItsm(<WorkflowVariablesPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search variables' })).toBeTruthy();
  expect(screen.getByRole('combobox', { name: 'Workflow' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Test' })).toBeTruthy();
});

it('英文表单列表页显示英文搜索与创建操作', async () => {
  renderItsm(<FormListPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search forms' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'New form' })).toBeTruthy();
});

it('英文视图模板列表显示英文搜索入口', async () => {
  renderItsm(<ViewTemplatesPage />, { locale: 'en' });
  expect(await screen.findByRole('searchbox', { name: 'Search view templates' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'New view template' })).toBeTruthy();
});

it('英文表单设计页显示英文返回和预览操作', async () => {
  renderItsm(<FormDesignerPage />, { locale: 'en' });
  expect(await screen.findByRole('link', { name: 'Back to forms' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Preview form' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Save draft' })).toBeTruthy();
});
