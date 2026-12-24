import useApiClient from '@/utils/request';
export const useRoleApi = () => {
  const { get, post, put, del } = useApiClient();
  return {
    getAccessibleGroups: async () => get('/system_mgmt/group_data_rule/accessible_groups/'),
    getRoles: async (params: any) => await post('/system_mgmt/role/search_role_list/', params),
    addRole: async (params: { client_id: string; name: string; description?: string }) =>
      await post('/system_mgmt/role/create_role/', params),
    updateRole: async (params: { role_id: number; role_name: string; description?: string }) =>
      await post('/system_mgmt/role/update_role/', params),
    deleteRole: async (params: any) => await post('/system_mgmt/role/delete_role/', params),
    getUsersByRole: async (params: any) => await get('/system_mgmt/role/search_role_users/', params),
    getAllUser: async () => await get('/system_mgmt/user/user_all/'),
    getRoleMenus: async (params: any) => await get('/system_mgmt/role/get_role_menus/', params),
    getAllMenus: async (params: any) => await get('/system_mgmt/role/get_all_menus/', params),
    setRoleMenus: async (params: { role_id: number; role_name: string; menus: string[] }) =>
      await post('/system_mgmt/role/set_role_menus/', params),
    addUser: async (params: any) => await post('/system_mgmt/role/add_user/', params),
    deleteUser: async (params: any) => await post('/system_mgmt/role/delete_user/', params),
    getGroupDataRule: async (params: any) => await get('/system_mgmt/group_data_rule/', params),
    deleteGroupDataRule: async (params: any) => await del(`/system_mgmt/group_data_rule/${params.id}/`),
    addGroupDataRule: async (params: any) => await post('/system_mgmt/group_data_rule/', params),
    updateGroupDataRule: async (params: any) =>
      await put(`/system_mgmt/group_data_rule/${params.id}/`, params),
    copyGroupDataRule: async (params: { id: string; name: string; app: string; group_id: string }) =>
      await post(`/system_mgmt/group_data_rule/${params.id}/copy/`, params),
    getAppData: async (params: any) => await get('/system_mgmt/group_data_rule/get_app_data/', params),
    getAppModules: async (params: any) => await get('/system_mgmt/group_data_rule/get_app_module/', params),
    addApplication: async (params: any) => await post('/system_mgmt/app/', params),
    updateApplication: async (params: any) => await put(`/system_mgmt/app/${params.id}/`, params),
    deleteApplication: async (params: any) => await del(`/system_mgmt/app/${params.id}/`),
    getRoleGroups: async (params: any) => await get('/system_mgmt/role/get_role_groups/', params),
    addRoleGroups: async (params: any) => await post('/system_mgmt/role/batch_assign_group_roles/', params),
    deleteRoleGroups: async (params: any) => await post('/system_mgmt/role/revoke_group_roles/', params),

    // 新增的菜单管理API
    getCustomMenus: async (params: any) => await get('/system_mgmt/custom_menu_group/', params),
    getCustomMenuDetail: async (params: any) => await get(`/system_mgmt/custom_menu_group/${params.id}/`),
    addCustomMenu: async (params: any) => await post('/system_mgmt/custom_menu_group/', params),
    updateCustomMenu: async (params: any) => await put(`/system_mgmt/custom_menu_group/${params.id}/`, params),
    deleteCustomMenu: async (params: any) => await del(`/system_mgmt/custom_menu_group/${params.id}/`),
    toggleCustomMenuStatus: async (params: any) =>
      await post(`/system_mgmt/custom_menu_group/${params.id}/change_enable/`, { is_enabled: params.is_enabled }),
    copyCustomMenu: async (params: any) =>
      await post(`/system_mgmt/custom_menu_group/${params.id}/copy/`, params)
  };
};
