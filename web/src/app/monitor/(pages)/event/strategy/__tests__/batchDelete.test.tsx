import React, { useEffect } from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import zh from '@/app/monitor/locales/zh.json';
import Strategy from '../page';

const harness = vi.hoisted(() => ({
  allowModule: true,
  post: vi.fn(),
  get: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}));

vi.mock('@/utils/request', () => ({
  default: () => ({
    post: harness.post,
    get: harness.get,
    patch: harness.patch,
    del: harness.del,
    isLoading: false
  })
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, _defaultMessage?: string, values?: Record<string, unknown>) => {
      const value = key.split('.').reduce<unknown>((current, segment) => {
        if (!current || typeof current !== 'object') return undefined;
        return (current as Record<string, unknown>)[segment];
      }, zh);
      const template = typeof value === 'string' ? value : key;
      if (!values) return template;
      return template.replace(/\{(\w+)\}/g, (match, token: string) => {
        const next = values[token];
        return next == null || typeof next === 'function' ? match : String(next);
      });
    }
  })
}));

vi.mock('@/hooks/usePermissions', () => ({
  default: () => ({
    hasPermission: (required: string[]) =>
      harness.allowModule && required.some((item) => ['Add', 'Edit', 'Delete'].includes(item))
  })
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({ convertToLocalizedTime: (value: string) => value })
}));

vi.mock('@/app/monitor/context/common', () => ({
  useCommon: () => ({ userList: [] })
}));

vi.mock('@/console-layout', () => ({
  useScreenAwareRouter: () => ({ push: vi.fn(), replace: vi.fn() })
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => ({ get: () => null, toString: () => '' }),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/monitor/event/strategy'
}));

vi.mock('@/components/permission', () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>
}));

vi.mock('@/components/search-action-bar', () => ({
  default: ({ actions }: { actions?: React.ReactNode }) => <div>{actions}</div>
}));

vi.mock('@/app/monitor/components/resizableSidebar', () => ({
  default: ({ children }: { children: React.ReactNode }) => <div>{children}</div>
}));

vi.mock('@/app/monitor/components/treeSelector', () => ({
  default: function TreeSelectorMock({
    defaultSelectedKey,
    onNodeSelect
  }: {
    defaultSelectedKey?: React.Key;
    onNodeSelect?: (key: string) => void;
  }) {
    useEffect(() => {
      if (defaultSelectedKey != null && defaultSelectedKey !== '') {
        onNodeSelect?.(String(defaultSelectedKey));
      }
    }, [defaultSelectedKey]);
    return <div data-testid="strategy-tree" />;
  }
}));

vi.mock('@/app/monitor/components/scanResultDrawer', () => ({
  default: () => null
}));

vi.mock('@/app/monitor/(pages)/event/strategy/selectAssets', () => ({
  default: () => null
}));

vi.mock('@/components/custom-table', () => ({
  default: ({
    dataSource = [],
    rowSelection
  }: {
    dataSource?: Array<{ id?: number | string; name?: string }>;
    rowSelection?: {
      selectedRowKeys?: React.Key[];
      onChange?: (keys: React.Key[]) => void;
      getCheckboxProps?: (record: { id?: number | string; name?: string }) => { disabled?: boolean };
    };
  }) => (
    <div>
      <button type="button" onClick={() => rowSelection?.onChange?.(dataSource.map((row) => row.id as React.Key))}>
        全选
      </button>
      {dataSource.map((row) => {
        const props = rowSelection?.getCheckboxProps?.(row);
        const checked = (rowSelection?.selectedRowKeys || []).some((key) => String(key) === String(row.id));
        return (
          <label key={String(row.id)}>
            <input
              type="checkbox"
              aria-label={String(row.name)}
              disabled={Boolean(props?.disabled)}
              checked={checked}
              onChange={() => {
                if (props?.disabled) return;
                const selected = rowSelection?.selectedRowKeys || [];
                const next = checked
                  ? selected.filter((key) => String(key) !== String(row.id))
                  : [...selected, row.id as React.Key];
                rowSelection?.onChange?.(next);
              }}
            />
            {row.name}
          </label>
        );
      })}
    </div>
  )
}));

const policies = [
  {
    id: 11,
    name: 'CPU策略',
    permission: ['View', 'Operate'],
    source: { values: [] },
    enable: true,
    monitor_object: 7
  },
  {
    id: 12,
    name: '内存策略',
    permission: ['View'],
    source: { values: [] },
    enable: true,
    monitor_object: 7
  }
];

beforeEach(() => {
  harness.allowModule = true;
  sessionStorage.clear();
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn()
  });
  harness.get.mockImplementation(async (url: string) => {
    if (String(url).includes('/monitor/api/monitor_object')) {
      return [
        {
          id: 7,
          name: 'host',
          display_name: '主机',
          icon: '',
          policy_count: 2,
          type: 'OS',
          level: 'base'
        }
      ];
    }
    if (String(url).includes('/monitor/api/monitor_policy')) {
      return { count: policies.length, items: policies };
    }
    return [];
  });
  harness.post.mockResolvedValue({ succeeded_ids: [11], failed_ids: [], failures: [] });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('策略列表批量删除', () => {
  it('无删除权限的行不可勾选，确认后只提交可删 id', async () => {
    const user = userEvent.setup();
    render(<Strategy />);

    const allowed = await screen.findByRole('checkbox', { name: 'CPU策略' });
    const blocked = screen.getByRole('checkbox', { name: '内存策略' });
    const batchDelete = screen.getByRole('button', { name: '批量删除' });

    expect((blocked as HTMLInputElement).disabled).toBe(true);
    expect((allowed as HTMLInputElement).disabled).toBe(false);
    expect((batchDelete as HTMLButtonElement).disabled).toBe(true);

    await user.click(screen.getByRole('button', { name: '全选' }));

    expect((screen.getByRole('checkbox', { name: 'CPU策略' }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('checkbox', { name: '内存策略' }) as HTMLInputElement).checked).toBe(false);
    expect((screen.getByRole('button', { name: '批量删除' }) as HTMLButtonElement).disabled).toBe(false);

    await user.click(screen.getByRole('button', { name: '批量删除' }));
    expect(screen.getByText('确定删除选中的 1 条策略？')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /确\s*认/ }));

    await waitFor(() => {
      expect(harness.post).toHaveBeenCalledWith('/monitor/api/monitor_policy/batch_delete/', [11]);
    });
  });

  it('没有策略删除权限时每一行都不可勾选', async () => {
    harness.allowModule = false;
    render(<Strategy />);

    const allowed = await screen.findByRole('checkbox', { name: 'CPU策略' });
    const blocked = screen.getByRole('checkbox', { name: '内存策略' });

    expect((allowed as HTMLInputElement).disabled).toBe(true);
    expect((blocked as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: '批量删除' }) as HTMLButtonElement).disabled).toBe(true);
  });
});
