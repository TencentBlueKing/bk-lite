import { bindPost } from '@/utils/bindRequest';
import useApiClient from '@/utils/request';
import type {
  ConfigParams,
  ConfigListParams,
} from '@/app/node-manager/types/cloudregion';
import React from 'react';
import { AxiosRequestConfig } from 'axios';

/**
 * 配置管理API Hook
 * 职责：处理采集器配置的增删改查和应用操作
 */
const useConfigApi = () => {
  const { get, post, del, patch } = useApiClient();

  return {
    // 获取配置文件列表
    getConfiglist: async (
      params: ConfigListParams,
      config?: AxiosRequestConfig
    ) =>
      await post(
        '/node_mgmt/api/configuration/config_node_asso/',
        params,
        config
      ),

    // 查询节点信息以及关联的配置
    getAssoNodes: bindPost<ConfigListParams>(post, '/node_mgmt/api/configuration/config_node_asso/'),

    // 获取子配置文件列表
    getChildConfig: async (
      params: {
        collector_config_id: string;
        config_type?: string;
        page?: number;
        page_size?: number;
      },
      config?: AxiosRequestConfig
    ) => await get('/node_mgmt/api/child_config', { params, ...config }),

    // 创建一个配置文件
    createConfig: bindPost<ConfigParams>(post, '/node_mgmt/api/configuration/'),

    // 创建一个子配置文件
    createChildConfig: bindPost<{
      collect_type: string;
      config_type: string;
      content: string;
      collector_config: string;
    }>(post, '/node_mgmt/api/child_config'),

    // 更新子配置内容
    updateChildConfig: async (
      id: string,
      data: {
        collect_type: string;
        config_type: string;
        content: string;
        collector_config: string;
      }
    ) => await patch(`/node_mgmt/api/child_config/${id}`, data),

    // 部分更新配置
    updateConfig: async (id: string, data: ConfigParams) =>
      await patch(`/node_mgmt/api/configuration/${id}/`, data),

    // 删除配置
    deleteConfig: async (id: string) => await del(`/node_mgmt/api/configuration/${id}/`),

    // 应用指定采集器配置文件到指定节点
    applyConfig: async (
      data: {
        node_id?: string;
        collector_configuration_id?: string;
      }[]
    ) =>
      await post(
        '/node_mgmt/api/configuration/apply_to_node/',
        JSON.stringify(data)
      ),

    // 解绑应用
    cancelApply: bindPost<{
      node_id?: string;
      collector_configuration_id?: string;
    }>(post, '/node_mgmt/api/configuration/cancel_apply_to_node/'),

    // 批量删除采集器配置
    batchDeleteCollector: bindPost<{ ids: string[] }>(post, '/node_mgmt/api/configuration/bulk_delete/'),

    // 删除子配置
    deleteSubConfig: async (id: React.Key) => await del(`/node_mgmt/api/child_config/${String(id)}/`),
  };
};

export default useConfigApi;
