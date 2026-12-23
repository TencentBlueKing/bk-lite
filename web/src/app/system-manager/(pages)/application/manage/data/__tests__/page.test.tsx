import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DataManagement from '../page';

const harness = vi.hoisted(() => {
  const modal = {
    open: false,
    editing: false,
    selected: null as {
      id: string;
      name: string;
      description: string;
      group_id: string;
      group_name?: string;
      rules: Record<string, unknown>;
    } | null,
  };
  return {
    modal,
    showDataModal: vi.fn((data?: typeof modal.selected) => {
      modal.editing = Boolean(data);
      modal.selected = data ?? null;
      modal.open = true;
    }),
    handleModalCancel: vi.fn(() => {
      modal.open = false;
    }),
    moduleConfigLoading: false,
    groups: [{ id: 10, name: '广州' }] as Array<{ id: number | string; name: string }>,
    dataList: [{
      id: '1',
      name: '广州主机',
      description: '测试',
      group_id: '10',
      group_name: '广州',
      rules: {
        host: [
          { id: 'a', permission: ['View'] },
          { id: 'b', permission: ['View'] },
          { id: 'c', permission: ['View'] },
          { id: 'd', permission: ['View'] },
          { id: 'e', permission: ['View', 'Operate'] },
          { id: 'f', permission: ['Operate'] },
        ],
        unused: [{ id: '-1', permission: [] }],
      },
    }],
    formProps: {
      current: null as null | {
        open: boolean;
        mode: string;
        orgId: string;
        rule: {
          name: string;
          description: string;
          group_id: string;
          rules: Record<string, unknown>;
        } | null;
      },
    },
  };
});

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams('id=1&clientId=cmdb'),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, string>) => {
      const template = fallback || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    },
  }),
}));

vi.mock('@/components/permission', () => ({
  default: ({ children }: { children: React.ReactNode }) => <span>{children}</span>,
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({
    groups: harness.groups,
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAccessibleGroups: vi.fn().mockResolvedValue([]),
  }),
}));

vi.mock('@/app/system-manager/components/user/userRuleFormModal', () => ({
  default: (props: typeof harness.formProps.current) => {
    harness.formProps.current = props;
    return props?.open ? <div>rule-drawer</div> : null;
  },
}));

vi.mock('@/app/system-manager/hooks/useDataManagement', () => ({
  useDataList: () => ({
    dataList: harness.dataList,
    loading: false,
    currentPage: 1,
    pageSize: 20,
    total: 1,
    search: '',
    groupId: '',
    fetchDataList: vi.fn(),
    handleTableChange: vi.fn(),
    handleSearch: vi.fn(),
    handleGroupFilter: vi.fn(),
    handleDelete: vi.fn(),
  }),
  useDataModal: () => ({
    dataModalOpen: harness.modal.open,
    selectedData: harness.modal.selected,
    isEditing: harness.modal.editing,
    modalLoading: false,
    defaultGroupId: '10',
    showDataModal: harness.showDataModal,
    handleDataModalSubmit: vi.fn(),
    handleModalCancel: harness.handleModalCancel,
  }),
  useModuleConfig: () => ({
    supportedModules: ['host'],
    moduleConfigLoading: harness.moduleConfigLoading,
    moduleConfigs: [
      { name: 'host', display_name: '主机' },
      { name: 'unused', display_name: '未使用' },
    ],
    fetchAppModules: vi.fn(),
  }),
}));

describe('data rule list range', () => {
  beforeEach(() => {
    harness.modal.open = false;
    harness.modal.editing = false;
    harness.modal.selected = null;
    harness.moduleConfigLoading = false;
    harness.groups = [{ id: 10, name: '广州' }];
    harness.dataList = [{
      id: '1',
      name: '广州主机',
      description: '测试',
      group_id: '10',
      group_name: '广州',
      rules: {
        host: [
          { id: 'a', permission: ['View'] },
          { id: 'b', permission: ['View'] },
          { id: 'c', permission: ['View'] },
          { id: 'd', permission: ['View'] },
          { id: 'e', permission: ['View', 'Operate'] },
          { id: 'f', permission: ['Operate'] },
        ],
        unused: [{ id: '-1', permission: [] }],
      },
    }];
    harness.formProps.current = null;
    harness.showDataModal.mockClear();
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: (query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
  });

  it('shows rule names while the catalog is still loading', () => {
    harness.moduleConfigLoading = true;
    render(<DataManagement />);
    expect(screen.getByText('广州主机')).toBeTruthy();
    expect(screen.queryByText('1 个类型，6 个资源')).toBeNull();
    expect(screen.queryByText(/host /)).toBeNull();
  });

  it('writes the effective range and skips types that were not added', () => {
    render(<DataManagement />);
    expect(screen.getByText('1 个类型，6 个资源')).toBeTruthy();
    expect(screen.queryByText('详情')).toBeNull();
    expect(screen.getByRole('button', { name: '详情' })).toBeTruthy();
    expect(screen.queryByText(/未使用/)).toBeNull();
    expect(screen.queryByText('rule-drawer')).toBeNull();
  });

  it('opens a readonly preview when the rule name is clicked', () => {
    render(<DataManagement />);
    fireEvent.click(screen.getByText('广州主机'));
    expect(screen.getByText('rule-drawer')).toBeTruthy();
    expect(harness.formProps.current?.mode).toBe('preview');
    expect(harness.formProps.current?.rule?.name).toBe('广州主机');
  });

  it('shows the current organization name when the stored name is stale', () => {
    harness.groups = [{ id: 1, name: '默认组织' }];
    harness.dataList = [{
      id: '2',
      name: 'cmdbde',
      description: '',
      group_id: '1',
      group_name: 'Default',
      rules: { host: [{ id: 'a', permission: ['View'] }], unused: [{ id: '-1', permission: [] }] },
    }];
    render(<DataManagement />);
    expect(screen.getByText('默认组织')).toBeTruthy();
    expect(screen.queryByText('Default')).toBeNull();
  });

  it('keeps the stored organization name when the group is not in the current list', () => {
    harness.groups = [{ id: 1, name: '默认组织' }];
    harness.dataList = [{
      id: '3',
      name: '外部规则',
      description: '',
      group_id: '99',
      group_name: '外部组织',
      rules: { host: [{ id: 'a', permission: ['View'] }], unused: [{ id: '-1', permission: [] }] },
    }];
    render(<DataManagement />);
    expect(screen.getByText('外部组织')).toBeTruthy();
  });

  it('opens the new-rule drawer with the organization and rules filled in', () => {
    render(<DataManagement />);
    fireEvent.click(screen.getByText('common.copy'));
    expect(screen.getByText('rule-drawer')).toBeTruthy();
    expect(harness.formProps.current?.mode).toBe('create');
    expect(harness.formProps.current?.orgId).toBe('10');
    expect(harness.formProps.current?.rule?.name).toBe('');
    expect(harness.formProps.current?.rule?.description).toBe('');
    expect(harness.formProps.current?.rule?.group_id).toBe('10');
    expect(harness.formProps.current?.rule?.rules.host).toHaveLength(6);
  });
});
