import useApiClient from '@/utils/request';

export const useIncidentsApi = () => {
  const { get, post, patch, del } = useApiClient();

  return {
    getIncidentList: async (params: any) => get('/alerts/api/incident/', { params }),
    getIncidentDetail: async (id: string) => get(`/alerts/api/incident/${id}/`),
    createIncidentDetail: async (params: any) => post(`/alerts/api/incident/`, params),
    modifyIncidentDetail: async (id: string, params: any) => patch(`/alerts/api/incident/${id}/`, params),
    incidentActionOperate: async (actionType: string, params: any) => {
      // Operator endpoints return per-item messages in `data`; callers render them.
      return post(`/alerts/api/incident/operator/${actionType}/`, params, {
        suppressErrorNotification: true,
      });
    },

    getIncidentUpdates: async (incidentPk: string, params?: any) =>
      get(`/alerts/api/incident/${incidentPk}/updates/`, { params }),
    createIncidentUpdate: async (incidentPk: string, data: any) =>
      post(`/alerts/api/incident/${incidentPk}/updates/`, data),
    editIncidentUpdate: async (incidentPk: string, updateId: number, data: any) =>
      patch(`/alerts/api/incident/${incidentPk}/updates/${updateId}/`, data),
    deleteIncidentUpdate: async (incidentPk: string, updateId: number) =>
      del(`/alerts/api/incident/${incidentPk}/updates/${updateId}/`),
    toggleKeyInfo: async (incidentPk: string, updateId: number) =>
      post(`/alerts/api/incident/${incidentPk}/updates/${updateId}/key_info/`),
    getDiagnosis: async (incidentPk: string) => get(`/alerts/api/incident/${incidentPk}/updates/diagnosis/`),
    addAlertsToIncident: async (incidentId: string, alertIds: number[]) =>
      post(`/alerts/api/incident/${incidentId}/alerts/add/`, {
        alert: alertIds,
      }),

    removeAlertsFromIncident: async (incidentId: string, alertIds: number[]) =>
      post(`/alerts/api/incident/${incidentId}/alerts/remove/`, {
        alert: alertIds,
      }),

    getImpactTopology: async (incidentId: string, instUuids: string[]) =>
      post(`/alerts/api/incident/${incidentId}/impact_topology/`, {
        inst_uuids: instUuids,
      }, {
        suppressErrorNotification: true,
      }),

    getImpactTopologyAlerts: async (incidentId: string, instUuid: string, page: number) =>
      post(`/alerts/api/incident/${incidentId}/impact_topology_alerts/`, {
        inst_uuid: instUuid,
        page,
      }, {
        suppressErrorNotification: true,
      }),
  };
};
