import { useCallback, useMemo } from 'react';
import useApiClient from '@/utils/request';
import type {
  CustomReportingBatchActivityResponse,
  CustomReportingCreateTaskPayload,
  CustomReportingCredentialResponse,
  CustomReportingCredentialRevokeResponse,
  CustomReportingFieldRegistrationItem,
  CustomReportingOnboardingDocument,
  CustomReportingStats,
  CustomReportingTask,
  CustomReportingTaskDetail,
  CustomReportingTaskListResponse,
  CustomReportingUpdateTaskPayload,
} from '@/app/cmdb/types/customReporting';

const CUSTOM_REPORTING_BASE = '/cmdb/api/custom_reporting/tasks';

export const useCustomReportingApi = () => {
  const { get, post, put, del } = useApiClient();

  const queries = useMemo(
    () => ({
      getTaskList: (params?: Record<string, any>) =>
        get<CustomReportingTaskListResponse>(`${CUSTOM_REPORTING_BASE}/`, { params }),
      getStats: () => get<CustomReportingStats>(`${CUSTOM_REPORTING_BASE}/stats/`),
      getTaskDetail: (taskId: number | string) =>
        get<CustomReportingTaskDetail>(`${CUSTOM_REPORTING_BASE}/${taskId}/`),
      getTaskBatchActivity: (taskId: number | string) =>
        get<CustomReportingBatchActivityResponse>(`${CUSTOM_REPORTING_BASE}/${taskId}/batch_activity/`),
      getOnboardingDocument: (taskId: number | string) =>
        get<CustomReportingOnboardingDocument>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/onboarding_document/`
        ),
      getFieldRegistrations: (taskId: number | string) =>
        get<CustomReportingFieldRegistrationItem[]>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/field_registrations/`
        ),
    }),
    [get]
  );

  const actions = useMemo(
    () => ({
      createTask: (params: CustomReportingCreateTaskPayload) =>
        post<CustomReportingTask>(`${CUSTOM_REPORTING_BASE}/`, params),
      issueCredential: (taskId: number | string, params?: { name?: string }) =>
        post<CustomReportingCredentialResponse>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/issue_credential/`,
          params || {}
        ),
      rotateCredential: (taskId: number | string, credentialId: number) =>
        post<CustomReportingCredentialResponse>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/rotate_credential/`,
          { credential_id: credentialId }
        ),
      revokeCredential: (taskId: number | string, credentialId: number) =>
        post<CustomReportingCredentialRevokeResponse>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/revoke_credential/`,
          { credential_id: credentialId }
        ),
      approveCleanupReview: (taskId: number | string, reviewId: number) =>
        post<{ id: number; status: string }>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/reviews/${reviewId}/approve/`,
          {}
        ),
      rejectCleanupReview: (taskId: number | string, reviewId: number) =>
        post<{ id: number; status: string }>(
          `${CUSTOM_REPORTING_BASE}/${taskId}/reviews/${reviewId}/reject/`,
          {}
        ),
    }),
    [post]
  );

  const updateTask = useCallback(
    (taskId: number | string, params: CustomReportingUpdateTaskPayload) =>
      put<CustomReportingTask>(`${CUSTOM_REPORTING_BASE}/${taskId}/`, params),
    [put]
  );

  const deleteTask = useCallback(
    (taskId: number | string) => del(`${CUSTOM_REPORTING_BASE}/${taskId}/`),
    [del]
  );

  return useMemo(
    () => ({
      getTaskList: queries.getTaskList,
      getStats: queries.getStats,
      getTaskDetail: queries.getTaskDetail,
      getTaskBatchActivity: queries.getTaskBatchActivity,
      createTask: actions.createTask,
      updateTask,
      deleteTask,
      getOnboardingDocument: queries.getOnboardingDocument,
      getFieldRegistrations: queries.getFieldRegistrations,
      issueCredential: actions.issueCredential,
      rotateCredential: actions.rotateCredential,
      revokeCredential: actions.revokeCredential,
      approveCleanupReview: actions.approveCleanupReview,
      rejectCleanupReview: actions.rejectCleanupReview,
      supportsBatchQueries: true,
      supportsReviewQueries: true,
    }),
    [queries, actions, updateTask, deleteTask]
  );
};
