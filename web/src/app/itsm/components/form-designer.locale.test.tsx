import { cleanup, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { renderItsm } from '../test-utils';
import { FormDesigner } from './form-designer';

afterEach(cleanup);

it('表单设计器在英文环境显示画布与空状态文案', () => {
  renderItsm(<FormDesigner fields={[]} onChange={() => {}} />, { locale: 'en' });

  expect(screen.getByText('Form canvas')).toBeTruthy();
  expect(screen.getByText('Drag a control here or click Add')).toBeTruthy();
});
