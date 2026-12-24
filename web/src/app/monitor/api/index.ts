import { useCallback } from 'react';
import useApiClient, { type RequestConfig } from '@/utils/request';
import { METRIC_CATALOG_PAGE_SIZE, readMetricCatalogPage } from './fetchMetricCatalogPages';
import React from 'react';
import { AxiosRequestConfig } from 'axios';
import {
  GroupInfo,
  InstanceParam,
  MetricItem
} from '@/app/monitor/types';
import { useMonitorObjects } from '@/app/module-link/useMonitorObjects';
import {
  demoMonitorAlerts,
  withMonitorUiDemoFallback,
} from '@/app/monitor/utils/uiDemoMock';

export interface MetricsParam {
  monitor_object_id?: React.Key;
  monitor_plugin_id?: string | number;
  monitor_object_name?: string;
  id?: React.Key;
  id_in?: string;
  name?: string;
  name_in?: string;
  keyword?: string;
  include_ifmib?: boolean;
  is_ifmib?: boolean;
  page?: number;
  page_size?: number;
}

export interface MetricCatalogPage<T> {
  count: number;
  items: T[];
  metric_groups?: MetricCatalogGroup[];
}

export interface MetricCatalogGroup extends GroupInfo {
  id: number;
  monitor_plugin?: React.Key;
  display_name?: string;
  is_pre?: boolean;
}

const useMonitorApi = () => {
  const { get, patch, post } = useApiClient();

  const getMetricCatalogPage = useCallback(async <T,>(
    url: string,
    params: MetricsParam,
    config?: RequestConfig
  ): Promise<MetricCatalogPage<T>> => {
    const response: unknown = await get(url, {
      ...config,
      params: {
        ...params,
        page: params.page ?? 1,
        page_size: params.page_size ?? METRIC_CATALOG_PAGE_SIZE
      }
    });
    return readMetricCatalogPage<T>(response);
  }, [get]);

  const getMonitorMetrics = useCallback(async (
    params: MetricsParam = {},
    config?: RequestConfig
  ) => {
    return getMetricCatalogPage<MetricItem>(
      `/monitor/api/metrics/`,
      params,
      { ...config, metricRequestSlot: true }
    );
  }, [getMetricCatalogPage]);

  const getMetricsGroup = useCallback(async (
    params: MetricsParam = {},
    config?: AxiosRequestConfig
  ) => {
    return getMetricCatalogPage<MetricCatalogGroup>(
      `/monitor/api/metrics_group/`,
      params,
      config
    );
  }, [getMetricCatalogPage]);

  const getMonitorObject = useMonitorObjects(get);

  const getMonitorAlert = useCallback(async (
    params: {
      status_in?: string | string[];
      level_in?: string;
      monitor_instance_id?: string;
      process_host_id?: string;
      monitor_objects?: React.Key;
      content?: string;
      page?: number;
      page_size?: number;
      created_at_after?: string;
      created_at_before?: string;
      my_alert?: number | string;
    } = {},
    config?: AxiosRequestConfig
  ) => {
    return await withMonitorUiDemoFallback(
      () => get(`/monitor/api/monitor_alert/`, {
        params,
        ...config
      }),
      () => demoMonitorAlerts(params as Record<string, unknown>)
    );
  }, [get]);

  const getInstanceList = useCallback(async (
    objectId?: React.Key,
    params: InstanceParam = {},
    config?: AxiosRequestConfig
  ) => {
    const { instance_id_in, ...rest } = params;
    return await get(`/monitor/api/monitor_instance/${String(objectId)}/list/`, {
      params: {
        ...rest,
        ...(instance_id_in?.length
          ? { instance_id_in: JSON.stringify(instance_id_in) }
          : {}),
      },
      ...config,
      metricRequestSlot: true
    });
  }, [get]);

  const lookupInstance = useCallback(async (
    params: { instance_id: string },
    config?: AxiosRequestConfig
  ) => {
    return await get(`/monitor/api/monitor_instance/lookup/`, {
      params,
      ...config
    });
  }, [get]);

  const getEffectivePlugins = useCallback(async (
    objectId?: React.Key,
    params: {
      instance_id?: string;
    } = {},
    config?: AxiosRequestConfig
  ) => {
    return await get(`/monitor/api/monitor_instance/${String(objectId)}/effective_plugins/`, {
      params,
      ...config,
      metricRequestSlot: true
    });
  }, [get]);

  const getMonitorPlugin = useCallback(async (
    params: {
      monitor_object_id?: React.Key | null;
      monitor_object_type?: string | null;
      keyword?: string;
      page?: number;
      page_size?: number;
    } = {},
    config?: AxiosRequestConfig
  ) => {
    return await get('/monitor/api/monitor_plugin/', {
      params,
      ...config,
      metricRequestSlot: true
    });
  }, [get]);

  return {
    getMonitorMetrics,
    getMetricsGroup,
    getMonitorObject,
    getMonitorAlert,
    getInstanceList,
    lookupInstance,
    getEffectivePlugins,
    getMonitorPlugin,
    patchMonitorAlert: async (
      id: React.Key,
      data: {
        status?: string;
      }
    ) => await patch(`/monitor/api/monitor_alert/${String(id)}/`, data),

    claimMonitorAlert: async (id: React.Key) => await post(`/monitor/api/monitor_alert/${String(id)}/claim/`),
    assignMonitorAlert: async (
      id: React.Key,
      handlers: Array<string | number>
    ) =>
      await post(`/monitor/api/monitor_alert/${String(id)}/assign/`, {
        handlers
      }),

    reassignMonitorAlert: async (
      id: React.Key,
      handlers: Array<string | number>
    ) =>
      await post(`/monitor/api/monitor_alert/${String(id)}/reassign/`, {
        handlers
      }),

    getAllUsers: async (organizationIds?: Array<string | number>) => {
      const params =
        organizationIds && organizationIds.length
          ? { organization_ids: organizationIds.join(',') }
          : undefined;
      return await get(`/monitor/api/system_mgmt/user_all/`, { params });
    },

    getUnitList: async () => await get(`/monitor/api/unit/list`),
    getVmMetricNames: async (params: {
      monitor_object_id: React.Key;
      monitor_plugin_id: React.Key;
      keyword?: string;
    }) => await get(`/monitor/api/metrics/vm-metric-names/`, { params }),

    testMetricQuery: async (data: {
      query: string;
      monitor_object_id?: React.Key;
      monitor_plugin_id?: React.Key;
    }) =>
      await post(`/monitor/api/metrics/test_query/`, data, {
        suppressErrorNotification: true
      })
  };
};

export default useMonitorApi;
