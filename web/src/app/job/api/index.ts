import { useCallback } from 'react';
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
  ScriptListResponse,
  Script,
  ScriptFormData,
  PlaybookParams,
  PlaybookListResponse,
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

const useJobApi = () => {
  const { get, post, put, del, patch } = useApiClient();

  const getDangerousRuleList = async (
    params: DangerousRuleParams = {},
    config?: AxiosRequestConfig
  ): Promise<DangerousRuleListResponse> => {
    return await get('/job_mgmt/api/dangerous_rule/', {
      params,
      ...config,
    });
  };

  const getDangerousRuleDetail = async (
    id: number,
    config?: AxiosRequestConfig
  ): Promise<DangerousRule> => {
    return await get(`/job_mgmt/api/dangerous_rule/${id}/`, config);
  };

  const createDangerousRule = async (
    data: DangerousRuleFormData
  ): Promise<DangerousRule> => {
    return await post('/job_mgmt/api/dangerous_rule/', data);
  };

  const updateDangerousRule = async (
    id: number,
    data: Partial<DangerousRuleFormData>
  ): Promise<DangerousRule> => {
    return await put(`/job_mgmt/api/dangerous_rule/${id}/`, data);
  };

  const patchDangerousRule = async (
    id: number,
    data: Partial<DangerousRule>
  ): Promise<DangerousRule> => {
    return await patch(`/job_mgmt/api/dangerous_rule/${id}/`, data);
  };

  const deleteDangerousRule = async (id: number): Promise<void> => {
    return await del(`/job_mgmt/api/dangerous_rule/${id}/`);
  };

  // Get enabled dangerous rules for script validation
  const getEnabledDangerousRules = async (
    config?: AxiosRequestConfig
  ): Promise<{ confirm: string[]; forbidden: string[] }> => {
    return await get('/job_mgmt/api/dangerous_rule/enabled_rules/', config);
  };

  // Dangerous path management
  const getDangerousPathList = async (
    params: DangerousRuleParams = {},
    config?: AxiosRequestConfig
  ): Promise<DangerousRuleListResponse> => {
    return await get('/job_mgmt/api/dangerous_path/', {
      params,
      ...config,
    });
  };

  const getDangerousPathDetail = async (
    id: number,
    config?: AxiosRequestConfig
  ): Promise<DangerousRule> => {
    return await get(`/job_mgmt/api/dangerous_path/${id}/`, config);
  };

  const createDangerousPath = async (
    data: DangerousRuleFormData
  ): Promise<DangerousRule> => {
    return await post('/job_mgmt/api/dangerous_path/', data);
  };

  const updateDangerousPath = async (
    id: number,
    data: Partial<DangerousRuleFormData>
  ): Promise<DangerousRule> => {
    return await put(`/job_mgmt/api/dangerous_path/${id}/`, data);
  };

  const patchDangerousPath = async (
    id: number,
    data: Partial<DangerousRule>
  ): Promise<DangerousRule> => {
    return await patch(`/job_mgmt/api/dangerous_path/${id}/`, data);
  };

  const deleteDangerousPath = async (id: number): Promise<void> => {
    return await del(`/job_mgmt/api/dangerous_path/${id}/`);
  };

  // Get enabled dangerous paths for file distribution validation
  const getEnabledDangerousPaths = async (
    config?: AxiosRequestConfig
  ): Promise<EnabledDangerousPaths> => {
    return await get('/job_mgmt/api/dangerous_path/enabled_paths/', config);
  };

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

  const getTargetSelectionIds = (params: Pick<TargetParams, 'name'>): Promise<{ ids: number[] }> =>
    get('/job_mgmt/api/target/selection_ids/', { params });

  const adjustOrganizations = (
    resource: BatchResource,
    adjustment: OrganizationAdjustment
  ): Promise<OrganizationPreview> =>
    post(`/job_mgmt/api/${resource}/adjust_organizations/`, adjustment);

  const createTarget = async (
    data: FormData
  ): Promise<Target> => {
    return await post('/job_mgmt/api/target/', data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  const updateTarget = async (
    id: number,
    data: FormData
  ): Promise<Target> => {
    return await put(`/job_mgmt/api/target/${id}/`, data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  const deleteTarget = async (id: number): Promise<void> => {
    return await del(`/job_mgmt/api/target/${id}/`);
  };

  const batchDeleteTargets = (ids: number[]): Promise<{ deleted_count: number }> =>
    post('/job_mgmt/api/target/batch_delete/', { ids });

  const syncTargets = async (data: { node_ids?: string[]; team: number[] }): Promise<void> => {
    return await post('/job_mgmt/api/target/sync_from_nodes/', data);
  };

  const testTargetConnection = async (
    data: FormData
  ): Promise<{ success: boolean; message?: string }> => {
    return await post('/job_mgmt/api/target/test_connection/', data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  const testSavedTargetConnection = async (
    id: number,
    data: FormData
  ): Promise<{ success: boolean; message?: string }> => {
    return await post(`/job_mgmt/api/target/${id}/test_connection/`, data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  const downloadTargetImportTemplate = async (): Promise<Blob> => {
    return await get('/job_mgmt/api/target/import_template/', {
      responseType: 'blob',
    });
  };

  const importTargets = async (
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
  };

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

  // Script management
  const getScriptList = useCallback(async (
    params: ScriptParams = {},
    config?: AxiosRequestConfig
  ): Promise<ScriptListResponse> => {
    return await get('/job_mgmt/api/script/', {
      params,
      ...config,
    });
  }, [get]);

  const getScriptSelectionIds = (params: Omit<ScriptParams, 'page' | 'page_size'>): Promise<{ ids: number[] }> =>
    get('/job_mgmt/api/script/selection_ids/', { params });

  const getScriptDetail = async (
    id: number,
    config?: AxiosRequestConfig
  ): Promise<Script> => {
    return await get(`/job_mgmt/api/script/${id}/`, config);
  };

  const getScriptRevisions = async (
    id: number,
    params: { page?: number; page_size?: number } = {}
  ): Promise<TemplateRevisionList> => {
    return await get(`/job_mgmt/api/script/${id}/revisions/`, { params });
  };

  const compareScriptRevision = async (
    id: number,
    revisionId: number
  ): Promise<ScriptRevisionCompare> => {
    return await get(`/job_mgmt/api/script/${id}/revisions/${revisionId}/compare/`);
  };

  const restoreScriptRevision = async (
    id: number,
    revisionId: number
  ): Promise<Script> => {
    return await post(`/job_mgmt/api/script/${id}/revisions/${revisionId}/restore/`);
  };

  const createScript = async (
    data: ScriptFormData
  ): Promise<Script> => {
    return await post('/job_mgmt/api/script/', data);
  };

  const updateScript = async (
    id: number,
    data: Partial<ScriptFormData>
  ): Promise<Script> => {
    return await put(`/job_mgmt/api/script/${id}/`, data);
  };

  const deleteScript = async (id: number): Promise<void> => {
    return await del(`/job_mgmt/api/script/${id}/`);
  };

  const batchDeleteScripts = (ids: number[]): Promise<{ deleted_count: number }> =>
    post('/job_mgmt/api/script/batch_delete/', { ids });

  const exportScripts = async (ids: number[]): Promise<Blob> => {
    return await post('/job_mgmt/api/script/export/', { ids }, {
      responseType: 'blob',
    });
  };

  const importScripts = async (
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
  };

  // Playbook management
  const getPlaybookList = useCallback(async (
    params: PlaybookParams = {},
    config?: AxiosRequestConfig
  ): Promise<PlaybookListResponse> => {
    return await get('/job_mgmt/api/playbook/', {
      params,
      ...config,
    });
  }, [get]);

  const getPlaybookSelectionIds = (params: Omit<PlaybookParams, 'page' | 'page_size'>): Promise<{ ids: number[] }> =>
    get('/job_mgmt/api/playbook/selection_ids/', { params });

  const getPlaybookDetail = async (
    id: number,
    config?: AxiosRequestConfig
  ): Promise<Playbook> => {
    return await get(`/job_mgmt/api/playbook/${id}/`, config);
  };

  const createPlaybook = async (
    data: FormData
  ): Promise<Playbook> => {
    return await post('/job_mgmt/api/playbook/', data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  const updatePlaybook = async (
    id: number,
    data: Partial<PlaybookFormData>
  ): Promise<Playbook> => {
    return await patch(`/job_mgmt/api/playbook/${id}/`, data);
  };

  const deletePlaybook = async (id: number): Promise<void> => {
    return await del(`/job_mgmt/api/playbook/${id}/`);
  };

  const upgradePlaybook = async (
    id: number,
    data: FormData
  ): Promise<Playbook> => {
    return await post(`/job_mgmt/api/playbook/${id}/upgrade/`, data, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  const getPlaybookRevisions = async (
    id: number,
    params: { page?: number; page_size?: number } = {}
  ): Promise<TemplateRevisionList> => {
    return await get(`/job_mgmt/api/playbook/${id}/revisions/`, { params });
  };

  const comparePlaybookRevision = async (
    id: number,
    revisionId: number
  ): Promise<PlaybookRevisionCompare> => {
    return await get(`/job_mgmt/api/playbook/${id}/revisions/${revisionId}/compare/`);
  };

  const restorePlaybookRevision = async (
    id: number,
    revisionId: number
  ): Promise<Playbook> => {
    return await post(`/job_mgmt/api/playbook/${id}/revisions/${revisionId}/restore/`);
  };

  const downloadPlaybook = async (id: number): Promise<Blob> => {
    return await get(`/job_mgmt/api/playbook/${id}/download/`, {
      responseType: 'blob',
    });
  };

  const downloadPlaybookTemplate = async (): Promise<Blob> => {
    return await get('/job_mgmt/api/playbook/download_template/', {
      responseType: 'blob',
    });
  };

  const batchDeletePlaybook = async (ids: number[]): Promise<{ deleted_count: number }> => {
    return await post('/job_mgmt/api/playbook/batch_delete/', { ids });
  };

  const previewPlaybookFile = async (
    id: number,
    filePath: string,
    revision?: string,
    asOf?: string,
  ): Promise<PlaybookFilePreview> => {
    return await get(`/job_mgmt/api/playbook/${id}/preview_file/`, {
      params: {
        file_path: filePath,
        ...(revision ? { revision } : {}),
        ...(asOf ? { as_of: asOf } : {}),
      },
    });
  };

  // File distribution - upload file first
  const uploadDistributionFile = async (
    file: File
  ): Promise<{ id: number; original_name: string; file_key: string; file_size: number; created_at: string }> => {
    const formData = new FormData();
    formData.append('file', file);
    return await post('/job_mgmt/api/distribution_file/upload/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  };

  // File distribution - execute distribution with file IDs
  const createFileDistribution = async (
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
  ): Promise<void> => {
    return await post('/job_mgmt/api/execution/file_distribution/', data);
  };

  // Scheduled Task management
  const getScheduledTaskList = async (
    params: ScheduledTaskParams = {},
    config?: AxiosRequestConfig
  ): Promise<ScheduledTaskListResponse> => {
    return await get('/job_mgmt/api/scheduled_task/', {
      params,
      ...config,
    });
  };

  const getScheduledTaskDetail = async (
    id: number,
    config?: AxiosRequestConfig
  ): Promise<ScheduledTask & Partial<ScheduledTaskFormData>> => {
    return await get(`/job_mgmt/api/scheduled_task/${id}/`, config);
  };

  const createScheduledTask = async (
    data: ScheduledTaskFormData
  ): Promise<ScheduledTask> => {
    return await post('/job_mgmt/api/scheduled_task/', data);
  };

  const updateScheduledTask = async (
    id: number,
    data: Partial<ScheduledTaskFormData>
  ): Promise<ScheduledTask> => {
    return await put(`/job_mgmt/api/scheduled_task/${id}/`, data);
  };

  const patchScheduledTask = async (
    id: number,
    data: Partial<ScheduledTask>
  ): Promise<ScheduledTask> => {
    return await patch(`/job_mgmt/api/scheduled_task/${id}/`, data);
  };

  const deleteScheduledTask = async (id: number): Promise<void> => {
    return await del(`/job_mgmt/api/scheduled_task/${id}/`);
  };

  const runScheduledTaskNow = async (id: number): Promise<void> => {
    return await post(`/job_mgmt/api/scheduled_task/${id}/run_now/`);
  };

  // 自定义区间优先 start_date/end_date，否则回退 days（默认 7）
  const buildDashboardRangeQuery = (params: DashboardRangeParams) => {
    if (params.startDate && params.endDate) {
      return { start_date: params.startDate, end_date: params.endDate };
    }
    return { days: params.days ?? 7 };
  };

  const getDashboardTrend = async (
    params: DashboardRangeParams,
    config?: AxiosRequestConfig
  ): Promise<DashboardTrend[]> => {
    return await get('/job_mgmt/api/dashboard/trend/', {
      params: buildDashboardRangeQuery(params),
      ...config,
    });
  };

  const getDashboardSuccessRateCompare = async (
    params: DashboardRangeParams,
    config?: AxiosRequestConfig
  ): Promise<DashboardSuccessRateCompare> => {
    return await get('/job_mgmt/api/dashboard/success_rate_compare/', {
      params: buildDashboardRangeQuery(params),
      ...config,
    });
  };

  const getDashboardStats = async (
    config?: AxiosRequestConfig
  ): Promise<DashboardStats> => {
    return await get('/job_mgmt/api/dashboard/stats/', config);
  };

  const getDashboardJobTypeDistribution = async (
    config?: AxiosRequestConfig
  ): Promise<DashboardJobTypeDistributionItem[]> => {
    return await get('/job_mgmt/api/dashboard/job_type_distribution/', config);
  };

  const getDashboardExecutionStatusDistribution = async (
    params: DashboardRangeParams,
    config?: AxiosRequestConfig
  ): Promise<DashboardExecutionStatusDistributionItem[]> => {
    return await get('/job_mgmt/api/dashboard/execution_status_distribution/', {
      params: buildDashboardRangeQuery(params),
      ...config,
    });
  };

  interface TemplateParamItem {
    name: string;
    value: unknown;
    is_modified: boolean;
  }

  interface AdhocParamItem {
    value: string;
  }

  // Quick Execution
  const quickExecute = async (data: {
    name?: string;
    script_id?: number;
    script_type?: string;
    script_content?: string;
    target_source: ExecutionTargetSource;
    target_list: TargetListItem[];
    params?: TemplateParamItem[] | AdhocParamItem[];
    timeout?: number;
    team?: number[];
  }): Promise<any> => {
    return await post('/job_mgmt/api/execution/quick_execute/', data);
  };

  const playbookExecute = async (data: {
    name?: string;
    playbook_id: number;
    playbook_version?: string;
    playbook_as_of?: string;
    target_source: ExecutionTargetSource;
    target_list: TargetListItem[];
    params?: TemplateParamItem[];
    timeout?: number;
    team?: number[];
  }): Promise<any> => {
    return await post('/job_mgmt/api/execution/quick_execute/', data);
  };

  // Job Record management
  const getJobRecordList = async (
    params: JobRecordParams = {},
    config?: AxiosRequestConfig
  ): Promise<JobRecordListResponse> => {
    return await get('/job_mgmt/api/execution/', {
      params,
      ...config,
    });
  };

  const getJobRecordDetail = async (
    id: number,
    config?: AxiosRequestConfig
  ): Promise<JobRecordDetail> => {
    return await get(`/job_mgmt/api/execution/${id}/`, config);
  };

  // Re-execute job
  const reExecuteJob = async (id: number): Promise<JobRecordDetail> => {
    return await post(`/job_mgmt/api/execution/${id}/re_execute/`);
  };

  // Cancel execution
  // 后端按状态分流：pending 直接 cancelled；running 进入 cancelling（远端执行可能仍在进行）
  const cancelExecution = async (id: number): Promise<{ message: string; status: 'cancelled' | 'cancelling' }> => {
    return await post(`/job_mgmt/api/execution/${id}/cancel/`);
  };

  const getCrontabPreview = async (
    cronExpression: string
  ): Promise<{ result: boolean; data: { next_runs: string[] } }> => {
    return await post('/job_mgmt/api/scheduled_task/crontab_preview/', {
      cron_expression: cronExpression,
    });
  };

  return {
    getDangerousRuleList,
    getDangerousRuleDetail,
    createDangerousRule,
    updateDangerousRule,
    patchDangerousRule,
    deleteDangerousRule,
    getEnabledDangerousRules,
    getDangerousPathList,
    getDangerousPathDetail,
    createDangerousPath,
    updateDangerousPath,
    patchDangerousPath,
    deleteDangerousPath,
    getEnabledDangerousPaths,
    getTargetList,
    getTargetSelectionIds,
    adjustOrganizations,
    createTarget,
    updateTarget,
    deleteTarget,
    batchDeleteTargets,
    syncTargets,
    testTargetConnection,
    testSavedTargetConnection,
    downloadTargetImportTemplate,
    importTargets,
    queryNodes,
    getScriptList,
    getScriptSelectionIds,
    getScriptDetail,
    getScriptRevisions,
    compareScriptRevision,
    restoreScriptRevision,
    createScript,
    updateScript,
    deleteScript,
    batchDeleteScripts,
    exportScripts,
    importScripts,
    getPlaybookList,
    getPlaybookSelectionIds,
    getPlaybookDetail,
    createPlaybook,
    updatePlaybook,
    deletePlaybook,
    upgradePlaybook,
    getPlaybookRevisions,
    comparePlaybookRevision,
    restorePlaybookRevision,
    downloadPlaybook,
    downloadPlaybookTemplate,
    batchDeletePlaybook,
    previewPlaybookFile,
    uploadDistributionFile,
    createFileDistribution,
    getScheduledTaskList,
    getScheduledTaskDetail,
    createScheduledTask,
    updateScheduledTask,
    patchScheduledTask,
    deleteScheduledTask,
    runScheduledTaskNow,
    getDashboardTrend,
    getDashboardSuccessRateCompare,
    getDashboardStats,
    getDashboardJobTypeDistribution,
    getDashboardExecutionStatusDistribution,
    getJobRecordList,
    getJobRecordDetail,
    reExecuteJob,
    cancelExecution,
    getCrontabPreview,
    quickExecute,
    playbookExecute,
  };
};

export default useJobApi;
