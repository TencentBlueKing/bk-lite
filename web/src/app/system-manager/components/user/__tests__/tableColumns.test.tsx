import React from 'react';
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createUserTableColumns } from '../tableColumns';
import type { UserDataType } from '@/app/system-manager/types/user';

vi.mock('antd', () => {
  const Container = ({ children }: { children?: React.ReactNode }) => <div>{children}</div>;
  return {
    Button: Container,
    Popconfirm: Container,
    Tag: Container,
    Popover: ({
      children,
      content,
      placement,
      autoAdjustOverflow,
    }: {
      children?: React.ReactNode;
      content?: React.ReactNode;
      placement?: string;
      autoAdjustOverflow?: boolean;
    }) => (
      <div>
        {children}
        <div data-testid="role-expand" data-placement={placement} data-adjust={String(autoAdjustOverflow)}>{content}</div>
      </div>
    ),
  };
});
vi.mock('@/components/permission', () => ({ default: () => null }));
vi.mock('@/components/ellipsis-with-tooltip', () => ({ default: () => null }));

const translate = (key: string, fallback?: string) => {
  const templates: Record<string, string> = {
    'system.role.moduleAdmin': '模块管理员',
    'system.role.moduleAuditor': '模块审计员',
    'common.expand': '展开',
  };
  return templates[key] || fallback || key;
};

const appDisplayNameMap = new Map([
  ['cmdb', '配置平台'],
  ['monitor', '监控中心'],
  ['custom-app', '真实自定义应用'],
]);

function renderRoles(roles: UserDataType['roles'], groupRoles: string[] = []) {
  const columns = createUserTableColumns({
    t: translate,
    appDisplayNameMap,
    onOpenDetail: vi.fn(), onEditUser: vi.fn(), onOpenPasswordModal: vi.fn(),
    onDeleteUser: vi.fn(), onChangeUserStatus: vi.fn(), convertToLocalizedTime: vi.fn(),
  });
  const column = columns.find((item) => 'dataIndex' in item && item.dataIndex === 'roles');
  if (!column || !('render' in column) || !column.render) throw new Error('Missing roles column');
  const user: UserDataType = {
    key: '1', username: 'module-user', email: '', display_name: '', groups: [],
    roles, group_role_list: groupRoles,
  };
  const cell = column.render(undefined, user, 0);
  if (!React.isValidElement(cell)) throw new Error('Missing roles cell');
  render(cell);
}

afterEach(cleanup);

describe('user role labels', () => {
  it('shows each app on its own row with separate role tags', () => {
    renderRoles([
      { id: '1', name: 'cmdb@@module_admin' },
      { id: '2', name: 'cmdb@@normal' },
      { id: '3', name: 'monitor@@module_auditor' },
    ]);
    expect(screen.getByText('配置平台')).toBeTruthy();
    expect(screen.getByText('模块管理员')).toBeTruthy();
    expect(screen.getByText('normal')).toBeTruthy();
    expect(screen.getByText('监控中心')).toBeTruthy();
    expect(screen.getByText('模块审计员')).toBeTruthy();
    expect(screen.queryByText('模块管理员, normal')).toBeNull();
    expect(screen.queryByText(/module_admin|module_auditor/)).toBeNull();
    expect(screen.queryByRole('button', { name: '展开' })).toBeNull();
  });

  it('formats the encoded string roles returned by the user-list API', () => {
    const payload = JSON.parse('{"roles":["cmdb@@module_admin","cmdb@@normal","monitor@@module_auditor"]}');
    renderRoles(payload.roles);
    expect(screen.getByText('配置平台')).toBeTruthy();
    expect(screen.getByText('模块管理员')).toBeTruthy();
    expect(screen.getByText('normal')).toBeTruthy();
    expect(screen.getByText('监控中心')).toBeTruthy();
    expect(screen.getByText('模块审计员')).toBeTruthy();
    expect(screen.queryByText(/module_admin|module_auditor/)).toBeNull();
  });

  it('opens the full app list under the expand control, aligned to its right edge', () => {
    renderRoles([
      { id: '1', name: 'cmdb@@normal' },
      { id: '2', name: 'monitor@@normal' },
      { id: '3', name: 'custom-app@@module_admin' },
    ], ['custom-app@@module_auditor']);
    expect(screen.getByRole('button', { name: '展开' })).toBeTruthy();
    const card = screen.getByTestId('role-expand');
    expect(card.getAttribute('data-placement')).toBe('bottomRight');
    expect(card.getAttribute('data-adjust')).toBe('false');
    expect(card.querySelector('.w-max')).toBeTruthy();
    const fullList = within(card);
    expect(fullList.getByText('配置平台')).toBeTruthy();
    expect(fullList.getByText('监控中心')).toBeTruthy();
    expect(fullList.getByText('真实自定义应用')).toBeTruthy();
    expect(fullList.getByText('模块管理员')).toBeTruthy();
    expect(fullList.getByText('模块审计员')).toBeTruthy();
    expect(screen.getAllByText('真实自定义应用')).toHaveLength(1);
    expect(screen.queryByText(/module_admin|module_auditor/)).toBeNull();
  });
});
