import { useState, useEffect, useCallback, useRef } from 'react';
import { message } from 'antd';
import type { FormInstance } from 'antd';
import { useRoleApi } from '@/app/system-manager/api/application';
import { invalidateAppMenus } from '@/context/permissions';
import { permissionSelectionSignature } from '@/app/system-manager/utils/roleMenuCheckedKeys';
import type { Role, User, Menu } from '@/app/system-manager/types/application';
import { isModuleBuiltinRole } from '@/app/system-manager/utils/moduleRoles';

export type RoleDetailTabKey = 'permissions' | 'users' | 'organizations';

export function roleDetailTabKeys(roleName?: string | null): RoleDetailTabKey[] {
  if (isModuleBuiltinRole(roleName)) {
    return ['permissions', 'users'];
  }
  return ['permissions', 'users', 'organizations'];
}

export async function copyRoleWithMenus(params: {
  clientId: string;
  name: string;
  description: string;
  menus: string[];
  addRole: (body: { client_id: string; name: string; description?: string }) => Promise<{ id: number; name: string }>;
  setRoleMenus: (body: { role_id: number; role_name: string; menus: string[] }) => Promise<unknown>;
}): Promise<{ created: { id: number; name: string }; menusSaved: boolean }> {
  const created = await params.addRole({
    client_id: params.clientId,
    name: params.name,
    description: params.description,
  });
  try {
    await params.setRoleMenus({
      role_id: created.id,
      role_name: created.name,
      menus: params.menus,
    });
    return { created, menusSaved: true };
  } catch {
    return { created, menusSaved: false };
  }
}

interface Group {
  id: number;
  name: string;
  parent_id: number;
  description?: string;
}

interface UseRoleListParams {
  clientId: string;
  t: (key: string) => string;
}

export function useRoleList({ clientId, t }: UseRoleListParams) {
  const [roleList, setRoleList] = useState<Role[]>([]);
  const [selectedRole, setSelectedRole] = useState<Role | null>(null);
  const [loadingRoles, setLoadingRoles] = useState(true);
  const [menuData, setMenuData] = useState<Menu[]>([]);

  const { getRoles, getAllMenus, addRole, updateRole, deleteRole, setRoleMenus } = useRoleApi();

  const fetchAllMenus = useCallback(async () => {
    const menus = await getAllMenus({ params: { client_id: clientId } });
    setMenuData(menus);
  }, [clientId, getAllMenus]);

  const fetchRoles = useCallback(async () => {
    setLoadingRoles(true);
    try {
      const roles = await getRoles({ client_id: clientId });
      setRoleList(roles);
      return roles;
    } finally {
      setLoadingRoles(false);
    }
  }, [clientId, getRoles]);

  useEffect(() => {
    fetchAllMenus();
    fetchRoles().then(roles => {
      setSelectedRole(roles.length > 0 ? roles[0] : null);
    });
  }, [clientId]);

  const handleAddRole = useCallback(async (roleName: string, description = '') => {
    await addRole({
      client_id: clientId,
      name: roleName,
      description,
    });
    await fetchRoles();
    message.success(t('common.addSuccess'));
  }, [clientId, addRole, fetchRoles, t]);

  const handleUpdateRole = useCallback(async (roleId: number, roleName: string, description: string) => {
    await updateRole({
      role_id: roleId,
      role_name: roleName,
      description,
    });
    const roles = await fetchRoles();
    setSelectedRole((current) => {
      if (!current) {
        return current;
      }
      return roles.find((role) => role.id === current.id) ?? current;
    });
    message.success(t('common.updateSuccess'));
  }, [updateRole, fetchRoles, t]);

  const handleCopyRole = useCallback(async (roleName: string, description: string, menus: string[]) => {
    const result = await copyRoleWithMenus({
      clientId,
      name: roleName,
      description,
      menus,
      addRole,
      setRoleMenus,
    });
    if (result.menusSaved) {
      invalidateAppMenus();
      message.success(t('common.addSuccess'));
    } else {
      message.warning(t('system.role.copyMenusFailed'));
    }
    await fetchRoles();
  }, [clientId, addRole, setRoleMenus, fetchRoles, t]);

  const handleDeleteRole = useCallback(async (role: Role) => {
    try {
      await deleteRole({
        role_name: role.name,
        role_id: role.id,
      });
      message.success(t('common.delSuccess'));
      await fetchRoles();
    } catch (error) {
      console.error('Failed:', error);
      message.error(t('common.delFailed'));
    }
  }, [deleteRole, fetchRoles, t]);

  return {
    roleList,
    selectedRole,
    setSelectedRole,
    loadingRoles,
    menuData,
    fetchRoles,
    handleAddRole,
    handleUpdateRole,
    handleCopyRole,
    handleDeleteRole
  };
}

interface UseUserTabParams {
  selectedRole: Role | null;
  t: (key: string) => string;
}

export function useUserTab({ selectedRole, t }: UseUserTabParams) {
  const [tableData, setTableData] = useState<User[]>([]);
  const [loading, setLoading] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [total, setTotal] = useState(0);
  const [selectedUserKeys, setSelectedUserKeys] = useState<React.Key[]>([]);
  const [allUserList, setAllUserList] = useState<User[]>([]);
  const [allUserLoading, setAllUserLoading] = useState(false);
  const [deleteLoading, setDeleteLoading] = useState(false);

  const { getUsersByRole, getAllUser, addUser, deleteUser } = useRoleApi();

  const fetchUsersByRole = useCallback(async (role: Role, page: number, size: number, search?: string) => {
    setLoading(true);
    try {
      const data = await getUsersByRole({
        params: {
          role_id: role.id,
          search,
          page,
          page_size: size
        },
      });
      setTableData(data.items || []);
      setTotal(data.count);
      setCurrentPage(page);
      setPageSize(size);
    } finally {
      setLoading(false);
    }
  }, [getUsersByRole]);

  const fetchAllUsers = useCallback(async () => {
    setAllUserLoading(true);
    try {
      const users = await getAllUser();
      setAllUserList(users);
    } catch (error) {
      console.error(`${t('common.fetchFailed')}:`, error);
    } finally {
      setAllUserLoading(false);
    }
  }, [getAllUser, t]);

  const handleTableChange = useCallback((page: number, size?: number) => {
    if (!selectedRole) return;
    const newPageSize = size || pageSize;
    fetchUsersByRole(selectedRole, page, newPageSize);
  }, [selectedRole, pageSize, fetchUsersByRole]);

  const handleUserSearch = useCallback((value: string) => {
    if (selectedRole) {
      fetchUsersByRole(selectedRole, 1, pageSize, value);
    }
  }, [selectedRole, pageSize, fetchUsersByRole]);

  const handleAddUser = useCallback(async (userIds: number[]) => {
    await addUser({
      role_id: selectedRole?.id,
      user_ids: userIds
    });
    message.success(t('common.addSuccess'));
    if (selectedRole) {
      fetchUsersByRole(selectedRole, currentPage, pageSize);
    }
  }, [selectedRole, currentPage, pageSize, addUser, fetchUsersByRole, t]);

  const handleDeleteUser = useCallback(async (record: User) => {
    if (!selectedRole) return;
    try {
      await deleteUser({
        role_id: selectedRole.id,
        user_ids: [record.id]
      });
      message.success(t('common.delSuccess'));
      fetchUsersByRole(selectedRole, currentPage, pageSize);
    } catch (error) {
      console.error('Failed:', error);
      message.error(t('common.delFailed'));
    }
  }, [selectedRole, currentPage, pageSize, deleteUser, fetchUsersByRole, t]);

  const handleBatchDeleteUsers = useCallback(async () => {
    if (!selectedRole || selectedUserKeys.length === 0) return false;

    try {
      setDeleteLoading(true);
      await deleteUser({
        role_id: selectedRole.id,
        user_ids: selectedUserKeys,
      });
      message.success(t('common.delSuccess'));
      fetchUsersByRole(selectedRole, currentPage, pageSize);
      setSelectedUserKeys([]);
      return true;
    } catch (error) {
      console.error('Failed to delete users in batch:', error);
      message.error(t('common.delFailed'));
      return false;
    } finally {
      setDeleteLoading(false);
    }
  }, [selectedRole, selectedUserKeys, currentPage, pageSize, deleteUser, fetchUsersByRole, t]);

  return {
    tableData,
    loading,
    currentPage,
    pageSize,
    total,
    selectedUserKeys,
    setSelectedUserKeys,
    allUserList,
    allUserLoading,
    deleteLoading,
    fetchUsersByRole,
    fetchAllUsers,
    handleTableChange,
    handleUserSearch,
    handleAddUser,
    handleDeleteUser,
    handleBatchDeleteUsers
  };
}

interface UsePermissionTabParams {
  selectedRole: Role | null;
  t: (key: string) => string;
}

export function usePermissionTab({ selectedRole, t }: UsePermissionTabParams) {
  const [permissionsCheckedKeys, setPermissionsCheckedKeys] = useState<{ [key: string]: string[] }>({});
  const [loading, setLoading] = useState(false);
  const savedKeysRef = useRef<Record<string, string[]>>({});
  const savedSignatureRef = useRef('');

  const { getRoleMenus, setRoleMenus } = useRoleApi();

  const acceptPermissionsCheckedKeys = useCallback((keys: Record<string, string[]>) => {
    savedKeysRef.current = Object.fromEntries(
      Object.entries(keys).map(([menuName, operations]) => [menuName, [...operations]]),
    );
    savedSignatureRef.current = permissionSelectionSignature(keys);
    setPermissionsCheckedKeys(keys);
  }, []);

  const revertPermissionsCheckedKeys = useCallback(() => {
    setPermissionsCheckedKeys(savedKeysRef.current);
  }, []);

  const fetchRolePermissions = useCallback(async (role: Role) => {
    setLoading(true);
    try {
      const permissions = await getRoleMenus({ params: { role_id: role.id } });
      const permissionsMap: Record<string, string[]> = permissions.reduce((acc: Record<string, string[]>, item: string) => {
        const [name, ...operations] = item.split('-');
        if (!acc[name]) acc[name] = [];
        acc[name].push(...operations);
        return acc;
      }, {});
      acceptPermissionsCheckedKeys(permissionsMap);
    } catch (error) {
      console.error(`${t('common.fetchFailed')}:`, error);
    } finally {
      setLoading(false);
    }
  }, [acceptPermissionsCheckedKeys, getRoleMenus, t]);

  const handleConfirmPermissions = useCallback(async () => {
    if (!selectedRole) return;

    setLoading(true);
    try {
      const menus = Object.entries(permissionsCheckedKeys).flatMap(([menuName, operations]) =>
        operations.map(operation => `${menuName}-${operation}`)
      );
      await setRoleMenus({
        role_id: selectedRole.id,
        role_name: selectedRole.name,
        menus
      });
      acceptPermissionsCheckedKeys(permissionsCheckedKeys);
      invalidateAppMenus();
      message.success(t('common.updateSuccess'));
    } catch (error) {
      console.error('Failed:', error);
      message.error(t('common.updateFail'));
    } finally {
      setLoading(false);
    }
  }, [acceptPermissionsCheckedKeys, selectedRole, permissionsCheckedKeys, setRoleMenus, t]);

  const permissionsDirty = permissionSelectionSignature(permissionsCheckedKeys) !== savedSignatureRef.current;

  return {
    permissionsCheckedKeys,
    setPermissionsCheckedKeys,
    acceptPermissionsCheckedKeys,
    revertPermissionsCheckedKeys,
    permissionsDirty,
    loading,
    fetchRolePermissions,
    handleConfirmPermissions
  };
}

interface UseOrganizationTabParams {
  selectedRole: Role | null;
  t: (key: string) => string;
}

export function useOrganizationTab({ selectedRole, t }: UseOrganizationTabParams) {
  const [groupTableData, setGroupTableData] = useState<Group[]>([]);
  const [loading, setLoading] = useState(false);
  const [groupCurrentPage, setGroupCurrentPage] = useState(1);
  const [groupPageSize, setGroupPageSize] = useState(10);
  const [groupTotal, setGroupTotal] = useState(0);
  const [selectedGroupKeys, setSelectedGroupKeys] = useState<React.Key[]>([]);
  const [deleteLoading, setDeleteLoading] = useState(false);

  const { getRoleGroups, addRoleGroups, deleteRoleGroups } = useRoleApi();

  const fetchRoleGroups = useCallback(async (role: Role, page: number, size: number, search?: string) => {
    setLoading(true);
    try {
      const data = await getRoleGroups({
        params: {
          role_id: role.id,
          search,
          page,
          page_size: size
        },
      });
      setGroupTableData(data.items || []);
      setGroupTotal(data.count);
      setGroupCurrentPage(page);
      setGroupPageSize(size);
    } finally {
      setLoading(false);
    }
  }, [getRoleGroups]);

  const handleGroupTableChange = useCallback((page: number, size?: number) => {
    if (!selectedRole) return;
    const newPageSize = size || groupPageSize;
    fetchRoleGroups(selectedRole, page, newPageSize);
  }, [selectedRole, groupPageSize, fetchRoleGroups]);

  const handleGroupSearch = useCallback((value: string) => {
    if (selectedRole) {
      fetchRoleGroups(selectedRole, 1, groupPageSize, value);
    }
  }, [selectedRole, groupPageSize, fetchRoleGroups]);

  const handleAddGroups = useCallback(async (groupIds: number[]) => {
    await addRoleGroups({
      role_id: selectedRole?.id.toString(),
      group_ids: groupIds.map(id => id.toString())
    });
    message.success(t('common.addSuccess'));
    if (selectedRole) {
      fetchRoleGroups(selectedRole, groupCurrentPage, groupPageSize);
    }
  }, [selectedRole, groupCurrentPage, groupPageSize, addRoleGroups, fetchRoleGroups, t]);

  const handleDeleteGroup = useCallback(async (record: Group) => {
    if (!selectedRole) return;
    try {
      await deleteRoleGroups({
        role_id: selectedRole.id.toString(),
        group_ids: [record.id.toString()]
      });
      message.success(t('common.delSuccess'));
      fetchRoleGroups(selectedRole, groupCurrentPage, groupPageSize);
    } catch (error) {
      console.error('Failed:', error);
      message.error(t('common.delFailed'));
    }
  }, [selectedRole, groupCurrentPage, groupPageSize, deleteRoleGroups, fetchRoleGroups, t]);

  const handleBatchDeleteGroups = useCallback(async () => {
    if (!selectedRole || selectedGroupKeys.length === 0) return false;

    try {
      setDeleteLoading(true);
      await deleteRoleGroups({
        role_id: selectedRole.id.toString(),
        group_ids: selectedGroupKeys.map(key => key.toString())
      });
      message.success(t('common.delSuccess'));
      fetchRoleGroups(selectedRole, groupCurrentPage, groupPageSize);
      setSelectedGroupKeys([]);
      return true;
    } catch (error) {
      console.error('Failed to delete groups in batch:', error);
      message.error(t('common.delFailed'));
      return false;
    } finally {
      setDeleteLoading(false);
    }
  }, [selectedRole, selectedGroupKeys, groupCurrentPage, groupPageSize, deleteRoleGroups, fetchRoleGroups, t]);

  return {
    groupTableData,
    loading,
    groupCurrentPage,
    groupPageSize,
    groupTotal,
    selectedGroupKeys,
    setSelectedGroupKeys,
    deleteLoading,
    fetchRoleGroups,
    handleGroupTableChange,
    handleGroupSearch,
    handleAddGroups,
    handleDeleteGroup,
    handleBatchDeleteGroups
  };
}

interface UseRoleModalParams {
  roleForm: FormInstance;
  handleAddRole: (name: string, description: string) => Promise<void>;
  handleUpdateRole: (roleId: number, name: string, description: string) => Promise<void>;
  handleCopyRole: (name: string, description: string, menus: string[]) => Promise<void>;
}

export function useRoleModal({ roleForm, handleAddRole, handleUpdateRole, handleCopyRole }: UseRoleModalParams) {
  const [roleModalOpen, setRoleModalOpen] = useState(false);
  const [isEditingRole, setIsEditingRole] = useState(false);
  const [editingRole, setEditingRole] = useState<Role | null>(null);
  const [copySourceMenus, setCopySourceMenus] = useState<string[]>([]);
  const [isCopyingRole, setIsCopyingRole] = useState(false);
  const [modalLoading, setModalLoading] = useState(false);
  const { getRoleMenus } = useRoleApi();

  const showRoleModal = useCallback((role: Role | null = null) => {
    setIsEditingRole(!!role);
    setEditingRole(role);
    setIsCopyingRole(false);
    setCopySourceMenus([]);
    if (role) {
      roleForm.setFieldsValue({
        roleName: role.name,
        description: role.description ?? '',
      });
    } else {
      roleForm.resetFields();
    }
    setRoleModalOpen(true);
  }, [roleForm]);

  const showCopyRoleModal = useCallback(async (role: Role) => {
    try {
      const menus = await getRoleMenus({ params: { role_id: role.id } });
      setIsEditingRole(false);
      setEditingRole(null);
      setIsCopyingRole(true);
      setCopySourceMenus(Array.isArray(menus) ? menus : []);
      roleForm.setFieldsValue({
        roleName: '',
        description: role.description ?? '',
      });
      setRoleModalOpen(true);
    } catch (error) {
      console.error('Failed:', error);
    }
  }, [roleForm, getRoleMenus]);

  const handleRoleModalSubmit = useCallback(async () => {
    setModalLoading(true);
    try {
      await roleForm.validateFields();
      const roleName = roleForm.getFieldValue('roleName');
      const description = roleForm.getFieldValue('description') ?? '';
      if (isEditingRole && editingRole) {
        await handleUpdateRole(editingRole.id, roleName, description);
      } else if (isCopyingRole) {
        await handleCopyRole(roleName, description, copySourceMenus);
      } else {
        await handleAddRole(roleName, description);
      }
      setRoleModalOpen(false);
    } catch (error) {
      console.error('Failed:', error);
    } finally {
      setModalLoading(false);
    }
  }, [roleForm, isEditingRole, editingRole, isCopyingRole, copySourceMenus, handleAddRole, handleUpdateRole, handleCopyRole]);

  return {
    roleModalOpen,
    setRoleModalOpen,
    isEditingRole,
    modalLoading,
    showRoleModal,
    showCopyRoleModal,
    handleRoleModalSubmit
  };
}
