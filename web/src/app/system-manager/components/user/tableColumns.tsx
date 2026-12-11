import React from 'react';
import { Button, Popconfirm, Popover, Tag } from 'antd';
import { ColumnsType } from 'antd/es/table';
import PermissionWrapper from '@/components/permission';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { Key } from 'react';
import type { ChangeUserStatusAction, UserDataType } from '@/app/system-manager/types/user';
import { getRandomColor } from '@/app/system-manager/utils';
import { isModuleBuiltinRole, moduleRoleLabel } from '@/app/system-manager/utils/moduleRoles';
import { canDirectlyDeleteUser } from '@/app/system-manager/utils/userDeleteGuards';

const VISIBLE_APP_ROLE_ROWS = 2;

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

const splitEncodedRole = (role: EncodedRole) => {
  const encoded = (typeof role === 'string' ? role : role.name || '').trim();
  const parts = encoded.split('@@');
  if (parts.length >= 2) {
    return {
      appKey: parts.slice(0, -1).join('@@'),
      roleName: parts[parts.length - 1],
    };
  }
  return { appKey: 'default', roleName: encoded };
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
    tags: (namesByApp.get(appKey) || []).map((name) => ({
      name,
      label: moduleRoleLabel(name, t),
      module: isModuleBuiltinRole(name),
    })),
  }));
};

function AppRoleTags({ tags, grow = false }: { tags: AppRoleTag[]; grow?: boolean }) {
  return (
    <span className={grow ? 'flex min-w-0 flex-1 flex-wrap items-center gap-1' : 'flex flex-wrap items-center gap-1'}>
      {tags.map((tag) => (
        tag.module ? (
          <span key={tag.name} className="text-xs leading-5 text-[var(--color-primary)]">{tag.label}</span>
        ) : (
          <Tag
            key={tag.name}
            className="m-0 border-0 bg-[var(--color-fill-2)] text-xs text-[var(--color-text-2)]"
          >
            {tag.label}
          </Tag>
        )
      ))}
    </span>
  );
}

function AppRoleLines({
  lines,
  expandLabel,
  fitContent = false,
}: {
  lines: AppRoleLine[];
  expandLabel?: string;
  fitContent?: boolean;
}) {
  const visible = expandLabel ? lines.slice(0, VISIBLE_APP_ROLE_ROWS) : lines;
  const showExpand = Boolean(expandLabel) && lines.length > VISIBLE_APP_ROLE_ROWS;
  return (
    <div className={fitContent ? 'flex w-max flex-col gap-1' : 'flex w-full flex-col gap-1'}>
      {visible.map((line, index) => (
        <div key={line.appKey} className={fitContent ? 'flex items-start gap-2' : 'flex w-full items-start gap-2'}>
          <span className="shrink-0 text-xs leading-5 text-[var(--color-text-1)]">{line.appLabel}</span>
          <AppRoleTags tags={line.tags} grow={!fitContent} />
          {showExpand && index === visible.length - 1 && (
            <Popover
              placement="bottomRight"
              trigger="click"
              arrow={false}
              autoAdjustOverflow={false}
              content={<AppRoleLines lines={lines} fitContent />}
            >
              <button
                type="button"
                className="ml-auto shrink-0 cursor-pointer border-0 bg-transparent p-0 text-xs leading-5 text-[var(--color-primary)]"
                onClick={(event) => event.stopPropagation()}
              >
                {expandLabel}
              </button>
            </Popover>
          )}
        </div>
      ))}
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
}: TableColumnsProps): ColumnsType<UserDataType> => {
  return [
    {
      title: t('system.user.table.username'),
      dataIndex: 'username',
      width: 200,
      fixed: 'left',
      render: (text: string, record: UserDataType) => {
        const color = getRandomColor();
        return (
          <div className="flex h-[17px] min-w-0 items-center">
            <span
              className="mr-1 flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-[10px] text-center leading-5 text-[var(--color-bg)]"
              style={{ backgroundColor: color }}
            >
              {text?.substring(0, 1)}
            </span>
            <div
              className="min-w-0 cursor-pointer truncate text-[var(--color-primary)]"
              role="button"
              tabIndex={0}
              onClick={() => onOpenDetail(record.key)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') onOpenDetail(record.key);
              }}
            >
              <EllipsisWithTooltip text={text} className="min-w-0 truncate" />
            </div>
          </div>
        );
      },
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
            dotColor = '#FF9C01';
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
      render: (_roles: UserDataType['roles'], record: UserDataType) => {
        const lines = collectAppRoleLines(
          record.roles,
          record.group_role_list,
          appDisplayNameMap,
          t,
        );
        if (lines.length === 0) return null;
        return (
          <AppRoleLines
            lines={lines}
            expandLabel={lines.length > VISIBLE_APP_ROLE_ROWS ? t('common.expand', '展开') : undefined}
          />
        );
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
