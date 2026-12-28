import useApiClient from '@/utils/request';
import {
  AlertSourceOption,
  AlertSourceIntegrationGuide,
  K8sRenderParams,
  SnmpTrapNodeListResponse,
  SourceItem,
  TeamSecretsResponse,
  TeamSecretResponse,
} from '@/app/alarm/types/integration';

export const useSourceApi = () => {
  const { get, post } = useApiClient();

  return {
    getAlertSources: async (): Promise<SourceItem[]> => get('/alerts/api/alert_source/'),
    getAlertSourceOptions: async (): Promise<AlertSourceOption[]> =>
      get('/alerts/api/alert_source/options/'),
    getPushSourceIdOptions: async (): Promise<string[]> =>
      get('/alerts/api/push_source_ids/options/'),
    getPushSourceStats: async (id: number | string): Promise<{ id: string; count: number }[]> =>
      get(`/alerts/api/alert_source/${id}/push_source_stats/`),
    getAlertSourcesDetail: async (id: number | string): Promise<SourceItem> =>
      get(`/alerts/api/alert_source/${id}`),
    getAlertSourceIntegrationGuide: async (id: number | string): Promise<AlertSourceIntegrationGuide> =>
      get(`/alerts/api/alert_source/${id}/integration-guide/`),
    getAlertSourceIntegrationMaterial: async (
      id: number | string,
      teamId: string,
    ): Promise<AlertSourceIntegrationGuide> =>
      post(`/alerts/api/alert_source/${id}/integration-material/`, { team_id: teamId }),

    getK8sMeta: async () => get('/alerts/api/alert_source/k8s_meta/'),
    getK8sCloudRegions: async (): Promise<{ id: number; name: string }[]> =>
      get('/alerts/api/alert_source/k8s_cloud_regions/'),
    getK8sReceiverEndpoint: async (cloudRegionId: number): Promise<{ receiver_url: string }> =>
      post('/alerts/api/alert_source/k8s_receiver_endpoint/', { cloud_region_id: cloudRegionId }),
    getAlertSnmpTrapNodeList: async (data: {
      cloud_region_id?: number;
      page?: number;
      page_size?: number;
      is_active?: boolean;
      is_container?: boolean;
    }): Promise<SnmpTrapNodeListResponse> => post('/alerts/api/alert_source/snmp_trap_nodes/', data),

    downloadK8sFile: async (fileKey: string, params: K8sRenderParams) =>
      post(`/alerts/api/alert_source/k8s_download/${fileKey}/`, params, {
        responseType: 'blob',
      }),

    listTeamSecrets: async (sourceId: number | string): Promise<TeamSecretsResponse> =>
      get(`/alerts/api/alert_source/${sourceId}/team_secrets/`),
    addTeamSecret: async (sourceId: number | string, teamId: string): Promise<TeamSecretResponse> =>
      post(`/alerts/api/alert_source/${sourceId}/team_secrets/add/`, { team_id: teamId }),
    revealTeamSecret: async (sourceId: number | string, teamId: string): Promise<TeamSecretResponse> =>
      post(`/alerts/api/alert_source/${sourceId}/team_secrets/reveal/`, { team_id: teamId }),
    regenerateTeamSecret: async (sourceId: number | string, teamId: string): Promise<TeamSecretResponse> =>
      post(`/alerts/api/alert_source/${sourceId}/team_secrets/regenerate/`, { team_id: teamId }),
    removeTeamSecret: async (sourceId: number | string, teamId: string): Promise<void> =>
      post(`/alerts/api/alert_source/${sourceId}/team_secrets/remove/`, { team_id: teamId }),
    getDailyEventStats: async (): Promise<{ today_count: number; yesterday_count: number }> =>
      get('/alerts/api/alert_source/daily_event_stats/'),
  };
};
