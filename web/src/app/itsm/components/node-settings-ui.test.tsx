import React from 'react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { NodeSettings } from './node-settings';
import type { CanvasNodeData } from '../constants/demo-flow';
import { renderItsm as render, renderItsm } from '../test-utils';
const listWorkflowHandlerGroupOptions = vi.hoisted(() => vi.fn().mockResolvedValue({ items: [{ id: 7, name: '服务台' }] }));
vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => ({ ready: true, listWorkflowHandlerGroupOptions }) }));
vi.mock('./user-selector', () => ({
  UserSelector: ({ ariaLabel, onChange }: { ariaLabel?: string; onChange: (value: string[]) => void }) => (
    ariaLabel ? <button onClick={() => onChange(['alice'])}>{ariaLabel}</button> : <span>用户选择器</span>
  ),
}));
vi.mock('./form-renderer',()=>({FormRenderer:({fieldPerm}:{fieldPerm:Record<string,string>})=><div data-testid="preview">{JSON.stringify(fieldPerm)}</div>}));
Object.defineProperty(window, 'matchMedia', { writable: true, value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }) });
afterEach(cleanup);
const fields=[{key:'section',label:'申请信息',type:'section',children:[{key:'title',label:'申请标题',type:'input'}]}];
const data:CanvasNodeData={label:'审批',nodeType:'approval',assignees:[],orSign:false};
it('批量按钮一次改完全部字段，按钮本身不保持选中', async () => {
  const change = vi.fn();
  render(<NodeSettings data={data} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '字段配置' }));
  fireEvent.click(screen.getByRole('button', { name: '只读' }));
  expect(screen.getByRole('cell', { name: '申请信息状态' }).textContent).toContain('只读');
  expect(screen.getByRole('button', { name: '只读' }).getAttribute('aria-pressed')).toBeNull();
  expect(screen.getByText('全部设为')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '应用到流程草稿' }));
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({
    fieldPerm: { section: 'read', title: 'read' },
  })));
});
it('节点配置分处理人操作和字段，并显示字段分组', async()=>{
  render(<NodeSettings data={data} fields={fields} onChange={vi.fn()} />);
  fireEvent.click(screen.getByRole('button',{name:'配置节点'}));
  expect(await screen.findByText('用户选择器')).toBeTruthy();
  fireEvent.click(screen.getByRole('tab',{name:'字段配置'}));
  expect(await screen.findByText('申请信息')).toBeTruthy();
  expect(screen.getByRole('combobox',{name:'申请信息状态'})).toBeTruthy();
});
it('节点预览使用配置的权限，审批节点不提供提交按钮',async()=>{
  render(<NodeSettings data={{...data,fieldPerm:{title:'read'},actions:['approve','reject']}} fields={fields} onChange={vi.fn()} />);
  fireEvent.click(screen.getByRole('button',{name:'预览节点'}));
  const dialog=await screen.findByRole('dialog');
  expect(within(dialog).getByTestId('preview').textContent).toContain('"title":"read"');
  expect(within(dialog).queryByRole('button',{name:/提\s*交/})).toBeNull();
  expect(within(dialog).getByRole('button',{name:/同\s*意/})).toBeTruthy();
});
it('取消最后一个操作仍提交空操作列表',async()=>{
  const change=vi.fn();
  render(<NodeSettings data={{...data,actions:['approve']}} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button',{name:'配置节点'}));
  fireEvent.click(await screen.findByRole('tab',{name:'操作按钮'}));
  fireEvent.click(screen.getByRole('checkbox',{name:'同意'}));
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'应用到流程草稿'}));
  await waitFor(()=>expect(change).toHaveBeenCalledWith(expect.objectContaining({actions:[]})));
});
it('转交启用时才显示范围，指定人员后才应用配置', async () => {
  const change = vi.fn();
  render(<NodeSettings data={{ ...data, actions: ['approve'] }} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  expect(screen.queryByRole('group', { name: '转交范围' })).toBeNull();
  fireEvent.click(screen.getByRole('checkbox', { name: '转交' }));
  expect(screen.getByRole('radio', { name: '本组织不限' })).toHaveProperty('checked', true);
  expect(listWorkflowHandlerGroupOptions).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('radio', { name: '指定人员' }));
  const apply = screen.getByRole('button', { name: '应用到流程草稿' });
  expect(screen.queryByText('请至少选择一名可接收转交的人员')).toBeNull();
  expect(screen.getByTitle('必填')).toBeTruthy();
  expect(apply).toHaveProperty('disabled', true);
  fireEvent.click(screen.getByRole('button', { name: '可接收转交的人员' }));
  fireEvent.click(apply);
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({
    actions: expect.arrayContaining(['approve', 'transfer']),
    transferScope: { type: 'users', users: ['alice'] },
  })));
});
it('指定处理组时才读取组名，应用保存组 ID', async () => {
  const change = vi.fn();
  render(<NodeSettings data={{ ...data, actions: ['transfer'] }} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  fireEvent.click(screen.getByRole('radio', { name: '指定处理组' }));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '可接收转交的处理组' }));
  fireEvent.click(await screen.findByText('服务台'));
  fireEvent.click(screen.getByRole('button', { name: '应用到流程草稿' }));
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({
    transferScope: { type: 'handler_groups', group_ids: [7] },
  })));
});
it('旧的缺项转交配置可在抽屉里修正', async () => {
  const change = vi.fn();
  const node: CanvasNodeData = { ...data, actions: ['transfer'], transferScope: { type: 'handler_groups' } as CanvasNodeData['transferScope'] };
  render(<NodeSettings data={node} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  expect(screen.queryByText('请至少选择一个可接收转交的处理组')).toBeNull();
  expect(screen.getByTitle('必填')).toBeTruthy();
  const apply = screen.getByRole('button', { name: '应用到流程草稿' });
  expect(apply).toHaveProperty('disabled', true);
  fireEvent.click(screen.getByRole('radio', { name: '本组织不限' }));
  fireEvent.click(apply);
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({ transferScope: null })));
});

it('设置单个按钮的意见必填，停用按钮后清除该设置', async () => {
  const change = vi.fn();
  render(<NodeSettings data={{ ...data, actions: ['approve', 'return'] }} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  const group = screen.getByRole('group', { name: '处理意见必填' });
  fireEvent.click(within(group).getByRole('checkbox', { name: '同意处理意见必填' }));
  fireEvent.click(within(group).getByRole('checkbox', { name: '回退处理意见必填' }));
  fireEvent.click(screen.getByRole('checkbox', { name: '回退' }));
  expect(within(group).queryByRole('checkbox', { name: '回退处理意见必填' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '应用到流程草稿' }));
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({
    actions: ['approve'],
    requiredOpinionActions: ['approve'],
  })));
});

it('在同一节点编辑按钮名称与顺序，预览生效并移除停用按钮的展示配置', async () => {
  const change = vi.fn();
  render(<NodeSettings data={{ ...data, actions: ['approve', 'reject', 'return'], requiredOpinionActions: ['approve'] }} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  fireEvent.change(screen.getByRole('textbox', { name: '同意显示名称' }), { target: { value: '  批准申请  ' } });
  fireEvent.change(screen.getByRole('textbox', { name: '回退显示名称' }), { target: { value: '发回补全' } });
  fireEvent.click(screen.getByRole('button', { name: '上移拒绝' }));
  fireEvent.click(screen.getByRole('checkbox', { name: '回退' }));
  fireEvent.click(screen.getByRole('tab', { name: '节点预览' }));
  const preview = screen.getByRole('group', { name: '节点操作预览' });
  expect(within(preview).getAllByRole('button').map(button => button.textContent?.replace(/\s/g, ''))).toEqual(['驳回', '批准申请']);
  expect(screen.getByText('批准申请前需填写处理意见。')).toBeTruthy();
  expect(change).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '应用到流程草稿' }));
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({
    actions: ['approve', 'reject'],
    actionDisplay: [{ action: 'reject' }, { action: 'approve', label: '批准申请' }],
    requiredOpinionActions: ['approve'],
  })));
});

it('删除按钮行会停用该操作并清掉名称与必填意见', async () => {
  const change = vi.fn();
  render(<NodeSettings data={{ ...data, actions: ['approve', 'return'], actionDisplay: [{ action: 'return', label: '发回' }, { action: 'approve' }], requiredOpinionActions: ['return'] }} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  fireEvent.click(screen.getByRole('button', { name: '删除回退' }));
  expect(screen.queryByRole('textbox', { name: '回退显示名称' })).toBeNull();
  expect(screen.getByRole('checkbox', { name: '回退' })).toHaveProperty('checked', false);
  fireEvent.click(screen.getByRole('button', { name: '应用到流程草稿' }));
  await waitFor(() => expect(change).toHaveBeenCalledWith(expect.objectContaining({
    actions: ['approve'],
    actionDisplay: [{ action: 'approve' }],
    requiredOpinionActions: [],
  })));
});

it('只改旧节点名称时保留隐式启用规则，清空名称后恢复默认名称', async () => {
  const change = vi.fn();
  render(<NodeSettings data={data} fields={fields} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  fireEvent.click(await screen.findByRole('tab', { name: '操作按钮' }));
  const name = screen.getByRole('textbox', { name: '同意显示名称' });
  fireEvent.change(name, { target: { value: '通过审批' } });
  fireEvent.change(name, { target: { value: ' ' } });
  fireEvent.click(screen.getByRole('tab', { name: '节点预览' }));
  const preview = screen.getByRole('group', { name: '节点操作预览' });
  expect(within(preview).getByRole('button', { name: /同\s*意/ })).toBeTruthy();
  expect(within(preview).queryByRole('button', { name: '通过审批' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '应用到流程草稿' }));
  await waitFor(() => expect(change).toHaveBeenCalled());
  expect(change.mock.calls[0][0].actions).toBeUndefined();
  expect(change.mock.calls[0][0].actionDisplay).toContainEqual({ action: 'approve' });
});

it('服务处理组来源显示在节点抽屉，由服务配置办理人', async () => {
  render(<NodeSettings data={{ ...data, assigneeSource: 'service_group' }} fields={fields} onChange={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: '配置节点' }));
  const drawer = await screen.findByRole('dialog');
  expect(within(drawer).getByText('使用服务处理组')).toBeTruthy();
  expect(within(drawer).getByText('办理人来自提单服务在服务管理中绑定的处理组。')).toBeTruthy();
  expect(within(drawer).queryByRole('button', { name: '处理人来源说明' })).toBeNull();
  expect(within(drawer).queryByText('用户选择器')).toBeNull();
});

it('节点设置在英文环境显示本地化控件', async () => {
  renderItsm(<NodeSettings data={data} fields={fields} onChange={vi.fn()} />, { locale: 'en' });
  fireEvent.click(screen.getByRole('button', { name: 'Configure node' }));
  expect(await screen.findByRole('tab', { name: 'Assignees' })).toBeTruthy();
  expect(screen.getByRole('combobox', { name: 'Assignee source' })).toBeTruthy();
});
