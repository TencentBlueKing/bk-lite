import React from 'react';
import { Skeleton, Popconfirm } from 'antd';
import Icon from '@/components/icon';
import PermissionWrapper from "@/components/permission";
import { Role } from '@/app/system-manager/types/application';
import { isModuleBuiltinRole, moduleRoleLabel } from '@/app/system-manager/utils/moduleRoles';

type TranslateFunction = (key: string, fallback?: string, values?: { app: string }) => string;

interface RoleListProps {
  loadingRoles: boolean;
  roleList: Role[];
  selectedRole: Role | null;
  onSelectRole: (role: Role) => void;
  showRoleModal: (role: Role | null) => void;
  onDeleteRole: (role: Role) => void;
  t: TranslateFunction;
}

const RoleList: React.FC<RoleListProps> = ({
  loadingRoles,
  roleList,
  selectedRole,
  onSelectRole,
  showRoleModal,
  onDeleteRole,
  t
}) => {

  const renderRoleItem = (role: Role) => (
    <div
      key={role.id}
      className={`flex cursor-pointer items-center justify-between rounded-md p-2 mb-2 hover:bg-[var(--color-fill-1)] group ${selectedRole?.id === role.id ? 'bg-[var(--color-fill-2)] text-[var(--color-primary)]' : ''}`}
      onClick={() => onSelectRole(role)}
    >
      <div className="min-w-0 flex-1 truncate text-sm">
        {moduleRoleLabel(role.name, t)}
      </div>
      <div
        className="flex h-5 shrink-0 items-center gap-[5px] overflow-hidden text-base leading-none text-[var(--color-text-3)]"
        onClick={(event) => event.stopPropagation()}
      >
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
    <div className="flex h-full min-h-0 w-[200px] shrink-0 flex-col overflow-hidden border-r border-[var(--color-border-1)] px-3 pb-3 pt-4">
      <div className="flex shrink-0 items-center justify-between">
        <h2 className="text-[14.5px] font-semibold leading-[22px]">{t('system.role.title')}</h2>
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
