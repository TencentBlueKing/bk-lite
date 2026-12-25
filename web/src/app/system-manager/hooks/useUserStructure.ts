'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { message, Modal } from 'antd';
import { isSilentRequestError } from '@/utils/request';
import type {
  ChangeUserStatusAction,
  UserDataType,
} from '@/app/system-manager/types/user';
import { useUserApi } from '@/app/system-manager/api/user/index';
import { useGroupApi } from '@/app/system-manager/api/group/index';
import { useUserInfoContext } from '@/context/userInfo';
import { shouldBlockBatchDelete } from '@/app/system-manager/utils/userDeleteGuards';
import { rememberSelectedUsers, selectedUsersFromKeys } from '@/app/system-manager/utils/userBatchSelection';
import {
  ExtendedTreeDataNode,
  convertGroupsToTreeData,
  nodeExistsInTree,
  findNodeByKey,
  filterTreeBySearch,
  groupAncestorPath,
  hasChildren,
} from '@/app/system-manager/utils/userTreeUtils';

interface UseTreeDataResult {
  treeData: ExtendedTreeDataNode[];
  filteredTreeData: ExtendedTreeDataNode[];
  treeLoading: boolean;
  treeSearchValue: string;
  selectedTreeKeys: React.Key[];
  fetchTreeData: () => Promise<ExtendedTreeDataNode[]>;
  handleTreeSearchChange: (value: string) => void;
  handleTreeSelect: (selectedKeys: React.Key[], fetchUsersCallback: (params: any) => void, searchValue: string, pageSize: number) => void;
  setSelectedTreeKeys: React.Dispatch<React.SetStateAction<React.Key[]>>;
}

export function useTreeData(t: (key: string) => string): UseTreeDataResult {
  const [treeData, setTreeData] = useState<ExtendedTreeDataNode[]>([]);
  const [filteredTreeData, setFilteredTreeData] = useState<ExtendedTreeDataNode[]>([]);
  const [treeLoading, setTreeLoading] = useState<boolean>(true);
  const [treeSearchValue, setTreeSearchValue] = useState<string>('');
  const [selectedTreeKeys, setSelectedTreeKeys] = useState<React.Key[]>([]);

  const { getOrgTree } = useUserApi();

  const fetchTreeData = useCallback(async () => {
    try {
      setTreeLoading(true);
      const res = await getOrgTree();
      const convertedData = convertGroupsToTreeData(res);
      setTreeData(convertedData);
      setFilteredTreeData(filterTreeBySearch(convertedData, treeSearchValue));
      return convertedData;
    } catch {
      message.error(t('common.fetchFailed'));
      return [];
    } finally {
      setTreeLoading(false);
    }
  }, [getOrgTree, t, treeSearchValue]);

  const handleTreeSearchChange = useCallback((value: string) => {
    setTreeSearchValue(value);
    setFilteredTreeData(filterTreeBySearch(treeData, value));
  }, [treeData]);

  const handleTreeSelect = useCallback((
    selectedKeys: React.Key[],
    fetchUsersCallback: (params: any) => void,
    searchValue: string,
    pageSize: number
  ) => {
    if (selectedKeys.length === 0 || !nodeExistsInTree(filteredTreeData, selectedKeys[0])) {
      setSelectedTreeKeys([]);
      fetchUsersCallback({
        search: searchValue,
        page: 1,
        page_size: pageSize,
        group_id: undefined,
      });
    } else {
      const selectedNode = findNodeByKey(filteredTreeData, selectedKeys[0]);
      if (selectedNode && selectedNode.hasAuth === false) {
        return;
      }
      setSelectedTreeKeys(selectedKeys);
      fetchUsersCallback({
        search: searchValue,
        page: 1,
        page_size: pageSize,
        group_id: selectedKeys[0],
      });
    }
  }, [filteredTreeData]);

  useEffect(() => {
    fetchTreeData();
  }, []);

  return {
    treeData,
    filteredTreeData,
    treeLoading,
    treeSearchValue,
    selectedTreeKeys,
    fetchTreeData,
    handleTreeSearchChange,
    handleTreeSelect,
    setSelectedTreeKeys,
  };
}

interface UseUserTableResult {
  tableData: UserDataType[];
  loading: boolean;
  total: number;
  currentPage: number;
  pageSize: number;
  searchValue: string;
  employmentStatus: string;
  setEmploymentStatus: (value: string) => void;
  selectedRowKeys: React.Key[];
  selectedUsers: UserDataType[];
  fetchUsers: (params?: any) => Promise<void>;
  handleUserSearch: (value: string) => void;
  handleTableChange: (page: number, pageSize: number) => void;
  handleDeleteUser: (key: React.Key) => Promise<void>;
  handleChangeUserStatus: (key: React.Key, action: ChangeUserStatusAction) => Promise<void>;
  handleBatchUserStatus: (action: string) => void;
  setSelectedRowKeys: React.Dispatch<React.SetStateAction<React.Key[]>>;
  setCurrentPage: React.Dispatch<React.SetStateAction<number>>;
}

export function useUserTable(
  t: (key: string) => string,
  selectedTreeKeys: React.Key[]
): UseUserTableResult {
  const [tableData, setTableData] = useState<UserDataType[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [total, setTotal] = useState<number>(0);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(20);
  const [searchValue, setSearchValue] = useState<string>('');
  const [employmentStatus, setEmploymentStatus] = useState<string>('');
  const employmentStatusRef = useRef('');
  const [selectedRowKeys, setSelectedRowKeysState] = useState<React.Key[]>([]);
  const selectedRowKeysRef = useRef<React.Key[]>([]);
  const selectedUsersRef = useRef<Map<string, UserDataType>>(new Map());
  const [selectedUsers, setSelectedUsers] = useState<UserDataType[]>([]);
  selectedRowKeysRef.current = selectedRowKeys;

  const { getUsersList, deleteUser, changeUserStatus } = useUserApi();
  const { confirm } = Modal;

  const isChangeUserStatusAction = (action: string): action is ChangeUserStatusAction => {
    return ['enable', 'disable', 'unlock', 'unbind_otp'].includes(action);
  };

  const getStatusConfirmTitle = useCallback((action: ChangeUserStatusAction) => {
    switch (action) {
      case 'enable':
        return t('system.user.status.enableConfirm');
      case 'disable':
        return t('system.user.status.disableConfirm');
      case 'unlock':
        return t('system.user.status.unlockConfirm');
      case 'unbind_otp':
        return t('system.user.status.unbindOtpConfirm');
    }
  }, [t]);

  const fetchUsers = useCallback(async (params: any = {}) => {
    setLoading(true);
    try {
      const res = await getUsersList({
        group_id: params.group_id !== undefined ? params.group_id : selectedTreeKeys[0],
        employment_status: params.employment_status !== undefined ? params.employment_status : employmentStatusRef.current,
        ...params,
      });
      const data = res.users.map((item: UserDataType) => ({
        key: item.id,
        username: item.username,
        name: item.display_name,
        email: item.email,
        phone: item.phone,
        role: item.role,
        group_role_list: item.group_role_list || [],
        roles: item.roles || [],
        last_login: item.last_login,
        status: item.status,
        employment_status: item.employment_status,
        sync_source: item.sync_source ?? null,
        has_otp: item.has_otp === true,
      }));
      setTableData(data);
      setTotal(res.count);
      selectedUsersRef.current = rememberSelectedUsers(
        selectedUsersRef.current,
        selectedRowKeysRef.current,
        data,
      );
      setSelectedUsers(selectedUsersFromKeys(selectedUsersRef.current, selectedRowKeysRef.current));
    } catch {
      message.error(t('common.fetchFailed'));
    } finally {
      setLoading(false);
    }
  }, [getUsersList, selectedTreeKeys, t]);

  const handleUserSearch = useCallback((value: string) => {
    setSearchValue(value);
    fetchUsers({ search: value, page: currentPage, page_size: pageSize });
  }, [fetchUsers, currentPage, pageSize]);

  const handleTableChange = useCallback((page: number, newPageSize: number) => {
    setCurrentPage(page);
    setPageSize(newPageSize);
  }, []);

  const handleDeleteUser = useCallback(async (key: React.Key) => {
    try {
      await deleteUser({ user_ids: [key] });
      fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize });
      message.success(t('common.delSuccess'));
    } catch {
      message.error(t('common.delFailed'));
    }
  }, [deleteUser, fetchUsers, searchValue, currentPage, pageSize, t]);

  const handleChangeUserStatus = useCallback(async (key: React.Key, action: ChangeUserStatusAction) => {
    try {
      await changeUserStatus({ user_ids: [key], action });
      fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize });
      message.success(t('common.updateSuccess'));
    } catch {
      message.error(t('common.operationFailed'));
    }
  }, [changeUserStatus, fetchUsers, searchValue, currentPage, pageSize, t]);

  const handleBatchUserStatus = useCallback((action: string) => {
    if (action !== 'delete' && !isChangeUserStatusAction(action)) {
      return;
    }

    const currentSelectedUsers = selectedUsersFromKeys(selectedUsersRef.current, selectedRowKeys);
    if (action === 'delete' && shouldBlockBatchDelete(currentSelectedUsers)) {
      message.error(t('system.user.deleteBlockedBySyncSource'));
      return;
    }

    confirm({
      title: action === 'delete' ? t('common.delConfirm') : getStatusConfirmTitle(action),
      content: action === 'delete' ? t('common.delConfirmCxt') : undefined,
      centered: true,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      async onOk() {
        try {
          if (action === 'delete') {
            await deleteUser({ user_ids: selectedRowKeys });
            message.success(t('common.delSuccess'));
          } else {
            await changeUserStatus({ user_ids: selectedRowKeys, action });
            message.success(t('common.updateSuccess'));
          }

          selectedUsersRef.current = new Map();
          setSelectedUsers([]);
          setSelectedRowKeysState([]);
          fetchUsers({ search: searchValue, page: currentPage, page_size: pageSize });
        } catch {
          message.error(t(action === 'delete' ? 'common.delFailed' : 'common.operationFailed'));
        }
      },
    });
  }, [
    confirm,
    deleteUser,
    changeUserStatus,
    selectedRowKeys,
    fetchUsers,
    searchValue,
    currentPage,
    pageSize,
    t,
    getStatusConfirmTitle,
  ]);

  useEffect(() => {
    fetchUsers({
      search: searchValue,
      page: currentPage,
      page_size: pageSize,
      employment_status: employmentStatus,
    });
  }, [currentPage, pageSize, searchValue, employmentStatus]);

  return {
    tableData,
    loading,
    total,
    currentPage,
    pageSize,
    searchValue,
    employmentStatus,
    setEmploymentStatus: (value: string) => {
      employmentStatusRef.current = value;
      setEmploymentStatus(value);
      setCurrentPage(1);
    },
    selectedRowKeys,
    selectedUsers,
    fetchUsers,
    handleUserSearch,
    handleTableChange,
    handleDeleteUser,
    handleChangeUserStatus,
    handleBatchUserStatus,
    setSelectedRowKeys: (value) => {
      setSelectedRowKeysState((previous) => {
        const next = typeof value === 'function' ? value(previous) : value;
        selectedUsersRef.current = rememberSelectedUsers(selectedUsersRef.current, next, tableData);
        setSelectedUsers(selectedUsersFromKeys(selectedUsersRef.current, next));
        return next;
      });
    },
    setCurrentPage,
  };
}

interface UseGroupManagementResult {
  addGroupModalOpen: boolean;
  addSubGroupModalOpen: boolean;
  addGroupLoading: boolean;
  addGroupFormRef: React.RefObject<any>;
  handleAddRootGroup: () => void;
  handleGroupAction: (action: string, groupKey: number) => Promise<void>;
  onAddGroup: () => Promise<void>;
  resetAddGroupForm: () => void;
  closeGroupModals: () => void;
}

export function useGroupManagement(
  t: (key: string) => string,
  treeData: ExtendedTreeDataNode[],
  selectedTreeKeys: React.Key[],
  searchValue: string,
  currentPage: number,
  pageSize: number,
  fetchTreeData: () => Promise<ExtendedTreeDataNode[]>,
  fetchUsers: (params: any) => Promise<void>,
  setSelectedTreeKeys: React.Dispatch<React.SetStateAction<React.Key[]>>,
  setSelectedRowKeys: React.Dispatch<React.SetStateAction<React.Key[]>>,
  groupEditModalRef: React.RefObject<any>
): UseGroupManagementResult {
  const [addGroupModalOpen, setAddGroupModalOpen] = useState(false);
  const [addSubGroupModalOpen, setAddSubGroupModalOpen] = useState(false);
  const [addGroupLoading, setAddGroupLoading] = useState(false);
  const [currentParentGroupKey, setCurrentParentGroupKey] = useState<number | null>(null);

  const addGroupFormRef = useRef<any>(null);
  const { addTeamData, deleteTeam } = useGroupApi();
  const { refreshUserInfo } = useUserInfoContext();
  const { confirm } = Modal;

  const handleAddRootGroup = useCallback(() => {
    setCurrentParentGroupKey(null);
    setAddGroupModalOpen(true);
  }, []);

  const clearSelectionIfMissing = useCallback((nextTree: ExtendedTreeDataNode[]) => {
    if (selectedTreeKeys.length === 0) {
      return;
    }
    if (nodeExistsInTree(nextTree, selectedTreeKeys[0])) {
      return;
    }
    setSelectedTreeKeys([]);
    setSelectedRowKeys([]);
    fetchUsers({
      search: searchValue,
      page: currentPage,
      page_size: pageSize,
      group_id: undefined,
    });
  }, [
    selectedTreeKeys,
    setSelectedTreeKeys,
    setSelectedRowKeys,
    fetchUsers,
    searchValue,
    currentPage,
    pageSize,
  ]);

  const handleGroupAction = useCallback(async (action: string, groupKey: number) => {
    const node = findNodeByKey(treeData, groupKey);
    if (node && node.hasAuth === false) {
      return;
    }

    switch (action) {
      case 'addSubGroup':
        setCurrentParentGroupKey(groupKey);
        setAddSubGroupModalOpen(true);
        break;
      case 'edit': {
        const editGroup = findNodeByKey(treeData, groupKey);
        if (editGroup) {
          groupEditModalRef.current?.showModal({
            type: 'edit',
            groupId: groupKey,
            groupName: editGroup.title as string,
            roleIds: editGroup.roleIds || [],
            canRename: editGroup.syncSource == null || editGroup.parentId == null,
            parentPath: groupAncestorPath(treeData, groupKey),
            isVirtual: editGroup.isVirtual === true,
            syncSource: editGroup.syncSource ?? null,
          });
        }
        break;
      }
      case 'delete': {
        const targetGroup = findNodeByKey(treeData, groupKey);
        if (targetGroup?.syncSource != null) {
          return;
        }
        if (targetGroup) {
          const groupHasChildren = hasChildren(targetGroup);
          const confirmContent = groupHasChildren
            ? `${t('system.group.archiveWithChildrenWarning')}${t('system.group.archiveConfirmCxt')}`
            : t('system.group.archiveConfirmCxt');

          confirm({
            title: t('system.group.archiveConfirm'),
            content: confirmContent,
            centered: true,
            okText: t('common.confirm'),
            cancelText: t('common.cancel'),
            async onOk() {
              try {
                await deleteTeam({ id: groupKey });
                message.success(t('system.group.archiveSuccess'));

                const nextTree = await fetchTreeData();
                await refreshUserInfo();
                clearSelectionIfMissing(nextTree);
              } catch (err) {
                if (isSilentRequestError(err)) {
                  return;
                }
                const msg = err instanceof Error && err.message
                  ? err.message
                  : t('system.group.archiveFailed');
                message.error(msg);
              }
            },
          });
        }
        break;
      }
    }
  }, [
    treeData,
    groupEditModalRef,
    confirm,
    deleteTeam,
    fetchTreeData,
    refreshUserInfo,
    clearSelectionIfMissing,
    t,
  ]);

  const onAddGroup = useCallback(async () => {
    try {
      setAddGroupLoading(true);
      const values = await addGroupFormRef.current?.validateFields();
      await addTeamData({
        group_name: values.name,
        parent_group_id: currentParentGroupKey,
      });
      message.success(t('common.saveSuccess'));
      await fetchTreeData();
      await refreshUserInfo();
      setAddGroupModalOpen(false);
      setAddSubGroupModalOpen(false);
      addGroupFormRef.current?.resetFields();
    } catch {
      message.error(t('common.saveFailed'));
    } finally {
      setAddGroupLoading(false);
    }
  }, [addTeamData, currentParentGroupKey, fetchTreeData, refreshUserInfo, t]);

  const resetAddGroupForm = useCallback(() => {
    addGroupFormRef.current?.resetFields();
  }, []);

  const closeGroupModals = useCallback(() => {
    setAddGroupModalOpen(false);
    setAddSubGroupModalOpen(false);
    resetAddGroupForm();
  }, [resetAddGroupForm]);

  return {
    addGroupModalOpen,
    addSubGroupModalOpen,
    addGroupLoading,
    addGroupFormRef,
    handleAddRootGroup,
    handleGroupAction,
    onAddGroup,
    resetAddGroupForm,
    closeGroupModals,
  };
}
