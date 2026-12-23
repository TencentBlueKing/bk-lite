import { bindDelete, bindQuery, bindUpdate } from '@/utils/bindRequest';
import useApiClient from '@/utils/request';

/**
 * 环境变量管理API Hook
 * 职责：处理云区域环境变量的CRUD操作
 */
const useVariableApi = () => {
  const { get, post, del, patch } = useApiClient();

  return {
    // 获取变量列表
    getVariableList: bindQuery<{
      cloud_region_id: number;
      search?: string;
      page?: number;
      page_size?: number;
    }>(get, '/node_mgmt/api/sidecar_env/'),

    // 创建环境变量
    createVariable: async (data: {
      key: string;
      value?: string;
      description?: string;
      cloud_region_id: number;
      type?: string;
    }) => await post('/node_mgmt/api/sidecar_env/', data),

    // 部分更新环境变量
    updateVariable: bindUpdate<number, {
      key: string;
      value?: string;
      description?: string;
      type?: string;
    }>(patch, '/node_mgmt/api/sidecar_env/'),

    // 删除环境变量
    deleteVariable: bindDelete<string>(del, '/node_mgmt/api/sidecar_env/'),
  };
};

export default useVariableApi;
