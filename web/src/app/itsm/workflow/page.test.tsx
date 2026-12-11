import React from 'react';
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Page from './page';
import { renderItsm as render } from '../test-utils';
const api = vi.hoisted(() => ({ ready: true, listWorkflows: vi.fn(), listWorkflowVersions: vi.fn(), enableWorkflowVersion: vi.fn(), discardWorkflowDraft: vi.fn(), importWorkflow: vi.fn(), duplicateWorkflow: vi.fn(), push: vi.fn() }));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: api.push }) }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);
beforeEach(() => {
  vi.clearAllMocks();
  api.listWorkflows.mockResolvedValue({ items: [{ id: 1, name: '采购流程', key: 'purchase', current_version_id: 99, current_version_no: 2, published_version_no: 2 }], can_add: true, can_edit: true, can_publish: true });
  api.listWorkflowVersions.mockResolvedValue({ items: [{ id: 100, version_no: 3, is_published: false, is_current: false, ticket_count: 0 }, {id:99,version_no:2,is_published:true,is_current:true,ticket_count:4}, {id:98,version_no:1,is_published:true,is_current:false,ticket_count:2}] });
});
it('导入只有全局入口，操作使用有名称的图标按钮，展示业务版本号', async () => {
  render(<Page />); await screen.findByText('采购流程');
  expect(screen.getAllByRole('button',{name:'导入'})).toHaveLength(1);
  expect(screen.queryByText('导入为新流程')).toBeNull();
  expect(screen.getAllByText('最新发布版本').length).toBeGreaterThan(0);
  expect(screen.getAllByText('当前预览版本').length).toBeGreaterThan(0);
  expect(screen.getByText('V2 启用中').getAttribute('data-tone')).toBe('active');
  expect(screen.getByRole('button',{name:'设计流程'})).toBeTruthy();
  expect(screen.getByRole('button',{name:'版本'}).className).not.toContain('text-[var(--color-text-2)]');
  expect(screen.getByRole('button',{name:'导出'}).querySelector('.anticon-download')).toBeNull();
  expect(screen.queryByRole('button',{name:'更多操作'})).toBeNull();
});
it('列表同时显示已发布版本与草稿，版本管理可只读查看当前已发布版', async () => {
  api.listWorkflows.mockResolvedValue({ items: [{ id: 1, name: '采购流程', key: 'purchase', current_version_id: 99,
    current_version_no: 6, published_version_no: 6, draft_version_no: 7 }], can_edit: true, can_publish: true });
  api.listWorkflowVersions.mockResolvedValue({ items: [{ id: 100, version_no: 7, is_published: false, is_current: false, ticket_count: 0 },
    { id: 99, version_no: 6, is_published: true, is_current: true, ticket_count: 4 }] });
  render(<Page />); await screen.findByText('采购流程');
  expect(screen.getByText('V6 已发布').getAttribute('data-tone')).toBe('published');
  expect(screen.getByText('V7 草稿').getAttribute('data-tone')).toBe('draft');
  fireEvent.click(screen.getByRole('button', { name: '版本' }));
  const dialog = await screen.findByRole('dialog');
  const buttons = await within(dialog).findAllByRole('button', { name: '查看此版本' });
  expect(buttons).toHaveLength(1);
  fireEvent.click(buttons[0]);
  expect(api.push).toHaveBeenCalledWith('/itsp/workflow/designer/1?version=6');
});
it('版本管理保留查看与启用，复制和丢弃不重复出现', async () => {
  api.listWorkflows.mockResolvedValue({ items: [{ id: 1, name: '采购流程', key: 'purchase', current_version_id: 99,
    current_version_no: 6, published_version_no: 6, draft_version_no: 7 }], can_add: true, can_edit: true, can_publish: true });
  api.listWorkflowVersions.mockResolvedValue({ items: [{ id: 100, version_no: 7, is_published: false, is_current: false, ticket_count: 0 },
    { id: 99, version_no: 6, is_published: true, is_current: true, ticket_count: 4 }] });
  render(<Page />); fireEvent.click(await screen.findByRole('button', { name: '版本' }));
  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByText('草稿')).toBeTruthy();
  expect(within(dialog).getByRole('button', { name: '查看此版本' })).toBeTruthy();
  expect(within(dialog).queryByRole('button', { name: '丢弃草稿' })).toBeNull();
  expect(within(dialog).queryByRole('button', { name: '复制为新流程' })).toBeNull();
});
it('版本弹窗区分草稿与历史，切换后刷新当前状态', async () => {
  api.enableWorkflowVersion.mockImplementation(async () => { api.listWorkflowVersions.mockResolvedValue({items:[{id:98,version_no:1,is_published:true,is_current:true,ticket_count:2}]}); });
  render(<Page />); fireEvent.click(await screen.findByRole('button',{name:'版本'}));
  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByText('草稿')).toBeTruthy();
  expect(within(dialog).getAllByRole('button',{name:'启用此版本'})).toHaveLength(1);
  const user = userEvent.setup();
  await user.click(within(dialog).getByRole('button',{name:'启用此版本'}));
  fireEvent.click(await screen.findByRole('button', { name: /^启\s*用$/ }));
  await within(dialog).findByText('当前启用');
  expect(api.enableWorkflowVersion).toHaveBeenCalledWith(1,98);
});
it('只读用户不显示新增、导入和设计操作', async () => {
  api.listWorkflows.mockResolvedValue({items:[{id:1,name:'只读流程',key:'read'}],can_add:false,can_edit:false,can_publish:false});
  render(<Page />);await screen.findByText('只读流程');
  expect(screen.queryByRole('button',{name:'导入'})).toBeNull();
  expect(screen.queryByRole('button',{name:'设计流程'})).toBeNull();
});
it('发布状态按当前启用版本分组，与关键词共同筛选并回到首页', async () => {
  api.listWorkflows.mockResolvedValue({items:[
    ...Array.from({length:21},(_,i)=>({id:i+1,name:`采购流程${i+1}`,key:`purchase_${i+1}`,current_version_id:99,current_version_no:2})),
    {id:22,name:'草稿流程',key:'draft',current_version_id:null},
  ],can_add:false,can_edit:false});
  render(<Page />); await screen.findByText('采购流程1');
  fireEvent.click(screen.getByTitle('2'));
  expect(screen.getByText('草稿流程')).toBeTruthy();
  fireEvent.click(screen.getByRole('tab',{name:'已发布'}));
  expect(screen.getByText('采购流程1')).toBeTruthy();
  expect(screen.queryByText('草稿流程')).toBeNull();
  const search = screen.getByRole('searchbox',{name:'搜索流程'});
  fireEvent.change(search,{target:{value:'draft'}});
  fireEvent.keyDown(search,{key:'Enter',code:'Enter',charCode:13});
  fireEvent.keyUp(search,{key:'Enter',code:'Enter',charCode:13});
  expect(screen.queryByText('采购流程1')).toBeNull();
  fireEvent.click(screen.getByRole('tab',{name:'未发布'}));
  expect(screen.getByText('草稿流程')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'新建流程'})).toBeNull();
});

it('无草稿时预览当前启用版本，最新发布版本仍单独显示', async () => {
  api.listWorkflows.mockResolvedValue({items:[{id:1,name:'采购流程',key:'purchase',published_version_no:6,current_version_id:98,current_version_no:5}],can_edit:true});
  render(<Page />); await screen.findByText('采购流程');
  const published = screen.getByText('V6 已发布');
  expect(published.getAttribute('data-tone')).toBe('published');
  expect(published.className).toContain('color-primary-bg');
  expect(published.className).not.toContain('text-[var(--color-primary)]');
  expect(published.className).toContain('color-text-1');
  expect(screen.getByText('V5 启用中').getAttribute('data-tone')).toBe('active');
});
