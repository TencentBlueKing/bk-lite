import React from 'react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ResourceBoard } from './resource-board';
import { renderItsm as render } from '../test-utils';
const api = vi.hoisted(() => ({ ready: true, listResources: vi.fn(), createResource: vi.fn(), updateResource: vi.fn() }));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => api }));
vi.mock('@/components/custom-table', () => ({ default: ({ dataSource }: { dataSource: {name:string}[] }) => <div>{dataSource.map(row => <p key={row.name}>{row.name}</p>)}</div> }));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);
beforeEach(() => {
  vi.clearAllMocks();
  api.listResources.mockResolvedValue({items:[{id:1,name:'已有设置',kind:'assistant'}]});
  api.createResource.mockResolvedValue({id:2});
});
it('公共新建打开独立表单，取消不写入，保存使用原业务接口', async () => {
  render(<ResourceBoard title="AI 设置" kind="ai" fields={['name','kind']} />);
  await screen.findByText('已有设置');
  fireEvent.click(screen.getByRole('button',{name:'新建'}));
  fireEvent.change(screen.getByRole('textbox',{name:'名称'}),{target:{value:'测试对象'}});
  fireEvent.click(screen.getByRole('button',{name:/Cancel|取\s*消/}));
  expect(api.createResource).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'新建'}));
  fireEvent.change(screen.getByRole('textbox',{name:'名称'}),{target:{value:'[Review] 新对象'}});
  fireEvent.change(screen.getByRole('textbox',{name:'类型'}),{target:{value:'assistant'}});
  fireEvent.click(screen.getByRole('button',{name:/保\s*存/}));
  await waitFor(()=>expect(api.createResource).toHaveBeenCalledWith('ai',{name:'[Review] 新对象',kind:'assistant'}));
});
it('应用列表搜索过滤且无配置的操作不会出现', async () => {
  render(<ResourceBoard title="AI 设置" kind="ai" fields={['name','kind']} />);
  await screen.findByText('已有设置');
  const search = screen.getByRole('searchbox',{name:'搜索AI 设置'});
  fireEvent.change(search,{target:{value:'不存在'}});
  fireEvent.keyDown(search,{key:'Enter',code:'Enter',charCode:13});
  fireEvent.keyUp(search,{key:'Enter',code:'Enter',charCode:13});
  expect(screen.queryByText('已有设置')).toBeNull();
  expect(screen.queryByRole('button',{name:'编辑'})).toBeNull();
});

it('英文环境翻译资源目录操作并保留已有资源名称', async () => {
  render(<ResourceBoard title="AI 设置" kind="ai" fields={['name', 'kind']} />, { locale: 'en' });
  await screen.findByText('已有设置');
  fireEvent.click(screen.getByRole('button', { name: 'New' }));
  const dialog = screen.getByRole('dialog');
  expect(within(dialog).getByText('Create AI settings')).toBeTruthy();
  expect(within(dialog).getByRole('textbox', { name: 'Name' })).toBeTruthy();
  expect(within(dialog).getByRole('textbox', { name: 'Type' })).toBeTruthy();
  expect(screen.getByRole('searchbox', { name: 'Search AI settings' })).toBeTruthy();
  expect(screen.getByText('已有设置')).toBeTruthy();
});
