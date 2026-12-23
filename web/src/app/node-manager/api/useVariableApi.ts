import useApiClient from '@/utils/request';

/**
 * 环境变量管理API Hook
 * 职责：处理云区域环境变量的CRUD操作
 */
const useVariableApi = () => {
  const { get, post, del, patch } = useApiClient();

  return {
    // 获取变量列表
    getVariableList: async (params: {
      cloud_region_id: number;
      search?: string;
      page?: number;
      page_size?: number;
    }) => await get('/node_mgmt/api/sidecar_env/', { params }),

    // 创建环境变量
    createVariable: async (data: {
      key: string;
      value?: string;
      description?: string;
      cloud_region_id: number;
      type?: string;
    }) => await post('/node_mgmt/api/sidecar_env/', data),

    // 部分更新环境变量
    updateVariable: async (
      id: number,
      data: {
        key: string;
        value?: string;
        description?: string;
        type?: string;
      }
    ) => await patch(`/node_mgmt/api/sidecar_env/${id}/`, data),

    // 删除环境变量
    deleteVariable: async (id: string) => await del(`/node_mgmt/api/sidecar_env/${id}/`),
  };
};

export default useVariableApi;
