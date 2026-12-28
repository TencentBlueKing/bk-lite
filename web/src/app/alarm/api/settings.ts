import useApiClient from '@/utils/request';
import {
  NotificationTemplateListParams,
  NotificationTemplateDraftTestSendRequest,
  NotificationTemplatePayload,
  NotificationTemplatePreviewRequest,
  NotificationTemplateTestSendRequest,
} from '@/app/alarm/types/settings';

export const useSettingApi = () => {
  const { get, post, del, put, patch } = useApiClient();

  // Alarm Strategy API (告警策略)
  const getAlarmStrategyList = (params: any) =>
    get('/alerts/api/alarm_strategy/', { params });

  const createAlarmStrategy = (params: any) =>
    post('/alerts/api/alarm_strategy/', params);

  const updateAlarmStrategy = (id: string | number, params: any) =>
    put(`/alerts/api/alarm_strategy/${id}/`, params);

  const deleteAlarmStrategy = (id: string | number) =>
    del(`/alerts/api/alarm_strategy/${id}/`);

  return {
    getAssignmentList: (params: any) =>
      get('/alerts/api/assignment/', { params }),
    getAssignment: (id: string | number) =>
      get(`/alerts/api/assignment/${id}/`),
    createAssignment: (params: any) =>
      post('/alerts/api/assignment/', params),
    updateAssignment: (id: string | number, params: any) =>
      put(`/alerts/api/assignment/${id}/`, params),
    deleteAssignment: (id: string | number) =>
      del(`/alerts/api/assignment/${id}/`),
    patchAssignment: (id: string | number, params: any) =>
      patch(`/alerts/api/assignment/${id}/`, params),
    getShieldList: (params: any) => get('/alerts/api/shield/', { params }),
    getShield: (id: string | number) => get(`/alerts/api/shield/${id}/`),
    createShield: (params: any) => post('/alerts/api/shield/', params),
    updateShield: (id: string | number, params: any) =>
      put(`/alerts/api/shield/${id}/`, params),
    deleteShield: (id: string | number) =>
      del(`/alerts/api/shield/${id}/`),
    patchShield: (id: string | number, params: any) =>
      patch(`/alerts/api/shield/${id}/`, params),
    getAggregationRule: (params: any) =>
      get(`/alerts/api/aggregation_rule/`, { params }),
    getAlarmStrategyList,
    createAlarmStrategy,
    updateAlarmStrategy,
    deleteAlarmStrategy,

    // Legacy aliases for backward compatibility (映射到新API)
    getCorrelationRuleList: (params: any) =>
      getAlarmStrategyList(params),
    createCorrelationRule: (params: any) =>
      createAlarmStrategy(params),
    updateCorrelationRule: (id: string | number, params: any) =>
      updateAlarmStrategy(id, params),
    deleteCorrelationRule: (id: string | number) =>
      deleteAlarmStrategy(id),
    getLevelList: (params?: any) => get('/alerts/api/level/', { params }),
    createLevel: (params: any) => post('/alerts/api/level/', params),
    updateLevel: (id: string | number, params: any) =>
      put(`/alerts/api/level/${id}/`, params),
    deleteLevel: (id: string | number) => del(`/alerts/api/level/${id}/`),
    getGlobalConfig: (key: any) =>
      get(`/alerts/api/settings/get_setting_key/${key}/`),
    updateGlobalConfig: (id: any, params: any) =>
      put(`/alerts/api/settings/${id}/`, params),
    toggleGlobalConfig: (id: any, params: any) =>
      patch(`/alerts/api/settings/${id}/`, params),
    getLogList: (params: any) => get('/alerts/api/log/', { params }),
    getChannelList: (params: any) =>
      get('/alerts/api/settings/get_channel_list/', { params }),
    getEnrichmentList: (params: any) =>
      get('/alerts/api/enrichment/', { params }),
    getEnrichment: (id: string | number) =>
      get(`/alerts/api/enrichment/${id}/`),
    createEnrichment: (params: any) =>
      post('/alerts/api/enrichment/', params),
    updateEnrichment: (id: string | number, params: any) =>
      put(`/alerts/api/enrichment/${id}/`, params),
    deleteEnrichment: (id: string | number) =>
      del(`/alerts/api/enrichment/${id}/`),
    patchEnrichment: (id: string | number, params: any) =>
      patch(`/alerts/api/enrichment/${id}/`, params),
    getEnrichmentMetrics: () =>
      get('/alerts/api/enrichment/metrics/'),
    getCmdbContextFields: () =>
      get('/alerts/api/enrichment/cmdb_context_fields/', { suppressErrorNotification: true }),
    getNotificationTemplateList: (params?: NotificationTemplateListParams) =>
      get('/alerts/api/notification_templates/', { params, suppressErrorNotification: true }),
    getNotificationTemplate: (id: string | number) =>
      get(`/alerts/api/notification_templates/${id}/`, { suppressErrorNotification: true }),
    createNotificationTemplate: (params: NotificationTemplatePayload) =>
      post('/alerts/api/notification_templates/', params, { suppressErrorNotification: true }),
    updateNotificationTemplate: (id: string | number, params: NotificationTemplatePayload) =>
      put(`/alerts/api/notification_templates/${id}/`, params, { suppressErrorNotification: true }),
    deleteNotificationTemplate: (id: string | number) =>
      del(`/alerts/api/notification_templates/${id}/`, { suppressErrorNotification: true }),
    previewNotificationTemplate: (params: NotificationTemplatePreviewRequest) =>
      post('/alerts/api/notification_templates/preview/', params, { suppressErrorNotification: true }),
    getNotificationTemplateOptions: (params?: { channel_type?: string; channel_id?: number }) =>
      get('/alerts/api/notification_templates/options/', { params }),
    getNotificationTemplateCatalog: () =>
      get('/alerts/api/notification_templates/catalog/', { suppressErrorNotification: true }),
    testSendNotificationTemplate: (id: string | number, params: NotificationTemplateTestSendRequest) =>
      post(`/alerts/api/notification_templates/${id}/test_send/`, params, { suppressErrorNotification: true }),
    testSendDraftNotificationTemplate: (params: NotificationTemplateDraftTestSendRequest) =>
      post('/alerts/api/notification_templates/test_send/', params, { suppressErrorNotification: true }),

    // Action Rule API (告警处理动作规则)
    getActionRuleList: (params: any) => get('/alerts/api/action_rule/', { params }),
    getActionRule: (id: number) => get(`/alerts/api/action_rule/${id}/`),
    createActionRule: (params: any) => post('/alerts/api/action_rule/', params),
    updateActionRule: (id: number, params: any) => put(`/alerts/api/action_rule/${id}/`, params),
    deleteActionRule: (id: number) => del(`/alerts/api/action_rule/${id}/`),
    patchActionRule: (id: number, params: any) => patch(`/alerts/api/action_rule/${id}/`, params),
    getActionExecutions: (params: any) => get('/alerts/api/action_execution/', { params }),
    manualTriggerAction: (params: any) =>
      post('/alerts/api/action_execution/manual_trigger/', params, {
        headers: { 'Idempotency-Key': crypto.randomUUID() },
      }),

    getActionJobScripts: (params: any) => get('/alerts/api/action_job/scripts/', { params }),
    getActionJobScript: (id: number) => get(`/alerts/api/action_job/scripts/${id}/`),
  };
};
