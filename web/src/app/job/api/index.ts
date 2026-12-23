import { useCallback } from 'react';
import { getJobTemplate, listJobTemplates, uploadJobFile, type JobTemplateKind } from '@/app/module-link/jobTemplates';
import useApiClient from '@/utils/request';
import { AxiosRequestConfig } from 'axios';
import {
  DangerousRuleParams,
  DangerousRuleFormData,
  DangerousRuleListResponse,
  DangerousRule,
  EnabledDangerousPaths,
  TargetParams,
  TargetListResponse,
  BatchResource,
  OrganizationAdjustment,
  OrganizationPreview,
  Target,
  ScriptParams,
  Script,
  ScriptFormData,
  PlaybookParams,
  Playbook,
  PlaybookFormData,
  PlaybookFilePreview,
  ScriptRevisionCompare,
  PlaybookRevisionCompare,
  TemplateRevisionList,
  ScheduledTaskParams,
  ScheduledTaskListResponse,
  ScheduledTask,
  ScheduledTaskFormData,
  JobRecordParams,
  JobRecordListResponse,
  JobRecordDetail,
  DashboardSuccessRateCompare,
  DashboardTrend,
  DashboardRangeParams,
  DashboardStats,
  DashboardJobTypeDistributionItem,
  DashboardExecutionStatusDistributionItem,
  ExecutionTargetSource,
  TargetListItem,
} from '@/app/job/types';

interface TemplateLibrary {
  script: { item: Script; params: ScriptParams; comparison: ScriptRevisionCompare };
  playbook: { item: Playbook; params: PlaybookParams; comparison: PlaybookRevisionCompare };
}

function useTemplateLibrary<K extends JobTemplateKind>(
  kind: K,
  { get, post, del }: ReturnType<typeof useApiClient>,
) {
  type Item = TemplateLibrary[K]['item'];
  type Params = TemplateLibrary[K]['params'];
  type Comparison = TemplateLibrary[K]['comparison'];
  const base = `/job_mgmt/api/${kind}/`;
  const list = useCallback(
    (params?: Params, config?: AxiosRequestConfig) => listJobTemplates<Item>(get, kind, params, config),
    [get, kind],
  );
  return {
    list,
    detail: (id: number, config?: AxiosRequestConfig) => getJobTemplate<Item>(get, kind, id, config),
    selectionIds: (params: Omit<Params, 'page' | 'page_size'>) =>
      get<{ ids: number[] }>(`${base}selection_ids/`, { params }),
    revisions: async (id: number, params: { page?: number; page_size?: number } = {}) =>
      get<TemplateRevisionList>(`${base}${id}/revisions/`, { params }),
    compare: async (id: number, revision: number) =>
      get<Comparison>(`${base}${id}/revisions/${revision}/compare/`),
    restore: async (id: number, revision: number) =>
      post<Item>(`${base}${id}/revisions/${revision}/restore/`),
    remove: async (id: number) => del<void>(`${base}${id}/`),
    batchDelete: (ids: number[]) => post<{ deleted_count: number }>(`${base}batch_delete/`, { ids }),
  };
}

const useJobApi = () => {
  const client = useApiClient();
  const { get, post, put, del, patch } = client;
  const scripts = useTemplateLibrary('script', client);
  const playbooks = useTemplateLibrary('playbook', client);

  // Target management
  const getTargetList = useCallback(async (
    params: TargetParams = {},
    config?: AxiosRequestConfig
  ): Promise<TargetListResponse> => {
    return await get('/job_mgmt/api/target/', {
      params,
      ...config,
    });
  }, [get]);

  // Query nodes from Node Manager
  const queryNodes = async (
    params: {
      cloud_region_id?: number;
      keyword?: string;
      name?: string;
      ip?: string;
      os?: string;
      page?: number;
      page_size?: number;
    } = {},
    config?: AxiosRequestConfig
  ): Promise<{
    result: boolean;
    data: {
      count: number;
      items: Array<{
        id: string;
        name: string;
        ip: string;
        os_type: string;
        cloud_region_id: number;
        cloud_region_name: string;
      }>;
    };
  }> => {
    return await get('/job_mgmt/api/target/query_nodes/', {
      params,
      ...config,
    });
  };

  // 自定义区间优先 start_date/end_date，否则回退 days（默认 7）
  const buildDashboardRangeQuery = (params: DashboardRangeParams) => {
    if (params.startDate && params.endDate) {
      return { start_date: params.startDate, end_date: params.endDate };
    }
    return { days: params.days ?? 7 };
  };

  interface TemplateParamItem {
    name: string;
    value: unknown;
    is_modified: boolean;
  }

  interface AdhocParamItem {
    value: string;
  }

  return {
    getDangerousRuleList: async (
      params: DangerousRuleParams = {},
      config?: AxiosRequestConfig
    ): Promise<DangerousRuleListResponse> =>
      await get('/job_mgmt/api/dangerous_rule/', {
        params,
        ...config,
      }),

    getDangerousRuleDetail: async (
      id: number,
      config?: AxiosRequestConfig
    ): Promise<DangerousRule> =>
      await get(`/job_mgmt/api/dangerous_rule/${id}/`, config),

    createDangerousRule: async (
      data: DangerousRuleFormData
    ): Promise<DangerousRule> => await post('/job_mgmt/api/dangerous_rule/', data),
    updateDangerousRule: async (
      id: number,
      data: Partial<DangerousRuleFormData>
    ): Promise<DangerousRule> => await put(`/job_mgmt/api/dangerous_rule/${id}/`, data),

    patchDangerousRule: async (
      id: number,
      data: Partial<DangerousRule>
    ): Promise<DangerousRule> =>
      await patch(`/job_mgmt/api/dangerous_rule/${id}/`, data),

    deleteDangerousRule: async (id: number): Promise<void> => await del(`/job_mgmt/api/dangerous_rule/${id}/`),

    // Get enabled dangerous rules for script validation
    getEnabledDangerousRules: async (
      config?: AxiosRequestConfig
    ): Promise<{ confirm: string[]; forbidden: string[] }> =>
      await get('/job_mgmt/api/dangerous_rule/enabled_rules/', config),

    // Dangerous path management
    getDangerousPathList: async (
      params: DangerousRuleParams = {},
      config?: AxiosRequestConfig
    ): Promise<DangerousRuleListResponse> =>
      await get('/job_mgmt/api/dangerous_path/', {
        params,
        ...config,
      }),

    getDangerousPathDetail: async (
      id: number,
      config?: AxiosRequestConfig
    ): Promise<DangerousRule> =>
      await get(`/job_mgmt/api/dangerous_path/${id}/`, config),

    createDangerousPath: async (
      data: DangerousRuleFormData
    ): Promise<DangerousRule> => await post('/job_mgmt/api/dangerous_path/', data),
    updateDangerousPath: async (
      id: number,
      data: Partial<DangerousRuleFormData>
    ): Promise<DangerousRule> => await put(`/job_mgmt/api/dangerous_path/${id}/`, data),

    patchDangerousPath: async (
      id: number,
      data: Partial<DangerousRule>
    ): Promise<DangerousRule> =>
      await patch(`/job_mgmt/api/dangerous_path/${id}/`, data),

    deleteDangerousPath: async (id: number): Promise<void> => await del(`/job_mgmt/api/dangerous_path/${id}/`),

    // Get enabled dangerous paths for file distribution validation
    getEnabledDangerousPaths: async (
      config?: AxiosRequestConfig
    ): Promise<EnabledDangerousPaths> =>
      await get('/job_mgmt/api/dangerous_path/enabled_paths/', config),
    getTargetList,

    getTargetSelectionIds: (params: Pick<TargetParams, 'name'>): Promise<{ ids: number[] }> =>
      get('/job_mgmt/api/target/selection_ids/', { params }),
    adjustOrganizations: (
      resource: BatchResource,
      adjustment: OrganizationAdjustment
    ): Promise<OrganizationPreview> =>
      post(`/job_mgmt/api/${resource}/adjust_organizations/`, adjustment),

    createTarget: async (
      data: FormData
    ): Promise<Target> =>
      await post('/job_mgmt/api/target/', data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),

    updateTarget: async (
      id: number,
      data: FormData
    ): Promise<Target> =>
      await put(`/job_mgmt/api/target/${id}/`, data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),

    deleteTarget: async (id: number): Promise<void> => await del(`/job_mgmt/api/target/${id}/`),
    batchDeleteTargets: (ids: number[]): Promise<{ deleted_count: number }> =>
      post('/job_mgmt/api/target/batch_delete/', { ids }),
    syncTargets: async (data: { node_ids?: string[]; team: number[] }): Promise<void> =>
      await post('/job_mgmt/api/target/sync_from_nodes/', data),
    testTargetConnection: async (
      data: FormData
    ): Promise<{ success: boolean; message?: string }> =>
      await post('/job_mgmt/api/target/test_connection/', data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),

    testSavedTargetConnection: async (
      id: number,
      data: FormData
    ): Promise<{ success: boolean; message?: string }> =>
      await post(`/job_mgmt/api/target/${id}/test_connection/`, data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),

    downloadTargetImportTemplate: async (): Promise<Blob> =>
      await get('/job_mgmt/api/target/import_template/', {
        responseType: 'blob',
      }),

    importTargets: async (
      file: File
    ): Promise<{
      created: Array<{ row: number; id: number; name: string }>;
      updated: Array<{ row: number; id: number; name: string }>;
      failed: Array<{ row: number; reason: string; values?: string[] }>;
    }> => {
      const formData = new FormData();
      formData.append('file', file);
      return await post('/job_mgmt/api/target/import/', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
    },
    queryNodes,
    getScriptList: scripts.list,
    getScriptSelectionIds: scripts.selectionIds,
    getScriptDetail: scripts.detail,
    getScriptRevisions: scripts.revisions,
    compareScriptRevision: scripts.compare,
    restoreScriptRevision: scripts.restore,

    // Script management
    createScript: async (
      data: ScriptFormData
    ): Promise<Script> => await post('/job_mgmt/api/script/', data),
    updateScript: async (
      id: number,
      data: Partial<ScriptFormData>
    ): Promise<Script> => await put(`/job_mgmt/api/script/${id}/`, data),
    deleteScript: scripts.remove,
    batchDeleteScripts: scripts.batchDelete,

    exportScripts: async (ids: number[]): Promise<Blob> =>
      await post('/job_mgmt/api/script/export/', { ids }, {
        responseType: 'blob',
      }),

    importScripts: async (
      file: File,
      team: number[],
    ): Promise<{
      created: Array<{ name: string; id: number }>;
      skipped: Array<{ name: string; reason: string }>;
      failed: Array<{ name: string; reason: string }>;
    }> => {
      const formData = new FormData();
      formData.append('file', file);
      team.forEach((id) => {
        formData.append('team', String(id));
      });
      return await post('/job_mgmt/api/script/import/', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
    },
    getPlaybookList: playbooks.list,
    getPlaybookSelectionIds: playbooks.selectionIds,
    getPlaybookDetail: playbooks.detail,

    // Playbook management
    createPlaybook: async (
      data: FormData
    ): Promise<Playbook> =>
      await post('/job_mgmt/api/playbook/', data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),

    updatePlaybook: async (
      id: number,
      data: Partial<PlaybookFormData>
    ): Promise<Playbook> => await patch(`/job_mgmt/api/playbook/${id}/`, data),
    deletePlaybook: playbooks.remove,

    upgradePlaybook: async (
      id: number,
      data: FormData
    ): Promise<Playbook> =>
      await post(`/job_mgmt/api/playbook/${id}/upgrade/`, data, {
        headers: { 'Content-Type': 'multipart/form-data' },
      }),
    getPlaybookRevisions: playbooks.revisions,
    comparePlaybookRevision: playbooks.compare,
    restorePlaybookRevision: playbooks.restore,

    downloadPlaybook: async (id: number): Promise<Blob> =>
      await get(`/job_mgmt/api/playbook/${id}/download/`, {
        responseType: 'blob',
      }),

    downloadPlaybookTemplate: async (): Promise<Blob> =>
      await get('/job_mgmt/api/playbook/download_template/', {
        responseType: 'blob',
      }),
    batchDeletePlaybook: async (ids: number[]) => playbooks.batchDelete(ids),

    previewPlaybookFile: async (
      id: number,
      filePath: string,
      revision?: string,
      asOf?: string,
    ): Promise<PlaybookFilePreview> =>
      await get(`/job_mgmt/api/playbook/${id}/preview_file/`, {
        params: {
          file_path: filePath,
          ...(revision ? { revision } : {}),
          ...(asOf ? { as_of: asOf } : {}),
        },
      }),
    uploadDistributionFile: (file: File) => uploadJobFile(post, file),

    // File distribution - execute distribution with file IDs
    createFileDistribution: async (
      data: {
        name: string;
        file_ids?: number[];
        file_source?: 'upload' | 'target';
        source_target_id?: number;
        source_target_ids?: number[];
        source_node_ids?: string[];
        group_by_source?: boolean;
        source_file_path?: string;
        target_source: ExecutionTargetSource;
        target_list: TargetListItem[];
        target_path: string;
        timeout?: number;
        overwrite_strategy?: string;
        team?: number[];
      }
    ): Promise<void> =>
      await post('/job_mgmt/api/execution/file_distribution/', data),

    // Scheduled Task management
    getScheduledTaskList: async (
      params: ScheduledTaskParams = {},
      config?: AxiosRequestConfig
    ): Promise<ScheduledTaskListResponse> =>
      await get('/job_mgmt/api/scheduled_task/', {
        params,
        ...config,
      }),

    getScheduledTaskDetail: async (
      id: number,
      config?: AxiosRequestConfig
    ): Promise<ScheduledTask & Partial<ScheduledTaskFormData>> =>
      await get(`/job_mgmt/api/scheduled_task/${id}/`, config),

    createScheduledTask: async (
      data: ScheduledTaskFormData
    ): Promise<ScheduledTask> => await post('/job_mgmt/api/scheduled_task/', data),
    updateScheduledTask: async (
      id: number,
      data: Partial<ScheduledTaskFormData>
    ): Promise<ScheduledTask> => await put(`/job_mgmt/api/scheduled_task/${id}/`, data),

    patchScheduledTask: async (
      id: number,
      data: Partial<ScheduledTask>
    ): Promise<ScheduledTask> =>
      await patch(`/job_mgmt/api/scheduled_task/${id}/`, data),

    deleteScheduledTask: async (id: number): Promise<void> => await del(`/job_mgmt/api/scheduled_task/${id}/`),
    runScheduledTaskNow: async (id: number): Promise<void> =>
      await post(`/job_mgmt/api/scheduled_task/${id}/run_now/`),
    getDashboardTrend: async (
      params: DashboardRangeParams,
      config?: AxiosRequestConfig
    ): Promise<DashboardTrend[]> =>
      await get('/job_mgmt/api/dashboard/trend/', {
        params: buildDashboardRangeQuery(params),
        ...config,
      }),

    getDashboardSuccessRateCompare: async (
      params: DashboardRangeParams,
      config?: AxiosRequestConfig
    ): Promise<DashboardSuccessRateCompare> =>
      await get('/job_mgmt/api/dashboard/success_rate_compare/', {
        params: buildDashboardRangeQuery(params),
        ...config,
      }),

    getDashboardStats: async (
      config?: AxiosRequestConfig
    ): Promise<DashboardStats> => await get('/job_mgmt/api/dashboard/stats/', config),
    getDashboardJobTypeDistribution: async (
      config?: AxiosRequestConfig
    ): Promise<DashboardJobTypeDistributionItem[]> =>
      await get('/job_mgmt/api/dashboard/job_type_distribution/', config),

    getDashboardExecutionStatusDistribution: async (
      params: DashboardRangeParams,
      config?: AxiosRequestConfig
    ): Promise<DashboardExecutionStatusDistributionItem[]> =>
      await get('/job_mgmt/api/dashboard/execution_status_distribution/', {
        params: buildDashboardRangeQuery(params),
        ...config,
      }),

    // Job Record management
    getJobRecordList: async (
      params: JobRecordParams = {},
      config?: AxiosRequestConfig
    ): Promise<JobRecordListResponse> =>
      await get('/job_mgmt/api/execution/', {
        params,
        ...config,
      }),

    getJobRecordDetail: async (
      id: number,
      config?: AxiosRequestConfig
    ): Promise<JobRecordDetail> => await get(`/job_mgmt/api/execution/${id}/`, config),

    // Re-execute job
    reExecuteJob: async (id: number): Promise<JobRecordDetail> =>
      await post(`/job_mgmt/api/execution/${id}/re_execute/`),

    // Cancel execution
    // 后端按状态分流：pending 直接 cancelled；running 进入 cancelling（远端执行可能仍在进行）
    cancelExecution: async (id: number): Promise<{ message: string; status: 'cancelled' | 'cancelling' }> =>
      await post(`/job_mgmt/api/execution/${id}/cancel/`),
    getCrontabPreview: async (
      cronExpression: string
    ): Promise<{ result: boolean; data: { next_runs: string[] } }> =>
      await post('/job_mgmt/api/scheduled_task/crontab_preview/', {
        cron_expression: cronExpression,
      }),

    // Quick Execution
    quickExecute: async (data: {
      name?: string;
      script_id?: number;
      script_type?: string;
      script_content?: string;
      target_source: ExecutionTargetSource;
      target_list: TargetListItem[];
      params?: TemplateParamItem[] | AdhocParamItem[];
      timeout?: number;
      team?: number[];
    }): Promise<any> => await post('/job_mgmt/api/execution/quick_execute/', data),

    playbookExecute: async (data: {
      name?: string;
      playbook_id: number;
      playbook_version?: string;
      playbook_as_of?: string;
      target_source: ExecutionTargetSource;
      target_list: TargetListItem[];
      params?: TemplateParamItem[];
      timeout?: number;
      team?: number[];
    }): Promise<any> => await post('/job_mgmt/api/execution/quick_execute/', data),
  };
};

export default useJobApi;
