import useApiClient from '@/utils/request';
import { SourceFeild } from '@/app/monitor/types/event';
import { AxiosRequestConfig } from 'axios';
import {
  demoMonitorPolicies,
  withMonitorUiDemoFallback,
} from '@/app/monitor/utils/uiDemoMock';

const useEventApi = () => {
  const { get, post, patch, del } = useApiClient();

  return {
    getMonitorEventDetail: async (
      id?: string | number,
      params: {
        page?: number;
        page_size?: number;
      } = {}
    ) =>
      await get(`/monitor/api/monitor_event/query/${id}/`, {
        params,
      }),

    getEventRaw: async (id?: string | number) => await get(`/monitor/api/monitor_event/raw_data/${id}/`),
    getMonitorPolicy: async (
      id?: any,
      params: {
        name?: string;
        page?: number;
        page_size?: number;
        monitor_object_id?: React.Key;
        monitor_instance_id?: string;
      } = {},
      config?: AxiosRequestConfig
    ) => {
      const request = () =>
        get(`/monitor/api/monitor_policy/${id}`, {
          params,
          ...config,
        });
      if (id) return await request();
      return await withMonitorUiDemoFallback(request, () =>
        demoMonitorPolicies(params)
      );
    },

    getPolicyTemplate: async (
      params: {
        monitor_object_name?: string | null;
        plugin_id?: string | number;
      },
      config?: AxiosRequestConfig
    ) => await post('/monitor/api/monitor_policy/template/', params, config),

    bulkCreatePoliciesFromTemplates: async (data: Record<string, unknown>) =>
      await post('/monitor/api/monitor_policy/bulk_create_from_templates/', data),
    savePolicyTemplate: async (data: Record<string, unknown>) =>
      post('/monitor/api/monitor_policy/template/save/', data),
    updatePolicyTemplate: async (data: Record<string, unknown>) =>
      post('/monitor/api/monitor_policy/template/update/', data),
    importPolicyTemplates: async (file: File, overwrite = false) => {
      const data = new FormData();
      data.append('file', file);
      data.append('overwrite', String(overwrite));
      return post('/monitor/api/monitor_policy/template/import/', data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
    },

    exportPolicyTemplates: async (keys: string[]) =>
      post('/monitor/api/monitor_policy/template/export/', { keys }, { responseType: 'blob' }),
    bulkDeletePolicyTemplates: async (keys: string[]) =>
      post('/monitor/api/monitor_policy/template/bulk_delete/', { keys }),
    previewMonitorPolicy: async (
      data: Record<string, unknown>,
      config?: AxiosRequestConfig
    ) => await post('/monitor/api/monitor_policy/preview/', data, config),

    dryRunMonitorPolicy: async (
      data: Record<string, unknown>,
      config?: AxiosRequestConfig
    ) => await post('/monitor/api/monitor_policy/dry_run/', data, config),

    getSystemChannelList: async (
      params: {
        channel_type?: string;
        channel_method?: string;
      } = {}
    ) =>
      await get('/monitor/api/system_mgmt/search_channel_list/', {
        params,
      }),

    patchMonitorPolicy: async (
      id: number,
      data: {
        enable?: boolean;
        source?: SourceFeild;
      }
    ) => await patch(`/monitor/api/monitor_policy/${id}/`, data),

    deleteMonitorPolicy: async (id: React.Key) => await del(`/monitor/api/monitor_policy/${String(id)}/`),
    batchDeleteMonitorPolicy: async (ids: React.Key[]) =>
      await post('/monitor/api/monitor_policy/batch_delete/', ids),
    getTemplateObjects: async () => await get('/monitor/api/monitor_policy/template/monitor_object/'),
    getSnapshot: async (
      params: {
        id?: React.Key;
        page?: number;
        page_size?: number;
      } = {}
    ) => {
      const { id, ...rest } = params;
      return await get(`/monitor/api/monitor_alert/snapshots/${String(id)}/`, {
        params: rest,
      });
    },

    getUnitList: async () => await get(`/monitor/api/unit/list/`),
  };
};

export default useEventApi;
