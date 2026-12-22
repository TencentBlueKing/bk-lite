"use client";
import React, { useState, useCallback, useMemo, useEffect, useRef } from 'react';
import { Button, Dropdown, Form, Input, Select, Tabs } from 'antd';
import { DownOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useSearchParams } from 'next/navigation';
import { useScreenAwareRouter } from '@/console-layout';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';
import {
  registerRolePermissionRevert,
  revertRolePermissionEditIfDirty,
  setRolePermissionEditDirty,
} from '@/app/system-manager/utils/rolePermissionEditDirty';
import { useUserInfoContext } from '@/context/userInfo';
import { useMenus } from '@/context/menus';
import { localizePermissionMenus } from '@/app/system-manager/utils/permissionMenuTitles';
import { useRoleApi } from '@/app/system-manager/api/application';
import {
  allCheckedKeys,
  copiedRoleCheckedKeys,
  roleHasImplicitAllMenus,
  viewOnlyCheckedKeys,
} from '@/app/system-manager/utils/roleMenuCheckedKeys';
import OperateModal from '@/components/operate-modal';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import PermissionWrapper from "@/components/permission";
import PermissionTable from './permissionTable';
import RoleList from './roleList';
import UserTab from './UserTab';
import OrganizationTab from './OrganizationTab';
import type { Role } from '@/app/system-manager/types/application';
import { MODULE_AUDITOR_ROLE } from '@/utils/moduleAccess';
import {
  isModuleBuiltinRole,
  moduleRoleDescription,
  moduleRoleLabel,
} from '@/app/system-manager/utils/moduleRoles';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import {
  useRoleList,
  useUserTab,
  usePermissionTab,
  useOrganizationTab,
  useRoleModal,
  roleDetailTabKeys,
  type RoleDetailTabKey,
} from '@/app/system-manager/hooks/useRolePageData';

const { TabPane } = Tabs;

const RoleManagement: React.FC = () => {
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const guardUnsaved = useUnsavedConfirm();
  const searchParams = useSearchParams();
  const clientId = searchParams?.get('clientId') || '';
  const { configMenus } = useMenus();
  const { isSuperUser } = useUserInfoContext();

  const [roleForm] = Form.useForm();
  const [activeTab, setActiveTab] = useState<RoleDetailTabKey>('permissions');
  const [addUserModalOpen, setAddUserModalOpen] = useState(false);
  const [addGroupModalOpen, setAddGroupModalOpen] = useState(false);
  const [userModalLoading, setUserModalLoading] = useState(false);
  const [groupModalLoading, setGroupModalLoading] = useState(false);

  const {
    roleList,
    selectedRole,
    setSelectedRole,
    loadingRoles,
    menuData,
    handleAddRole,
    handleUpdateRole,
    handleCopyRole,
    handleDeleteRole
  } = useRoleList({ clientId, t });

  const appName = resolveAppDisplayName(
    { name: clientId, is_build_in: true },
    t,
  );
  const moduleRoleSummary = isModuleBuiltinRole(selectedRole?.name)
    ? moduleRoleDescription(selectedRole?.name, appName, t)
    : '';
  const roleHeading = moduleRoleLabel(selectedRole?.name, t);
  const roleDescription = (moduleRoleSummary || selectedRole?.description || '').trim();

  const localizedMenuData = useMemo(
    () => localizePermissionMenus(menuData, configMenus, clientId),
    [menuData, configMenus, clientId],
  );

  const userTab = useUserTab({ selectedRole, t });
  const permissionTab = usePermissionTab({ selectedRole, t });
  const organizationTab = useOrganizationTab({ selectedRole, t });
  const { getRoleMenus } = useRoleApi();
  const [copyingMenus, setCopyingMenus] = useState(false);
  const [copyOpen, setCopyOpen] = useState(false);
  const [copyRoleId, setCopyRoleId] = useState<number | null>(null);
  const copySeqRef = useRef(0);
  const seenRoleIdRef = useRef<number | undefined>(undefined);
  const selectedRoleIdRef = useRef(selectedRole?.id);
  selectedRoleIdRef.current = selectedRole?.id;
  const copySources = roleList.filter((role) => role.id !== selectedRole?.id);

  const copyMenusFrom = async (roleId: number) => {
    const seq = copySeqRef.current + 1;
    copySeqRef.current = seq;
    const targetRoleId = selectedRoleIdRef.current;
    const source = roleList.find((role) => role.id === roleId);
    setCopyingMenus(true);
    try {
      const stored = await getRoleMenus({ params: { role_id: roleId } });
      if (seq !== copySeqRef.current || selectedRoleIdRef.current !== targetRoleId) {
        return;
      }
      permissionTab.setPermissionsCheckedKeys(copiedRoleCheckedKeys(
        moduleRoleLabel(source?.name, t),
        menuData,
        Array.isArray(stored) ? stored.map(String) : [],
      ));
    } catch {
      if (seq !== copySeqRef.current || selectedRoleIdRef.current !== targetRoleId) {
        return;
      }
      permissionTab.setPermissionsCheckedKeys({});
    } finally {
      if (seq === copySeqRef.current) {
        setCopyingMenus(false);
      }
    }
  };

  const {
    roleModalOpen,
    setRoleModalOpen,
    isEditingRole,
    modalLoading,
    showRoleModal,
    handleRoleModalSubmit
  } = useRoleModal({ roleForm, handleAddRole, handleUpdateRole, handleCopyRole });

  const loadTabForRole = useCallback((role: Role, key: RoleDetailTabKey) => {
    if (key === 'users') {
      userTab.fetchUsersByRole(role, 1, userTab.pageSize);
    } else if (key === 'permissions') {
      if (!roleHasImplicitAllMenus(role.name)) {
        permissionTab.fetchRolePermissions(role);
      }
    } else {
      organizationTab.fetchRoleGroups(role, 1, organizationTab.groupPageSize);
    }
  }, [userTab, permissionTab, organizationTab]);

  const handleTabChange = useCallback((key: string) => {
    const nextTab = key as RoleDetailTabKey;
    if (nextTab === activeTab) {
      return;
    }
    const leavePermissions = activeTab === 'permissions' && nextTab !== 'permissions';
    const apply = () => setActiveTab(nextTab);
    if (!leavePermissions) {
      apply();
      return;
    }
    guardUnsaved(permissionTab.permissionsDirty, () => {
      permissionTab.revertPermissionsCheckedKeys();
      apply();
    });
  }, [activeTab, guardUnsaved, permissionTab.permissionsDirty, permissionTab.revertPermissionsCheckedKeys]);

  const onSelectRole = useCallback((role: Role) => {
    if (role.id === selectedRole?.id) {
      return;
    }
    guardUnsaved(permissionTab.permissionsDirty, () => {
      permissionTab.revertPermissionsCheckedKeys();
      setSelectedRole(role);
    });
  }, [guardUnsaved, permissionTab.permissionsDirty, permissionTab.revertPermissionsCheckedKeys, selectedRole?.id, setSelectedRole]);

  useEffect(() => {
    if (!selectedRole) return;
    const keys = roleDetailTabKeys(selectedRole.name);
    const switched = seenRoleIdRef.current !== selectedRole.id;
    seenRoleIdRef.current = selectedRole.id;
    const tab = switched && keys.includes('permissions')
      ? 'permissions'
      : (keys.includes(activeTab) ? activeTab : keys[0]);
    if (tab !== activeTab) {
      setActiveTab(tab);
      return;
    }
    if (tab === 'permissions' && roleHasImplicitAllMenus(selectedRole.name)) {
      return;
    }
    loadTabForRole(selectedRole, tab);
    // Fetch follows the selected role and remaining tab, not the hook object identities.
  }, [selectedRole, activeTab]);

  useEffect(() => {
    if (!selectedRole || activeTab !== 'permissions' || !roleHasImplicitAllMenus(selectedRole.name)) {
      return;
    }
    permissionTab.acceptPermissionsCheckedKeys(
      selectedRole.name === MODULE_AUDITOR_ROLE
        ? viewOnlyCheckedKeys(menuData)
        : allCheckedKeys(menuData),
    );
  }, [activeTab, menuData, selectedRole]);

  useEffect(() => {
    registerRolePermissionRevert(permissionTab.revertPermissionsCheckedKeys);
    setRolePermissionEditDirty(permissionTab.permissionsDirty);
    return () => {
      registerRolePermissionRevert(null);
      setRolePermissionEditDirty(false);
    };
  }, [permissionTab.permissionsDirty, permissionTab.revertPermissionsCheckedKeys]);

  useEffect(() => {
    if (!permissionTab.permissionsDirty) {
      return;
    }
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    const guardLinkClick = (event: MouseEvent) => {
      if (
        event.defaultPrevented
        || event.button !== 0
        || event.metaKey
        || event.ctrlKey
        || event.shiftKey
        || event.altKey
      ) {
        return;
      }
      const anchor = (event.target as HTMLElement | null)?.closest('a');
      if (!anchor || anchor.target === '_blank') {
        return;
      }
      const href = anchor.getAttribute('href');
      if (!href || href.startsWith('#')) {
        return;
      }
      const next = new URL(anchor.href, window.location.href);
      const current = new URL(window.location.href);
      if (next.origin !== current.origin) {
        return;
      }
      if (next.pathname === current.pathname && next.search === current.search) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      guardUnsaved(true, () => {
        revertRolePermissionEditIfDirty();
        router.push(`${next.pathname}${next.search}${next.hash}`);
      });
    };
    window.addEventListener('beforeunload', warnBeforeUnload);
    document.addEventListener('click', guardLinkClick, true);
    return () => {
      window.removeEventListener('beforeunload', warnBeforeUnload);
      document.removeEventListener('click', guardLinkClick, true);
    };
  }, [guardUnsaved, permissionTab.permissionsDirty, router]);

  const handleAddUserWrapper = useCallback(async (userIds: number[]) => {
    setUserModalLoading(true);
    try {
      await userTab.handleAddUser(userIds);
    } finally {
      setUserModalLoading(false);
    }
  }, [userTab]);

  const handleAddGroupsWrapper = useCallback(async (groupIds: number[]) => {
    setGroupModalLoading(true);
    try {
      await organizationTab.handleAddGroups(groupIds);
    } finally {
      setGroupModalLoading(false);
    }
  }, [organizationTab]);

  const permissionActions = roleHasImplicitAllMenus(selectedRole?.name) ? null : (
    <div className="flex shrink-0 items-center gap-4">
      <Button
        type="link"
        size="small"
        className="h-auto p-0"
        loading={copyingMenus}
        disabled={copySources.length === 0}
        onClick={() => {
          setCopyRoleId(null);
          setCopyOpen(true);
        }}
      >
        {t('system.user.form.copyExistingRoleMenus')}
      </Button>
      <Dropdown
        trigger={['click']}
        menu={{
          items: [
            { key: 'view', label: t('system.user.form.selectAllView') },
            { key: 'all', label: t('common.selectAll') },
            { key: 'clear', label: t('common.clear') },
          ],
          onClick: ({ key }) => {
            if (key === 'view') {
              permissionTab.setPermissionsCheckedKeys(viewOnlyCheckedKeys(menuData));
              return;
            }
            if (key === 'all') {
              permissionTab.setPermissionsCheckedKeys(allCheckedKeys(menuData));
              return;
            }
            permissionTab.setPermissionsCheckedKeys({});
          },
        }}
      >
        <Button type="link" size="small" className="!inline-flex !w-fit !flex-none h-auto items-center gap-1 p-0 [&>span]:!w-auto [&>span]:!flex-none">
          {t('system.user.form.menuQuickActions')}
          <DownOutlined className="text-[10px]" />
        </Button>
      </Dropdown>
      <PermissionWrapper requiredPermissions={['Edit Permission']}>
        <Button
          type="primary"
          loading={permissionTab.loading}
          onClick={permissionTab.handleConfirmPermissions}
        >
          {t('common.confirm')}
        </Button>
      </PermissionWrapper>
    </div>
  );

  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden">
      <div className="flex min-h-0 w-full flex-1 overflow-hidden rounded-md bg-[var(--color-bg)]">
        <RoleList
          loadingRoles={loadingRoles}
          roleList={roleList}
          selectedRole={selectedRole}
          onSelectRole={onSelectRole}
          showRoleModal={showRoleModal}
          onDeleteRole={handleDeleteRole}
          t={t}
        />
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden p-4">
          {selectedRole && roleDescription ? (
            <div className="mb-2 shrink-0">
              <h2 className="m-0 truncate text-base font-semibold leading-tight text-[var(--color-text-1)]">
                {roleHeading}
              </h2>
              <EllipsisWithTooltip
                className="mt-1 line-clamp-2 text-xs leading-snug text-[var(--color-text-3)]"
                text={roleDescription}
              />
            </div>
          ) : null}
          <Tabs
            className="flex min-h-0 flex-1 flex-col [&>.ant-tabs-nav]:mb-3 [&>.ant-tabs-content-holder]:min-h-0 [&>.ant-tabs-content-holder]:flex-1 [&>.ant-tabs-content-holder]:overflow-hidden [&_.ant-tabs-content]:h-full [&_.ant-tabs-tabpane]:m-0 [&_.ant-tabs-tabpane]:h-full [&_.ant-tabs-tabpane]:min-h-0 [&_.ant-tabs-tabpane]:overflow-hidden"
            defaultActiveKey="permissions"
            activeKey={activeTab}
            onChange={handleTabChange}
          >
            {roleDetailTabKeys(selectedRole?.name).map((key) => {
              if (key === 'permissions') {
                return (
                  <TabPane tab={t('system.role.permissions')} key="permissions">
                    <div className="flex h-full min-h-0 flex-col">
                      {permissionActions ? (
                        <div className="mb-3 flex shrink-0 justify-end">
                          {permissionActions}
                        </div>
                      ) : null}
                      <PermissionTable
                        t={t}
                        readOnly={roleHasImplicitAllMenus(selectedRole?.name)}
                        loading={permissionTab.loading}
                        menuData={localizedMenuData}
                        permissionsCheckedKeys={
                          permissionTab.permissionsCheckedKeys
                        }
                        setPermissionsCheckedKeys={
                          permissionTab.setPermissionsCheckedKeys
                        }
                      />
                    </div>
                  </TabPane>
                );
              }
              if (key === 'users') {
                return (
                  <TabPane tab={t('system.role.users')} key="users">
                    <UserTab
                      tableData={userTab.tableData}
                      loading={userTab.loading}
                      currentPage={userTab.currentPage}
                      pageSize={userTab.pageSize}
                      total={userTab.total}
                      selectedUserKeys={userTab.selectedUserKeys}
                      setSelectedUserKeys={userTab.setSelectedUserKeys}
                      allUserList={userTab.allUserList}
                      allUserLoading={userTab.allUserLoading}
                      deleteLoading={userTab.deleteLoading}
                      addUserModalOpen={addUserModalOpen}
                      setAddUserModalOpen={setAddUserModalOpen}
                      modalLoading={userModalLoading}
                      t={t}
                      onSearch={userTab.handleUserSearch}
                      onTableChange={userTab.handleTableChange}
                      onAddUser={handleAddUserWrapper}
                      onDeleteUser={userTab.handleDeleteUser}
                      onBatchDelete={userTab.handleBatchDeleteUsers}
                      onFetchAllUsers={userTab.fetchAllUsers}
                      hidePlatformIdentities={isModuleBuiltinRole(selectedRole?.name)}
                      canManageUsers={!isModuleBuiltinRole(selectedRole?.name) || isSuperUser}
                    />
                  </TabPane>
                );
              }
              return (
                <TabPane tab={t('system.role.organizations')} key="organizations">
                  <OrganizationTab
                    groupTableData={organizationTab.groupTableData}
                    loading={organizationTab.loading}
                    groupCurrentPage={organizationTab.groupCurrentPage}
                    groupPageSize={organizationTab.groupPageSize}
                    groupTotal={organizationTab.groupTotal}
                    selectedGroupKeys={organizationTab.selectedGroupKeys}
                    setSelectedGroupKeys={organizationTab.setSelectedGroupKeys}
                    deleteLoading={organizationTab.deleteLoading}
                    addGroupModalOpen={addGroupModalOpen}
                    setAddGroupModalOpen={setAddGroupModalOpen}
                    modalLoading={groupModalLoading}
                    t={t}
                    onSearch={organizationTab.handleGroupSearch}
                    onTableChange={organizationTab.handleGroupTableChange}
                    onAddGroups={handleAddGroupsWrapper}
                    onDeleteGroup={organizationTab.handleDeleteGroup}
                    onBatchDelete={organizationTab.handleBatchDeleteGroups}
                  />
                </TabPane>
              );
            })}
          </Tabs>
        </div>
      </div>
      <OperateModal
        title={t('system.user.form.copyExistingRoleMenus')}
        open={copyOpen}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        okButtonProps={{ disabled: copyRoleId == null || copyingMenus, loading: copyingMenus }}
        onOk={() => {
          if (copyRoleId == null) {
            return;
          }
          setCopyOpen(false);
          void copyMenusFrom(copyRoleId);
        }}
        onCancel={() => setCopyOpen(false)}
      >
        <Select
          className="w-full"
          showSearch
          optionFilterProp="label"
          value={copyRoleId ?? undefined}
          placeholder={`${t('common.selectMsg')}${t('system.role.title')}`}
          options={copySources.map((role) => ({
            value: role.id,
            label: moduleRoleLabel(role.name, t),
          }))}
          onChange={setCopyRoleId}
        />
      </OperateModal>
      <OperateModal
        title={
          isEditingRole ? t('system.role.updateRole') : t('system.role.addRole')
        }
        closable={false}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        okButtonProps={{ loading: modalLoading }}
        cancelButtonProps={{ disabled: modalLoading }}
        open={roleModalOpen}
        onOk={handleRoleModalSubmit}
        onCancel={() => setRoleModalOpen(false)}
      >
        <Form form={roleForm} layout="vertical">
          <Form.Item
            name="roleName"
            label={t('common.name')}
            rules={[
              {
                required: true,
                message: `${t('common.inputMsg')}${t('common.name')}`,
              },
            ]}
          >
            <Input placeholder={`${t('common.inputMsg')}${t('common.name')}`} />
          </Form.Item>
          <Form.Item
            name="description"
            label={t('system.role.description')}
          >
            <Input.TextArea
              rows={3}
              placeholder={`${t('common.inputMsg')}${t('system.role.description')}`}
            />
          </Form.Item>
        </Form>
      </OperateModal>
    </div>
  );
};

export default RoleManagement;
