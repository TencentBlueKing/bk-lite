import { useCallback, useMemo } from 'react';
import type { AxiosRequestConfig } from 'axios';
import useApiClient, { type RequestConfig } from '@/utils/request';
import type { InstanceParam } from '@/app/monitor/types';
import type { SearchParams } from '@/app/monitor/types/search';
import type { ViewColumnPreference, ViewInstanceSearchProps } from '@/app/monitor/types/view';

/** 面板自行处理指标失败，调用方仍可显式开启错误提示。 */
const metricConfig = (config?: AxiosRequestConfig, metricRequestSlot = false) => ({
  suppressErrorNotification: true,
  ...config,
  ...(metricRequestSlot ? { metricRequestSlot: true } : {}),
});

const useViewApi = () => {
  const { get, post, put } = useApiClient();

  // 看板用这些函数触发取数 effect，只在对应请求方法变更时重建引用。
  const actions = useMemo(() => {
    const query = (endpoint: string, metricRequestSlot = false) => async (params: SearchParams, config?: RequestConfig) =>
      await post(`/monitor/api/metrics_instance/${endpoint}/`, params, metricConfig(config, metricRequestSlot));

    return {
      getInstanceQuery: query('query_by_metric_range', true),
      getInstanceInstantQuery: query('query_by_metric', true),
      queryFlowConversations: query('query_flow_conversations'),
      getInstanceSearch: async (objectId: React.Key, data: InstanceParam, config?: AxiosRequestConfig) =>
        await post(`/monitor/api/monitor_instance/${String(objectId)}/search/`, data, { ...config, metricRequestSlot: true }),
      getInstanceChainStatus: async (
        objectId: React.Key,
        data: { instance_ids: string[] },
        config?: AxiosRequestConfig
      ) => await post(`/monitor/api/monitor_instance/${String(objectId)}/chain_status/`, data, metricConfig(config, true)),
      diagnoseInstanceChain: async (objectId: React.Key, instanceId: string, config?: AxiosRequestConfig) =>
        await post(
          `/monitor/api/monitor_instance/${String(objectId)}/chain/diagnose/`,
          { instance_id: instanceId },
          metricConfig(config, true)
        ),
      getInstanceDisplayMetrics: async (
        objectId: React.Key,
        data: { instance_ids: string[]; unassigned?: boolean; include_spark?: boolean },
        config?: AxiosRequestConfig
      ) => await post(`/monitor/api/monitor_instance/${String(objectId)}/display_metrics/`, data, metricConfig(config, true)),
    };
  }, [post]);

  const queries = useMemo(
    () => ({
      getInstanceChain: async (
        objectId: React.Key,
        instanceId: string,
        focus?: string,
        config?: AxiosRequestConfig
      ) =>
        await get(`/monitor/api/monitor_instance/${String(objectId)}/chain/`, {
          params: { instance_id: instanceId, ...(focus ? { focus } : {}) },
          ...metricConfig(config, true),
        }),
      getInstanceQueryParams: async (
        name: string,
        params: { monitor_object_id?: React.Key } = {},
        config?: AxiosRequestConfig
      ) => await get(`/monitor/api/monitor_instance/query_params_enum/${name}/`, { params, ...config }),
      getMetricsInstanceQuery: async (params: ViewInstanceSearchProps) =>
        await get('/monitor/api/metrics_instance/query_by_instance/', { params }),
      getViewColumnPreference: async (objectId: React.Key, config?: AxiosRequestConfig) =>
        await get<ViewColumnPreference | null>(
          `/monitor/api/monitor_object/${String(objectId)}/view_column_preference/`,
          config
        ),
    }),
    [get]
  );

  const saveViewColumnPreference = useCallback(
    async (objectId: React.Key, fieldKeys: string[], fixedFieldKeys: string[] = []) =>
      await put<ViewColumnPreference>(
        `/monitor/api/monitor_object/${String(objectId)}/view_column_preference/`,
        { field_keys: fieldKeys, fixed_field_keys: fixedFieldKeys }
      ),
    [put]
  );

  return {
    getInstanceQuery: actions.getInstanceQuery,
    getInstanceInstantQuery: actions.getInstanceInstantQuery,
    queryFlowConversations: actions.queryFlowConversations,
    getInstanceSearch: actions.getInstanceSearch,
    getInstanceDisplayMetrics: actions.getInstanceDisplayMetrics,
    getInstanceChainStatus: actions.getInstanceChainStatus,
    getInstanceChain: queries.getInstanceChain,
    diagnoseInstanceChain: actions.diagnoseInstanceChain,
    getInstanceQueryParams: queries.getInstanceQueryParams,
    getMetricsInstanceQuery: queries.getMetricsInstanceQuery,
    getViewColumnPreference: queries.getViewColumnPreference,
    saveViewColumnPreference,
  };
};

export default useViewApi;
