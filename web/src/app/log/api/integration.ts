import type { K8sDaemonSetToleration } from '@/components/k8s-tolerations/tolerations';
import useApiClient from '@/utils/request';
import React from 'react';
import {
  InstanceInfo,
  IntegrationLogInstance
} from '@/app/log/types/integration';
import { GroupInfo } from '@/app/log/types/integration';
import { cloneDeep } from 'lodash';
import { AxiosRequestConfig } from 'axios';
import {
  ExtractorPublicationStatus,
  GrokPatternCatalogResponse,
  LogExtractorDraft,
  LogExtractorListResponse,
  LogExtractorPreviewResult,
  LogExtractorRule,
  LogExtractorScopeQuery
} from '@/app/log/types/extractor';
import {
  SyslogSourceDeviceListResponse,
  SyslogSourceDeviceQuery
} from '@/app/log/types/syslogSourceDevice';
interface NodeConfigParam {
  configs?: any;
  collect_type?: string;
  collector?: string;
  instances?: Omit<IntegrationLogInstance, 'key'>[];
}

interface GetFieldsParams {
  query?: string;
  scope?: string;
  start_time?: string;
  end_time?: string;
  log_groups?: React.Key[];
}

const useIntegrationApi = () => {
  const { get, post, put, del, patch } = useApiClient();

  return {
    getCollectTypes: async (
      params: {
        collector?: React.Key | null;
        collect_type_id?: React.Key | null;
        add_policy_count?: boolean;
        add_instance_count?: boolean;
        name?: string;
        page?: number;
        page_size?: number;
      } = {},
      config?: AxiosRequestConfig
    ) =>
      await get('/log/collect_types/', {
        params,
        ...config
      }),

    getDisplayCategoryEnum: async () => await get('/log/collect_types/display_category_enum/'),
    getLogNodeList: async (data: {
      cloud_region_id?: number;
      page?: number;
      page_size?: number;
      os?: 'linux' | 'windows';
      is_active?: boolean;
      is_container?: boolean;
    }) => await post('/log/node_mgmt/nodes/', data),

    getCloudRegionProxyAddress: async (data: {
      cloud_region_id?: number | string | null;
    }) => await post('/log/node_mgmt/cloud_region_proxy_address/', data),
    batchCreateInstances: async (data: NodeConfigParam) =>
      await post('/log/collect_instances/batch_create/', data),
    getInstanceList: async (
      data: {
        collect_type_id?: React.Key;
        page?: number;
        page_size?: number;
        name?: string;
        unassigned?: boolean;
      },
      config?: AxiosRequestConfig
    ) => await post('/log/collect_instances/search/', data, config),

    getCollectInstanceStatus: async (data: { instance_id: string }) =>
      await post('/log/collect_instances/collect_status/', data),
    getCollectInstanceStatusPage: async (
      data: { instance_ids: string[] },
      config?: AxiosRequestConfig
    ) =>
      await post(
        '/log/collect_instances/collect_status_page/',
        data,
        config
      ),

    getCloudRegionList: async () => await get('/log/k8s_collect/cloud_region_list/'),
    createK8sInstance: async (
      params: {
        organizations?: React.Key[];
        id?: string;
        name?: string;
        collect_type_id?: React.Key;
      } = {}
    ) => await post('/log/k8s_collect/create_instance/', params),

    getK8sCommand: async (
      params: {
        instance_id?: string;
        cloud_region_id?: React.Key;
        image_registry_prefix?: string;
      } = {}
    ) => await post('/log/k8s_collect/generate_install_command/', params),

    getK8sCollectSetting: async (instanceId: string) =>
      await get('/log/k8s_collect/collect_setting/', {
        params: { instance_id: instanceId }
      }),

    saveK8sCollectSetting: async (data: {
      instance_id?: string;
      cloud_region_id?: React.Key;
      runtime_profile?: 'standard' | 'docker' | 'custom';
      host_log_path?: string;
      docker_container_log_path?: string;
      namespace_patterns?: string;
      pod_patterns?: string;
      image_registry_prefix?: string;
      tolerations?: K8sDaemonSetToleration[] | null;
    }) => await post('/log/k8s_collect/collect_setting/', data),

    checkK8sCollectStatus: async (
      params: {
        instance_id?: string;
      } = {}
    ) => await post('/log/k8s_collect/check_collect_status/', params),

    getInstanceChildConfig: async (data: {
      instance_id?: string | number;
      instance_type?: string;
    }) => await post(`/log/api/node_mgmt/get_instance_asso_config/`, data),

    deleteLogInstance: async (data: {
      instance_ids: any;
      clean_child_config: boolean;
    }) => await post(`/log/collect_instances/remove_collect_instance/`, data),

    clearRemovedCollector: async (data: { instance_id: React.Key }) =>
      await post('/log/collect_instances/clear_removed_collector/', data),
    reassignCollectorNode: async (data: {
      instance_id: React.Key;
      node_id: string;
    }) => await post('/log/collect_instances/reassign_collector_node/', data),

    updateMonitorInstance: async (data: InstanceInfo) =>
      await post('/log/collect_instances/instance_update/', data),
    setInstancesGroup: async (data: {
      instance_ids: React.Key[];
      organizations: React.Key[];
    }) => await post(`/log/collect_instances/set_organizations/`, data),

    getConfigContent: async (data: { ids: React.Key[] }) =>
      await post('/log/collect_configs/get_config_content/', data),
    updateInstanceCollectConfig: async (data: {
      instance_id?: React.Key;
      collect_type_id?: React.Key;
      child: {
        id: string;
        content_data: any;
      };
    }) =>
      await post(
        `/log/collect_configs/update_instance_collect_config/`,
        data
      ),

    getLogStreams: async (
      params: {
        name?: string;
        page?: number;
        page_size?: number;
        collect_type_id?: React.Key;
      } = {}
    ) =>
      await get('/log/log_group/', {
        params
      }),

    createLogStreams: async (data: GroupInfo) => await post(`/log/log_group/`, data),
    updateLogStreams: async (data: GroupInfo) => {
      const params = cloneDeep(data);
      delete params.id;
      return await put(`/log/log_group/${String(data.id)}/`, params);
    },

    deleteLogStream: async (id: React.Key) => await del(`/log/log_group/${String(id)}/`),
    updateDefaultLogStreams: async (data: GroupInfo) => {
      const params = cloneDeep(data);
      delete params.id;
      return await patch(`/log/log_group/${String(data.id)}/`, params);
    },

    getCollectTypesById: async (
      params: {
        collect_type_id?: React.Key | null;
      } = {}
    ) => await get(`/log/collect_types/${String(params.collect_type_id)}`),

    getFields: async (
      params: GetFieldsParams = {},
      config?: AxiosRequestConfig
    ) =>
      await get('/log/collect_types/all_attrs/', {
        params,
        ...config
      }),

    getFieldValues: async (
      params: {
        filed?: string;
        start_time?: string;
        end_time?: string;
        limit?: number;
        log_groups?: React.Key[];
      } = {},
      config?: AxiosRequestConfig
    ) =>
      await get(`/log/search/field_values/`, {
        params,
        ...config
      }),

    getSyslogSourceDevices: async (params: SyslogSourceDeviceQuery) =>
      await get<SyslogSourceDeviceListResponse>(
        '/log/syslog_source_devices/',
        { params }
      ),

    getLogExtractors: async (scope: LogExtractorScopeQuery) =>
      await get<LogExtractorListResponse>('/log/log_extractors/', {
        params: scope
      }),

    getGrokPatterns: async () =>
      await get<GrokPatternCatalogResponse>(
        '/log/log_extractors/grok_patterns/',
        { suppressErrorNotification: true }
      ),

    createLogExtractor: async (data: LogExtractorDraft) =>
      await post<{
        resource: LogExtractorRule;
        publication: ExtractorPublicationStatus;
        generation: number;
      }>('/log/log_extractors/', data),

    updateLogExtractor: async (
      id: number,
      data: LogExtractorDraft
    ) =>
      await put<{
        resource: LogExtractorRule;
        publication: ExtractorPublicationStatus;
        generation: number;
      }>(`/log/log_extractors/${id}/`, data),

    deleteLogExtractor: async (id: number) =>
      await del<{
        generation: number;
        publication: ExtractorPublicationStatus;
      }>(`/log/log_extractors/${id}/`),

    reorderLogExtractors: async (
      scope: LogExtractorScopeQuery,
      ids: number[]
    ) =>
      await post<{
        generation: number;
        publication: ExtractorPublicationStatus;
      }>('/log/log_extractors/reorder/', { ...scope, ids }),

    previewLogExtractor: async (
      data: LogExtractorScopeQuery & {
        event: Record<string, unknown>;
        draft: LogExtractorDraft;
        rule_id?: number;
      }
    ) =>
      await post<LogExtractorPreviewResult>(
        '/log/log_extractors/preview/',
        data
      ),

    getLogExtractorSamples: async (scope: LogExtractorScopeQuery) =>
      await get<unknown>('/log/log_extractors/samples/', {
        params: scope
      }),

    getLogExtractorPublicationStatus: async (
      scope: LogExtractorScopeQuery
    ) =>
      await get<ExtractorPublicationStatus>(
        '/log/log_extractors/publication_status/',
        { params: scope }
      ),

    retryLogExtractorPublication: async (
      scope: LogExtractorScopeQuery
    ) =>
      await post<{
        generation: number;
        publication: ExtractorPublicationStatus;
      }>('/log/log_extractors/retry/', scope)
  };
};

export default useIntegrationApi;
