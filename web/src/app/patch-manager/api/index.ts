import useApiClient from '@/utils/request';
import { AxiosRequestConfig } from 'axios';
import {
  ListResponse,
  OSType,
  Patch,
  PatchDashboardStats,
  PatchSource,
  PatchSourceParams,
  PatchTarget,
  PatchTargetParams,
  PatchParams,
  CandidateItem,
  BaselineComplianceDetailsParams,
  BaselineComplianceDetailsResponse,
  BaselineComplianceObjectsParams,
  BaselineComplianceObjectsResponse,
  IngestResult,
  NoticeCandidates,
  NoticeRuleInput,
  ScanSetting,
} from '@/app/patch-manager/types';

const BASE = '/patch_mgmt/api';

const usePatchManagerApi = () => {
  const { get, post, put, patch, del } = useApiClient();

  interface TargetConnectivityResult {
    target_id?: number;
    connectivity_status: string;
    port: number | null;
    detail: string;
    transport: 'node_executor' | 'nats_ssh' | 'ansible_winrm' | 'unknown';
    stage: string;
    reason_code: string;
  }

  return {
    // ── 补丁源 ──────────────────────────────────────────────────────────────────
    getPatchSourceList: async (
      params: PatchSourceParams = {},
      config?: AxiosRequestConfig
    ): Promise<ListResponse<PatchSource>> =>
      get(`${BASE}/patch_source/`, { params, ...config }),

    testPatchSourceConnectivity: async (data: Partial<PatchSource>): Promise<{
      connectivity_status: string; detail: string; status_code: number | null;
    }> => post(`${BASE}/patch_source/test_connectivity/`, data, { timeout: 20000 }),
    testExistingPatchSourceConnectivity: async (
      id: number,
      data: Partial<PatchSource>,
    ): Promise<{ connectivity_status: string; detail: string; status_code: number | null }> =>
      post(`${BASE}/patch_source/${id}/check_connectivity/`, data, { timeout: 20000 }),

    createPatchSource: async (data: Partial<PatchSource>): Promise<PatchSource> =>
      post(`${BASE}/patch_source/`, data),
    updatePatchSource: async (id: number, data: Partial<PatchSource>): Promise<PatchSource> =>
      patch(`${BASE}/patch_source/${id}/`, data),
    deletePatchSource: async (id: number): Promise<void> =>
      del(`${BASE}/patch_source/${id}/`),
    setPatchSourceEnabled: async (id: number, isEnabled: boolean): Promise<PatchSource> =>
      post(`${BASE}/patch_source/${id}/set_enabled/`, { is_enabled: isEnabled }),

    // 批量探测补丁源连通性；单个探测也走此接口，传 [id]
    checkPatchSourceConnectivity: async (
      sourceIds: number[]
    ): Promise<Array<{ source_id: number; connectivity_status: string; last_checked_at: string | null }>> =>
      post(`${BASE}/patch_source/check_connectivity/`, { source_ids: sourceIds }, { timeout: 60000 }),

    // 同步补丁源到补丁库(Linux yum/dnf 元数据);同步执行,超时放宽到 60s
    syncPatchSource: async (
      id: number
    ): Promise<{ total: number; created: number; updated: number }> =>
      post(`${BASE}/patch_source/${id}/sync/`, undefined, { timeout: 60000 }),

    // 预览补丁源候选补丁（不写库），供「同步入库」抽屉展示
    previewSyncPatchSource: async (
      id: number,
      params: { search?: string; page?: number; page_size?: number },
      config?: AxiosRequestConfig,
    ): Promise<{ items: CandidateItem[]; total: number; page: number; page_size: number }> =>
      post(`${BASE}/patch_source/${id}/preview_sync/`, params, { timeout: 60000, ...config }),

    // 将选中的候选补丁入库
    ingestPatchSource: async (
      id: number,
      keys: string[],
      severityOverrides?: Record<string, string>
    ): Promise<IngestResult> =>
      post(`${BASE}/patch_source/${id}/ingest/`, { keys, severity_overrides: severityOverrides }, { timeout: 120000 }),

    // ── 补丁库 ──────────────────────────────────────────────────────────────────
    getWindowsServerVersions: async (): Promise<Array<{ label: string; build: string }>> =>
      get(`${BASE}/patch/windows_versions/`),
    getPatchList: async (
      params: PatchParams = {},
      config?: AxiosRequestConfig
    ): Promise<ListResponse<Patch>> =>
      get(`${BASE}/patch/`, { params, ...config }),

    getPatchDetail: async (id: number): Promise<Patch> =>
      get(`${BASE}/patch/${id}/`),
    createPatch: async (data: Partial<Patch>): Promise<Patch> =>
      post(`${BASE}/patch/`, data),
    saveManualWindowsPatch: async (
      data: Partial<Patch>,
      file?: File,
      id?: number,
    ): Promise<Patch> => {
      const body = new FormData();
      body.append('metadata', JSON.stringify(data));
      if (file) body.append('file', file);
      const config = {
        headers: { 'Content-Type': undefined },
        timeout: 0,
      };
      return id
        ? put(`${BASE}/patch/${id}/`, body, config)
        : post(`${BASE}/patch/`, body, config);
    },

    uploadWindowsPatchPackage: async (id: number, file: File, replace = false): Promise<Patch> => {
      const body = new FormData();
      body.append('file', file);
      return post(`${BASE}/patch/${id}/${replace ? 'replace_package' : 'upload_package'}/`, body, {
        headers: { 'Content-Type': undefined },
        timeout: 0,
      });
    },

    updatePatch: async (id: number, data: Partial<Patch>): Promise<Patch> =>
      put(`${BASE}/patch/${id}/`, data),
    deletePatches: async (ids: number[]): Promise<{ deleted_count: number }> =>
      post(`${BASE}/patch/batch_delete/`, { ids }),

    // ── 目标管理 ────────────────────────────────────────────────────────────────
    getPatchTargetList: async (
      params: PatchTargetParams = {},
      config?: AxiosRequestConfig
    ): Promise<ListResponse<PatchTarget>> =>
      get(`${BASE}/patch_target/`, { params, ...config }),

    createPatchTarget: async (data: FormData | Partial<PatchTarget>): Promise<PatchTarget> =>
      post(
        `${BASE}/patch_target/`,
        data,
        data instanceof FormData ? { headers: { 'Content-Type': undefined } } : undefined,
      ),

    createPatchTargetBatch: async (data: Partial<PatchTarget>[]): Promise<PatchTarget[]> =>
      post(`${BASE}/patch_target/batch_create/`, { targets: data }),
    updatePatchTarget: async (id: number, data: FormData | Partial<PatchTarget>): Promise<PatchTarget> =>
      put(
        `${BASE}/patch_target/${id}/`,
        data,
        data instanceof FormData ? { headers: { 'Content-Type': undefined } } : undefined,
      ),

    deletePatchTarget: async (id: number): Promise<void> =>
      del(`${BASE}/patch_target/${id}/`),

    // 沿补丁真实执行链路同步探测；Windows Ansible win_ping 最长约 30s。
    downloadPatchTargetImportTemplate: async (): Promise<Blob> =>
      get(`${BASE}/patch_target/import_template/`, { responseType: 'blob' }),
    importPatchTargets: async (
      file: File,
    ): Promise<{
      created: Array<{ row: number; id: number; name: string }>;
      updated: Array<{ row: number; id: number; name: string }>;
      failed: Array<{ row: number; reason: string; values?: string[] }>;
    }> => {
      const formData = new FormData();
      formData.append('file', file);
      return post(`${BASE}/patch_target/import/`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
    },

    batchCheckPatchTargetConnectivity: async (
      targetIds: number[],
    ): Promise<{
      queued: Array<{ target_id: number }>;
      failed: Array<{ target_id: number; reason: string }>;
    }> => post(`${BASE}/patch_target/batch_check_connectivity/`, { target_ids: targetIds }),

    checkPatchTargetConnectivity: async (
      id: number,
      data?: FormData | Partial<PatchTarget>,
    ): Promise<TargetConnectivityResult> =>
      post(`${BASE}/patch_target/${id}/check_connectivity/`, data, {
        timeout: 45000,
        ...(data instanceof FormData ? { headers: { 'Content-Type': undefined } } : {}),
      }),

    testPatchTargetConnectivity: async (
      data: FormData | Partial<PatchTarget>,
    ): Promise<TargetConnectivityResult> =>
      post(`${BASE}/patch_target/test_connectivity/`, data, {
        timeout: 45000,
        ...(data instanceof FormData ? { headers: { 'Content-Type': undefined } } : {}),
      }),

    // 已纳入节点列表（轻量：仅 node_id + name），不受分页限制
    getImportedNodeIds: async (
      config?: AxiosRequestConfig,
    ): Promise<{ items: Array<{ node_id: string; name: string }> }> =>
      get(`${BASE}/patch_target/imported-node-ids/`, config),

    // 查询节点管理云区域列表（用于手动录入选择云区域）
    getCloudRegionList: async (
      params: { page?: number; page_size?: number; search?: string } = {}
    ): Promise<{ count: number; items: Array<{ id: number; name: string; display_name?: string }> }> =>
      get('/node_mgmt/api/cloud_region/', { params }),

    // 查询节点管理纳管节点（用于扫描/安装选择 node_mgmt 目标）
    queryNodes: async (
      params: {
        page?: number;
        page_size?: number;
        name?: string;
      },
      config?: AxiosRequestConfig
    ): Promise<{ count: number; items: Array<{ id: string; name: string; ip: string; operating_system?: string }> }> => {
      const { page, page_size, name } = params;
      const qs = new URLSearchParams();
      if (page !== undefined) qs.append('page', String(page));
      if (page_size !== undefined) qs.append('page_size', String(page_size));
      const body = name ? { filters: { keyword: [{ value: name, lookup_expr: 'icontains' }] } } : {};
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      return post(`/node_mgmt/api/node/search/${suffix}`, body, config);
    },

    // ── Dashboard ────────────────────────────────────────────────────────────────
    getPatchDashboardStats: async (
      config?: AxiosRequestConfig
    ): Promise<PatchDashboardStats> =>
      get(`${BASE}/dashboard/stats/`, config),

    // ── 扫描设置 ──
    // ── 扫描设置 ───────────────────────────────────────────────────────────────────
    getScanSetting: async (): Promise<ScanSetting> =>
      get(`${BASE}/scan_setting/`),
    updateScanSetting: async (
      data: Omit<Partial<ScanSetting>, 'notification_rules'> & {
        notification_rules?: NoticeRuleInput[];
      },
      file?: File,
    ): Promise<ScanSetting> => {
      if (!file) return put(`${BASE}/scan_setting/save/`, data);
      const body = new FormData();
      body.append('payload', JSON.stringify(data));
      body.append('file', file);
      return put(`${BASE}/scan_setting/save/`, body, {
        headers: { 'Content-Type': undefined },
        timeout: 0,
      });
    },

    getScanNotificationCandidates: async (): Promise<NoticeCandidates> =>
      get(`${BASE}/scan_setting/notification_candidates/`),

    // ── 基线管理 ──
    // ── 基线管理 ──────────────────────────────────────────────────────────────────
    getBaselineList: async (
      params: { page?: number; page_size?: number; search?: string; patch_ids?: string; os_type?: OSType } = {},
      config?: AxiosRequestConfig
    ): Promise<ListResponse<any>> =>
      get(`${BASE}/baseline/`, { params, ...config }),

    getBaselineDetail: async (id: number): Promise<any> =>
      get(`${BASE}/baseline/${id}/`),
    createBaseline: async (data: Record<string, any>): Promise<any> =>
      post(`${BASE}/baseline/`, data),
    updateBaseline: async (id: number, data: Record<string, any>): Promise<any> =>
      put(`${BASE}/baseline/${id}/`, data),
    deleteBaseline: async (id: number): Promise<void> =>
      del(`${BASE}/baseline/${id}/`),
    getBaselineRequirements: async (id: number, config?: AxiosRequestConfig): Promise<any[]> =>
      get(`${BASE}/baseline/${id}/requirements/`, config),
    addBaselineRequirements: async (id: number, data: { patch_ids: number[]; condition?: string }): Promise<any> =>
      post(`${BASE}/baseline/${id}/requirements/`, data),
    removeBaselineRequirements: async (id: number, requirementIds: number[]): Promise<void> =>
      del(`${BASE}/baseline/${id}/requirements/`, { data: { requirement_ids: requirementIds } }),
    saveBaseline: async (id: number | undefined, data: Record<string, any>): Promise<any> =>
      id == null ? post(`${BASE}/baseline/save/`, data) : put(`${BASE}/baseline/${id}/save/`, data),
    bindHostsToBaseline: async (id: number, targetIds: number[]): Promise<any> =>
      post(`${BASE}/baseline/${id}/bind_hosts/`, { target_ids: targetIds }),
    getBaselineHosts: async (id: number, config?: AxiosRequestConfig): Promise<any[]> =>
      get(`${BASE}/baseline/${id}/hosts/`, config),
    assessBaseline: async (id: number): Promise<any> =>
      post(`${BASE}/baseline/${id}/assess/`),
    getBaselineComplianceObjects: async (
      id: number,
      params: BaselineComplianceObjectsParams,
      config?: AxiosRequestConfig,
    ): Promise<BaselineComplianceObjectsResponse> =>
      get(`${BASE}/baseline/${id}/compliance_matrix_objects/`, { params, ...config }),

    getBaselineComplianceDetails: async (
      id: number,
      params: BaselineComplianceDetailsParams,
      config?: AxiosRequestConfig,
    ): Promise<BaselineComplianceDetailsResponse> =>
      get(`${BASE}/baseline/${id}/compliance_matrix_details/`, { params, ...config }),

    confirmPatchDecision: async (
      id: number,
      data: {
        binding_id?: number;
        requirement_id?: number;
        decision: 'install' | 'skip';
        items?: Array<{ binding_id: number; requirement_id: number }>;
      },
    ): Promise<{
      decision: string;
      display_status?: string;
      compliance_status?: string;
      catalog_url?: string;
      succeeded?: number;
      failed?: number;
      errors?: Array<{ binding_id: number; requirement_id: number; code: string; detail: string }>;
    }> =>
      post(`${BASE}/baseline/${id}/confirm_patch_decision/`, data),

    // ── 治理任务 ──
    // ── 治理任务 ──────────────────────────────────────────────────────────────────
    getGovernanceTaskList: async (
      params: { page?: number; page_size?: number; search?: string; task_type?: 'install' | 'reboot' } = {},
      config?: AxiosRequestConfig
    ): Promise<ListResponse<any>> =>
      get(`${BASE}/governance/`, { params, ...config }),

    getGovernanceTaskDetail: async (
      id: number,
      config?: AxiosRequestConfig,
    ): Promise<any> => get(`${BASE}/governance/${id}/`, config),

    getGovernanceRiskItemDetail: async (
      taskId: number,
      riskItemId: string,
      config?: AxiosRequestConfig,
    ): Promise<any> =>
      get(`${BASE}/governance/${taskId}/risk-item-detail/`, {
        params: { risk_item_id: riskItemId },
        ...config,
      }),

    createGovernanceTask: async (data: Record<string, any>): Promise<any> =>
      post(`${BASE}/governance/`, data),
    cancelGovernanceTask: async (id: number, reason: string): Promise<any> =>
      post(`${BASE}/governance/${id}/cancel/`, { reason }),
    retryGovernanceTaskHost: async (taskId: number, riskItemId: string): Promise<any> =>
      post(`${BASE}/governance/${taskId}/retry-host/`, { risk_item_id: riskItemId }),

    // ── 风险治理 ──
    // ── 风险治理 ──────────────────────────────────────────────────────────────────
    getRiskList: async (
      params: {
        view?: string;
        compliance?: string;
        remediation?: string;
        severity?: string;
        os_type?: string;
        host_id?: number;
        baseline_id?: number;
        patch_id?: number;
        search?: string;
        page?: number;
        page_size?: number;
      } = {},
      config?: AxiosRequestConfig
    ): Promise<any> =>
      get(`${BASE}/risk/`, { params, ...config }),

    getRiskSummary: async (config?: AxiosRequestConfig): Promise<any> =>
      get(`${BASE}/risk/summary/`, config),
    remediateRisk: async (data: {
      items: Array<{ host_id: number; patch_id: number }>;
      execution_mode?: 'now' | 'window';
      execution_window_start?: string;
      execution_window_end?: string;
      auto_reboot?: boolean;
      name: string;
    }): Promise<any> => post(`${BASE}/risk/remediate/`, data),

    rebootRisk: async (data: {
      target_ids: number[];
      execution_window_start?: string;
      execution_window_end?: string;
      name: string;
      scope_token: string;
    }): Promise<any> => post(`${BASE}/risk/reboot/`, data),

    previewRebootRisk: async (targetIds: number[]): Promise<{
      target_ids: number[];
      scope_token: string;
      items: Array<Record<string, any>>;
    }> => post(`${BASE}/risk/reboot_preview/`, { target_ids: targetIds }),
  };
};

export default usePatchManagerApi;
