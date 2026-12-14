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
      trigger,
      getPopupContainer,
    }: {
      children?: React.ReactNode;
      content?: React.ReactNode;
      placement?: string;
      autoAdjustOverflow?: boolean;
      trigger?: string;
      getPopupContainer?: () => HTMLElement;
    }) => (
      <div>
        {children}
        <div data-testid="role-expand" data-placement={placement} data-adjust={String(autoAdjustOverflow)} data-trigger={trigger} data-popup={getPopupContainer ? 'body' : ''}>{content}</div>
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
    const builtin = screen.getByText('模块管理员');
    expect(builtin.className).toBe(screen.getByText('normal').className);
    expect(screen.getByText('模块审计员').className).toBe(builtin.className);
    expect(builtin.className).not.toContain('color-mix');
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

  it('keeps an in-app admin role untranslated and ahead of ordinary roles', () => {
    renderRoles([
      { id: '1', name: 'cmdb@@normal' },
      { id: '2', name: 'cmdb@@module_admin' },
      { id: '3', name: 'cmdb@@admin' },
      { id: '4', name: 'cmdb@@manager' },
    ]);
    const admin = screen.getByText('admin');
    expect(admin.className).toContain('text-[var(--color-text-2)]');
    expect(admin.className).not.toContain('font-medium');
    expect(screen.queryByText('管理员')).toBeNull();
    expect(screen.queryByText('超级管理员')).toBeNull();
    const order = screen.getByText('配置平台').parentElement?.textContent || '';
    expect(order.indexOf('admin')).toBeLessThan(order.indexOf('模块管理员'));
    expect(order.indexOf('模块管理员')).toBeLessThan(order.indexOf('normal'));
    expect(order.indexOf('normal')).toBeLessThan(order.indexOf('manager'));
  });

  it('labels an admin role with no application as the platform superuser and aligns it with app names', () => {
    renderRoles(['@@admin', 'cmdb@@admin', 'cmdb@@normal']);
    const platform = screen.getByText('超级管理员');
    const app = screen.getByText('配置平台');
    const appAdmin = screen.getByText('admin');
    expect(platform.style.backgroundColor.replace(/\s/g, '')).toBe('rgb(241,243,245)');
    expect(platform.style.color.replace(/\s/g, '')).toBe('rgb(71,85,105)');
    expect(platform.className).toContain('font-medium');
    expect(platform.className).toContain('h-5');
    expect(platform.querySelector('svg')?.getAttribute('class')).toContain('h-3');
    expect(platform.className).not.toContain('color-mix');
    expect(platform.className).not.toBe(app.className);
    expect(platform.parentElement).toBe(app.parentElement);
    expect(platform.parentElement?.children[0]).toBe(platform);
    expect(appAdmin.className).toContain('text-[var(--color-text-2)]');
    expect(screen.queryByText('default')).toBeNull();
    expect(screen.queryByText('管理员')).toBeNull();
  });

  it('labels an auditor role with no application as the platform auditor and uses the superuser chip', () => {
    renderRoles(['@@auditor', 'cmdb@@auditor']);
    const platform = screen.getByText('超级审计员');
    const app = screen.getByText('配置平台');
    const appAuditor = screen.getByText('auditor');
    expect(platform.style.backgroundColor.replace(/\s/g, '')).toBe('rgb(241,243,245)');
    expect(platform.style.color.replace(/\s/g, '')).toBe('rgb(71,85,105)');
    expect(platform.className).toContain('font-medium');
    expect(platform.className).toContain('h-5');
    expect(platform.querySelector('circle')).not.toBeNull();
    expect(platform.className).not.toContain('color-mix');
    expect(platform.parentElement).toBe(app.parentElement);
    expect(platform.parentElement?.children[0]).toBe(platform);
    expect(appAuditor.className).toContain('text-[var(--color-text-2)]');
    expect(appAuditor.className).not.toContain('color-mix');
  });

  it('opens the full app list under the expand control, aligned to its right edge', () => {
    renderRoles([
      { id: '0', name: '@@admin' },
      { id: '4', name: '@@auditor' },
      { id: '1', name: 'cmdb@@normal' },
      { id: '2', name: 'monitor@@normal' },
      { id: '3', name: 'custom-app@@module_admin' },
    ], ['custom-app@@module_auditor']);
    expect(screen.getByRole('button', { name: '展开' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '+1' })).toBeNull();
    expect((document.querySelector('.w-max') as HTMLElement).style.columnGap).toBe('16px');
    const card = screen.getByTestId('role-expand');
    expect(card.getAttribute('data-trigger')).toBe('hover');
    expect(card.getAttribute('data-placement')).toBe('bottomRight');
    expect(card.getAttribute('data-adjust')).toBe('true');
    expect(card.getAttribute('data-popup')).toBe('body');
    expect(card.querySelector('.w-max')).toBeTruthy();
    const fullList = within(card);
    expect(fullList.getByText('配置平台')).toBeTruthy();
    expect(fullList.getByText('监控中心')).toBeTruthy();
    expect(fullList.getByText('真实自定义应用')).toBeTruthy();
    expect(fullList.getByText('模块管理员').className).toContain('h-[22px]');
    const popoverSuperuser = fullList.getByText('超级管理员');
    expect(popoverSuperuser.className).toContain('h-[22px]');
    expect(popoverSuperuser.style.backgroundColor.replace(/\s/g, '')).toBe('rgb(241,243,245)');
    expect(popoverSuperuser.style.color.replace(/\s/g, '')).toBe('rgb(71,85,105)');
    expect(popoverSuperuser.querySelector('svg')).not.toBeNull();
    expect(fullList.getByText('超级审计员').style.backgroundColor.replace(/\s/g, '')).toBe('rgb(241,243,245)');
    expect(fullList.getByText('超级审计员').querySelector('circle')).not.toBeNull();
    expect(fullList.getByText('超级管理员').querySelector('circle')).toBeNull();
    expect(fullList.getByText('模块审计员').className).not.toContain('color-mix');
    expect(screen.getAllByText('normal')[0].className).toContain('h-5');
    expect(fullList.getByText('模块审计员')).toBeTruthy();
    expect(screen.queryByText(/module_admin|module_auditor/)).toBeNull();
  });
});
