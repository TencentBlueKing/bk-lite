import { useCallback, useMemo } from 'react';
import useApiClient from '@/utils/request';

export const useScanApi = () => {
  const { get, post, put, del } = useApiClient();

  const queries = useMemo(
    () => ({
      getScanList: (params?: Record<string, unknown>) => get('/cmdb/api/scan/', { params }),
      getScanDetail: (scanId: number | string) => get(`/cmdb/api/scan/${scanId}/`),
      getScanExecution: (executionId: number | string) =>
        get(`/cmdb/api/scan/executions/${executionId}/`),
      getScanHits: (executionId: number | string, params?: Record<string, unknown>) =>
        get(`/cmdb/api/scan/executions/${executionId}/hits/`, { params }),
    }),
    [get]
  );

  const actions = useMemo(() => {
    const onHits = (action: string) => (executionId: number | string, hitIds: number[]) =>
      post(`/cmdb/api/scan/executions/${executionId}/${action}/`, { hit_ids: hitIds });

    return {
      createScan: (params: Record<string, unknown>) => post('/cmdb/api/scan/', params),
      executeScan: (scanId: number | string) => post(`/cmdb/api/scan/${scanId}/exec/`),
      writeCmdb: onHits('write_cmdb'),
      writeCmdbAndGenerateCollect: onHits('write_cmdb_and_generate_collect'),
      generateCollect: onHits('generate_collect'),
      pushMonitor: onHits('push_monitor'),
      classifyHits: (executionId: number | string, hitIds: number[], cmdbModelId: string) =>
        post(`/cmdb/api/scan/executions/${executionId}/classify_hits/`, {
          hit_ids: hitIds,
          cmdb_model_id: cmdbModelId,
        }),
      rematchSoid: (executionId: number | string, soid: string, hitIds?: number[]) =>
        post(`/cmdb/api/scan/executions/${executionId}/rematch_soid/`, {
          soid,
          ...(hitIds?.length ? { hit_ids: hitIds } : {}),
        }),
    };
  }, [post]);

  const updateScan = useCallback(
    (scanId: number | string, params: Record<string, unknown>) =>
      put(`/cmdb/api/scan/${scanId}/`, params),
    [put]
  );

  const deleteScan = useCallback((scanId: number | string) => del(`/cmdb/api/scan/${scanId}/`), [del]);

  return {
    getScanList: queries.getScanList,
    getScanDetail: queries.getScanDetail,
    createScan: actions.createScan,
    updateScan,
    deleteScan,
    executeScan: actions.executeScan,
    getScanExecution: queries.getScanExecution,
    getScanHits: queries.getScanHits,
    writeCmdb: actions.writeCmdb,
    writeCmdbAndGenerateCollect: actions.writeCmdbAndGenerateCollect,
    generateCollect: actions.generateCollect,
    pushMonitor: actions.pushMonitor,
    classifyHits: actions.classifyHits,
    rematchSoid: actions.rematchSoid,
  };
};
