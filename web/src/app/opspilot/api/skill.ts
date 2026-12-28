import useApiClient from '@/utils/request';
import type {
  InvocationLogParams,
  InvocationLogResponse,
  SkillListParams,
  SkillListResponse,
  SkillDetail,
  RuleParams,
  RuleResponse,
  RulePayload,
  LlmModel,
  SkillDetailPayload,
  SkillTool,
  SkillTemplate,
  CreateSkillPayload,
  Skill,
  SkillPackage,
  SkillPackageListResponse,
} from '@/app/opspilot/types/skill';
import type { mysql, oracle, postgres, mssql } from '@/app/opspilot/utils/toolConnections/databaseTools';
import type { redis, elasticsearch, jenkins, kubernetes } from '@/app/opspilot/utils/toolConnections/services';
import type { ActiveDirectoryInstanceFormValue } from '@/app/opspilot/utils/toolConnections/activeDirectory';

export const useSkillApi = () => {
  const { get, post, patch, del, put } = useApiClient();

  function connectionTest<Row>(name: string) {
    return async (instance: Omit<Row, 'testStatus'>): Promise<void> => {
      await post(`/opspilot/model_provider_mgmt/skill_tools/test_${name}_connection/`, instance);
    };
  }

  const testRedisConnection = connectionTest<ReturnType<typeof redis.create>>('redis');
  const testMysqlConnection = connectionTest<ReturnType<typeof mysql.create>>('mysql');
  const testOracleConnection = connectionTest<ReturnType<typeof oracle.create>>('oracle');
  const testMssqlConnection = connectionTest<ReturnType<typeof mssql.create>>('mssql');
  const testPostgresConnection = connectionTest<ReturnType<typeof postgres.create>>('postgres');
  const testEsConnection = connectionTest<ReturnType<typeof elasticsearch.create>>('es');
  const testJenkinsConnection = connectionTest<ReturnType<typeof jenkins.create>>('jenkins');
  const testKubernetesConnection = connectionTest<ReturnType<typeof kubernetes.create>>('kubernetes');
  const testAdConnection = connectionTest<ActiveDirectoryInstanceFormValue>('ad');

  return {
    fetchInvocationLogs: async (params: InvocationLogParams): Promise<InvocationLogResponse> =>
      get('/opspilot/model_provider_mgmt/skill_log/', { params }),
    fetchSkill: async (params: SkillListParams): Promise<SkillListResponse> =>
      get('/opspilot/model_provider_mgmt/llm/', { params }),
    fetchSkillDetail: async (id: string | null): Promise<SkillDetail> =>
      get(`/opspilot/model_provider_mgmt/llm/${id}/`),
    exportAgent: async (id: string | number): Promise<Blob> =>
      get(`/opspilot/model_provider_mgmt/llm/${id}/export/`, {
        responseType: 'blob',
        suppressErrorNotification: true,
      }),

    importAgent: async (file: File): Promise<{ id: number; name: string; notes: string[] }> => {
      const form = new FormData();
      form.append('file', file);
      // 客户端默认 Content-Type 是 application/json。axios 1.19 会因此把 FormData
      // 收成 {"file":{}}，服务端拿不到 ZIP。必须改成 multipart，和技能包导入一致。
      return post('/opspilot/model_provider_mgmt/llm/import_agent/', form, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      });
    },

    updateRule: async (key: string | number, postData: Partial<RulePayload>): Promise<void> => {
      await patch(`/opspilot/model_provider_mgmt/rule/${key}/`, postData);
    },
    createRule: async (postData: RulePayload): Promise<void> => {
      await post('/opspilot/model_provider_mgmt/rule/', postData);
    },
    fetchRules: async (params: RuleParams): Promise<RuleResponse> =>
      get('/opspilot/model_provider_mgmt/rule/', { params }),
    deleteRule: async (id: number): Promise<void> => {
      await del(`/opspilot/model_provider_mgmt/rule/${id}/`);
    },
    fetchLlmModels: (): Promise<LlmModel[]> =>
      get('/opspilot/model_provider_mgmt/llm_model/'),
    saveSkillDetail: async (id: string | null, payload: SkillDetailPayload): Promise<void> => {
      await put(`/opspilot/model_provider_mgmt/llm/${id}/`, payload);
    },
    fetchSkillTools: async (): Promise<SkillTool[]> => get('/opspilot/model_provider_mgmt/skill_tools/'),
    fetchTimeseriesPredictServings: async (): Promise<{ id: number; name: string }[]> => {
      const res = await get('/opspilot/model_provider_mgmt/skill_tools/timeseries_predict_servings/');
      const payload = res?.data ?? res;
      const items = Array.isArray(payload?.items) ? payload.items : [];
      return items.map((item: { id: number; name: string }) => ({ id: item.id, name: item.name }));
    },

    fetchLogClusteringServings: async (): Promise<{ id: number; name: string }[]> => {
      const res = await get('/opspilot/model_provider_mgmt/skill_tools/log_clustering_servings/');
      const payload = res?.data ?? res;
      const items = Array.isArray(payload?.items) ? payload.items : [];
      return items.map((item: { id: number; name: string }) => ({ id: item.id, name: item.name }));
    },
    testRedisConnection,
    testMysqlConnection,
    testOracleConnection,
    testMssqlConnection,
    testPostgresConnection,
    testEsConnection,
    testJenkinsConnection,
    testKubernetesConnection,
    testAdConnection,

    fetchSkillTemplates: async (): Promise<SkillTemplate[]> =>
      get('/opspilot/model_provider_mgmt/llm/get_template_list/'),
    createSkill: async (payload: CreateSkillPayload): Promise<Skill> =>
      post('/opspilot/model_provider_mgmt/llm/', payload),
    togglePin: async (id: string | number): Promise<void> =>
      post(`/opspilot/model_provider_mgmt/llm/${id}/toggle_pin/`),
    fetchSkillPackages: async (params?: { search?: string; is_enabled?: boolean | number }): Promise<SkillPackageListResponse> => {
      const response = await get('/opspilot/model_provider_mgmt/skill_packages/', { params });
      if (Array.isArray(response)) {
        return { items: response, count: response.length };
      }
      return {
        items: response?.items || response?.results || [],
        count: response?.count ?? response?.items?.length ?? response?.results?.length ?? 0,
      };
    },

    importSkillPackageZip: async (file: File): Promise<SkillPackage> => {
      const formData = new FormData();
      formData.append('file', file);
      return post('/opspilot/model_provider_mgmt/skill_packages/import_zip/', formData, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      });
    },

    updateSkillPackage: async (id: number, payload: Partial<SkillPackage>): Promise<SkillPackage> =>
      patch(`/opspilot/model_provider_mgmt/skill_packages/${id}/`, payload),
    deleteSkillPackage: async (id: number): Promise<void> => {
      await del(`/opspilot/model_provider_mgmt/skill_packages/${id}/`);
    },
    fetchSkillChannels: async (skillId: string | number) => {
      const res = await get('/opspilot/model_provider_mgmt/skill_channel/', {
        params: { skill_id: skillId },
      });
      return (res?.data ?? res) as any[];
    },

    fetchSkillChannelAccountAssociationOptions: async (params: {
      channel_type: string;
      corp_id?: string;
      agent_id?: string;
      app_id?: string;
      client_id?: string;
    }) => {
      const res = await get('/opspilot/model_provider_mgmt/skill_channel/account_association_options/', {
        params,
      });
      return (res?.data ?? res) as Array<{
        id: number;
        name: string;
        integration_instance_id: number;
        integration_instance_name: string;
      }>;
    },

    createSkillChannel: async (payload: Record<string, any>) => {
      const res = await post('/opspilot/model_provider_mgmt/skill_channel/', payload);
      return res?.data ?? res;
    },

    updateSkillChannel: async (id: number | string, payload: Record<string, any>) => {
      const res = await put(`/opspilot/model_provider_mgmt/skill_channel/${id}/`, payload);
      return res?.data ?? res;
    },

    setSkillChannelEnabled: async (id: number | string, enabled: boolean) => {
      const res = await post(`/opspilot/model_provider_mgmt/skill_channel/${id}/set_enabled/`, { enabled });
      return res?.data ?? res;
    },

    deleteSkillChannel: async (id: number | string): Promise<void> => {
      await del(`/opspilot/model_provider_mgmt/skill_channel/${id}/`);
    },
    fetchWebChatSkillChannels: async () => {
      const res = await get('/opspilot/skill_channel/web_chat/');
      return (res?.data ?? res) as any[];
    },

    fetchPublishedWebSkills: async () => {
      const res = await get('/opspilot/skill_channel/web_skills/');
      return (res?.data ?? res) as any[];
    },

    getPublishedWebSkillChatUrl: (skillId: number | string) =>
      `/api/proxy/opspilot/skill_channel/skill/${skillId}/chat/`,
    fetchSkillConversations: async (channelId: number | string) => {
      const res = await get('/opspilot/skill_channel/conversations/', {
        params: { channel_id: channelId },
      });
      return (res?.data ?? res) as any[];
    },

    fetchSkillSessionMessages: async (sessionId: string) => {
      const res = await get('/opspilot/skill_channel/conversations/messages/', {
        params: { session_id: sessionId },
      });
      if (Array.isArray(res)) {
        return { messages: res, llm_context_usage: null };
      }
      return {
        messages: Array.isArray(res?.messages) ? res.messages : [],
        llm_context_usage: res?.llm_context_usage ?? null,
      };
    },

    deleteSkillSession: async (sessionId: string): Promise<void> => {
      await post('/opspilot/skill_channel/conversations/delete/', { session_id: sessionId });
    },
    fetchAdminSkillConversations: async (params: Record<string, string | number | undefined>) => {
      const res = await get('/opspilot/model_provider_mgmt/skill_channel/admin_conversations/', {
        params,
      });
      const payload = res?.data ?? res;
      return {
        items: Array.isArray(payload?.items) ? payload.items : [],
        count: Number(payload?.count || 0),
      };
    },

    fetchAdminSkillSessionMessages: async (sessionId: string, messageId?: number) => {
      const res = await get('/opspilot/model_provider_mgmt/skill_channel/admin_conversation_messages/', {
        params: { session_id: sessionId, message_id: messageId },
      });
      const payload = res?.data ?? res;
      if (Array.isArray(payload)) {
        return payload;
      }
      return Array.isArray(payload?.messages) ? payload.messages : [];
    },
  };
};
