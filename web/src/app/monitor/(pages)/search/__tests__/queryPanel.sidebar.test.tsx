import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import ResizableSidebar from '@/components/resizable-sidebar';
import { invalidateMonitorPluginCache } from '@/app/monitor/utils/monitorPluginCache';

import QueryPanel from '../queryPanel';

const monitorApi = {
  getMonitorObject: vi.fn(),
  getMonitorPlugin: vi.fn(),
  getMonitorMetrics: vi.fn(),
  getMetricsGroup: vi.fn(),
  getInstanceList: vi.fn(),
};
const viewApi = { getMetricsInstanceQuery: vi.fn() };

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (id: string) => id }),
}));
vi.mock('@/utils/request', () => ({ default: () => ({ isLoading: false }) }));
vi.mock('@/app/monitor/hooks', () => ({ useConditionList: () => [] }));
vi.mock('@/app/monitor/api', () => ({ default: () => monitorApi }));
vi.mock('@/app/monitor/api/view', () => ({ default: () => viewApi }));
vi.mock('../savedQueryDrawer', () => {
  const SavedQueryDrawerMock = React.forwardRef(() => null);
  SavedQueryDrawerMock.displayName = 'SavedQueryDrawerMock';
  return { default: SavedQueryDrawerMock };
});
vi.mock('../saveQueryModal', () => {
  const SaveQueryModalMock = React.forwardRef(() => null);
  SaveQueryModalMock.displayName = 'SaveQueryModalMock';
  return { default: SaveQueryModalMock };
});

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  monitorApi.getMonitorObject.mockResolvedValue([
    { id: 12, name: 'host', display_name: '主机', description: '', type: 'os' },
  ]);
  monitorApi.getMonitorPlugin.mockResolvedValue([]);
  monitorApi.getMonitorMetrics.mockResolvedValue({ count: 0, items: [] });
  monitorApi.getMetricsGroup.mockResolvedValue({ count: 0, items: [] });
  monitorApi.getInstanceList.mockResolvedValue([]);
  viewApi.getMetricsInstanceQuery.mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  invalidateMonitorPluginCache();
  window.localStorage.clear();
  vi.clearAllMocks();
});

describe('监控搜索查询栏共用分栏收起', () => {
  it('标题和收起按钮在同一工具栏，收起后仍能展开且查询区还在', async () => {
    const user = userEvent.setup();
    const { container } = render(
      <ResizableSidebar
        storageKey="test.monitor.search.queryPanel.width"
        collapseStorageKey="test.monitor.search.queryPanel.collapsed"
        defaultWidth={400}
        minWidth={320}
        maxWidth={560}
      >
        <QueryPanel onSearch={vi.fn()} />
      </ResizableSidebar>,
    );

    await waitFor(() => expect(monitorApi.getMonitorObject).toHaveBeenCalled());

    const title = screen.getByText('monitor.search.dataQuery');
    const collapse = screen.getByRole('button', { name: 'common.collapseSidebar' });
    expect(collapse.closest('[data-resizable-sidebar-collapse]')).not.toBeNull();
    expect(container.querySelector('[data-resizable-sidebar-inner]')?.contains(title)).toBe(true);
    expect(collapse.querySelector('.anticon-menu-fold')).not.toBeNull();
    expect(collapse.querySelector('.anticon-double-left')).toBeNull();
    expect(screen.getByRole('separator', { name: 'common.resizeSidebar' }).getAttribute('aria-valuenow')).toBe('400');

    await user.click(collapse);
    expect(document.querySelector('[data-sidebar-collapsed="true"]')).not.toBeNull();
    expect(screen.queryByRole('separator', { name: 'common.resizeSidebar' })).toBeNull();
    expect(screen.getByRole('button', { name: 'common.expandSidebar' }).querySelector('.anticon-menu-unfold')).not.toBeNull();

    await user.click(screen.getByRole('button', { name: 'common.expandSidebar' }));
    expect(screen.getByText('monitor.search.dataQuery')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'common.collapseSidebar' })).toBeTruthy();
  });

  it('全部折叠用向上双箭头，全部展开后改用向下双箭头', async () => {
    const user = userEvent.setup();
    render(
      <ResizableSidebar
        storageKey="test.monitor.search.queryPanel.width"
        collapseStorageKey="test.monitor.search.queryPanel.collapsed"
        defaultWidth={400}
        minWidth={320}
        maxWidth={560}
      >
        <QueryPanel onSearch={vi.fn()} />
      </ResizableSidebar>,
    );

    await waitFor(() => expect(monitorApi.getMonitorObject).toHaveBeenCalled());

    const collapseAll = screen.getByRole('button', { name: 'common.collapseAll' });
    const collapseIcon = collapseAll.querySelector('.anticon-double-left');
    expect(collapseIcon).not.toBeNull();
    expect(collapseIcon?.getAttribute('class')).toContain('-rotate-90');

    await user.click(collapseAll);

    const expandAll = screen.getByRole('button', { name: 'common.expandAll' });
    const expandIcon = expandAll.querySelector('.anticon-double-left');
    expect(expandIcon).not.toBeNull();
    expect(expandIcon?.getAttribute('class')).toContain('rotate-90');
    expect(expandIcon?.getAttribute('class')).not.toContain('-rotate-90');
  });
});
