import React from 'react';
import {cleanup,fireEvent,screen} from '@testing-library/react';
import {afterEach,it,expect,vi} from 'vitest';
import {renderItsm,renderItsm as render} from '../test-utils';
import {ConditionBuilder} from './condition-builder';
afterEach(cleanup);
it('英文界面显示英文条件和运算符',()=>{
  renderItsm(<ConditionBuilder fields={['amount']} value={{field:'amount',op:'=',value:'1'}} onChange={vi.fn()}/>,{locale:'en'});
  expect(screen.getAllByLabelText('Condition field').length).toBeGreaterThan(0);
  expect(screen.getByText('Equals')).toBeTruthy();
});
it('单条已有条件可回显并编辑，不丢失字段和运算符',()=>{
  const change=vi.fn();render(<ConditionBuilder fields={['amount']} value={{field:'amount',op:'>=',value:1000}} onChange={change}/>);
  expect((screen.getByPlaceholderText('比较值') as HTMLInputElement).value).toBe('1000');
  fireEvent.change(screen.getByPlaceholderText('比较值'),{target:{value:'2000'}});
  expect(change).toHaveBeenCalledWith({logic:'and',items:[{field:'amount',op:'>=',value:'2000'}]});
});
it('可以删除多余条件，最后一条不提供删除',()=>{
  const change=vi.fn();
  const {rerender}=render(<ConditionBuilder fields={['amount']} value={{logic:'and',items:[{field:'amount',op:'=',value:'1'},{field:'amount',op:'=',value:'2'}]}} onChange={change}/>);
  fireEvent.click(screen.getAllByRole('button',{name:'删除条件'})[0]);
  expect(change).toHaveBeenCalledWith({logic:'and',items:[{field:'amount',op:'=',value:'2'}]});
  rerender(<ConditionBuilder fields={['amount']} value={{logic:'and',items:[{field:'amount',op:'=',value:'2'}]}} onChange={change}/>);
  expect(screen.queryByRole('button',{name:'删除条件'})).toBeNull();
  expect(change).toHaveBeenCalledTimes(1);
});
it('数值字段编辑条件后仍保存数值，避免后端比较失败',()=>{
  const change=vi.fn();render(<ConditionBuilder fields={['amount']} fieldTypes={{amount:'number'}} value={{field:'amount',op:'>=',value:1000}} onChange={change}/>);
  fireEvent.change(screen.getByPlaceholderText('比较值'),{target:{value:'1200'}});
  expect(change).toHaveBeenLastCalledWith({logic:'and',items:[{field:'amount',op:'>=',value:1200}]});
});
it('静态枚举字段使用选项输入并保存选项值',()=>{
  const change=vi.fn();
  render(<ConditionBuilder fields={['region']} fieldTypes={{region:'select'}} formFields={[{key:'region',label:'区域',type:'select',source:{type:'static',options:[{label:'华南',value:'south'},{label:'华北',value:'north'}]}}]} value={{field:'region',op:'=',value:''}} onChange={change}/>);
  expect(screen.getByText('区域')).toBeTruthy();
  fireEvent.mouseDown(screen.getByRole('combobox',{name:'比较值'}));
  fireEvent.click(screen.getByText('华南'));
  expect(change).toHaveBeenLastCalledWith({logic:'and',items:[{field:'region',op:'=',value:'south'}]});
});
it('可新增嵌套条件组并设置或关系', async ()=>{
  const change=vi.fn();
  render(<ConditionBuilder fields={['region']} value={{logic:'and',items:[{field:'region',op:'=',value:'south'}]}} onChange={change}/>);
  fireEvent.mouseEnter(screen.getByRole('button', { name: '添加' }));
  fireEvent.click(await screen.findByRole('menuitem', { name: '添加条件组' }));
  expect(change).toHaveBeenLastCalledWith({logic:'and',items:[{field:'region',op:'=',value:'south'},{logic:'and',items:[{field:'region',op:'=',value:''}]}]});
  const nested={logic:'and' as const,items:[{field:'region',op:'=',value:'south'},{logic:'and' as const,items:[{field:'region',op:'=',value:''}]}]};
  cleanup();
  const nestedChange=vi.fn();
  render(<ConditionBuilder fields={['region']} value={nested} onChange={nestedChange}/>);
  fireEvent.mouseDown(screen.getAllByRole('combobox')[3]);
  fireEvent.click(screen.getByText('或者 (OR)'));
  expect(nestedChange).toHaveBeenLastCalledWith({logic:'and',items:[{field:'region',op:'=',value:'south'},{logic:'or',items:[{field:'region',op:'=',value:''}]}]});
});
it('运算符显示中文，选择后仍保存原有规则值',()=>{
  const change=vi.fn();
  render(<ConditionBuilder fields={['region']} value={{field:'region',op:'=',value:'south'}} onChange={change}/>);
  expect(screen.getByText('等于')).toBeTruthy();
  fireEvent.mouseDown(screen.getAllByRole('combobox')[2]);
  fireEvent.click(screen.getByText('不属于其中'));
  expect(change).toHaveBeenLastCalledWith({logic:'and',items:[{field:'region',op:'not_in',value:''}]});
});
