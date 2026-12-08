"use client";
import React, { useState, useCallback, useMemo, useEffect } from 'react';
import { Button, Input, Form, Tabs } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useSearchParams } from 'next/navigation';
import { useUserInfoContext } from '@/context/userInfo';
import { useMenus } from '@/context/menus';
import { localizePermissionMenus } from '@/app/system-manager/utils/permissionMenuTitles';
import OperateModal from '@/components/operate-modal';
import PermissionWrapper from "@/components/permission";
import PermissionTable from './permissionTable';
import RoleList from './roleList';
import UserTab from './UserTab';
import OrganizationTab from './OrganizationTab';
import type { Role } from '@/app/system-manager/types/application';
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

  const localizedMenuData = useMemo(
    () => localizePermissionMenus(menuData, configMenus, clientId),
    [menuData, configMenus, clientId],
  );

  const userTab = useUserTab({ selectedRole, t });
  const permissionTab = usePermissionTab({ selectedRole, t });
  const organizationTab = useOrganizationTab({ selectedRole, t });

  const {
    roleModalOpen,
    setRoleModalOpen,
    isEditingRole,
    modalLoading,
    showRoleModal,
    showCopyRoleModal,
    handleRoleModalSubmit
  } = useRoleModal({ roleForm, handleAddRole, handleUpdateRole, handleCopyRole });

  const loadTabForRole = useCallback((role: Role, key: RoleDetailTabKey) => {
    if (key === 'users') {
      userTab.fetchUsersByRole(role, 1, userTab.pageSize);
    } else if (key === 'permissions') {
      permissionTab.fetchRolePermissions(role);
    } else {
      organizationTab.fetchRoleGroups(role, 1, organizationTab.groupPageSize);
    }
  }, [userTab, permissionTab, organizationTab]);

  const handleTabChange = useCallback((key: string) => {
    setActiveTab(key as RoleDetailTabKey);
  }, []);

  const onSelectRole = useCallback((role: Role) => {
    setSelectedRole(role);
  }, [setSelectedRole]);

  useEffect(() => {
    if (!selectedRole) return;
    const keys = roleDetailTabKeys(selectedRole.name);
    const tab = keys.includes(activeTab) ? activeTab : keys[0];
    if (tab !== activeTab) {
      setActiveTab(tab);
      return;
    }
    loadTabForRole(selectedRole, tab);
    // Fetch follows the selected role and remaining tab, not the hook object identities.
  }, [selectedRole, activeTab]);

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

  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden">
      <div className="flex min-h-0 w-full flex-1 overflow-hidden rounded-md bg-[var(--color-bg)]">
        <RoleList
          appName={appName}
          loadingRoles={loadingRoles}
          roleList={roleList}
          selectedRole={selectedRole}
          onSelectRole={onSelectRole}
          showRoleModal={showRoleModal}
          onCopyRole={showCopyRoleModal}
          onDeleteRole={handleDeleteRole}
          t={t}
        />
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden p-4">
          {moduleRoleSummary && (
            <div className="mb-2 shrink-0">
              <div className="text-sm font-medium text-[var(--color-text-1)]">
                {moduleRoleLabel(selectedRole?.name, t, appName)}
              </div>
              <p className="mt-1 text-xs leading-5 text-[var(--color-text-3)]">
                {moduleRoleSummary}
              </p>
            </div>
          )}
          {selectedRole?.description ? (
            <p className="mb-2 shrink-0 text-xs leading-5 text-[var(--color-text-3)]">
              {selectedRole.description}
            </p>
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
                      <div className="mb-4 flex shrink-0 items-center justify-end">
                        <PermissionWrapper
                          requiredPermissions={['Edit Permission']}
                        >
                          <Button
                            type="primary"
                            loading={permissionTab.loading}
                            onClick={permissionTab.handleConfirmPermissions}
                          >
                            {t('common.confirm')}
                          </Button>
                        </PermissionWrapper>
                      </div>
                      <PermissionTable
                        t={t}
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
