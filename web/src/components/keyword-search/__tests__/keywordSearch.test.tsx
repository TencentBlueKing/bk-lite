import React, { useState } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { IntlProvider } from 'react-intl';
import { afterEach, describe, expect, it, vi } from 'vitest';

import KeywordSearch from '../index';

afterEach(() => {
  cleanup();
});

function renderSearch(ui: React.ReactElement) {
  return render(
    <IntlProvider locale="zh-CN" messages={{ 'common.search': '搜索' }}>
      {ui}
    </IntlProvider>,
  );
}

function Harness({
  onSearch,
  disabled,
}: {
  onSearch: (value: string) => void;
  disabled?: boolean;
}) {
  const [value, setValue] = useState('');
  return (
    <KeywordSearch
      allowClear
      disabled={disabled}
      placeholder="搜索名称"
      value={value}
      onChange={(event) => setValue(event.target.value)}
      onSearch={onSearch}
    />
  );
}

describe('KeywordSearch', () => {
  it('does not search while typing, then submits on Enter or icon click', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    renderSearch(<Harness onSearch={onSearch} />);

    const input = screen.getByPlaceholderText('搜索名称');
    await user.type(input, 'web');
    expect(onSearch).not.toHaveBeenCalled();

    await user.keyboard('{Enter}');
    expect(onSearch).toHaveBeenCalledTimes(1);
    expect(onSearch).toHaveBeenCalledWith('web', 'input');

    await user.click(screen.getByRole('button', { name: '搜索' }));
    expect(onSearch).toHaveBeenCalledTimes(2);
    expect(onSearch).toHaveBeenLastCalledWith('web', 'input');
  }, 10000);

  it('does not submit while IME is composing', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    renderSearch(<Harness onSearch={onSearch} />);

    const input = screen.getByPlaceholderText('搜索名称');
    await user.click(input);
    await user.keyboard('a');
    input.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }));
    await user.keyboard('{Enter}');
    expect(onSearch).not.toHaveBeenCalled();

    input.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true }));
    await user.keyboard('{Enter}');
    expect(onSearch).toHaveBeenCalledWith('a', 'input');
  });

  it('clears and submits an empty keyword', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    renderSearch(<Harness onSearch={onSearch} />);

    const input = screen.getByPlaceholderText('搜索名称');
    await user.type(input, 'web');
    await user.keyboard('{Enter}');
    onSearch.mockClear();

    await user.click(screen.getByLabelText('close-circle'));
    expect(onSearch).toHaveBeenCalledWith('', 'clear');
  });

  it('uses a leading icon for live filtering and does not submit on enter', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    const onChange = vi.fn();
    renderSearch(
      <KeywordSearch
        live
        allowClear
        placeholder="过滤候选项"
        onChange={onChange}
        onSearch={onSearch}
      />,
    );

    expect(screen.queryByRole('button', { name: '搜索' })).toBeNull();
    await user.type(screen.getByPlaceholderText('过滤候选项'), 'web');
    await user.keyboard('{Enter}');
    expect(onChange).toHaveBeenCalled();
    expect(onSearch).not.toHaveBeenCalled();
  });

  it('does not submit when disabled', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();
    renderSearch(<Harness disabled onSearch={onSearch} />);

    const input = screen.getByPlaceholderText('搜索名称');
    expect(input).toHaveProperty('disabled', true);
    await user.click(screen.getByRole('button', { name: '搜索' }));
    expect(onSearch).not.toHaveBeenCalled();
  });
});
