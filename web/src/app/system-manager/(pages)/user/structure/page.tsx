'use client';

import React, { useRef, useCallback, useMemo, useState } from 'react';
import { Input, Button, Form, Dropdown, Menu, Select } from 'antd';
import { useSecurityApi } from '@/app/system-manager/api/security';
import TopSection from '@/components/top-section';
import UserModal, { ModalRef } from './userModal';
import UserImportModal, { UserImportModalRef } from './userImportModal';
import PasswordModal, { PasswordModalRef } from '@/app/system-manager/components/user/passwordModal';
import GroupEditModal, { GroupModalRef } from '@/app/system-manager/components/group/GroupEditModal';
import ArchivedGroupDrawer from '@/app/system-manager/components/group/ArchivedGroupDrawer';
import UserDetailDrawer from '@/app/system-manager/components/user/UserDetailDrawer';
import UserBatchEditDrawer from '@/app/system-manager/components/user/UserBatchEditDrawer';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import { useUserInfoContext } from '@/context/userInfo';
import CustomTable from '@/components/custom-table';
import SystemManagerFillTable from '@/app/system-manager/components/system-manager-fill-table';
import SystemManagerResizablePane from '@/app/system-manager/components/system-manager-resizable-pane';
import { TableRowSelection } from '@/app/system-manager/types/user';
import PermissionWrapper from '@/components/permission';
import OperateModal from '@/components/operate-modal';
import SearchActionBar from '@/components/search-action-bar';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import GroupTree from '@/app/system-manager/components/user/GroupTree';
import { createUserTableColumns } from '@/app/system-manager/components/user/tableColumns';
import { useTreeData, useUserTable, useGroupManagement } from '@/app/system-manager/hooks/useUserStructure';
import { nodeExistsInTree } from '@/app/system-manager/utils/userTreeUtils';
import usePermissions from '@/hooks/usePermissions';
import { DownOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons';
import commonStyles from '@/app/system-manager/styles/common.module.scss';
import styles from './index.module.scss';
import SystemManagerWorkbenchShell, {
  SystemManagerWorkbenchPanel,
} from '@/app/system-manager/components/system-manager-workbench-shell';

const normalizeUserId = (userId: React.Key) => String(userId);

const User: React.FC = () => {
  const { t } = useTranslation();
  const { clientData } = useClientData();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { hasPermission } = usePermissions();
  const { refreshUserInfo } = useUserInfoContext();

  const userModalRef = useRef<ModalRef>(null);
  const userImportModalRef = useRef<UserImportModalRef>(null);
  const passwordModalRef = useRef<PasswordModalRef>(null);
  const groupEditModalRef = useRef<GroupModalRef>(null);
  const [archivedDrawerOpen, setArchivedDrawerOpen] = useState(false);
  const [detailUserId, setDetailUserId] = useState<string>();
  const [batchEditOpen, setBatchEditOpen] = useState(false);
  const [otpEnabled, setOtpEnabled] = useState(false);
  const { getSystemSettings } = useSecurityApi();
  React.useEffect(() => {
    let cancelled = false;
    getSystemSettings()
      .then((settings) => {
        if (!cancelled) {
          setOtpEnabled(settings.enable_otp === '1');
        }
      })
      .catch(() => {
        if (!cancelled) {
          setOtpEnabled(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // getSystemSettings 每次渲染都是新函数。OTP 开关只在进入页面时读一次。
  }, []);

  const {
    treeData,
    filteredTreeData,
    treeLoading,
    treeSearchValue,
    selectedTreeKeys,
    fetchTreeData,
    handleTreeSearchChange,
    handleTreeSelect,
    setSelectedTreeKeys,
  } = useTreeData(t);

  const {
    tableData,
    loading,
    total,
    currentPage,
    pageSize,
    searchValue,
    employmentStatus,
    setEmploymentStatus,
    selectedRowKeys,
    selectedUsers,
    fetchUsers,
    handleUserSearch,
    handleTableChange,
    handleDeleteUser,
    handleChangeUserStatus,
    handleBatchUserStatus,
    setSelectedRowKeys,
    setCurrentPage,
  } = useUserTable(t, selectedTreeKeys);

  const {
    addGroupModalOpen,
    addSubGroupModalOpen,
    addGroupLoading,
    addGroupFormRef,
    handleAddRootGroup,
    handleGroupAction,
    onAddGroup,
    closeGroupModals,
  } = useGroupManagement(
    t,
    treeData,
    selectedTreeKeys,
    searchValue,
    currentPage,
    pageSize,
    fetchTreeData,
    fetchUsers,
    setSelectedTreeKeys,
    setSelectedRowKeys,
    groupEditModalRef
  );

  const appDisplayNameMap = useMemo(() => new Map(
    clientData.map((item) => [item.name, resolveAppDisplayName(item, t)])
  ), [clientData, t]);

  const columns = useMemo(() => createUserTableColumns({
    t,
    appDisplayNameMap,
    convertToLocalizedTime,
    onOpenDetail: (userId: React.Key) => {
      setDetailUserId(normalizeUserId(userId));
    },
    onEditUser: (userId: React.Key) => {
      userModalRef.current?.showModal({ type: 'edit', userId: normalizeUserId(userId) });
    },
    onOpenPasswordModal: (userId: React.Key) => {
      passwordModalRef.current?.showModal({ userId: normalizeUserId(userId) });
    },
    onDeleteUser: handleDeleteUser,
    onChangeUserStatus: handleChangeUserStatus,
    otpEnabled,
  }), [t, appDisplayNameMap, convertToLocalizedTime, handleDeleteUser, handleChangeUserStatus, otpEnabled]);

  const rowSelection: TableRowSelection<any> = useMemo(() => ({
    selectedRowKeys,
    preserveSelectedRowKeys: true,
    onChange: (newSelectedRowKeys: React.Key[]) => setSelectedRowKeys(newSelectedRowKeys),
  }), [selectedRowKeys, setSelectedRowKeys]);

  const onTreeSelect = useCallback((selectedKeys: React.Key[]) => {
    setSelectedRowKeys([]);
    setCurrentPage(1);
    handleTreeSelect(selectedKeys, fetchUsers, searchValue, pageSize);
  }, [setSelectedRowKeys, setCurrentPage, handleTreeSelect, fetchUsers, searchValue, pageSize]);

  const openUserModal = useCallback((type: 'add') => {
    userModalRef.current?.showModal({
      type,
      groupKeys: type === 'add' ? selectedTreeKeys : [],
    });
  }, [selectedTreeKeys]);

  const onSuccessUserModal = useCallback(() => {
    fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize });
  }, [fetchUsers, searchValue, currentPage, pageSize]);

  const onSuccessGroupEdit = useCallback(async () => {
    await fetchTreeData();
    if (selectedTreeKeys.length > 0) {
      fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize });
    }
  }, [fetchTreeData, selectedTreeKeys, fetchUsers, searchValue, currentPage, pageSize]);

  const handleArchivedChanged = useCallback(async () => {
    const nextTree = await fetchTreeData();
    await refreshUserInfo();
    if (selectedTreeKeys.length > 0 && !nodeExistsInTree(nextTree, selectedTreeKeys[0])) {
      setSelectedTreeKeys([]);
      setSelectedRowKeys([]);
      fetchUsers({
        search: searchValue,
        page: currentPage,
        page_size: pageSize,
        group_id: undefined,
      });
    }
  }, [
    fetchTreeData,
    refreshUserInfo,
    selectedTreeKeys,
    setSelectedTreeKeys,
    setSelectedRowKeys,
    fetchUsers,
    searchValue,
    currentPage,
    pageSize,
  ]);

  const isDeleteDisabled = selectedRowKeys.length === 0;
  const canEditUser = hasPermission(['Edit User']);
  const canDeleteUser = hasPermission(['Delete User']);
  const hasBatchActions = canEditUser || canDeleteUser;
  const canBatchUnbindOtp = otpEnabled && selectedUsers.some((user) => user.has_otp);
  const handleClearSelected = useCallback(() => {
    setSelectedRowKeys([]);
    setBatchEditOpen(false);
  }, [setSelectedRowKeys]);

  return (
    <>
      <SystemManagerWorkbenchShell
        header={<TopSection title={t('system.user.title')} content={t('system.user.desc')} />}
        leftWidthClassName=""
        left={(
          <SystemManagerResizablePane
            storageKey="system-manager.user.structure.sidebarWidth"
            defaultWidth={260}
            minWidth={200}
            maxWidth={420}
          >
            <SystemManagerWorkbenchPanel bodyClassName="flex min-h-0 flex-col px-3 pb-3 pt-4">
              <div className={`flex h-full min-h-0 flex-col ${styles.userInfo}`}>
                <GroupTree
                  treeData={filteredTreeData}
                  searchValue={treeSearchValue}
                  onSearchChange={handleTreeSearchChange}
                  onAddRootGroup={handleAddRootGroup}
                  onOpenArchivedDrawer={() => setArchivedDrawerOpen(true)}
                  onTreeSelect={onTreeSelect}
                  onGroupAction={handleGroupAction}
                  t={t}
                  loading={treeLoading}
                />
              </div>
            </SystemManagerWorkbenchPanel>
          </SystemManagerResizablePane>
        )}
        right={(
          <SystemManagerWorkbenchPanel bodyClassName="flex min-h-0 flex-col p-4">
            <SearchActionBar
              layout="split"
              searchProps={{
                placeholder: t('system.user.table.searchPlaceholder'),
                'aria-label': t('system.user.table.searchPlaceholder'),
                onSearch: handleUserSearch,
              }}
              filters={(
                <Select
                  className="w-[140px]"
                  value={employmentStatus || undefined}
                  allowClear
                  placeholder={t('system.user.form.employmentStatus')}
                  onChange={(value) => setEmploymentStatus(value || '')}
                  options={[
                    { value: 'unspecified', label: t('system.user.form.employmentUnspecified') },
                    { value: 'employed', label: t('system.user.form.employmentEmployed') },
                    { value: 'resigned', label: t('system.user.form.employmentResigned') },
                  ]}
                />
              )}
              actions={(
                <>
                  <PermissionWrapper requiredPermissions={['Add User']}>
                    <Button icon={<UploadOutlined />} onClick={() => userImportModalRef.current?.showModal()}>
                      {t('common.import')}
                    </Button>
                  </PermissionWrapper>
                  {hasBatchActions && (
                    <Dropdown
                      overlay={
                        <Menu className={`${commonStyles.batchOperationMenu} ${styles.batchOperationMenuCentered}`}>
                          {canEditUser && (
                            <Menu.Item key="batch-edit">
                              <PermissionWrapper requiredPermissions={['Edit User']}>
                                <Button type="text" className="w-full" onClick={() => setBatchEditOpen(true)}>
                                  {t('common.edit')}
                                </Button>
                              </PermissionWrapper>
                            </Menu.Item>
                          )}
                          {canEditUser && (
                            <Menu.Item key="enable">
                              <PermissionWrapper requiredPermissions={['Edit User']}>
                                <Button type="text" className="w-full" onClick={() => handleBatchUserStatus('enable')}>
                                  {t('common.enable') || 'Enable'}
                                </Button>
                              </PermissionWrapper>
                            </Menu.Item>
                          )}
                          {canEditUser && (
                            <Menu.Item key="disable">
                              <PermissionWrapper requiredPermissions={['Edit User']}>
                                <Button type="text" className="w-full" onClick={() => handleBatchUserStatus('disable')}>
                                  {t('common.disable') || 'Disable'}
                                </Button>
                              </PermissionWrapper>
                            </Menu.Item>
                          )}
                          {canEditUser && (
                            <Menu.Item key="unlock">
                              <PermissionWrapper requiredPermissions={['Edit User']}>
                                <Button type="text" className="w-full" onClick={() => handleBatchUserStatus('unlock')}>
                                  {t('system.user.status.unlock') || 'Unlock'}
                                </Button>
                              </PermissionWrapper>
                            </Menu.Item>
                          )}
                          {canEditUser && canBatchUnbindOtp && (
                            <Menu.Item key="unbind_otp">
                              <PermissionWrapper requiredPermissions={['Edit User']}>
                                <Button type="text" className="w-full" onClick={() => handleBatchUserStatus('unbind_otp')}>
                                  {t('system.user.status.unbindOtp')}
                                </Button>
                              </PermissionWrapper>
                            </Menu.Item>
                          )}
                          {canDeleteUser && (
                            <Menu.Item key="delete">
                              <PermissionWrapper requiredPermissions={['Delete User']}>
                                <Button type="text" className="w-full" onClick={() => handleBatchUserStatus('delete')}>
                                  {t('common.delete') || 'Delete'}
                                </Button>
                              </PermissionWrapper>
                            </Menu.Item>
                          )}
                        </Menu>
                      }
                      trigger={['click']}
                      disabled={isDeleteDisabled}
                    >
                      <Button>
                        {t('common.batchOperation') || 'Batch Operation'}
                        <DownOutlined />
                      </Button>
                    </Dropdown>
                  )}
                  {selectedRowKeys.length > 0 ? (
                    <Button data-testid="user-list-clear-selected" onClick={handleClearSelected}>
                      {t('system.user.clearSelected')}
                    </Button>
                  ) : null}
                  <PermissionWrapper requiredPermissions={['Add User']}>
                    <Button type="primary" icon={<PlusOutlined />} onClick={() => openUserModal('add')}>
                      {t('common.new')}
                    </Button>
                  </PermissionWrapper>
                  <UserModal ref={userModalRef} treeData={treeData} onSuccess={onSuccessUserModal} />
                  <UserImportModal ref={userImportModalRef} treeData={treeData} onSuccess={onSuccessUserModal} />
                  <PasswordModal
                    ref={passwordModalRef}
                    onSuccess={() => fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize })}
                  />
                </>
              )}
            />
            <SystemManagerFillTable>
              <CustomTable
                loading={loading}
                pagination={{
                  pageSize,
                  current: currentPage,
                  total,
                  showSizeChanger: true,
                  onChange: handleTableChange,
                }}
                columns={columns}
                dataSource={tableData}
                rowSelection={rowSelection}
              />
            </SystemManagerFillTable>
          </SystemManagerWorkbenchPanel>
        )}
      />

      <GroupEditModal ref={groupEditModalRef} onSuccess={onSuccessGroupEdit} />

      <ArchivedGroupDrawer
        open={archivedDrawerOpen}
        onClose={() => setArchivedDrawerOpen(false)}
        onChanged={handleArchivedChanged}
      />

      <UserDetailDrawer
        open={Boolean(detailUserId)}
        userId={detailUserId}
        onClose={() => setDetailUserId(undefined)}
      />

      <UserBatchEditDrawer
        open={batchEditOpen}
        userIds={selectedRowKeys}
        selectedUsers={selectedUsers}
        treeData={treeData}
        onClose={() => setBatchEditOpen(false)}
        onRemoveUser={(userId) => {
          const next = selectedRowKeys.filter((key) => String(key) !== String(userId));
          setSelectedRowKeys(next);
          if (next.length === 0) {
            setBatchEditOpen(false);
          }
        }}
        onSuccess={() => {
          setSelectedRowKeys([]);
          fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize });
        }}
      />

      <OperateModal
        title={t('common.add')}
        closable={false}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        okButtonProps={{ loading: addGroupLoading }}
        cancelButtonProps={{ disabled: addGroupLoading }}
        open={addGroupModalOpen || addSubGroupModalOpen}
        onOk={onAddGroup}
        onCancel={closeGroupModals}
        destroyOnHidden={true}
      >
        <Form ref={addGroupFormRef}>
          <Form.Item
            name="name"
            label={t('system.group.form.name')}
            rules={[{ required: true, message: t('common.inputRequired') }]}
          >
            <Input placeholder={`${t('common.inputMsg')}${t('system.group.form.name')}`} />
          </Form.Item>
        </Form>
      </OperateModal>
    </>
  );
};

export default User;
