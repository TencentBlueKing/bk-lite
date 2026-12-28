import useApiClient from '@/utils/request';

export const useAlarmApi = () => {
  const { get, post } = useApiClient();

  return {
    getAlarmList: async (params: any) => get('/alerts/api/alerts/', { params }),
    getEventList: async (params: any) => get('/alerts/api/events/', { params }),
    getRelatedAlerts: async (
      alertId: number,
      params?: { time_window?: number; limit?: number }
    ) => get(`/alerts/api/alerts/${alertId}/related/`, { params }),

    alertActionOperate: async (actionType: string, params: any) => {
      // Operator endpoints return per-alert messages in `data`; callers render them.
      return post(`/alerts/api/alerts/operator/${actionType}/`, params, {
        suppressErrorNotification: true,
      });
    },

    previewSourceClose: async (alertIds: string[]) =>
      post(
        '/alerts/api/alerts/source_close_preview/',
        { alert_id: alertIds },
        { suppressErrorNotification: true }
      ),
  };
};
