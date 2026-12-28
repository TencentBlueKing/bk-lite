import { useCallback } from 'react';
import type useApiClient from '@/utils/request';
import { filterVisibleMonitorObjects } from './monitorVisibility';

export function useMonitorObjects(get: ReturnType<typeof useApiClient>['get']) {
  return useCallback(async (
    params: {
      name?: string;
      add_instance_count?: boolean;
      add_policy_count?: boolean;
      include_invisible?: boolean;
    } = {}
  ) => {
    const { include_invisible, ...queryParams } = params;
    const result = await get('/monitor/api/monitor_object/', {
      params: queryParams
    });
    if (!include_invisible && Array.isArray(result)) {
      return filterVisibleMonitorObjects(result);
    }
    return result;
  }, [get]);
}
