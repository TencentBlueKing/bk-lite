import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { renderItsm } from '../test-utils';
import { FieldFetchGuide } from './field-fetch-guide';

it('通用取数指引在英文界面显示英文操作说明', () => {
  renderItsm(<FieldFetchGuide mode="options" source="python" advanced />, { locale: 'en' });
  expect(screen.getByText('How do I fill in advanced settings?')).toBeTruthy();
  expect(screen.getByText('Input rows and script parameters')).toBeTruthy();
});
