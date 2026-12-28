import { useCallback } from 'react';
import useApiClient from '@/utils/request';
import { useShareCanvasDetailOverride } from '@/app/ops-analysis/context/shareCanvasDetail';
import { loadPlaybackCanvasDetail, usePlaybackInitialDetail } from '@/app/ops-analysis/context/playbackInitialDetail';

export interface ArchitectureResourceSearchParams {
  keyword: string;
  model_id: string;
  page: number;
  page_size: number;
  case_sensitive: boolean;
}

export const useArchitectureApi = () => {
  const { get, put, post, del } = useApiClient();
  const shareDetailOverride = useShareCanvasDetailOverride();
  const playbackDetail = usePlaybackInitialDetail();

  const getArchitectureModels = useCallback(
    (signal?: AbortSignal) => get('/operation_analysis/api/architecture/models/', signal ? { signal } : undefined),
    [get],
  );

  const searchArchitectureResources = useCallback(
    (params: ArchitectureResourceSearchParams, signal?: AbortSignal) =>
      post(
        '/operation_analysis/api/architecture/resource_search/',
        params,
        signal ? { signal } : undefined,
      ),
    [post],
  );

  const getMonitorLink = useCallback(
    (monitorId: string, signal?: AbortSignal) =>
      get(
        '/operation_analysis/api/architecture/monitor_link/',
        signal
          ? { params: { monitor_id: monitorId }, signal }
          : { params: { monitor_id: monitorId } },
      ),
    [get],
  );

  return {
    getArchitectureDetail: async (id: string | number, signal?: AbortSignal) => {
      if (shareDetailOverride) {
        return shareDetailOverride();
      }
      return loadPlaybackCanvasDetail(playbackDetail, 'architecture', id, (requestSignal) => (
        get(`/operation_analysis/api/architecture/${id}/`, { signal: requestSignal })
      ), signal);
    },

    saveArchitecture: async (id: string | number, data: any) =>
      put(`/operation_analysis/api/architecture/${id}/`, data),
    createArchitecture: async (data: any) => post('/operation_analysis/api/architecture/', data),
    deleteArchitecture: async (id: string | number) => del(`/operation_analysis/api/architecture/${id}/`),
    queryNodeStatus: async (instUuids: string[], signal?: AbortSignal) =>
      post('/operation_analysis/api/architecture/node_status/', {
        inst_uuids: instUuids,
      }, signal ? { signal } : undefined),
    getArchitectureModels,
    searchArchitectureResources,

    queryDisplayMetrics: async (instUuids: string[], signal?: AbortSignal) =>
      post('/operation_analysis/api/architecture/display_metrics/', {
        inst_uuids: instUuids,
      }, signal ? { signal } : undefined),
    getMonitorLink,
  };
};
