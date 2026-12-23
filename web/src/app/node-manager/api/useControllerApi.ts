import useApiClient from '@/utils/request';
import {
  BulkInstallBatch,
  BulkInstallCopyResult,
  ControllerManualInstallStatusItem,
  CreateBulkInstallParams,
  InstallerManifest,
  InstallerArtifactMetadata,
  InstallPageAdjustParams,
  InstallPageBulkAttempt,
  InstallPageBulkBatch,
  InstallPageListParams,
  InstallPageManualHost,
  InstallPageManualRecord,
  InstallPagePayload,
  InstallPageRemoteNode,
  InstallPageRemoteTask,
  ManualInstallController,
  RetryInstallParams
} from '../types/controller';

/**
 * 控制器管理API Hook
 * 职责：处理控制器相关操作
 */
const useControllerApi = () => {
  const { get, post } = useApiClient();

  return {
    // 获取控制器列表
    getControllerList: async ({
      name,
      search,
      os,
      page,
      page_size
    }: {
      name?: string;
      search?: string;
      os?: string;
      page?: number;
      page_size?: number;
    }) =>
      await get('/node_mgmt/api/controller/', {
        params: { search, os, name, page, page_size }
      }),

    // 控制器安装重试
    retryInstallController: async (params: RetryInstallParams) =>
      await post('/node_mgmt/api/installer/controller/retry/', params),

    // 控制器手动安装
    manualInstallController: async (params: ManualInstallController) =>
      await post(
        '/node_mgmt/api/installer/controller/manual_install/',
        params
      ),

    // 控制器手动安装的节点状态查询
    getManualInstallStatus: async (params: {
      node_ids: React.Key[] | string;
    }): Promise<ControllerManualInstallStatusItem[]> =>
      await post(
        '/node_mgmt/api/installer/controller/manual_install_status/',
        params
      ),

    // 获取手动安装控制器指令
    getInstallCommand: async (params: {
      package_id?: string;
      cloud_region_id?: number;
      os?: string;
      cpu_architecture?: string;
    }): Promise<string> =>
      await post('/node_mgmt/api/installer/get_install_command/', params),

    createBulkInstall: async (
      params: CreateBulkInstallParams
    ): Promise<BulkInstallBatch> =>
      await post(
        '/node_mgmt/api/installer/controller/bulk_install/',
        params
      ),

    getBulkInstallProgress: async (
      batchId: number | string
    ): Promise<BulkInstallBatch> =>
      await get(
        `/node_mgmt/api/installer/controller/bulk_install/${batchId}/`
      ),

    revokeBulkInstall: async (
      batchId: number | string
    ): Promise<BulkInstallBatch> =>
      await post(
        `/node_mgmt/api/installer/controller/bulk_install/${batchId}/revoke/`,
        {}
      ),

    copyBulkInstall: async (
      batchId: number | string
    ): Promise<BulkInstallCopyResult> =>
      await post(
        `/node_mgmt/api/installer/controller/bulk_install/${batchId}/copy/`,
        {}
      ),

    downloadBulkBootstrap: async (
      batchId: number | string
    ): Promise<Blob> =>
      await get(
        `/node_mgmt/api/installer/controller/bulk_install/${batchId}/bootstrap/`,
        { responseType: 'blob' }
      ),

    listInstallPageRemote: async (
      params: InstallPageListParams
    ): Promise<InstallPagePayload<InstallPageRemoteTask>> =>
      await get('/node_mgmt/api/installer/controller/install_page/remote/', {
        params
      }),

    listInstallPageRemoteNodes: async (
      taskId: number | string,
      params: InstallPageListParams
    ): Promise<InstallPagePayload<InstallPageRemoteNode>> =>
      await get(
        `/node_mgmt/api/installer/controller/install_page/remote/${taskId}/nodes/`,
        { params }
      ),

    retryInstallPage: async (
      taskId: number | string,
      params: RetryInstallParams & { cloud_region_id: number }
    ) =>
      await post(
        `/node_mgmt/api/installer/controller/install_page/remote/${taskId}/retry/`,
        params
      ),

    listInstallPageManual: async (
      params: InstallPageListParams
    ): Promise<InstallPagePayload<InstallPageManualRecord>> =>
      await get('/node_mgmt/api/installer/controller/install_page/manual/', {
        params
      }),

    listInstallPageManualHosts: async (
      recordId: number | string,
      params: InstallPageListParams
    ): Promise<InstallPagePayload<InstallPageManualHost>> =>
      await get(
        `/node_mgmt/api/installer/controller/install_page/manual/${recordId}/hosts/`,
        { params }
      ),

    listInstallPageBulk: async (
      params: InstallPageListParams
    ): Promise<InstallPagePayload<InstallPageBulkBatch>> =>
      await get('/node_mgmt/api/installer/controller/install_page/bulk/', {
        params
      }),

    listInstallPageBulkAttempts: async (
      batchId: number | string,
      params: InstallPageListParams
    ): Promise<InstallPagePayload<InstallPageBulkAttempt>> =>
      await get(
        `/node_mgmt/api/installer/controller/install_page/bulk/${batchId}/attempts/`,
        { params }
      ),

    adjustInstallPageBulk: async (
      batchId: number | string,
      params: InstallPageAdjustParams
    ) =>
      await post(
        `/node_mgmt/api/installer/controller/install_page/bulk/${batchId}/adjust/`,
        params
      ),

    getInstallerManifest: async (): Promise<InstallerManifest> =>
      await get('/node_mgmt/api/installer/manifest/'),
    getInstallerMetadata: async (
      os: string,
      arch?: string
    ): Promise<InstallerArtifactMetadata> =>
      await get(`/node_mgmt/api/installer/metadata/${os}/`, {
        params: arch ? { arch } : undefined
      })
  };
};

export default useControllerApi;
