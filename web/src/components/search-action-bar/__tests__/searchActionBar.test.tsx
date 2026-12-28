import React, { useState } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { IntlProvider } from 'react-intl';
import { afterEach, describe, expect, it, vi } from 'vitest';

import SearchActionBar from '../index';

afterEach(() => {
  cleanup();
});

function renderBar(ui: React.ReactElement) {
  return render(
    <IntlProvider locale="zh-CN" messages={{ 'common.search': '搜索' }}>
      {ui}
    </IntlProvider>,
  );
}

describe('SearchActionBar', () => {
  it('uses the in-box magnifier by default', () => {
    renderBar(
      <SearchActionBar
        searchProps={{ placeholder: '搜索名称' }}
        actions={<button type="button">新建</button>}
      />,
    );

    expect(screen.getByRole('button', { name: '搜索' })).toBeTruthy();
    expect(screen.getByPlaceholderText('搜索名称').closest('.ant-input-search')).toBeNull();
  });

  it('keeps the default gap below the toolbar', () => {
    const { container } = renderBar(
      <SearchActionBar
        searchProps={{ placeholder: '搜索名称' }}
        actions={<button type="button">新建</button>}
      />,
    );

    expect(container.firstElementChild?.className).toContain('mb-4');
    expect(container.firstElementChild?.className).not.toContain('!mb-0');
  });

  it('lets flush drop the shell margin without cancelling a caller gap', () => {
    const { container } = renderBar(
      <SearchActionBar
        spacing="flush"
        className="mb-4"
        searchProps={{ placeholder: '搜索名称' }}
        actions={<button type="button">新建</button>}
      />,
    );

    expect(container.firstElementChild?.className).toContain('mb-4');
    expect(container.firstElementChild?.className).not.toContain('!mb-0');
  });

  it('omits the shell margin when flush has no caller gap', () => {
    const { container } = renderBar(
      <SearchActionBar
        spacing="flush"
        searchProps={{ placeholder: '搜索名称' }}
        actions={<button type="button">新建</button>}
      />,
    );

    expect(container.firstElementChild?.className).not.toContain('mb-4');
    expect(container.firstElementChild?.className).not.toContain('!mb-0');
  });

  it('keeps grouped layout on the right by default', () => {
    const { container } = renderBar(
      <SearchActionBar
        searchProps={{ placeholder: '搜索名称' }}
        actions={<button type="button">新建</button>}
      />,
    );

    expect(container.firstElementChild?.className).toContain('justify-end');
    expect(container.firstElementChild?.className).not.toContain('justify-between');
    const trailing = container.firstElementChild?.children[0];
    expect(trailing?.className).toContain('gap-x-4');
    expect(trailing?.children).toHaveLength(2);
    expect(trailing?.children[0]?.querySelector('input')?.getAttribute('placeholder')).toBe('搜索名称');
    expect(trailing?.children[0]?.className).toContain('gap-2');
    expect(trailing?.children[1]?.textContent).toContain('新建');
    expect(trailing?.children[1]?.className).toContain('gap-2');
  });

  it('splits query left and actions right when layout is split', () => {
    const { container } = renderBar(
      <SearchActionBar
        layout="split"
        searchProps={{ placeholder: '搜索名称' }}
        filters={<span>状态</span>}
        actions={<button type="button">新建</button>}
      />,
    );

    expect(container.firstElementChild?.className).toContain('justify-between');
    const groups = container.firstElementChild?.children ?? [];
    expect(groups).toHaveLength(2);
    expect(groups[0]?.textContent).toContain('状态');
    const searchInput = groups[0]?.querySelector('input');
    const status = Array.from(groups[0]?.querySelectorAll('span') ?? []).find((node) => node.textContent === '状态');
    expect(searchInput?.getAttribute('placeholder')).toBe('搜索名称');
    expect(status).toBeTruthy();
    expect(searchInput && status && (searchInput.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();
    expect(groups[0]?.className).toContain('gap-2');
    expect(groups[1]?.textContent).toContain('新建');
    expect(groups[1]?.className).toContain('gap-2');
  });

  it('keeps scope and field selector before keyword search', () => {
    const { container } = renderBar(
      <SearchActionBar
        layout="split"
        scope={<span>组织</span>}
        searchProps={{ placeholder: '搜索名称' }}
        filters={<span>状态</span>}
        actions={<button type="button">新建</button>}
      />,
    );

    const query = container.firstElementChild?.children[0];
    const scope = Array.from(query?.querySelectorAll('span') ?? []).find((node) => node.textContent === '组织');
    const searchInput = query?.querySelector('input');
    const status = Array.from(query?.querySelectorAll('span') ?? []).find((node) => node.textContent === '状态');
    expect(scope && searchInput && (scope.compareDocumentPosition(searchInput) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();
    expect(searchInput && status && (searchInput.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING)).toBeTruthy();
  });

  it('forwards clear as the Antd Search source instead of input', async () => {
    const user = userEvent.setup();
    const onSearch = vi.fn();

    function Harness() {
      const [value, setValue] = useState('web');
      return (
        <SearchActionBar
          searchProps={{
            placeholder: '搜索名称',
            value,
            onChange: (event) => setValue(event.target.value),
            onSearch,
          }}
        />
      );
    }

    renderBar(<Harness />);
    await user.click(screen.getByLabelText('close-circle'));
    expect(onSearch).toHaveBeenCalledWith('', undefined, { source: 'clear' });
  });
});
