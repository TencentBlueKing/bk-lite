import {
  SearchParams,
  StoreConditions,
  FieldTopStatsParams,
  FieldTopStatsResponse
} from '@/app/log/types/search';
import useApiClient from '@/utils/request';
import React from 'react';
import { AxiosRequestConfig } from 'axios';

const useSearchApi = () => {
  const { post, get, del } = useApiClient();

  return {
    getLogs: async (data: SearchParams, config?: AxiosRequestConfig) =>
      await post(`/log/search/search/`, data, config),
    getHits: async (data: SearchParams, config?: AxiosRequestConfig) =>
      await post(`/log/search/hits/`, data, config),
    getLogTail: async (params = {}) => await get(`/log/search/tail/`, { params }),
    getFieldTopStats: async (
      data: FieldTopStatsParams
    ): Promise<FieldTopStatsResponse> => await post(`/log/search/top_stats/`, data),
    saveLogCondition: async (data: StoreConditions) => await post(`/log/search_conditions/`, data),
    getLogCondition: async (params = {}) => await get(`/log/search_conditions/`, { params }),
    delLogCondition: async (id: React.Key) => await del(`/log/search_conditions/${String(id)}/`)
  };
};

export default useSearchApi;
