import { listCloudRegions } from '@/app/module-link/cloudRegions';
import useApiClient from '@/utils/request';
import type { DeployCloudRegionParams } from '@/app/node-manager/types/cloudregion';

/**
 * 云区域管理API Hook
 * 职责：处理云区域的CRUD操作
 */
const useCloudRegionApi = () => {
  const { get, post, del, patch, put } = useApiClient();

  return {
    // 获取云区域列表
    getCloudList: async () => await listCloudRegions(get),

    // 创建云区域
    createCloudRegion: async (data: {
      name?: string;
      introduction?: string;
      proxy_address?: string;
    }) => await post('/node_mgmt/api/cloud_region/', data),

    // 删除云区域
    deleteCloudRegion: async (id: string | number) => await del(`/node_mgmt/api/cloud_region/${id}`),

    // 更新云区域
    updateCloudIntro: async (
      id: string,
      data: {
        name?: string;
        introduction?: string;
        proxy_address?: string;
      }
    ) => await put(`/node_mgmt/api/cloud_region/${id}/`, data),

    // 更新部分云区域
    updatePartCloudIntro: async (
      id: string,
      data: {
        name?: string;
        introduction?: string;
        proxy_address?: string;
      }
    ) => await patch(`/node_mgmt/api/cloud_region/${id}/`, data),

    // 部署云区域服务
    deployCloudRegion: async (data: DeployCloudRegionParams) =>
      await post('/node_mgmt/api/cloud_region/deploy_services/', data),

    // 获取云区域详情
    getCloudRegionDetail: async (id: string | number) => await get(`/node_mgmt/api/cloud_region/${id}/`),

    // 获取部署指令
    getDeployCommand: async (data = {}) => await post(`/node_mgmt/api/cloud_region/deploy_command/`, data),
    stageCloudRegionProxyAddress: async (
      id: string | number,
      proxyAddress: string
    ) =>
      await post(
        `/node_mgmt/api/cloud_region/${id}/stage_proxy_address/`,
        { proxy_address: proxyAddress }
      ),

    activateCloudRegionProxyAddress: async (id: string | number) =>
      await post(
        `/node_mgmt/api/cloud_region/${id}/activate_proxy_address/`,
        { confirmed: true }
      ),

    cancelCloudRegionProxyAddress: async (id: string | number) =>
      await post(
        `/node_mgmt/api/cloud_region/${id}/cancel_proxy_address/`,
        {}
      ),
  };
};

export default useCloudRegionApi;
