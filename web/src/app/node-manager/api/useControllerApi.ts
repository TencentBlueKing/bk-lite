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

  // 获取控制器列表
  const getControllerList = async ({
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
  }) => {
    return await get('/node_mgmt/api/controller/', {
      params: { search, os, name, page, page_size }
    });
  };

  // 控制器安装重试
  const retryInstallController = async (params: RetryInstallParams) => {
    return await post('/node_mgmt/api/installer/controller/retry/', params);
  };

  // 控制器手动安装
  const manualInstallController = async (params: ManualInstallController) => {
    return await post(
      '/node_mgmt/api/installer/controller/manual_install/',
      params
    );
  };

  // 控制器手动安装的节点状态查询

  const getManualInstallStatus = async (params: {
    node_ids: React.Key[] | string;
  }): Promise<ControllerManualInstallStatusItem[]> => {
    return await post(
      '/node_mgmt/api/installer/controller/manual_install_status/',
      params
    );
  };

  // 获取手动安装控制器指令
  const getInstallCommand = async (params: {
    package_id?: string;
    cloud_region_id?: number;
    os?: string;
    cpu_architecture?: string;
  }): Promise<string> => {
    return await post('/node_mgmt/api/installer/get_install_command/', params);
  };

  const createBulkInstall = async (
    params: CreateBulkInstallParams
  ): Promise<BulkInstallBatch> => {
    return await post(
      '/node_mgmt/api/installer/controller/bulk_install/',
      params
    );
  };

  const getBulkInstallProgress = async (
    batchId: number | string
  ): Promise<BulkInstallBatch> => {
    return await get(
      `/node_mgmt/api/installer/controller/bulk_install/${batchId}/`
    );
  };

  const revokeBulkInstall = async (
    batchId: number | string
  ): Promise<BulkInstallBatch> => {
    return await post(
      `/node_mgmt/api/installer/controller/bulk_install/${batchId}/revoke/`,
      {}
    );
  };

  const copyBulkInstall = async (
    batchId: number | string
  ): Promise<BulkInstallCopyResult> => {
    return await post(
      `/node_mgmt/api/installer/controller/bulk_install/${batchId}/copy/`,
      {}
    );
  };

  const listInstallPageRemote = async (
    params: InstallPageListParams
  ): Promise<InstallPagePayload<InstallPageRemoteTask>> => {
    return await get('/node_mgmt/api/installer/controller/install_page/remote/', {
      params
    });
  };

  const listInstallPageRemoteNodes = async (
    taskId: number | string,
    params: InstallPageListParams
  ): Promise<InstallPagePayload<InstallPageRemoteNode>> => {
    return await get(
      `/node_mgmt/api/installer/controller/install_page/remote/${taskId}/nodes/`,
      { params }
    );
  };

  const retryInstallPage = async (
    taskId: number | string,
    params: RetryInstallParams & { cloud_region_id: number }
  ) => {
    return await post(
      `/node_mgmt/api/installer/controller/install_page/remote/${taskId}/retry/`,
      params
    );
  };

  const listInstallPageManual = async (
    params: InstallPageListParams
  ): Promise<InstallPagePayload<InstallPageManualRecord>> => {
    return await get('/node_mgmt/api/installer/controller/install_page/manual/', {
      params
    });
  };

  const listInstallPageManualHosts = async (
    recordId: number | string,
    params: InstallPageListParams
  ): Promise<InstallPagePayload<InstallPageManualHost>> => {
    return await get(
      `/node_mgmt/api/installer/controller/install_page/manual/${recordId}/hosts/`,
      { params }
    );
  };

  const listInstallPageBulk = async (
    params: InstallPageListParams
  ): Promise<InstallPagePayload<InstallPageBulkBatch>> => {
    return await get('/node_mgmt/api/installer/controller/install_page/bulk/', {
      params
    });
  };

  const listInstallPageBulkAttempts = async (
    batchId: number | string,
    params: InstallPageListParams
  ): Promise<InstallPagePayload<InstallPageBulkAttempt>> => {
    return await get(
      `/node_mgmt/api/installer/controller/install_page/bulk/${batchId}/attempts/`,
      { params }
    );
  };

  const adjustInstallPageBulk = async (
    batchId: number | string,
    params: InstallPageAdjustParams
  ) => {
    return await post(
      `/node_mgmt/api/installer/controller/install_page/bulk/${batchId}/adjust/`,
      params
    );
  };

  const downloadBulkBootstrap = async (
    batchId: number | string
  ): Promise<Blob> => {
    return await get(
      `/node_mgmt/api/installer/controller/bulk_install/${batchId}/bootstrap/`,
      { responseType: 'blob' }
    );
  };

  const getInstallerManifest = async (): Promise<InstallerManifest> => {
    return await get('/node_mgmt/api/installer/manifest/');
  };

  const getInstallerMetadata = async (
    os: string,
    arch?: string
  ): Promise<InstallerArtifactMetadata> => {
    return await get(`/node_mgmt/api/installer/metadata/${os}/`, {
      params: arch ? { arch } : undefined
    });
  };

  return {
    getControllerList,
    retryInstallController,
    manualInstallController,
    getManualInstallStatus,
    getInstallCommand,
    createBulkInstall,
    getBulkInstallProgress,
    revokeBulkInstall,
    copyBulkInstall,
    downloadBulkBootstrap,
    listInstallPageRemote,
    listInstallPageRemoteNodes,
    retryInstallPage,
    listInstallPageManual,
    listInstallPageManualHosts,
    listInstallPageBulk,
    listInstallPageBulkAttempts,
    adjustInstallPageBulk,
    getInstallerManifest,
    getInstallerMetadata
  };
};

export default useControllerApi;
