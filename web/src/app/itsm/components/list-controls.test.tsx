import React from 'react';
import { fireEvent, screen, cleanup } from '@testing-library/react';
import { renderItsm as render } from '../test-utils';
import { afterEach, expect, it, vi } from 'vitest';
import { ItsmRowActions, ItsmListToolbar } from './list-controls';
vi.mock('@/components/more-actions-dropdown', () => ({ default: ({ items }: { items: Array<{key:string;label:React.ReactNode;disabled?:boolean;onClick?:()=>void;confirm?:{title:React.ReactNode}}> }) => <div aria-label="更多操作">{items.map(item => <button key={item.key} disabled={item.disabled} onClick={item.onClick}>{item.label}{item.confirm && <span>需确认</span>}</button>)}</div> }));
afterEach(cleanup);
it('编辑和删除用文字并排，删除先确认，不收进只有一项的更多', () => {
  const edit = vi.fn(); const remove = vi.fn();
  render(<ItsmRowActions items={[
    {key:'edit',label:'编辑',kind:'edit',onClick:edit},
    {key:'delete',label:'删除',kind:'delete',danger:true,onClick:remove,confirm:{title:'确定删除？'}},
  ]}/>);
  fireEvent.click(screen.getByRole('button',{name:'编辑'}));
  expect(edit).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('button',{name:'删除'})).toBeTruthy();
  expect(screen.queryByLabelText('更多操作')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'删除'}));
  expect(remove).not.toHaveBeenCalled();
});
it('只有一项低频操作时仍用文字显示，两项及以上才收进更多', () => {
  const edit = vi.fn();
  const { rerender } = render(<ItsmRowActions items={[
    {key:'edit',label:'编辑',kind:'edit',onClick:edit},
    {key:'preview',label:'预览',kind:'view'},
    {key:'export',label:'导出',kind:'export',more:true},
    {key:'hidden',label:'发布',kind:'publish',hidden:true},
  ]}/>);
  expect(screen.getByRole('button',{name:'导出'})).toBeTruthy();
  expect(screen.queryByLabelText('更多操作')).toBeNull();
  expect(screen.queryByRole('button',{name:'发布'})).toBeNull();
  rerender(<ItsmRowActions items={[
    {key:'edit',label:'编辑',kind:'edit',onClick:edit},
    {key:'preview',label:'预览',kind:'view'},
    {key:'export',label:'导出',kind:'export',more:true},
    {key:'delete',label:'删除',kind:'delete',danger:true,disabled:true,more:true,confirm:{title:'确定删除？'}},
  ]}/>);
  expect(screen.getByRole('button',{name:'编辑'})).toBeTruthy();
  expect(screen.getByRole('button',{name:'预览'})).toBeTruthy();
  const more = screen.getByLabelText('更多操作');
  expect(more.textContent).toContain('导出');
  expect(more.textContent).toContain('删除');
});
it('普通列表搜索与公共操作成组靠右，回车后才搜索，清空立即恢复', () => {
  const change = vi.fn();
  render(<ItsmListToolbar search={{value:'',onChange:change,placeholder:'搜索名称'}} actions={<button>新建</button>}/>);
  const input = screen.getByPlaceholderText('搜索名称');
  fireEvent.change(input,{target:{value:'金额'}});
  expect(change).not.toHaveBeenCalled();
  fireEvent.keyDown(input,{key:'Enter',code:'Enter',charCode:13});
  fireEvent.keyUp(input,{key:'Enter',code:'Enter',charCode:13});
  expect(change).toHaveBeenCalledWith('金额');
  fireEvent.change(input,{target:{value:''}});
  expect(change).toHaveBeenLastCalledWith('');
  expect(screen.getByRole('button',{name:'新建'})).toBeTruthy();
  expect(input.compareDocumentPosition(screen.getByRole('button',{name:'新建'})) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});
it('有分组时分组居前，搜索与公共操作居后', () => {
  render(<ItsmListToolbar leading={<button>全部</button>} search={{value:'',onChange:vi.fn()}} actions={<button>新建</button>} />);
  expect(screen.getByRole('button',{name:'全部'}).compareDocumentPosition(screen.getByRole('searchbox')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole('searchbox').compareDocumentPosition(screen.getByRole('button',{name:'新建'})) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});
