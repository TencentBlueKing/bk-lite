import { useMemo } from 'react';
import useApiClient from '@/utils/request';
import type { RequestConfig } from '@/utils/request';
import type {
  ApmApplication,
  ApmApplicationInput,
  ApmCloudRegion,
  ApmDashboard,
  ApmDeploymentEvent,
  ApmDeploymentStatus,
  ApmIngestSnippet,
  ApmIngestSnippetInput,
  ApmTimeWindow,
  ApmEvent,
  ApmEventQuery,
  ApmAlert,
  ApmAlertMetricSnapshot,
  ApmAlertQuery,
  ApmEventSnapshot,
  ApmHealth,
  ApmService,
  ApmServiceInstance,
  ApmServiceRed,
  ApmServiceRedBatchItem,
  ApmClientRollups,
  ApmServiceErrorBreakdown,
  ApmSlo,
  ApmSloInput,
  ApmPolicy,
  ApmPolicyDryRunResult,
  ApmPolicyInput,
  ApmPolicyQueryResult,
  ApmPage,
  ApmNotificationChannel,
  ApmNotificationDelivery,
  ApmNotificationRecipient,
  ApmTraceDetail,
  ApmTracePage,
  ApmTraceSearchParams,
  ApmSpanPage,
  ApmSpanSearchParams,
  ApmTopologyGraph,
  ApmIssuePage,
  ApmIssueSearchParams,
  InstanceStatus,
} from '@/app/apm/types';

interface InstanceQuery {
  application?: string;
  environment?: string;
  status?: InstanceStatus;
  started_at?: string;
  ended_at?: string;
  keyword?: string;
  page?: number;
  page_size?: number;
  unassigned?: boolean;
}

const useApmApi = () => {
  const { del, get, patch, post, put, isLoading } = useApiClient();

  // 按请求方法分别绑定，写入客户端更新时保持读取方法的引用稳定。
  const queries = useMemo(() => ({
    getServices: (params: { environment?: string; include_archived?: boolean; unassigned?: boolean } = {}) =>
      get<ApmService[]>('/apm/services/', { params }),
    getService: (serviceId: string, includeArchived = false) =>
      get<ApmService>(`/apm/services/${serviceId}/`, {
        params: { include_archived: includeArchived },
      }),
    getInstances: (params: InstanceQuery = {}) => get<ApmServiceInstance[]>('/apm/instances/', { params }),
    getInstancePage: (params: InstanceQuery) => get<ApmPage<ApmServiceInstance>>('/apm/instances/', { params }),
    getApplications: (config: RequestConfig = {}) => get<ApmApplication[]>('/apm/applications/', config),
    getApplication: (applicationId: string) => get<ApmApplication>(`/apm/applications/${applicationId}/`),
    getCloudRegions: (config: RequestConfig = {}) => get<ApmCloudRegion[]>('/apm/integration-config/regions/', config),
    getHealth: () => get<ApmHealth>('/apm/health/'),
    getDeployments: (params: {
      service_id?: string;
      environment?: string;
      status?: ApmDeploymentStatus;
      started_at?: string;
      ended_at?: string;
      page?: number;
      page_size?: number;
    } = {}) => get<ApmPage<ApmDeploymentEvent>>('/apm/deployments/', { params }),
    getDashboard: (window: ApmTimeWindow) => get<ApmDashboard>('/apm/dashboard/', { params: { window } }),
    getServiceRed: (
      serviceId: string,
      environment: string,
      startedAt?: string,
      endedAt?: string,
      endpoint?: string,
      options?: { include_breakdown?: boolean },
    ) =>
      get<ApmServiceRed>(`/apm/services/${serviceId}/metrics/`, {
        params: {
          environment,
          started_at: startedAt,
          ended_at: endedAt,
          endpoint,
          include_breakdown: options?.include_breakdown,
        },
      }),
    getServiceClientRollups: (serviceId: string, params: { environment: string; started_at?: string; ended_at?: string }) =>
      get<ApmClientRollups>(`/apm/services/${serviceId}/client-rollups/`, { params }),
    getServiceErrorBreakdown: (serviceId: string, params: { environment: string; started_at?: string; ended_at?: string; sample_limit?: number }) =>
      get<ApmServiceErrorBreakdown>(`/apm/services/${serviceId}/error-breakdown/`, { params }),
    getSlos: () => get<ApmSlo[]>('/apm/slos/'),
    getTraces: (params: ApmTraceSearchParams) => get<ApmTracePage>('/apm/traces/', { params }),
    getSpans: (params: ApmSpanSearchParams) => get<ApmSpanPage>('/apm/spans/', { params }),
    getIssues: (params: ApmIssueSearchParams = {}) => get<ApmIssuePage>('/apm/issues/', { params }),
    getTrace: (traceId: string) => get<ApmTraceDetail>(`/apm/traces/${traceId}/`),
    getTopology: (params: {
      started_at: string;
      ended_at: string;
      environment?: string;
      status?: 'ok' | 'error';
      span_name?: string;
      min_duration_ms?: number;
      include_inferred?: boolean;
      include_user_request?: boolean;
      application_id?: string;
    }) => get<ApmTopologyGraph>('/apm/topology/', { params, suppressErrorNotification: true }),
    getPolicies: () => get<ApmPolicy[]>('/apm/policies/'),
    getPolicy: (policyId: string) => get<ApmPolicy>(`/apm/policies/${policyId}/`),
    getEvents: (params: ApmEventQuery = {}) => get<ApmEvent[]>('/apm/events/', { params }),
    getAlerts: (params: ApmAlertQuery = {}) => get<ApmAlert[]>('/apm/alerts/', { params }),
    getAlertDistribution: (params: Pick<ApmAlertQuery, 'started_at' | 'ended_at' | 'status_group' | 'my_alert'>) =>
      get<Array<{ time: string; critical: number; error: number; warning: number }>>(
        '/apm/alerts/distribution/',
        { params }
      ),
    getEventEvidence: (alertId: string, eventId?: string) =>
      get<ApmEventSnapshot[]>(`/apm/alerts/${alertId}/event-evidence/`, {
        params: eventId ? { event_id: eventId } : {},
      }),
    getAlertSnapshots: (alertId: string) => get<ApmAlertMetricSnapshot>(`/apm/alerts/${alertId}/snapshots/`),
    getNotificationChannels: () => get<ApmNotificationChannel[]>('/apm/notification-channels/'),
    getNotificationDeliveries: (params: { status?: ApmNotificationDelivery['status']; event_id?: string } = {}) =>
      get<ApmNotificationDelivery[]>('/apm/notification-deliveries/', { params }),
    getNotificationRecipients: (params: { search?: string; limit?: number; organization_ids?: string } = {}) =>
      get<ApmNotificationRecipient[]>('/apm/notification-recipients/', { params }),
  }), [get]);

  const commands = useMemo(() => ({
    setServiceArchived: (serviceId: string, archived: boolean) =>
      post<ApmService>(`/apm/services/${serviceId}/${archived ? 'archive' : 'restore'}/`, {
        reason: 'manual',
      }),
    createApplication: (payload: ApmApplicationInput) => post<ApmApplication>('/apm/applications/', payload),
    getIngestSnippet: (payload: ApmIngestSnippetInput) => post<ApmIngestSnippet>(
      '/apm/integration-config/',
      payload,
      { suppressErrorNotification: true }
    ),
    getServiceRedBatch: (payload: {
      started_at: string;
      ended_at: string;
      include_breakdown?: boolean;
      targets: Array<{ service_id: string; environment: string }>;
    }) => post<{ items: ApmServiceRedBatchItem[] }>('/apm/services/metrics/batch/', payload),
    createSlo: (payload: ApmSloInput) => post<ApmSlo>('/apm/slos/', payload),
    setSloEnabled: (sloId: string, enabled: boolean) => post<ApmSlo>(`/apm/slos/${sloId}/${enabled ? 'enable' : 'disable'}/`),
    createPolicy: (payload: ApmPolicyInput) => post<ApmPolicy>('/apm/policies/', payload),
    setPolicyEnabled: (policyId: string, enabled: boolean) =>
      post<ApmPolicy>(`/apm/policies/${policyId}/${enabled ? 'enable' : 'disable'}/`),
    testPolicy: (policyId: string) => post<ApmPolicyQueryResult>(`/apm/policies/${policyId}/test-query/`),
    previewPolicy: (payload: ApmPolicyInput, suppressErrorNotification = false) => post<ApmPolicyQueryResult>(
      '/apm/policies/preview/',
      payload,
      suppressErrorNotification ? { suppressErrorNotification: true } : undefined,
    ),
    dryRunPolicy: (payload: ApmPolicyInput & { policy_id?: string; replay_hours?: 0 | 24 }) =>
      post<ApmPolicyDryRunResult>('/apm/policies/dry-run/', payload),
    closeAlert: (alertId: string) => post<ApmAlert>(`/apm/alerts/${alertId}/close/`),
    claimAlert: (alertId: string) => post<ApmAlert>(`/apm/alerts/${alertId}/claim/`),
    assignAlert: (alertId: string, handlers: Array<string | number>) =>
      post<ApmAlert>(`/apm/alerts/${alertId}/assign/`, { handlers }),
    reassignAlert: (alertId: string, handlers: Array<string | number>) =>
      post<ApmAlert>(`/apm/alerts/${alertId}/reassign/`, { handlers }),
    retryNotificationDelivery: (deliveryId: string, recipients?: string[]) =>
      post<ApmNotificationDelivery>(`/apm/notification-deliveries/${deliveryId}/retry/`,
        recipients === undefined ? {} : { recipients }),
  }), [post]);

  const replacements = useMemo(() => ({
    setInstanceOrganizations: (instanceId: string, organizationIds: number[]) =>
      put<ApmServiceInstance>(`/apm/instances/${instanceId}/organizations/`, {
        organization_ids: organizationIds,
      }),
    setServiceOrganizations: (serviceId: string, organizationIds: number[]) =>
      put<ApmService>(`/apm/services/${serviceId}/organizations/`, {
        organization_ids: organizationIds,
      }),
    updateApplication: (applicationId: string, payload: ApmApplicationInput) =>
      put<ApmApplication>(`/apm/applications/${applicationId}/`, payload),
  }), [put]);

  const updates = useMemo(() => ({
    updateSlo: (sloId: string, payload: Partial<ApmSloInput>) => patch<ApmSlo>(`/apm/slos/${sloId}/`, payload),
    updatePolicy: (policyId: string, payload: Partial<ApmPolicyInput>) =>
      patch<ApmPolicy>(`/apm/policies/${policyId}/`, payload),
  }), [patch]);

  const deletions = useMemo(() => ({
    deleteApplication: (applicationId: string) => del(`/apm/applications/${applicationId}/`),
    deleteSlo: (sloId: string) => del(`/apm/slos/${sloId}/`),
    deletePolicy: (policyId: string) => del(`/apm/policies/${policyId}/`),
  }), [del]);

  return {
    getServices: queries.getServices,
    getService: queries.getService,
    getInstances: queries.getInstances,
    getInstancePage: queries.getInstancePage,
    setInstanceOrganizations: replacements.setInstanceOrganizations,
    setServiceOrganizations: replacements.setServiceOrganizations,
    setServiceArchived: commands.setServiceArchived,
    getApplications: queries.getApplications,
    getApplication: queries.getApplication,
    getCloudRegions: queries.getCloudRegions,
    createApplication: commands.createApplication,
    updateApplication: replacements.updateApplication,
    deleteApplication: deletions.deleteApplication,
    getIngestSnippet: commands.getIngestSnippet,
    getHealth: queries.getHealth,
    getDeployments: queries.getDeployments,
    getDashboard: queries.getDashboard,
    getServiceRed: queries.getServiceRed,
    getServiceRedBatch: commands.getServiceRedBatch,
    getServiceClientRollups: queries.getServiceClientRollups,
    getServiceErrorBreakdown: queries.getServiceErrorBreakdown,
    getSlos: queries.getSlos,
    createSlo: commands.createSlo,
    updateSlo: updates.updateSlo,
    deleteSlo: deletions.deleteSlo,
    setSloEnabled: commands.setSloEnabled,
    getTraces: queries.getTraces,
    getSpans: queries.getSpans,
    getIssues: queries.getIssues,
    getTrace: queries.getTrace,
    getTopology: queries.getTopology,
    getPolicies: queries.getPolicies,
    getPolicy: queries.getPolicy,
    createPolicy: commands.createPolicy,
    updatePolicy: updates.updatePolicy,
    deletePolicy: deletions.deletePolicy,
    setPolicyEnabled: commands.setPolicyEnabled,
    testPolicy: commands.testPolicy,
    previewPolicy: commands.previewPolicy,
    dryRunPolicy: commands.dryRunPolicy,
    getEvents: queries.getEvents,
    getAlerts: queries.getAlerts,
    getAlertDistribution: queries.getAlertDistribution,
    getAlertSnapshots: queries.getAlertSnapshots,
    getEventEvidence: queries.getEventEvidence,
    closeAlert: commands.closeAlert,
    claimAlert: commands.claimAlert,
    assignAlert: commands.assignAlert,
    reassignAlert: commands.reassignAlert,
    getNotificationChannels: queries.getNotificationChannels,
    getNotificationDeliveries: queries.getNotificationDeliveries,
    getNotificationRecipients: queries.getNotificationRecipients,
    retryNotificationDelivery: commands.retryNotificationDelivery,
    isLoading,
  };
};

export default useApmApi;
