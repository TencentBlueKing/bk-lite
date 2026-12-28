import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import AccountAssociationField from '..';

beforeAll(() => {
  window.matchMedia = vi.fn().mockImplementation((media: string) => ({
    matches: false,
    media,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
});

afterEach(cleanup);

const options = [{
  id: 7,
  name: '测试关联',
  integration_instance_id: 3,
  integration_instance_name: '企业微信',
}];

describe('AccountAssociationField', () => {
  it('selects, clears to null, refreshes, and keeps the dropdown open when managing', () => {
    const onChange = vi.fn();
    const onRefresh = vi.fn();
    const onManage = vi.fn();
    const { container, rerender } = render(
      <AccountAssociationField
        options={options}
        onChange={onChange}
        onRefresh={onRefresh}
        onManage={onManage}
        placeholder="选择账号关联"
        manageLabel="管理账号关联"
      />,
    );

    const select = screen.getByRole('combobox');
    expect(screen.getByText('选择账号关联')).toBeTruthy();
    fireEvent.mouseDown(select);
    fireEvent.click(screen.getByText('测试关联（企业微信）'));
    expect(onChange).toHaveBeenCalledWith(7);

    rerender(
      <AccountAssociationField
        value={7}
        options={options}
        onChange={onChange}
        onRefresh={onRefresh}
        onManage={onManage}
        placeholder="选择账号关联"
        manageLabel="管理账号关联"
      />,
    );
    fireEvent.mouseDown(container.querySelector('.ant-select-clear')!);
    fireEvent.click(container.querySelector('.ant-select-clear')!);
    expect(onChange).toHaveBeenLastCalledWith(null);

    fireEvent.mouseDown(select);
    const manage = screen.getByRole('button', { name: /管理账号关联/ });
    expect(fireEvent.mouseDown(manage)).toBe(false);
    fireEvent.click(manage);
    expect(onManage).toHaveBeenCalledOnce();
    expect(screen.getByRole('combobox').getAttribute('aria-expanded')).toBe('true');

    fireEvent.click(screen.getByRole('button', { name: 'reload' }));
    expect(onRefresh).toHaveBeenCalledOnce();
  });
});
