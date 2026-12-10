import { screen } from '@testing-library/react';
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
