'use client';

import React, { useMemo, useState } from 'react';
import { Button, Checkbox, Empty, Input, Radio, Spin, Tooltip } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import CustomTable from '@/components/custom-table';
import PermissionWrapper from '@/components/permission';
import { useTranslation } from '@/utils/i18n';
import {
  extractTextFromTitle,
  filterTreeNode,
  resolveRoleTreeLabel,
} from '@/app/system-manager/utils/roleTreeUtils';
import type { UserKind } from '@/app/system-manager/hooks/useUserModalData';
import UserMergedMenusOverlay from './userMergedMenusOverlay';
import UserRoleCreateDrawer, {
  siblingRolesOf,
  type RoleCreateContext,
} from './userRoleCreateDrawer';
import UserRoleDetailPanel, { type SelectedUserRole } from './userRoleDetailPanel';
import {
  ROLE_MANAGE_PERMISSION_PATH,
  USER_ROLE_APP_COL_WIDTH,
  USER_ROLE_CREATE_COL_WIDTH,
  USER_ROLE_PILL_IDLE,
  USER_ROLE_PILL_INHERITED,
  USER_ROLE_PILL_PERSONAL,
  USER_ROLE_ROLES_COL_WIDTH,
  USER_ROLE_TABLE_BODY_HEIGHT,
} from './userDrawerVisual';

interface UserRolePermissionTabProps {
  userKind: UserKind;
  canEditPlatformIdentities: boolean;
  roleTreeData: TreeDataNode[];
  personalRoleIds: number[];
  organizationRoleIds: number[];
  organizationRoleSourceMap: Record<string, string>;
  roleLoading: boolean;
  onUserKindChange: (value: UserKind) => void;
  onRoleChange: (roleIds: React.Key[]) => void;
  onRefreshRoleTree?: () => Promise<void>;
}

const hasId = (ids: number[], target: React.Key) =>
  ids.some((id) => String(id) === String(target));

const UserRolePermissionTab: React.FC<UserRolePermissionTabProps> = ({
  userKind,
  canEditPlatformIdentities,
  roleTreeData,
  personalRoleIds,
  organizationRoleIds,
  organizationRoleSourceMap,
  roleLoading,
  onUserKindChange,
  onRoleChange,
  onRefreshRoleTree,
}) => {
  const { t } = useTranslation();
  const [search, setSearch] = useState('');
  const [overlayOpen, setOverlayOpen] = useState(false);
  const [selectedRole, setSelectedRole] = useState<SelectedUserRole | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [createContext, setCreateContext] = useState<RoleCreateContext | null>(null);
  const [roleMenusEpoch, setRoleMenusEpoch] = useState(0);

  const filteredTree = useMemo(() => {
    if (!search) {
      return roleTreeData;
    }
    return roleTreeData
      .map((node) => filterTreeNode(node, search, t))
      .filter(Boolean) as TreeDataNode[];
  }, [roleTreeData, search, t]);

  const mergedRoleIds = useMemo(
    () => [...new Set([...personalRoleIds, ...organizationRoleIds])],
    [organizationRoleIds, personalRoleIds],
  );

  const togglePersonal = (roleId: React.Key, checked: boolean) => {
    if (hasId(organizationRoleIds, roleId)) {
      return;
    }
    const next = checked
      ? [...personalRoleIds, Number(roleId)]
      : personalRoleIds.filter((id) => String(id) !== String(roleId));
    onRoleChange(next);
  };

  const openMergedOverlay = () => {
    setOverlayOpen(true);
  };

  const selectRole = (appNode: TreeDataNode, role: TreeDataNode) => {
    setSelectedRole({
      id: Number(role.key),
      name: extractTextFromTitle(resolveRoleTreeLabel(role, t)),
      roleKey: extractTextFromTitle(role.title),
      appKey: String(appNode.key),
      appLabel: extractTextFromTitle(resolveRoleTreeLabel(appNode, t)),
      inherited: hasId(organizationRoleIds, role.key),
    });
  };

  const openCreate = (
    appNode: TreeDataNode,
    options?: { templateRoleId?: number; mode?: 'create' | 'edit'; editingRoleId?: number },
  ) => {
    setCreateContext({
      appKey: String(appNode.key),
      appLabel: extractTextFromTitle(resolveRoleTreeLabel(appNode, t)),
      mode: options?.mode ?? 'create',
      editingRoleId: options?.editingRoleId,
      templateRoleId: options?.templateRoleId ?? options?.editingRoleId,
      siblingRoles: siblingRolesOf(appNode, t),
    });
    setCreateOpen(true);
  };

  const grantCreatedRole = async (roleId: number, roleName: string) => {
    await onRefreshRoleTree?.();
    if (!hasId(organizationRoleIds, roleId) && !hasId(personalRoleIds, roleId)) {
      onRoleChange([...personalRoleIds, roleId]);
    }
    if (createContext) {
      setSelectedRole({
        id: roleId,
        name: roleName,
        roleKey: roleName,
        appKey: createContext.appKey,
        appLabel: createContext.appLabel,
        inherited: false,
      });
    }
  };

  const viewMenusLink = (
    <Button
      type="link"
      className="h-auto shrink-0 p-0 text-[13px]"
      onClick={openMergedOverlay}
    >
      {t('system.user.form.viewSelectedRoleMenus')}
    </Button>
  );

  const clearSelectedLink = (
    <Button
      type="link"
      className="h-auto shrink-0 p-0 text-[13px]"
      disabled={personalRoleIds.length === 0}
      onClick={() => onRoleChange([])}
    >
      {t('system.user.form.clearSelectedRoles')}
    </Button>
  );

  return (
    <div className="flex flex-col gap-3">
      <div>
        <div className="mb-1 text-[13px] text-[var(--color-text-2)]">
          {t('system.user.form.accountIdentity')}
        </div>
        {canEditPlatformIdentities ? (
          <Radio.Group
            className="flex flex-wrap gap-x-6 gap-y-2"
            value={userKind}
            onChange={(event) => onUserKindChange(event.target.value)}
          >
            <Radio value="normal">{t('system.user.form.normalUser')}</Radio>
            <Radio value="superuser">{t('system.user.form.superuser')}</Radio>
            <Radio value="auditor">{t('system.user.form.auditor')}</Radio>
          </Radio.Group>
        ) : null}
      </div>

      {(userKind === 'superuser' || userKind === 'auditor') && (
        <p className="m-0 text-xs leading-5 text-[var(--color-text-3)]">
          {userKind === 'auditor' ? t('system.user.form.auditorTip') : t('system.user.form.superuserTip')}
        </p>
      )}

      {userKind === 'normal' ? (
        <Spin spinning={roleLoading}>
          <div className="mb-3 flex items-center gap-2">
            <Input
              className="w-60"
              prefix={<SearchOutlined />}
              placeholder={t('common.search')}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              allowClear
            />
            <span className="flex-1" />
            {viewMenusLink}
            {clearSelectedLink}
          </div>
          <div className="flex flex-col gap-5">
          {filteredTree.length === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <CustomTable
              size="small"
              pagination={false}
              autoScrollX={false}
              rowKey="key"
              scroll={{ y: USER_ROLE_TABLE_BODY_HEIGHT }}
              dataSource={filteredTree.map((appNode) => ({
                key: String(appNode.key),
                appNode,
              }))}
              columns={[
                {
                  title: t('system.permission.app'),
                  dataIndex: 'appNode',
                  width: USER_ROLE_APP_COL_WIDTH,
                  render: (appNode: TreeDataNode) => (
                    <span className="truncate text-[13px] text-[var(--color-text-1)]">
                      {resolveRoleTreeLabel(appNode, t)}
                    </span>
                  ),
                },
                {
                  title: t('system.user.form.role'),
                  key: 'roles',
                  width: USER_ROLE_ROLES_COL_WIDTH,
                  render: (_: unknown, record: { appNode: TreeDataNode }) => {
                    const roles = record.appNode.children || [];
                    if (roles.length === 0) {
                      return <span className="text-xs text-[var(--color-text-3)]">—</span>;
                    }
                    return (
                      <div className="flex flex-wrap gap-2">
                        {roles.map((role) => {
                          const inherited = hasId(organizationRoleIds, role.key);
                          const assigned = inherited || hasId(personalRoleIds, role.key);
                          const selected = selectedRole?.id === Number(role.key);
                          const source = organizationRoleSourceMap[String(role.key)];
                          const chipClass = inherited
                            ? USER_ROLE_PILL_INHERITED
                            : assigned
                              ? USER_ROLE_PILL_PERSONAL
                              : USER_ROLE_PILL_IDLE;
                          const label = resolveRoleTreeLabel(role, t);
                          const chip = (
                            <span
                              className={`${chipClass}${selected ? ' ring-1 ring-[var(--color-primary)]' : ''}`}
                              data-role-source={inherited ? 'inherited' : assigned ? 'personal' : 'idle'}
                              data-role-selected={selected ? 'true' : 'false'}
                            >
                              <Checkbox
                                className="translate-y-px"
                                checked={assigned}
                                disabled={inherited}
                                onChange={(event) => togglePersonal(role.key, event.target.checked)}
                              />
                              <button
                                type="button"
                                title={t('system.user.form.previewRolePermission')}
                                aria-label={t('system.user.form.previewRolePermission')}
                                className={`max-w-full cursor-pointer truncate border-0 bg-transparent p-0 text-left text-xs hover:underline ${inherited ? 'text-[var(--color-warning)]' : 'text-[var(--color-primary)]'}`}
                                onClick={() => selectRole(record.appNode, role)}
                              >
                                {label}
                              </button>
                            </span>
                          );
                          if (!inherited) {
                            return <span key={String(role.key)}>{chip}</span>;
                          }
                          return (
                            <Tooltip
                              key={String(role.key)}
                              title={t('system.user.detail.groupInheritFrom', undefined, { group: source || '' })}
                            >
                              {chip}
                            </Tooltip>
                          );
                        })}
                      </div>
                    );
                  },
                },
                {
                  title: t('common.new'),
                  key: 'create',
                  width: USER_ROLE_CREATE_COL_WIDTH,
                  render: (_: unknown, record: { appNode: TreeDataNode }) => (
                    <PermissionWrapper
                      requiredPermissions={['Add']}
                      permissionPath={ROLE_MANAGE_PERMISSION_PATH}
                    >
                      <Button
                        type="link"
                        size="small"
                        className="h-auto p-0"
                        data-testid="create-app-role"
                        onClick={() => openCreate(record.appNode)}
                      >
                        {t('common.new')}
                      </Button>
                    </PermissionWrapper>
                  ),
                },
              ] as ColumnsType<{ key: string; appNode: TreeDataNode }>}
            />
          )}
          {selectedRole ? (
            <UserRoleDetailPanel
              role={selectedRole}
              reloadToken={roleMenusEpoch}
              onEditThisRole={() => {
                const appNode = roleTreeData.find((node) => String(node.key) === selectedRole.appKey);
                if (appNode) {
                  openCreate(appNode, { mode: 'edit', editingRoleId: selectedRole.id });
                }
              }}
              onCreateFromTemplate={() => {
                const appNode = roleTreeData.find((node) => String(node.key) === selectedRole.appKey);
                if (appNode) {
                  openCreate(appNode, { templateRoleId: selectedRole.id });
                }
              }}
            />
          ) : null}
          </div>
        </Spin>
      ) : null}

      <UserMergedMenusOverlay
        open={overlayOpen}
        onClose={() => setOverlayOpen(false)}
        roleIds={mergedRoleIds}
        roleTreeData={roleTreeData}
        showHint
      />
      <UserRoleCreateDrawer
        open={createOpen}
        context={createContext}
        onClose={() => setCreateOpen(false)}
        onCreated={(roleId, roleName) => {
          void grantCreatedRole(roleId, roleName);
        }}
        onUpdated={(roleId, roleName) => {
          setRoleMenusEpoch((epoch) => epoch + 1);
          setSelectedRole((current) => (
            current && current.id === roleId ? { ...current, name: roleName } : current
          ));
          void onRefreshRoleTree?.();
        }}
      />
    </div>
  );
};

export default UserRolePermissionTab;
