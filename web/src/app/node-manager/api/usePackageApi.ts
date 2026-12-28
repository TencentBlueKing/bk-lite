import useApiClient from '@/utils/request';

// 包管理相关类型和接口
export interface PackageParams {
  os: string;
  cpu_architecture?: string;
  type: string;
  name: string;
  version?: string;
  object: string;
  file: File;
}

/**
 * 包管理API Hook
 * 职责：处理包的上传、删除和列表获取
 */
const usePackageApi = () => {
  const { get, post, del } = useApiClient();

  return {
    // 获取包列表
    getPackageList: async (params: {
      object?: string;
      os?: string;
      cpu_architecture?: string;
      type?: string;
      page?: number;
      page_size?: number;
    }) => await get('/node_mgmt/api/package', { params }),

    // 上传包
    uploadPackage: async (data: PackageParams) =>
      await post('/node_mgmt/api/package', data, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      }),

    // 删除包
    deletePackage: async (id: number) => await del(`/node_mgmt/api/package/${id}`),
    previewCollectorRelease: async (file: File) => {
      const data = new FormData();
      data.append('file', file);
      return await post('/node_mgmt/api/package/release/preview/', data, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
        suppressErrorNotification: true,
      });
    },

    applyCollectorRelease: async (params: {
      token: string;
      confirms?: string[];
    }) =>
      await post('/node_mgmt/api/package/release/apply/', params, {
        suppressErrorNotification: true,
      }),

    discardCollectorRelease: async (token: string) =>
      await post(
        '/node_mgmt/api/package/release/discard/',
        { token },
        { suppressErrorNotification: true }
      ),

    restoreCollectorRelease: async (collector: string) =>
      await post('/node_mgmt/api/package/release/restore/', { collector }),
  };
};

export default usePackageApi;
