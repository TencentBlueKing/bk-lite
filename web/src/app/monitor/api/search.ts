import useApiClient from '@/utils/request';
import React from 'react';
import type {
  SaveConditionParams,
  ListConditionParams
} from '@/app/monitor/types/search';

const useSearchApi = () => {
  const { get, post, del } = useApiClient();

  return {
    getMonitorConditions: async (params: ListConditionParams = {}) =>
      await get('/monitor/api/monitor_condition/', { params }),
    saveMonitorCondition: async (data: SaveConditionParams) =>
      await post('/monitor/api/monitor_condition/', data),
    deleteMonitorCondition: async (id: React.Key) =>
      await del(`/monitor/api/monitor_condition/${String(id)}/`)
  };
};

export default useSearchApi;
