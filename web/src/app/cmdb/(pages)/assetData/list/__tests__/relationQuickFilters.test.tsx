import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import RelationQuickFilters from '../relationQuickFilters';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/app/cmdb/api/instance', () => ({
  useInstanceApi: () => ({
    searchInstances: async () => ({
      insts: [
        { inst_uuid: 'a', inst_name: 'App A' },
        { inst_uuid: 'b', inst_name: 'App B' },
      ],
    }),
  }),
}));

it('关联筛选可连续勾选和取消，切换下拉框、按 Esc 或点击外部时收起', async () => {
  const onChange = vi.fn();
  const slots = ['app', 'apache'].map((id) => ({
    modelAsstId: id, targetModelId: id, labelName: id,
  }));
  render(<RelationQuickFilters slots={slots} onChange={onChange} />);
  const [first, second] = screen.getAllByRole('combobox');
  await act(async () => {
    fireEvent.mouseDown(first);
  });
  const a = await screen.findByText('App A');
  fireEvent.click(a);
  expect(first.getAttribute('aria-expanded')).toBe('true');
  fireEvent.click(screen.getByText('App B'));
  expect(onChange).toHaveBeenLastCalledWith([{ model_asst_id: 'app', inst_uuids: ['a', 'b'] }]);
  fireEvent.click(a);
  expect(onChange).toHaveBeenLastCalledWith([{ model_asst_id: 'app', inst_uuids: ['b'] }]);
  expect(first.getAttribute('aria-expanded')).toBe('true');

  await act(async () => {
    fireEvent.mouseDown(second);
  });
  expect(first.getAttribute('aria-expanded')).toBe('false');
  expect(second.getAttribute('aria-expanded')).toBe('true');
  fireEvent.keyDown(second, { key: 'Escape', keyCode: 27 });
  expect(second.getAttribute('aria-expanded')).toBe('false');
  await act(async () => {
    fireEvent.mouseDown(first);
  });
  expect(first.getAttribute('aria-expanded')).toBe('true');
  fireEvent.mouseDown(document.body);
  expect(first.getAttribute('aria-expanded')).toBe('false');
});
