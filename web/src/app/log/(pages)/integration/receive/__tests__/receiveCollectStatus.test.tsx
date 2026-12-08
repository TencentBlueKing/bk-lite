import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import zh from '@/app/log/locales/zh.json';

const api = vi.hoisted(() => ({
  getInstanceList: vi.fn(),
  getCollectInstanceStatus: vi.fn(),
  getCollectInstanceStatusPage: vi.fn(),
  getCollectTypes: vi.fn(),
  getDisplayCategoryEnum: vi.fn(),
  getLogExtractors: vi.fn(),
  deleteLogInstance: vi.fn(),
  clearRemovedCollector: vi.fn(),
  reassignCollectorNode: vi.fn()
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, _defaultMessage?: string, values?: Record<string, string>) => {
      const value = key.split('.').reduce<unknown>((current, segment) => {
        if (!current || typeof current !== 'object') return undefined;
        return (current as Record<string, unknown>)[segment];
      }, zh);
      if (typeof value !== 'string') return key;
      if (!values) return value;
      return value.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    }
  })
}));

vi.mock('@/utils/request', () => ({
  default: () => ({ isLoading: false })
}));

vi.mock('@/app/log/api/integration', () => ({
  default: () => api
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => ({ get: () => null })
}));

vi.mock('@/app/log/context/common', () => ({
  useCommon: () => ({ authOrganizations: [] })
}));

vi.mock('@/app/log/hooks/integration/common/other', () => ({
  useAssetMenuItems: () => []
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string) => value
  })
}));

vi.mock('@/components/catalog-scope-segmented', () => ({
  default: () => null
}));

vi.mock('@/components/time-selector', () => ({
  default: ({ onRefresh }: { onRefresh?: () => void }) => (
    <button type="button" onClick={onRefresh}>
      刷新
    </button>
  )
}));

vi.mock('@/components/permission', () => ({
  default: ({ children }: React.PropsWithChildren) => <>{children}</>
}));

vi.mock('@/components/ellipsis-with-tooltip', () => ({
  default: ({ text }: { text: string }) => <span>{text}</span>
}));

vi.mock('@/app/log/components/tree-selector', () => ({
  default: () => <div>tree</div>
}));

vi.mock('../updateConfig', () => ({ default: () => null }));
vi.mock('../updateK8sConfig', () => ({ default: () => null }));
vi.mock('../editInstance', () => ({ default: () => null }));
vi.mock('../logExtractorDrawer', () => ({ default: () => null }));
vi.mock('../reassignCollectorModal', () => ({ default: () => null }));

vi.mock('@/components/custom-table', () => ({
  default: ({
    columns,
    dataSource,
    loading
  }: {
    columns: Array<{
      key: string;
      title: React.ReactNode;
      dataIndex?: string;
      render?: (value: unknown, record: Record<string, unknown>) => React.ReactNode;
    }>;
    dataSource: Array<Record<string, unknown>>;
    loading?: boolean;
  }) => (
    <table>
      {loading ? <caption>table-loading</caption> : null}
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column.key}>{column.title}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {dataSource.map((row) => (
          <tr key={String(row.id)}>
            {columns.map((column) => (
              <td key={column.key}>
                {column.render
                  ? column.render(row[column.dataIndex || ''], row)
                  : String(row[column.dataIndex || ''] ?? '')}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}));

import ReceivePage from '../page';

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('receive instance collect status', () => {
  it('shows the current page status and still opens the drawer from the name', async () => {
    api.getCollectTypes.mockResolvedValue([]);
    api.getDisplayCategoryEnum.mockResolvedValue([]);
    api.getLogExtractors.mockResolvedValue({ can_operate: false });
    api.getInstanceList.mockResolvedValue({
      count: 2,
      items: [
        {
          id: 'inst-1',
          name: '接入文件',
          collect_type_id: 3,
          collect_type__name: 'file',
          collect_type__collector: 'Vector',
          organization: [],
          permission: ['View']
        },
        {
          id: 'inst-2',
          name: '边缘文件',
          collect_type_id: 3,
          collect_type__name: 'file',
          collect_type__collector: 'Vector',
          collector_node_removed: true,
          removed_collector_node_name: 'edge-a',
          organization: [],
          permission: ['View']
        }
      ]
    });
    api.getCollectInstanceStatusPage.mockResolvedValue({
      items: [
        {
          instance_id: 'inst-1',
          config_publish: { state: 'unpublished', published_at: null },
          collector_process: {
            state: 'reported',
            status: 0,
            report_stale: true,
            removed_node_name: ''
          },
          last_log: { state: 'empty', ingested_at: null }
        },
        {
          instance_id: 'inst-2',
          config_publish: {
            state: 'published',
            published_at: '2026-10-10T10:10:00.000Z'
          },
          collector_process: {
            state: 'node_removed',
            status: null,
            report_stale: false,
            removed_node_name: 'edge-a'
          },
          last_log: { state: 'unsupported', ingested_at: null }
        }
      ]
    });
    api.getCollectInstanceStatus.mockResolvedValue({
      config_publish: { state: 'unpublished', published_at: null },
      collector_process: {
        state: 'reported',
        status: 0,
        report_stale: true,
        removed_node_name: ''
      },
      last_log: { state: 'empty', ingested_at: null }
    });

    const user = userEvent.setup();
    render(<ReceivePage />);

    expect(await screen.findByRole('columnheader', { name: '配置发布时间' })).toBeTruthy();
    expect(
      screen.getAllByRole('columnheader').map((header) => header.textContent)
    ).toEqual([
      '名称',
      '采集节点',
      '采集方法',
      '采集器',
      '配置发布时间',
      '最后入库时间',
      '所属组织',
      '操作'
    ]);
    expect(screen.getByRole('columnheader', { name: '最后入库时间' })).toBeTruthy();
    expect(screen.queryByRole('columnheader', { name: '采集器进程状态' })).toBeNull();
    await waitFor(() =>
      expect(api.getCollectInstanceStatusPage).toHaveBeenCalledWith(
        { instance_ids: ['inst-1', 'inst-2'] },
        expect.anything()
      )
    );
    expect(await screen.findByText('未发布')).toBeTruthy();
    expect(screen.getByText('没有日志')).toBeTruthy();
    const statusRow = screen.getByRole('button', { name: '接入文件' }).closest('tr');
    const statusCollectorCell = statusRow?.querySelectorAll('td')[3];
    const statusTag = statusCollectorCell?.querySelector('.ant-tag');
    expect(statusTag?.textContent).toBe('Vector');
    expect(statusTag?.className).toContain('ant-tag-success');
    expect(statusTag?.getAttribute('aria-label')).toBe('正常（上报已过期）');
    const removedRow = screen.getByRole('button', { name: '边缘文件' }).closest('tr');
    expect(removedRow?.textContent).toContain('节点已删除');
    expect(removedRow?.textContent).toContain('Vector');
    const collectorCell = removedRow?.querySelectorAll('td')[3];
    expect(collectorCell?.textContent).toBe('Vector');
    expect(collectorCell?.textContent).not.toContain('节点已删除');
    expect(api.getCollectInstanceStatus).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(api.getInstanceList.mock.calls.length).toBeGreaterThan(1));
    await waitFor(() => expect(api.getCollectInstanceStatusPage).toHaveBeenCalledTimes(2));
    expect(api.getCollectInstanceStatus).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '接入文件' }));
    expect(await screen.findByText('采集器进程状态')).toBeTruthy();
    expect(screen.getByText('正常（上报已过期）')).toBeTruthy();
    expect(screen.getByText('最后一条入库时间')).toBeTruthy();
    expect(api.getCollectInstanceStatus).toHaveBeenCalledTimes(1);
    expect(api.getCollectInstanceStatus).toHaveBeenCalledWith({ instance_id: 'inst-1' });
  });

  it('shows the searched rows before the page status returns', async () => {
    api.getCollectTypes.mockResolvedValue([]);
    api.getDisplayCategoryEnum.mockResolvedValue([]);
    api.getLogExtractors.mockResolvedValue({ can_operate: false });
    api.getInstanceList.mockResolvedValue({
      count: 1,
      items: [
        {
          id: 'inst-1',
          name: '接入文件',
          collect_type__collector: 'Vector',
          organization: []
        }
      ]
    });
    let resolveStatus: (value: unknown) => void = () => undefined;
    api.getCollectInstanceStatusPage.mockReturnValue(
      new Promise((resolve) => {
        resolveStatus = resolve;
      })
    );

    render(<ReceivePage />);

    expect(await screen.findByRole('button', { name: '接入文件' })).toBeTruthy();
    expect(screen.queryByText('table-loading')).toBeNull();
    expect(screen.queryByText('未发布')).toBeNull();

    resolveStatus({
      items: [
        {
          instance_id: 'inst-1',
          config_publish: { state: 'unpublished', published_at: null },
          collector_process: {
            state: 'reported',
            status: 0,
            report_stale: false,
            removed_node_name: ''
          },
          last_log: { state: 'empty', ingested_at: null }
        }
      ]
    });

    expect(await screen.findByText('未发布')).toBeTruthy();
    expect(screen.queryByText('table-loading')).toBeNull();
  });

  it('keeps the list when the page status request fails', async () => {
    api.getCollectTypes.mockResolvedValue([]);
    api.getDisplayCategoryEnum.mockResolvedValue([]);
    api.getLogExtractors.mockResolvedValue({ can_operate: false });
    api.getInstanceList.mockResolvedValue({
      count: 1,
      items: [
        {
          id: 'inst-1',
          name: '接入文件',
          collect_type__collector: 'Vector',
          organization: []
        }
      ]
    });
    api.getCollectInstanceStatusPage.mockRejectedValue(new Error('down'));

    render(<ReceivePage />);

    expect(await screen.findByRole('button', { name: '接入文件' })).toBeTruthy();
    expect(await screen.findAllByText('暂时查不到')).toHaveLength(2);
    const failedCollector = screen
      .getByRole('button', { name: '接入文件' })
      .closest('tr')
      ?.querySelectorAll('td')[3]
      ?.querySelector('.ant-tag');
    expect(failedCollector?.textContent).toBe('Vector');
    expect(failedCollector?.getAttribute('aria-label')).toBe('暂时查不到');
  });
});
