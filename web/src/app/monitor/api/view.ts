import { useCallback } from 'react';
import useApiClient from '@/utils/request';
import type { RequestConfig } from '@/utils/request';
import { AxiosRequestConfig } from 'axios';
import { SearchParams } from '@/app/monitor/types/search';
import {
  ViewColumnPreference,
  ViewInstanceSearchProps,
} from '@/app/monitor/types/view';
import { InstanceParam } from '@/app/monitor/types';

/** 指标查询类接口由面板自行处理失败态，避免并行请求刷屏 toast。 */
const METRIC_QUERY_REQUEST_CONFIG: RequestConfig = {
  suppressErrorNotification: true,
};

const useViewApi = () => {
  const { get, post, put } = useApiClient();

  // 这些函数会被消费方放进 useEffect/useCallback 依赖数组(如各对象盘的 TopN 取数 effect)。
  // 必须用 useCallback 固定引用,否则每次重渲染都生成新函数 → effect 反复触发 → 重复发起查询。
  const getInstanceQuery = useCallback(
    async (params: SearchParams, config?: RequestConfig) => {
      return await post(
        `/monitor/api/metrics_instance/query_by_metric_range/`,
        params,
        {
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [post]
  );

  const getInstanceInstantQuery = useCallback(
    async (params: SearchParams, config?: RequestConfig) => {
      return await post(
        `/monitor/api/metrics_instance/query_by_metric/`,
        params,
        {
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [post]
  );

  const queryFlowConversations = useCallback(
    async (params: SearchParams, config?: RequestConfig) => {
      return await post(
        `/monitor/api/metrics_instance/query_flow_conversations/`,
        params,
        {
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [post]
  );

  const getInstanceSearch = useCallback(
    async (
      objectId: React.Key,
      data: InstanceParam,
      config?: AxiosRequestConfig
    ) => {
      return await post(
        `/monitor/api/monitor_instance/${String(objectId)}/search/`,
        data,
        config
      );
    },
    [post]
  );

  const getInstanceChainStatus = useCallback(
    async (
      objectId: React.Key,
      data: { instance_ids: string[] },
      config?: AxiosRequestConfig
    ) => {
      return await post(
        `/monitor/api/monitor_instance/${String(objectId)}/chain_status/`,
        data,
        {
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [post]
  );

  const getInstanceChain = useCallback(
    async (
      objectId: React.Key,
      instanceId: string,
      focus?: string,
      config?: AxiosRequestConfig
    ) => {
      return await get(
        `/monitor/api/monitor_instance/${String(objectId)}/chain/`,
        {
          params: { instance_id: instanceId, ...(focus ? { focus } : {}) },
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [get]
  );

  const diagnoseInstanceChain = useCallback(
    async (objectId: React.Key, instanceId: string, config?: AxiosRequestConfig) => {
      return await post(
        `/monitor/api/monitor_instance/${String(objectId)}/chain/diagnose/`,
        { instance_id: instanceId },
        {
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [post]
  );

  const getInstanceDisplayMetrics = useCallback(
    async (
      objectId: React.Key,
      data: {
        instance_ids: string[];
        unassigned?: boolean;
        include_spark?: boolean;
      },
      config?: AxiosRequestConfig
    ) => {
      return await post(
        `/monitor/api/monitor_instance/${String(objectId)}/display_metrics/`,
        data,
        {
          ...METRIC_QUERY_REQUEST_CONFIG,
          ...config,
        }
      );
    },
    [post]
  );

  const getInstanceQueryParams = useCallback(
    async (
      name: string,
      params: {
        monitor_object_id?: React.Key;
      } = {},
      config?: AxiosRequestConfig
    ) => {
      return await get(
        `/monitor/api/monitor_instance/query_params_enum/${name}/`,
        {
          params,
          ...config,
        }
      );
    },
    [get]
  );

  const getMetricsInstanceQuery = useCallback(
    async (params: ViewInstanceSearchProps) => {
      return await get(`/monitor/api/metrics_instance/query_by_instance/`, {
        params,
      });
    },
    [get]
  );

  const getViewColumnPreference = useCallback(
    async (objectId: React.Key, config?: AxiosRequestConfig) => {
      return await get<ViewColumnPreference | null>(
        `/monitor/api/monitor_object/${String(objectId)}/view_column_preference/`,
        config
      );
    },
    [get]
  );

  const saveViewColumnPreference = useCallback(
    async (
      objectId: React.Key,
      fieldKeys: string[],
      fixedFieldKeys: string[] = []
    ) => {
      return await put<ViewColumnPreference>(
        `/monitor/api/monitor_object/${String(objectId)}/view_column_preference/`,
        { field_keys: fieldKeys, fixed_field_keys: fixedFieldKeys }
      );
    },
    [put]
  );

  return {
    getInstanceQuery,
    getInstanceInstantQuery,
    queryFlowConversations,
    getInstanceSearch,
    getInstanceDisplayMetrics,
    getInstanceChainStatus,
    getInstanceChain,
    diagnoseInstanceChain,
    getInstanceQueryParams,
    getMetricsInstanceQuery,
    getViewColumnPreference,
    saveViewColumnPreference,
  };
};

export default useViewApi;
