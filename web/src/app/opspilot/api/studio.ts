import { useSession } from 'next-auth/react';
import { useAuth } from '@/context/auth';
import useApiClient from '@/utils/request';
import type {
  LogSearchParams,
  LogSearchResponse,
  WorkflowTaskParams,
  WorkflowTaskResponse,
  ChannelProps,
  BotDetail,
  RasaModel,
  LlmModel,
  BotConfigPayload,
  TokenConsumptionParams,
  TokenConsumptionResponse,
  TokenOverviewParams,
  TokenOverviewResponse,
  ConversationsParams,
  ConversationsResponse,
  ActiveUsersParams,
  ActiveUsersResponse,
  ExecuteWorkflowPayload,
  ExecuteWorkflowResponse,
  UserInfo,
  WorkflowLogParams,
  WorkflowLogResponse,
  WorkflowLogDetailParams,
  WorkflowLogDetailResponse,
  WorkflowExecutionDetailItem,
  ChatApplicationParams,
  ChatApplicationResponse,
  WebChatSession,
  SessionMessagesResponse,
  SkillGuideResponse,
} from '@/app/opspilot/types/studio';

export const useStudioApi = () => {
  const { get, post, del, patch } = useApiClient();
  const { data: session } = useSession();
  const authContext = useAuth();
  const token = authContext?.token || (session?.user as any)?.token || null;

  return {
    fetchLogs: async (params: LogSearchParams): Promise<LogSearchResponse> =>
      get('/opspilot/bot_mgmt/history/search_log/', { params }),
    fetchWorkflowTaskResult: async (params: WorkflowTaskParams): Promise<WorkflowTaskResponse> =>
      get('/opspilot/bot_mgmt/workflow_task_result/', { params }),
    fetchExecutionOutputData: async (params: { execution_id: string; id: number }): Promise<Record<string, unknown>> =>
      get('/opspilot/bot_mgmt/workflow_task_result/execution_output_data/', { params }),
    fetchExecutionDetail: async (executionId: string): Promise<WorkflowExecutionDetailItem[]> => {
      const query = new URLSearchParams({ execution_id: executionId });
      const response = await fetch(`/api/proxy/opspilot/bot_mgmt/workflow_task_result/execution_detail/?${query.toString()}`, {
        method: 'GET',
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        credentials: 'include',
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(errorText || 'Failed to fetch execution detail');
      }

      const data = await response.json();
      return Array.isArray(data) ? data : data?.data || [];
    },

    fetchChannels: async (botId: string | null): Promise<ChannelProps[]> =>
      get('/opspilot/bot_mgmt/bot/get_bot_channels/', { params: { bot_id: botId } }),
    fetchBotDetail: async (botId: string | null): Promise<BotDetail> =>
      get(`/opspilot/bot_mgmt/bot/${botId}/`),
    updateChannel: async (config: ChannelProps): Promise<void> =>
      post('/opspilot/bot_mgmt/bot/update_bot_channel/', config),
    deleteStudio: async (studioId: number): Promise<void> => del(`/opspilot/bot_mgmt/bot/${studioId}/`),
    toggleBotPin: async (botId: number): Promise<void> => post(`/opspilot/bot_mgmt/bot/${botId}/toggle_pin/`),
    fetchInitialData: async (botId: string | null): Promise<[RasaModel[], LlmModel[], ChannelProps[], BotDetail]> => {
      const [rasaModelsData, skillsResponse, channelsData, botData] = await Promise.all([
        get<RasaModel[]>('/opspilot/bot_mgmt/rasa_model/'),
        get<LlmModel[]>('/opspilot/model_provider_mgmt/llm/'),
        get<ChannelProps[]>('/opspilot/bot_mgmt/bot/get_bot_channels/', { params: { bot_id: botId } }),
        get<BotDetail>(`/opspilot/bot_mgmt/bot/${botId}`)
      ]);

      const skillsData = skillsResponse.filter((skill) => !skill.is_template);

      return [rasaModelsData, skillsData, channelsData, botData];
    },

    saveBotConfig: async (botId: string | null, payload: BotConfigPayload): Promise<void> =>
      patch(`/opspilot/bot_mgmt/bot/${botId}/`, payload),
    toggleOnlineStatus: async (botId: string | null): Promise<void> =>
      post('/opspilot/bot_mgmt/bot/stop_pilot/', { bot_ids: [Number(botId)] }),
    fetchTokenConsumption: async (params: TokenConsumptionParams): Promise<TokenConsumptionResponse> =>
      get('/opspilot/bot_mgmt/get_total_token_consumption/', { params }),
    fetchTokenOverview: async (params: TokenOverviewParams): Promise<TokenOverviewResponse> =>
      get('/opspilot/bot_mgmt/get_token_consumption_overview/', { params }),
    fetchConversations: async (params: ConversationsParams): Promise<ConversationsResponse> =>
      get('/opspilot/bot_mgmt/get_conversations_line_data/', { params }),
    fetchActiveUsers: async (params: ActiveUsersParams): Promise<ActiveUsersResponse> =>
      get('/opspilot/bot_mgmt/get_active_users_line_data/', { params }),
    executeWorkflow: async (payload: ExecuteWorkflowPayload): Promise<ExecuteWorkflowResponse> =>
      post(`/opspilot/bot_mgmt/execute_chat_flow/${payload.bot_id}/${payload.node_id}`, { message: payload.message, is_test: true }),
    getExecuteWorkflowSSEUrl: (botId: string, nodeId: string): string => {
      return `/api/proxy/opspilot/bot_mgmt/execute_chat_flow/${botId}/${nodeId}`;
    },
    getAllUsers: async (): Promise<UserInfo[]> => get('/system_mgmt/user/user_id_all/'),
    fetchWorkflowLogs: async (params: WorkflowLogParams): Promise<WorkflowLogResponse> =>
      get('/opspilot/bot_mgmt/bot/search_workflow_log/', { params }),
    fetchWorkflowLogDetail: async (params: WorkflowLogDetailParams): Promise<WorkflowLogDetailResponse> =>
      post('/opspilot/bot_mgmt/bot/get_workflow_log_detail/', params),
    fetchWebChatSessions: async (botId: string | number, nodeId?: string | number): Promise<WebChatSession[]> =>
      get('/opspilot/bot_mgmt/chat_application/web_chat_sessions/', { params: { bot_id: botId, node_id: nodeId } }),
    fetchApplication: async (params: ChatApplicationParams): Promise<ChatApplicationResponse> =>
      get('/opspilot/bot_mgmt/chat_application/', { params }),
    fetchSessionMessages: async (sessionId: string): Promise<SessionMessagesResponse> =>
      get('/opspilot/bot_mgmt/chat_application/session_messages/', { params: { session_id: sessionId } }),
    fetchSkillGuide: async (botId: string, nodeId: string): Promise<SkillGuideResponse> =>
      get('/opspilot/bot_mgmt/chat_application/skill_guide/', { params: { bot_id: botId, node_id: nodeId } }),
    deleteSessionHistory: async (nodeId: string | number, sessionId: string): Promise<void> =>
      post('/opspilot/bot_mgmt/chat_application/delete_session_history/', { node_id: nodeId, session_id: sessionId }),
  };
};
