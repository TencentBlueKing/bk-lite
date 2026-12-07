import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import zh from '@/app/log/locales/zh.json';

const api = vi.hoisted(() => ({
  getInstanceList: vi.fn(),
  getCollectInstanceStatus: vi.fn(),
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
    dataSource
  }: {
    columns: Array<{
      key: string;
      title: React.ReactNode;
      dataIndex?: string;
      render?: (value: unknown, record: Record<string, unknown>) => React.ReactNode;
    }>;
    dataSource: Array<Record<string, unknown>>;
  }) => (
    <table>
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
  it('opens the status drawer from the instance name and does not load it on list refresh', async () => {
    api.getCollectTypes.mockResolvedValue([]);
    api.getDisplayCategoryEnum.mockResolvedValue([]);
    api.getLogExtractors.mockResolvedValue({ can_operate: false });
    api.getInstanceList.mockResolvedValue({
      count: 1,
      items: [
        {
          id: 'inst-1',
          name: '接入文件',
          collect_type_id: 3,
          collect_type__name: 'file',
          collect_type__collector: 'Vector',
          organization: [],
          permission: ['View']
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

    expect(await screen.findByRole('button', { name: '接入文件' })).toBeTruthy();
    expect(screen.queryByRole('columnheader', { name: '配置发布时间' })).toBeNull();
    expect(screen.queryByRole('columnheader', { name: '采集器进程状态' })).toBeNull();
    expect(screen.queryByRole('columnheader', { name: '最后一条入库时间' })).toBeNull();
    expect(api.getCollectInstanceStatus).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(api.getInstanceList.mock.calls.length).toBeGreaterThan(1));
    expect(api.getCollectInstanceStatus).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '接入文件' }));
    expect(await screen.findByText('配置发布时间')).toBeTruthy();
    expect(screen.getByText('未发布')).toBeTruthy();
    expect(screen.getByText('采集器进程状态')).toBeTruthy();
    expect(screen.getByText('正常（上报已过期）')).toBeTruthy();
    expect(screen.getByText('最后一条入库时间')).toBeTruthy();
    expect(screen.getByText('没有日志')).toBeTruthy();
    expect(api.getCollectInstanceStatus).toHaveBeenCalledTimes(1);
    expect(api.getCollectInstanceStatus).toHaveBeenCalledWith({ instance_id: 'inst-1' });

    await user.click(screen.getByRole('button', { name: '刷新' }));
    await waitFor(() => expect(api.getInstanceList.mock.calls.length).toBeGreaterThan(2));
    expect(api.getCollectInstanceStatus).toHaveBeenCalledTimes(1);
  });
});
