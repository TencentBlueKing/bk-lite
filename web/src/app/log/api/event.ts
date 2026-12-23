import useApiClient from '@/utils/request';
import React from 'react';
import { LogAlertParams, StrategyFields } from '@/app/log/types/event';
import { AxiosRequestConfig } from 'axios';

const useLogEventApi = () => {
  const { get, post, del, put, patch } = useApiClient();

  return {
    createPolicy: async (data: StrategyFields) => await post('/log/policy/', data),
    dryRunPolicy: async (data: StrategyFields) => await post('/log/policy/dry_run/', data),
    getPolicy: async (
      id?: React.Key,
      params: {
        name?: string;
        page?: number;
        page_size?: number;
        collect_type?: React.Key;
      } = {},
      config?: AxiosRequestConfig
    ) =>
      await get(`/log/policy/${String(id)}`, {
        params,
        ...config,
      }),

    getSystemChannelList: async () => await get('/log/system_mgmt/search_channel_list/'),
    patchPolicy: async (data: StrategyFields) => {
      const { id, ...rest } = data;
      return await patch(`/log/policy/${id}/`, rest);
    },

    updatePolicy: async (data: StrategyFields) => {
      const { id, ...rest } = data;
      return await put(`/log/policy/${id}/`, rest);
    },

    deletePolicy: async (id: React.Key) => await del(`/log/policy/${String(id)}/`),
    getLogAlert: async (
      params: LogAlertParams = {},
      config?: AxiosRequestConfig
    ) =>
      await get(`/log/alert/`, {
        params,
        ...config,
      }),

    getLogAlertStats: async (
      params: LogAlertParams = {},
      config?: AxiosRequestConfig
    ) =>
      await get(`/log/alert/stats/`, {
        params,
        ...config,
      }),

    patchLogAlert: async (data: LogAlertParams) => {
      const { id, ...rest } = data;
      return await patch(`/log/alert/${String(id)}/`, rest);
    },

    claimLogAlert: async (id: React.Key) => await post(`/log/alert/${String(id)}/claim/`),
    assignLogAlert: async (
      id: React.Key,
      handlers: Array<string | number>
    ) => await post(`/log/alert/${String(id)}/assign/`, { handlers }),

    reassignLogAlert: async (
      id: React.Key,
      handlers: Array<string | number>
    ) => await post(`/log/alert/${String(id)}/reassign/`, { handlers }),

    geEventList: async (
      params: {
        alert_id?: React.Key;
        page?: number;
        page_size?: number;
      } = {}
    ) =>
      await get(`/log/event/`, {
        params,
      }),

    getEventRaw: async (id?: React.Key) =>
      await get(`/log/alert/last_event/`, {
        params: {
          alert_id: id,
        },
      }),

    getEventRawData: async (id?: React.Key) =>
      await get(`/log/event_raw_data/by_event_id/`, {
        params: {
          event_id: id,
        },
      }),

    getAlertSnapshots: async (alertId: React.Key) => await get(`/log/alert/snapshots/${String(alertId)}/`),
  };
};

export default useLogEventApi;
