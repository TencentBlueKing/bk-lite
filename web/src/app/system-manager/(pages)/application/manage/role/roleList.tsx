import React from 'react';
import { Skeleton, Popconfirm } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import Icon from '@/components/icon';
import PermissionWrapper from "@/components/permission";
import { Role } from '@/app/system-manager/types/application';
import { isModuleBuiltinRole, moduleRoleLabel } from '@/app/system-manager/utils/moduleRoles';

type TranslateFunction = (key: string, fallback?: string, values?: { app: string }) => string;

interface RoleListProps {
  appName?: string;
  loadingRoles: boolean;
  roleList: Role[];
  selectedRole: Role | null;
  onSelectRole: (role: Role) => void;
  showRoleModal: (role: Role | null) => void;
  onCopyRole: (role: Role) => void;
  onDeleteRole: (role: Role) => void;
  t: TranslateFunction;
}

const RoleList: React.FC<RoleListProps> = ({
  appName,
  loadingRoles,
  roleList,
  selectedRole,
  onSelectRole,
  showRoleModal,
  onCopyRole,
  onDeleteRole,
  t
}) => {

  const renderRoleItem = (role: Role) => (
    <div
      key={role.id}
      className={`flex items-center rounded-md justify-between p-2 mb-2 hover:bg-[var(--color-fill-1)] group ${selectedRole?.id === role.id ? 'bg-[var(--color-fill-2)] text-[var(--color-primary)]' : ''}`}
    >
      <div className="cursor-pointer text-sm" onClick={() => onSelectRole(role)}>
        {moduleRoleLabel(role.name, t, appName)}
      </div>
      <div className="flex h-5 items-center gap-[5px] overflow-hidden text-base leading-none text-[var(--color-text-3)]">
        <PermissionWrapper requiredPermissions={['Add']} className="inline-flex">
          <span
            className="hidden h-4 w-4 items-center justify-center group-hover:inline cursor-pointer hover:text-[var(--color-text-active)]"
            onClick={() => onCopyRole(role)}
            aria-label={t('common.copy')}
          >
            <CopyOutlined className="text-xs" />
          </span>
        </PermissionWrapper>
        {!isModuleBuiltinRole(role.name) && (
          <>
            <PermissionWrapper requiredPermissions={['Edit']} className="inline-flex">
              <span
                className="hidden h-4 w-4 items-center justify-center group-hover:inline cursor-pointer hover:text-[var(--color-text-active)] [&_svg]:h-4 [&_svg]:w-4"
                onClick={() => showRoleModal(role)}
              >
                <Icon type="bianji" />
              </span>
            </PermissionWrapper>
            <PermissionWrapper requiredPermissions={['Delete']} className="inline-flex">
              <Popconfirm
                title={t('common.delConfirm')}
                okText={t('common.confirm')}
                cancelText={t('common.cancel')}
                onConfirm={() => onDeleteRole(role)}
              >
                <span className="hidden h-4 w-4 items-center justify-center group-hover:inline cursor-pointer hover:text-[var(--color-text-active)] [&_svg]:h-4 [&_svg]:w-4">
                  <Icon type="shanchu" />
                </span>
              </Popconfirm>
            </PermissionWrapper>
          </>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex h-full min-h-0 w-[200px] shrink-0 flex-col overflow-hidden border-r border-[var(--color-border-1)] p-4">
      <div className="flex shrink-0 items-center justify-between">
        <h2 className="font-semibold">{t('system.role.title')}</h2>
        <PermissionWrapper requiredPermissions={['Add']}>
          <button
            type="button"
            aria-label={t('common.new')}
            className="grid h-7 w-7 place-items-center rounded-md text-[var(--color-text-3)] hover:bg-[var(--color-fill-1)] hover:text-[var(--color-primary)]"
            onClick={() => showRoleModal(null)}
          >
            <Icon type="xinzeng" className="text-xl" aria-hidden="true" />
          </button>
        </PermissionWrapper>
      </div>
      <div className="mt-4 min-h-0 flex-1 overflow-y-auto">
        {loadingRoles ? (
          <Skeleton active paragraph={{ rows: 5 }} />
        ) : (
          roleList.map(renderRoleItem)
        )}
      </div>
    </div>
  );
};

export default RoleList;
