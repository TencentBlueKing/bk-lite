import React, { useState } from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ResizableSidebar, { SidebarToolbar } from '..';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

const StatefulTree = () => {
  const [query, setQuery] = useState('host');
  return (
    <SidebarToolbar>
      <input
        aria-label="tree-search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
    </SidebarToolbar>
  );
};

describe('ResizableSidebar accessibility', () => {
  it('exposes collapse as a button and supports keyboard toggle', async () => {
    const user = userEvent.setup();
    render(
      <ResizableSidebar storageKey="test.sidebar.width" collapseStorageKey="test.sidebar.collapsed">
        <div>tree</div>
      </ResizableSidebar>,
    );

    const toggle = screen.getByRole('button', { name: 'common.collapseSidebar' });
    expect(toggle.getAttribute('aria-expanded')).toBe('true');

    await user.click(toggle);
    expect(document.querySelector('[data-sidebar-collapsed="true"]')).not.toBeNull();
    const expand = screen.getByRole('button', { name: 'common.expandSidebar' });
    expect(expand.getAttribute('aria-expanded')).toBe('false');

    expand.focus();
    await user.keyboard('{Enter}');
    expect(screen.getByRole('button', { name: 'common.collapseSidebar' }).getAttribute('aria-expanded')).toBe('true');
  });

  it('lets the resize handle change width from the keyboard', async () => {
    const user = userEvent.setup();
    render(
      <ResizableSidebar storageKey="test.sidebar.keyboard" defaultWidth={216} minWidth={180} maxWidth={480}>
        <div>tree</div>
      </ResizableSidebar>,
    );

    const handle = screen.getByRole('separator', { name: 'common.resizeSidebar' });
    handle.focus();
    await user.keyboard('{ArrowRight}');
    expect(handle.getAttribute('aria-valuenow')).toBe('232');
  });

  it('pins the collapse button to the sidebar even when the toolbar has padding', () => {
    render(
      <ResizableSidebar storageKey="test.sidebar.padded" defaultWidth={240}>
        <SidebarToolbar className="px-3 pt-3">
          <input aria-label="tree-search" />
        </SidebarToolbar>
      </ResizableSidebar>,
    );

    const collapse = screen.getByRole('button', { name: 'common.collapseSidebar' });
    const dock = collapse.closest('[data-resizable-sidebar-collapse]');
    const toolbar = screen.getByLabelText('tree-search').closest('[class*="px-3"]');
    expect(dock).not.toBeNull();
    expect(toolbar?.contains(collapse)).toBe(false);
    expect(dock?.parentElement?.getAttribute('data-resizable-sidebar-inner')).toBe('');
  });

  it('keeps search state after collapse and expand', async () => {
    const user = userEvent.setup();
    render(
      <ResizableSidebar storageKey="test.sidebar.state" collapseStorageKey="test.sidebar.state.collapsed" defaultWidth={240}>
        <StatefulTree />
      </ResizableSidebar>,
    );

    const search = screen.getByLabelText('tree-search');
    await user.clear(search);
    await user.type(search, 'mysql');
    await user.click(screen.getByRole('button', { name: 'common.collapseSidebar' }));
    expect(screen.queryByRole('separator', { name: 'common.resizeSidebar' })).toBeNull();

    await user.click(screen.getByRole('button', { name: 'common.expandSidebar' }));
    expect(screen.getByLabelText('tree-search')).toHaveProperty('value', 'mysql');
    expect(screen.getByRole('separator', { name: 'common.resizeSidebar' }).getAttribute('aria-valuenow')).toBe('240');
  });
});
