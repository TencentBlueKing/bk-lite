import { bindPost } from '@/utils/bindRequest';
import useApiClient from '@/utils/request';
import type {
  BatchUpdateUsersParams,
  BatchUpdateUsersResponse,
  ChangeUserStatusParams,
  ChangeUserStatusResponse,
  UserImportResult,
} from '@/app/system-manager/types/user';

export const useUserApi = () => {
  const { get, post } = useApiClient();

  function getUsersList(params: any) {
    return get('/system_mgmt/user/search_user_list/', { params });
  }
  function getUserIdAll() {
    return get('/system_mgmt/user/user_id_all/');
  }
  async function getOrgTree() {
    return await get('/system_mgmt/group/search_group_list/');
  }
  async function getClientDetail(params: any) {
    return await get('/core/api/get_client_detail/', params);
  }
  const getRoleList = bindPost<any>(post, '/system_mgmt/role/get_role_tree/');
  const getUserDetail = bindPost<any>(post, '/system_mgmt/user/get_user_detail/');
  const addUser = bindPost<any>(post, `/system_mgmt/user/create_user/`);
  const editUser = bindPost<any>(post, `/system_mgmt/user/update_user/`);
  const deleteUser = bindPost<any>(post, `/system_mgmt/user/delete_user/`);
  const setUserPassword = bindPost<any>(post, `/system_mgmt/user/reset_password/`);
  const changeUserStatus = bindPost<ChangeUserStatusParams, ChangeUserStatusResponse>(
    post,
    `/system_mgmt/user/change_status/`
  );
  const batchUpdateUsers = bindPost<BatchUpdateUsersParams, BatchUpdateUsersResponse>(
    post,
    '/system_mgmt/user/batch_update_users/'
  );
  const importUsers = bindPost<{ group_id: number; file_name: string; users: any[] }, UserImportResult>(
    post,
    `/system_mgmt/user/import_users/`
  );
  return {
    getUsersList,
    getUserIdAll,
    getOrgTree,
    getClientDetail,
    getRoleList,
    getUserDetail,
    editUser,
    addUser,
    deleteUser,
    setUserPassword,
    changeUserStatus,
    batchUpdateUsers,
    importUsers,
  }
}
