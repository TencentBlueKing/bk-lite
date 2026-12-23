import useApiClient from '@/utils/request';
import {
  QuotaRuleParams,
  QuotaRuleResponse,
  QuotaRulePayload,
  GroupUser,
  MyQuotaResponse,
} from '../types/settings';

export const useQuotaApi = () => {
  const { get, post, put, del } = useApiClient();

  return {
    fetchQuotaRules: async (params: QuotaRuleParams): Promise<QuotaRuleResponse> =>
      get('/opspilot/quota_rule_mgmt/quota_rule/', { params }),
    fetchGroupUsers: async (): Promise<GroupUser[]> =>
      get('/opspilot/quota_rule_mgmt/quota_rule/get_group_user/'),
    fetchModelsByGroup: async (groupId: string): Promise<unknown[]> =>
      post('/opspilot/model_provider_mgmt/llm_model/search_by_groups/', { group_id: groupId }),
    deleteQuotaRule: async (id: number): Promise<void> => {
      await del(`/opspilot/quota_rule_mgmt/quota_rule/${id}/`);
    },
    saveQuotaRule: async (mode: 'add' | 'edit', id: number | undefined, payload: QuotaRulePayload): Promise<void> => {
      if (mode === 'add') {
        await post('/opspilot/quota_rule_mgmt/quota_rule/', payload);
      } else if (mode === 'edit' && id) {
        await put(`/opspilot/quota_rule_mgmt/quota_rule/${id}/`, payload);
      }
    },

    fetchMyQuota: async (): Promise<MyQuotaResponse> => get('/opspilot/quota_rule_mgmt/quota_rule/my_quota/'),
  };
};
