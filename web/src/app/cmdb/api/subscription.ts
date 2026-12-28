import useApiClient from '@/utils/request';
import type {
  PageResult,
  SubscriptionListParams,
  SubscriptionRule,
  SubscriptionRuleCreate,
  SubscriptionRuleUpdate,
} from '../types/subscription';

export const useSubscriptionApi = () => {
  const { get, post, patch, del } = useApiClient();

  return {
    getSubscriptionRules: async (
      params?: SubscriptionListParams
    ): Promise<PageResult<SubscriptionRule>> =>
      get('/cmdb/api/subscription/', { params }),

    getSubscriptionRule: async (id: number): Promise<SubscriptionRule> => get(`/cmdb/api/subscription/${id}/`),
    createSubscriptionRule: async (
      data: SubscriptionRuleCreate
    ): Promise<SubscriptionRule> => post('/cmdb/api/subscription/', data),
    updateSubscriptionRule: async (
      id: number,
      data: SubscriptionRuleUpdate
    ): Promise<SubscriptionRule> => patch(`/cmdb/api/subscription/${id}/`, data),

    deleteSubscriptionRule: async (id: number): Promise<void> => {
      await del(`/cmdb/api/subscription/${id}/`);
    },
    toggleSubscriptionRule: async (id: number): Promise<SubscriptionRule> =>
      post(`/cmdb/api/subscription/${id}/toggle/`),
  };
};
