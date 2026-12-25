import React, { Fragment } from 'react';
import { Button, Popconfirm, Popover } from 'antd';
import { ColumnType } from 'antd/es/table';
import PermissionWrapper from '@/components/permission';
import UserAvatar from '@/components/user-avatar';
import type { Key } from 'react';
import type { ChangeUserStatusAction, UserDataType } from '@/app/system-manager/types/user';
import { isModuleBuiltinRole, moduleRoleLabel } from '@/app/system-manager/utils/moduleRoles';
import { canDirectlyDeleteUser } from '@/app/system-manager/utils/userDeleteGuards';

const VISIBLE_APP_ROLE_ROWS = 2;
const APP_ADMIN_ROLE = 'admin';
const PLATFORM_AUDITOR_ROLE = 'auditor';

const platformIdentityLabel = (
  name: string,
  t: TableColumnsProps['t'],
) => {
  if (name === APP_ADMIN_ROLE) return t('system.user.form.superuser', '超级管理员');
  if (name === PLATFORM_AUDITOR_ROLE) return t('system.user.form.auditor', '超级审计员');
  return null;
};

const isPlatformIdentity = (name: string) => name === APP_ADMIN_ROLE || name === PLATFORM_AUDITOR_ROLE;

type EncodedRole = string | { name?: string };

interface AppRoleTag {
  name: string;
  label: string;
  module: boolean;
}

interface AppRoleLine {
  appKey: string;
  appLabel: string;
  tags: AppRoleTag[];
}

const UNSCOPED_APP_KEY = 'default';

const splitEncodedRole = (role: EncodedRole) => {
  const encoded = (typeof role === 'string' ? role : role.name || '').trim();
  const parts = encoded.split('@@');
  if (parts.length >= 2) {
    const appKey = parts.slice(0, -1).join('@@');
    return {
      appKey: appKey || UNSCOPED_APP_KEY,
      roleName: parts[parts.length - 1],
    };
  }
  return { appKey: UNSCOPED_APP_KEY, roleName: encoded };
};

const collectAppRoleLines = (
  roles: ReadonlyArray<EncodedRole> | undefined,
  groupRoles: readonly string[] | undefined,
  appDisplayNameMap: Map<string, string>,
  t: TableColumnsProps['t'],
): AppRoleLine[] => {
  const order: string[] = [];
  const namesByApp = new Map<string, string[]>();
  const push = (role: EncodedRole) => {
    const { appKey, roleName } = splitEncodedRole(role);
    if (!roleName) return;
    if (!namesByApp.has(appKey)) {
      namesByApp.set(appKey, []);
      order.push(appKey);
    }
    const names = namesByApp.get(appKey);
    if (!names || names.includes(roleName)) return;
    names.push(roleName);
  };
  (roles || []).forEach(push);
  (groupRoles || []).forEach(push);
  return order.map((appKey) => ({
    appKey,
    appLabel: appDisplayNameMap.get(appKey) || appKey,
    tags: (namesByApp.get(appKey) || [])
      .map((name) => ({
        name,
        label: (appKey === UNSCOPED_APP_KEY ? platformIdentityLabel(name, t) : null) || moduleRoleLabel(name, t),
        module: isModuleBuiltinRole(name),
      }))
      .sort((left, right) => {
        const rank = (tag: AppRoleTag) => (isPlatformIdentity(tag.name) ? 0 : tag.module ? 1 : 2);
        return rank(left) - rank(right);
      }),
  }));
};

const APP_NAME_CLASS = 'text-xs leading-5 text-[var(--color-text-1)]';
const ROLE_CHIP_CLASS = 'inline-flex h-5 items-center rounded bg-[var(--color-fill-2)] px-1.5 text-xs leading-5 text-[var(--color-text-2)]';
const SUPERUSER_CHIP_CLASS = 'inline-flex h-5 items-center gap-1 rounded px-1.5 text-xs font-medium leading-5';
const SUPERUSER_CHIP_STYLE = { backgroundColor: 'var(--color-fill-2)', color: 'var(--color-text-2)' };
const POPOVER_NAME_CLASS = 'text-xs leading-[22px] text-[var(--color-text-1)]';
const POPOVER_CHIP_CLASS = 'inline-flex h-[22px] items-center rounded bg-[var(--color-fill-2)] px-1.5 text-xs leading-[22px] text-[var(--color-text-2)]';
const POPOVER_SUPERUSER_CLASS = 'inline-flex h-[22px] items-center gap-1 rounded px-1.5 text-xs font-medium leading-[22px]';

function ShieldCheckIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-3 w-3 shrink-0"
      aria-hidden
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}

function EyeIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      className="h-3 w-3 shrink-0"
      aria-hidden
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}

function AppRoleLines({
  lines,
  t,
  fitContent = false,
}: {
  lines: AppRoleLine[];
  t: TableColumnsProps['t'];
  fitContent?: boolean;
}) {
  const hiddenCount = Math.max(0, lines.length - VISIBLE_APP_ROLE_ROWS);
  const showExpand = !fitContent && hiddenCount > 0;
  const visible = showExpand ? lines.slice(0, VISIBLE_APP_ROLE_ROWS) : lines;
  return (
    <div
      className="w-max"
      style={{
        display: 'inline-grid',
        gridTemplateColumns: 'max-content max-content',
        columnGap: 16,
        rowGap: 4,
        alignItems: 'center',
        whiteSpace: 'nowrap',
      }}
    >
      {visible.map((line, index) => {
        const expand = showExpand && index === visible.length - 1 ? (
          <Popover
            placement="bottomRight"
            trigger="hover"
            arrow={false}
            autoAdjustOverflow
            getPopupContainer={() => document.body}
            content={<AppRoleLines lines={lines} t={t} fitContent />}
          >
            <button
              type="button"
              className="ml-1 cursor-pointer border-0 bg-transparent p-0 text-xs leading-5 text-[var(--color-primary)]"
              onClick={(event) => event.stopPropagation()}
            >
              {t('common.expand', '展开')}
            </button>
          </Popover>
        ) : null;
        const unscoped = line.appKey === UNSCOPED_APP_KEY;
        const platformTags = unscoped ? line.tags.filter((tag) => isPlatformIdentity(tag.name)) : [];
        const roleTags = platformTags.length > 0
          ? line.tags.filter((tag) => !isPlatformIdentity(tag.name))
          : line.tags;
        const chipClass = fitContent ? POPOVER_CHIP_CLASS : ROLE_CHIP_CLASS;
        const superuserClass = fitContent ? POPOVER_SUPERUSER_CLASS : SUPERUSER_CHIP_CLASS;
        const identityLabel = (tag: AppRoleTag) => (
          <span key={tag.name} className={superuserClass} style={SUPERUSER_CHIP_STYLE}>
            {tag.name === APP_ADMIN_ROLE ? <ShieldCheckIcon /> : <EyeIcon />}
            {tag.label}
          </span>
        );
        const tags = (
          <span className="flex items-center gap-1">
            {roleTags.map((tag) => (
              <span key={tag.name} className={chipClass}>{tag.label}</span>
            ))}
            {expand}
          </span>
        );
        const platformLabel = platformTags.length === 1 ? (
          identityLabel(platformTags[0])
        ) : platformTags.length > 1 ? (
          <span className="flex items-center gap-1">
            {platformTags.map((tag) => identityLabel(tag))}
          </span>
        ) : null;
        return (
          <Fragment key={line.appKey}>
            {platformLabel || (unscoped ? tags : (
              <span className={fitContent ? POPOVER_NAME_CLASS : APP_NAME_CLASS}>{line.appLabel}</span>
            ))}
            {platformLabel || !unscoped ? tags : <span />}
          </Fragment>
        );
      })}
    </div>
  );
}

interface TableColumnsProps {
  t: (key: string, fallback?: string, values?: { app: string }) => string;
  appDisplayNameMap: Map<string, string>;
  onOpenDetail: (userId: Key) => void;
  onEditUser: (userId: Key) => void;
  onOpenPasswordModal: (userId: Key) => void;
  onDeleteUser: (userId: Key) => void;
  onChangeUserStatus: (userId: Key, action: ChangeUserStatusAction) => void;
  otpEnabled?: boolean;
  convertToLocalizedTime: (isoString: string, format?: string) => string;
}

export const createUserTableColumns = ({
  t,
  appDisplayNameMap,
  onOpenDetail,
  onEditUser,
  onOpenPasswordModal,
  onDeleteUser,
  onChangeUserStatus,
  otpEnabled = false,
  convertToLocalizedTime,
}: TableColumnsProps): Array<ColumnType<UserDataType> & { lockWidth?: boolean }> => {
  return [
    {
      title: t('system.user.table.username'),
      dataIndex: 'username',
      width: 200,
      fixed: 'left',
      render: (text: string, record: UserDataType) => (
        <UserAvatar
          userId={record.id || record.key}
          userName={text}
          avatarUrl={record.avatar_url}
          onNameClick={() => onOpenDetail(record.key)}
        />
      ),
    },
    {
      title: t('system.user.table.lastName'),
      dataIndex: 'name',
      width: 120,
    },
    {
      title: t('system.user.table.status') || 'Status',
      dataIndex: 'status',
      width: 90,
      render: (status?: UserDataType['status']) => {
        let dotColor = 'var(--color-text-4)';
        let text: string = status || '-';

        switch (status) {
          case 'normal':
            dotColor = 'var(--color-success)';
            text = t('system.user.status.normal') || 'Normal';
            break;
          case 'disabled':
            dotColor = 'var(--color-text-4)';
            text = t('system.user.status.disabled') || 'Disabled';
            break;
          case 'locked':
            dotColor = 'var(--color-fail)';
            text = t('system.user.status.locked') || 'Locked';
            break;
          case 'password_expired':
            dotColor = 'var(--color-warning)';
            text = t('system.user.status.password_expired') || 'Password Expired';
            break;
        }

        return (
          <div className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full flex-shrink-0 relative top-[0.5px]" style={{ backgroundColor: dotColor }}></span>
            <span className="text-[13px] leading-none" style={{ color: 'var(--color-text-2)' }}>{text}</span>
          </div>
        );
      },
    },
    {
      title: t('system.user.form.employmentStatus'),
      dataIndex: 'employment_status',
      width: 130,
      render: (value?: string) => {
        if (value === 'employed') return t('system.user.form.employmentEmployed');
        if (value === 'resigned') return t('system.user.form.employmentResigned');
        return t('system.user.form.employmentUnspecified');
      },
    },
    {
      title: t('system.user.table.email'),
      dataIndex: 'email',
      width: 200,
    },
    {
      title: t('system.user.table.phone'),
      dataIndex: 'phone',
      width: 130,
    },
    {
      title: t('system.user.table.lastLogin'),
      dataIndex: 'last_login',
      width: 170,
      render: (text: string) => text ? convertToLocalizedTime(text) : '-'
    },
    {
      title: t('system.user.table.role'),
      dataIndex: 'roles',
      width: 300,
      lockWidth: true,
      render: (_roles: UserDataType['roles'], record: UserDataType) => {
        const lines = collectAppRoleLines(
          record.roles,
          record.group_role_list,
          appDisplayNameMap,
          t,
        );
        if (lines.length === 0) return null;
        return <AppRoleLines lines={lines} t={t} />;
      },
    },
    {
      title: t('common.actions'),
      dataIndex: 'key',
      width: 240,
      fixed: 'right',
      render: (key: Key, record: UserDataType) => {
        const { status } = record;
        return (
          <div className="flex flex-wrap items-center gap-2">
            <PermissionWrapper requiredPermissions={['Edit User']}>
              <Button type="link" className="p-0" onClick={() => onEditUser(key)}>
                {t('common.edit')}
              </Button>
            </PermissionWrapper>
            <PermissionWrapper requiredPermissions={['Edit User']}>
              <Button type="link" className="p-0" onClick={() => onOpenPasswordModal(key)}>
                {t('system.common.password')}
              </Button>
            </PermissionWrapper>
            {status === 'locked' && (
              <PermissionWrapper requiredPermissions={['Edit User']}>
                <Popconfirm
                  title={t('system.user.status.unlockConfirm')}
                  okText={t('common.confirm')}
                  cancelText={t('common.cancel')}
                  onConfirm={() => onChangeUserStatus(key, 'unlock')}
                >
                  <Button type="link" className="p-0">{t('system.user.status.unlock') || 'Unlock'}</Button>
                </Popconfirm>
              </PermissionWrapper>
            )}
            {status === 'disabled' ? (
              <PermissionWrapper requiredPermissions={['Edit User']}>
                <Popconfirm
                  title={t('system.user.status.enableConfirm')}
                  okText={t('common.confirm')}
                  cancelText={t('common.cancel')}
                  onConfirm={() => onChangeUserStatus(key, 'enable')}
                >
                  <Button type="link" className="p-0">{t('common.enable') || 'Enable'}</Button>
                </Popconfirm>
              </PermissionWrapper>
            ) : (
              <PermissionWrapper requiredPermissions={['Edit User']}>
                <Popconfirm
                  title={t('system.user.status.disableConfirm')}
                  okText={t('common.confirm')}
                  cancelText={t('common.cancel')}
                  onConfirm={() => onChangeUserStatus(key, 'disable')}
                >
                  <Button type="link" className="p-0">{t('common.disable') || 'Disable'}</Button>
                </Popconfirm>
              </PermissionWrapper>
            )}
            {otpEnabled && record.has_otp && (
              <PermissionWrapper requiredPermissions={['Edit User']}>
                <Popconfirm title={t('system.user.status.unbindOtpConfirm')} okText={t('common.confirm')} cancelText={t('common.cancel')} onConfirm={() => onChangeUserStatus(key, 'unbind_otp')}>
                  <Button type="link" className="p-0">{t('system.user.status.unbindOtp')}</Button>
                </Popconfirm>
              </PermissionWrapper>
            )}
            <PermissionWrapper requiredPermissions={['Delete User']}>
              <Popconfirm
                title={t('common.delConfirm')}
                okText={t('common.confirm')}
                cancelText={t('common.cancel')}
                disabled={!canDirectlyDeleteUser(record)}
                onConfirm={() => onDeleteUser(key)}
              >
                <Button type="link" className="p-0" disabled={!canDirectlyDeleteUser(record)}>
                  {t('common.delete')}
                </Button>
              </Popconfirm>
            </PermissionWrapper>
          </div>
        );
      },
    },
  ];
};
