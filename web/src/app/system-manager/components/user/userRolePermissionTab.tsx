'use client';

import React, { useMemo, useState } from 'react';
import { Button, Checkbox, Empty, Input, Radio, Spin, Tooltip } from 'antd';
import { EyeOutlined, PlusOutlined, SearchOutlined } from '@ant-design/icons';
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
  USER_ROLE_PILL_IDLE,
  USER_ROLE_PILL_INHERITED,
  USER_ROLE_PILL_PERSONAL,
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
  const [keyword, setKeyword] = useState('');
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
    setSelectedRole(null);
    setOverlayOpen(true);
  };

  const showRole = (appNode: TreeDataNode, role: TreeDataNode) => {
    setOverlayOpen(false);
    setSelectedRole({
      id: Number(role.key),
      name: extractTextFromTitle(resolveRoleTreeLabel(role, t)),
      roleKey: extractTextFromTitle(role.title),
      appKey: String(appNode.key),
      appLabel: extractTextFromTitle(resolveRoleTreeLabel(appNode, t)),
      inherited: hasId(organizationRoleIds, role.key),
    });
  };

  const activateRole = (appNode: TreeDataNode, role: TreeDataNode) => {
    if (!hasId(organizationRoleIds, role.key) && !hasId(personalRoleIds, role.key)) {
      togglePersonal(role.key, true);
    }
    showRole(appNode, role);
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
    <Tooltip title={t('system.user.form.viewSelectedRoleMenus')}>
      <Button
        type="link"
        className="ml-3 h-auto shrink-0 p-0"
        icon={<EyeOutlined />}
        onClick={openMergedOverlay}
      >
        {t('system.user.form.previewSelectedRolePermissions')}
      </Button>
    </Tooltip>
  );

  const clearSelectedLink = (
    <Button
      type="link"
      className="h-auto shrink-0 p-0"
      disabled={personalRoleIds.length === 0}
      onClick={() => onRoleChange([])}
    >
      {t('system.user.form.clearSelectedRoles')}
    </Button>
  );

  const fieldLabelClass = 'mb-2 text-sm leading-[22px] text-[var(--color-text-2)]';

  return (
    <div className="flex flex-col">
      {canEditPlatformIdentities ? (
        <div className={userKind === 'normal' ? 'mb-6' : undefined}>
          <div className={fieldLabelClass}>
            {t('system.user.form.accountIdentity')}
          </div>
          <Radio.Group
            value={userKind}
            onChange={(event) => onUserKindChange(event.target.value)}
          >
            <Radio value="normal">{t('system.user.form.normalUser')}</Radio>
            <Radio value="superuser">{t('system.user.form.superuser')}</Radio>
            <Radio value="auditor">{t('system.user.form.auditor')}</Radio>
          </Radio.Group>
          {(userKind === 'superuser' || userKind === 'auditor') && (
            <p className="mb-0 mt-2 text-xs leading-5 text-[var(--color-text-3)]">
              {userKind === 'auditor' ? t('system.user.form.auditorTip') : t('system.user.form.superuserTip')}
            </p>
          )}
        </div>
      ) : null}

      {userKind === 'normal' ? (
        <Spin spinning={roleLoading}>
          <div className="mb-3 flex items-center">
            <Input
              className="w-60"
              prefix={<SearchOutlined />}
              placeholder={t('common.search')}
              value={keyword}
              allowClear
              onChange={(event) => {
                const next = event.target.value;
                setKeyword(next);
                if (!next) {
                  setSearch('');
                }
              }}
              onPressEnter={() => setSearch(keyword.trim())}
            />
            {viewMenusLink}
            <span className="ml-auto text-xs text-[var(--color-text-3)]">
              {t('system.user.form.selectedRoleCount', undefined, { count: String(mergedRoleIds.length) })}
            </span>
            <span className="mx-3 h-3 w-px bg-[var(--color-border-2)]" aria-hidden />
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
              className="[&_.ant-table-thead>tr>th]:!bg-[var(--ant-table-header-bg,#fafafa)] [&_.ant-table-thead>tr>th]:!font-semibold [&_.ant-table-thead>tr>th]:!text-[var(--ant-table-header-color,var(--color-text-1))]"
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
                  lockWidth: true,
                  render: (appNode: TreeDataNode) => (
                    <span className="truncate text-[13px] text-[var(--color-text-1)]">
                      {resolveRoleTreeLabel(appNode, t)}
                    </span>
                  ),
                },
                {
                  title: t('system.user.form.role'),
                  key: 'roles',
                  render: (_: unknown, record: { appNode: TreeDataNode }) => {
                    const roles = record.appNode.children || [];
                    return (
                      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2.5">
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
                          const labelText = extractTextFromTitle(label);
                          const chip = (
                            <span
                              className={chipClass}
                              data-role-source={inherited ? 'inherited' : assigned ? 'personal' : 'idle'}
                              data-role-selected={selected ? 'true' : 'false'}
                            >
                              <Checkbox
                                className="shrink-0 translate-y-px"
                                checked={assigned}
                                disabled={inherited}
                                onChange={(event) => {
                                  const checked = event.target.checked;
                                  togglePersonal(role.key, checked);
                                  if (checked) {
                                    showRole(record.appNode, role);
                                    return;
                                  }
                                  if (selectedRole?.id === Number(role.key)) {
                                    setSelectedRole(null);
                                  }
                                }}
                              />
                              <button
                                type="button"
                                title={labelText || t('system.user.form.previewRolePermission')}
                                aria-label={t('system.user.form.previewRolePermission')}
                                className={`cursor-pointer border-0 bg-transparent p-0 text-left text-[13px] leading-5 hover:text-[var(--color-primary)] ${selected ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-1)]'}`}
                                onClick={() => activateRole(record.appNode, role)}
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
                        <PermissionWrapper
                          requiredPermissions={['Add']}
                          permissionPath={ROLE_MANAGE_PERMISSION_PATH}
                        >
                          <Button
                            type="text"
                            size="small"
                            className="inline-flex h-6 w-6 items-center justify-center rounded p-0 !text-[var(--color-text-1)] hover:!bg-[var(--color-fill-2)]"
                            icon={<PlusOutlined className="text-base" />}
                            aria-label={t('system.user.form.createRole')}
                            data-testid="create-app-role"
                            onClick={() => openCreate(record.appNode)}
                          />
                        </PermissionWrapper>
                      </div>
                    );
                  },
                },
              ] as ColumnsType<{ key: string; appNode: TreeDataNode }>}
            />
          )}
          {selectedRole ? (
            <UserRoleDetailPanel
              role={selectedRole}
              reloadToken={roleMenusEpoch}
              onClose={() => setSelectedRole(null)}
              onEditThisRole={() => {
                const appNode = roleTreeData.find((node) => String(node.key) === selectedRole.appKey);
                if (appNode) {
                  openCreate(appNode, { mode: 'edit', editingRoleId: selectedRole.id });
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
