import { fireEvent, screen } from '@testing-library/react';
import { useState } from 'react';
import { expect, it } from 'vitest';
import { renderItsm } from '../test-utils';
import { FieldParameterBindings } from './field-parameter-bindings';

it('参数绑定表头和来源在英文界面显示英文', () => {
  renderItsm(<FieldParameterBindings tableLayout value={{ amount: 1 }} fields={[]} onChange={() => {}} />, { locale: 'en' });
  expect(screen.getByText('Parameter')).toBeTruthy();
  expect(screen.getByText('Required')).toBeTruthy();
  expect(screen.getByText('Parameter value')).toBeTruthy();
  expect(screen.getByText('Fixed value')).toBeTruthy();
});

it('没有可绑字段时选择同行字段不会退回固定值', async () => {
  function Probe() {
    const [value, setValue] = useState<Record<string, unknown>>({});
    return <FieldParameterBindings tableLayout sameRow schema={{ properties: { module: { type: 'string' } } }} value={value} fields={[]} onChange={setValue} />;
  }
  renderItsm(<Probe />);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '参数1值来源' }));
  fireEvent.click(await screen.findByText('同行字段', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByRole('combobox', { name: '参数1值来源' }).closest('.ant-select')?.querySelector('.ant-select-selection-item')?.textContent).toBe('同行字段');
  expect(screen.getByRole('combobox', { name: '参数1联动字段' })).toBeTruthy();
});
