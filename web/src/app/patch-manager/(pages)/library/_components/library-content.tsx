'use client';

import { useState, useEffect, useMemo, useRef } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Tag, Button, Input, Select, Space, Modal, Form, message, Tooltip, Upload, Dropdown } from 'antd';
import PermissionWrapper from '@/components/permission';
import type { ColumnsType } from 'antd/es/table';
import { PlusOutlined, CloudDownloadOutlined, EditOutlined, DeleteOutlined, CloseOutlined, DownOutlined, InboxOutlined, UploadOutlined } from '@ant-design/icons';
import SearchCombination from '@/components/search-combination';
import type { FieldConfig, SearchFilters } from '@/components/search-combination/types';
import useApiClient from '@/utils/request';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import usePatchManagerApi from '@/app/patch-manager/api';
import { createListRequestCoordinator } from '@/app/patch-manager/utils/list-request-coordinator';
import type { Patch, PatchOriginType, PatchSeverity, OSType, PackageStatus, PatchParams, CandidateItem, PatchSource, IngestResult } from '@/app/patch-manager/types';
import SeverityTag from '@/app/patch-manager/components/severity-tag';
import ReadyTag from '@/app/patch-manager/components/ready-tag';
import PatchSourceDisplay from '@/app/patch-manager/components/patch-source-display';
import CustomTable from '@/components/custom-table';
import OperateDrawer from '@/components/operate-drawer';
import PatchDeletePopconfirm from '@/app/patch-manager/components/delete-popconfirm';
import FilterToolbar from '@/components/filter-toolbar';
import KeywordSearch from '@/components/keyword-search';
import {
  getWindowsPackageUploadState,
  windowsPackageReplacementSelected,
} from '@/app/patch-manager/components/windows-package-upload-state';
import {
  LINUX_SOURCE_TYPE_FILTER_VALUES,
  PACKAGE_STATUS_FILTER_VALUES,
  presentPackageStatus,
} from '@/app/patch-manager/components/library-presentation';
import {
  createCandidateSelection,
  reconcileCandidatePageSelection,
  removeCandidateFromSelection,
} from '@/app/patch-manager/components/candidate-selection';
import { useTranslation } from '@/utils/i18n';
import { useScreenAwareRouter } from '@/console-layout';
import { PATCH_MANAGER_POLL_INTERVAL_MS } from '@/app/patch-manager/constants/polling';
import {
  formatArchitecture,
  formatArchitectures,
  LINUX_ARCHITECTURE_FILTER_OPTIONS,
  LINUX_ARCHITECTURE_OPTIONS,
  normalizeArchitecture,
  WINDOWS_ARCHITECTURE_FILTER_OPTIONS,
  WINDOWS_ARCHITECTURE_OPTIONS,
} from '@/app/patch-manager/constants/architecture';
import {
  LIBRARY_PERMISSION_PATH,
  type LibraryTabKey,
} from './library-routes';

const OS_TYPE_MAP: Record<LibraryTabKey, OSType> = {
  win: 'windows',
  linux: 'linux',
};

const SOURCE_TYPE_LABELS: Record<PatchOriginType, string> = {
  manual: '手动',
  wsus: 'WSUS',
  yum_repo: 'yum repo',
  dnf_repo: 'dnf repo',
  apt_repo: 'apt repo',
};

function getPatchSourceTypes(patch: Patch): PatchOriginType[] {
  const types: PatchOriginType[] = (patch.source_details || []).map((item) => item.source_type);
  if (types.length === 0 && patch.source_type) types.push(patch.source_type);
  return Array.from(new Set(types));
}

function getPatchName(patch: Patch): string {
  if (patch.os_type === 'windows') {
    return patch.windows_detail?.kb_number || patch.title || '--';
  }
  return patch.linux_detail?.pkg_name || patch.title || '--';
}

function getPatchVersion(patch: Patch): string {
  if (patch.os_type === 'windows') {
    return (patch.windows_detail?.product_list || []).join('、') || '--';
  }
  return patch.linux_detail?.distro_name || '--';
}

function getPatchArch(patch: Patch): string {
  const archs = patch.os_type === 'windows'
    ? patch.windows_detail?.architectures
    : patch.linux_detail?.architectures;
  return formatArchitectures(archs);
}

function normalizeRepoType(repoType?: string): string {
  switch (repoType) {
    case 'yum_repo':
      return 'yum';
    case 'dnf_repo':
      return 'dnf';
    case 'apt_repo':
      return 'apt';
    default:
      return repoType || 'yum';
  }
}

export default function LibraryContent({ activeTab }: { activeTab: LibraryTabKey }) {
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const api = usePatchManagerApi();
  const { isLoading } = useApiClient();
  const { convertToLocalizedTime } = useLocalizedTime();
  const [windowsVersions, setWindowsVersions] = useState<Array<{ label: string; build: string }>>([]);
  const [data, setData] = useState<Patch[]>([]);
  const [loading, setLoading] = useState(false);
  const listRequestCoordinatorRef = useRef(createListRequestCoordinator(setLoading));
  const [filters, setFilters] = useState<SearchFilters>({});
  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [candidateSearch, setCandidateSearch] = useState('');
  const [candidateSelection, setCandidateSelection] = useState(createCandidateSelection);
  const [editingPatch, setEditingPatch] = useState<Patch | null>(null);
  const [createSaving, setCreateSaving] = useState(false);
  const [editSaving, setEditSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [selectedPatchIds, setSelectedPatchIds] = useState<number[]>([]);
  const [createForm] = Form.useForm();
  const [editForm] = Form.useForm();
  const editPackageFileList = Form.useWatch('package_file', editForm);
  const [pagination, setPagination] = useState({ current: 1, pageSize: 20, total: 0 });

  // 同步入库抽屉
  const [sources, setSources] = useState<PatchSource[]>([]);
  const sourceRequestCoordinatorRef = useRef(createListRequestCoordinator(() => undefined));
  const [selectedSourceId, setSelectedSourceId] = useState<number | null>(null);
  const [candidateData, setCandidateData] = useState<CandidateItem[]>([]);
  const [candidateLoading, setCandidateLoading] = useState(false);
  const candidateRequestCoordinatorRef = useRef(createListRequestCoordinator(setCandidateLoading));
  const [candidateActionLoading, setCandidateActionLoading] = useState(false);
  const [candidatePagination, setCandidatePagination] = useState({ current: 1, pageSize: 20, total: 0 });
  const [candidateSeverity, setCandidateSeverity] = useState<Record<string, string>>({});
  const [batchSeverityOpen, setBatchSeverityOpen] = useState(false);
  const [batchSeverityValue, setBatchSeverityValue] = useState<string | undefined>(undefined);

  const SEVERITY_SELECT_OPTIONS = (['critical', 'important', 'moderate', 'low'] as const)
    .map((value) => ({ label: t(`patchManager.severityValues.${value}`), value }));
  const severityFilterOptions = (['critical', 'important', 'moderate', 'low', 'unspecified'] as const)
    .map((id) => ({ id, name: t(`patchManager.severityValues.${id}`) }));
  const readyFilterOptions = PACKAGE_STATUS_FILTER_VALUES
    .map((id) => ({ id, name: t(`patchManager.readyStatus.${presentPackageStatus(id)}`) }));

  const buildParams = (page: number, pageSize: number, currentFilters: SearchFilters): PatchParams => {
    const params: PatchParams = {
      page,
      page_size: pageSize,
      os_type: activeTab === 'win' ? 'windows' : 'linux',
    };
    Object.entries(currentFilters).forEach(([key, conds]) => {
      conds.forEach((c) => {
        if (c.lookup_expr === 'icontains') {
          if (key === 'name') params.name = String(c.value);
          else if (key === 'title') params.search = String(c.value);
          else if (key === 'version') params.version = String(c.value);
        } else if (c.lookup_expr === 'in') {
          const arr = c.value as string[];
          if (arr.length === 0) return;
          if (key === 'severity') params.severity = arr[0] as PatchSeverity;
          else if (key === 'ready') params.pkg_status = arr[0] as PackageStatus;
          else if (key === 'arch') params.arch = arr[0];
          else if (key === 'version') params.version = arr[0];
          else if (key === 'sourceType') params.source_type = arr[0] as PatchOriginType;
        }
      });
    });
    return params;
  };

  const loadData = async (
    page?: number,
    pageSize?: number,
    currentFilters?: SearchFilters,
    silent = false,
  ) => {
    const coordinator = listRequestCoordinatorRef.current;
    const ticket = coordinator.begin({ visible: !silent });
    if (!ticket) return;
    const targetPage = page ?? pagination.current;
    const targetSize = pageSize ?? pagination.pageSize;
    const targetFilters = currentFilters ?? filters;
    try {
      const res = await api.getPatchList(
        buildParams(targetPage, targetSize, targetFilters),
        { signal: ticket.signal },
      );
      if (coordinator.shouldApply(ticket)) {
        setData(res.items || []);
        setPagination((p) => ({ ...p, current: targetPage, pageSize: targetSize, total: res.count || 0 }));
      }
    } catch {
      if (coordinator.shouldApply(ticket)) {
        setData([]);
        setPagination((p) => ({ ...p, current: targetPage, pageSize: targetSize, total: 0 }));
      }
    } finally {
      coordinator.finish(ticket);
    }
  };

  useEffect(() => {
    if (isLoading) return;
    setSelectedPatchIds([]);
    setPagination((p) => ({ ...p, current: 1 }));
    loadData(1, pagination.pageSize, filters);
  }, [isLoading, activeTab]);

  const hasProcessingPackage = data.some((patch) => patch.pkg_status === 'downloading');
  useEffect(() => {
    if (!hasProcessingPackage) return;
    const timer = window.setInterval(
      () => loadData(undefined, undefined, undefined, true),
      PATCH_MANAGER_POLL_INTERVAL_MS,
    );
    return () => window.clearInterval(timer);
  }, [hasProcessingPackage, activeTab, pagination.current, pagination.pageSize, filters]);

  const apiRef = useRef(api);
  apiRef.current = api;
  useCurrentEffect(({ guard }) => {
    if (isLoading) return undefined;
    apiRef.current.getWindowsServerVersions()
      .then(guard((items) => {
        setWindowsVersions(Array.isArray(items) ? items : []);
      }))
      .catch(() => undefined);
  }, [isLoading]);

  useEffect(() => () => {
    listRequestCoordinatorRef.current.invalidate();
    sourceRequestCoordinatorRef.current.invalidate();
    candidateRequestCoordinatorRef.current.invalidate();
  }, []);

  const editPackageUploadState = useMemo(
    () => getWindowsPackageUploadState(editingPatch),
    [editingPatch],
  );

  const editInitialValues = useMemo(() => {
    if (!editingPatch) return {};
    const base = { title: editingPatch.title, severity: editingPatch.severity };
    if (activeTab === 'win') {
      return {
        ...base,
        name: editingPatch.windows_detail?.kb_number || '',
        version: editingPatch.windows_detail?.product_list?.[0] || '',
        arch: normalizeArchitecture((editingPatch.windows_detail?.architectures || [])[0]),
        package_file: getWindowsPackageUploadState(editingPatch).fileList,
      };
    }
    return {
      ...base,
      name: editingPatch.linux_detail?.pkg_name || '',
      minVer: editingPatch.linux_detail?.pkg_version || '',
      dist: editingPatch.linux_detail?.distro_name || '',
      arch: normalizeArchitecture((editingPatch.linux_detail?.architectures || [])[0]),
    };
  }, [editingPatch, activeTab]);

  const winFieldConfigs: FieldConfig[] = [
    { name: 'name', label: t('patchManager.kbNumber'), lookup_expr: 'icontains' },
    { name: 'title', label: t('patchManager.libraryPage.description'), lookup_expr: 'icontains' },
    { name: 'version', label: t('patchManager.libraryPage.applicableVersion'), lookup_expr: 'icontains', options: windowsVersions.map((item) => ({ id: item.label, name: item.label })) },
    { name: 'arch', label: t('patchManager.arch'), lookup_expr: 'in', options: WINDOWS_ARCHITECTURE_FILTER_OPTIONS },
    { name: 'severity', label: t('patchManager.severity'), lookup_expr: 'in', options: severityFilterOptions },
    { name: 'ready', label: t('patchManager.libraryPage.readyStatus'), lookup_expr: 'in', options: readyFilterOptions },
    { name: 'sourceType', label: t('patchManager.libraryPage.sourceType'), lookup_expr: 'in', options: [{ id: 'manual', name: t('patchManager.manual') }, { id: 'wsus', name: 'WSUS' }] },
  ];

  const linuxFieldConfigs: FieldConfig[] = [
    { name: 'name', label: t('patchManager.packageName'), lookup_expr: 'icontains' },
    { name: 'title', label: t('patchManager.libraryPage.description'), lookup_expr: 'icontains' },
    { name: 'version', label: t('patchManager.distro'), lookup_expr: 'icontains' },
    { name: 'arch', label: t('patchManager.arch'), lookup_expr: 'in', options: LINUX_ARCHITECTURE_FILTER_OPTIONS },
    { name: 'severity', label: t('patchManager.severity'), lookup_expr: 'in', options: severityFilterOptions },
    { name: 'ready', label: t('patchManager.libraryPage.readyStatus'), lookup_expr: 'in', options: readyFilterOptions },
    { name: 'sourceType', label: t('patchManager.libraryPage.sourceType'), lookup_expr: 'in', options: LINUX_SOURCE_TYPE_FILTER_VALUES.map((id) => ({ id, name: SOURCE_TYPE_LABELS[id] })) },
  ];

  const selectedPatches = useMemo(
    () => data.filter((patch) => selectedPatchIds.includes(patch.id)),
    [data, selectedPatchIds],
  );
  const batchDeleteBlocked = selectedPatches.some(
    (patch) => (patch.baseline_requirement_count ?? 0) > 0,
  );

  const handleDelete = async (patchIds: number[]) => {
    if (patchIds.length === 0) return;
    const targetPatches = data.filter((patch) => patchIds.includes(patch.id));
    if (targetPatches.some((patch) => (patch.baseline_requirement_count ?? 0) > 0)) return;
    setDeleting(true);
    try {
      const result = await api.deletePatches(patchIds);
      message.success(patchIds.length === 1
        ? t('patchManager.libraryPage.deleted')
        : t('patchManager.libraryPage.batchDeleted', undefined, { count: result.deleted_count }));
      setSelectedPatchIds([]);
      await loadData();
    } catch {
    } finally {
      setDeleting(false);
    }
  };

  const confirmBatchDelete = () => {
    if (selectedPatchIds.length === 0 || batchDeleteBlocked) return;
    Modal.confirm({
      title: t('patchManager.libraryPage.batchDeleteConfirm', undefined, { count: selectedPatchIds.length }),
      content: t('patchManager.libraryPage.batchDeleteDescription'),
      okText: t('patchManager.delete'),
      cancelText: t('patchManager.cancel'),
      okButtonProps: { danger: true },
      onOk: () => handleDelete(selectedPatchIds),
    });
  };

  const columns: ColumnsType<Patch> = useMemo(() => {
    const isWin = activeTab === 'win';
    return [
      { title: isWin ? t('patchManager.kbNumber') : t('patchManager.packageName'), dataIndex: 'name', width: 120, render: (_: unknown, r: Patch) => getPatchName(r) },
      { title: t('patchManager.libraryPage.description'), dataIndex: 'title', ellipsis: true },
      { title: t('patchManager.severity'), dataIndex: 'severity', width: 100, render: (v: PatchSeverity) => <SeverityTag severity={v} /> },
      { title: isWin ? t('patchManager.libraryPage.applicableVersion') : t('patchManager.distro'), dataIndex: 'version', width: 140, render: (_: unknown, r: Patch) => getPatchVersion(r) },
      { title: t('patchManager.arch'), dataIndex: 'arch', width: 100, render: (_: unknown, r: Patch) => getPatchArch(r) },
      {
        title: t('patchManager.libraryPage.source'),
        dataIndex: 'sources',
        width: 220,
        render: (_: unknown, r: Patch) => (
          <PatchSourceDisplay
            sourceType={r.source_type}
            sourceDetails={r.source_details}
          />
        ),
      },
      {
        title: t('patchManager.libraryPage.sourceType'),
        dataIndex: 'sourceType',
        width: 140,
        render: (_: unknown, r: Patch) => {
          const sourceTypes = getPatchSourceTypes(r);
          const text = sourceTypes.map((value) => value === 'manual' ? t('patchManager.manual') : SOURCE_TYPE_LABELS[value]).join('，') || '--';
          return <Tooltip title={text}><Tag color={sourceTypes.includes('manual') ? 'warning' : 'default'} className="max-w-[120px] overflow-hidden text-ellipsis">{text}</Tag></Tooltip>;
        },
      },
      { title: t('patchManager.libraryPage.readyStatus'), dataIndex: 'pkg_status', width: 120, render: (_: unknown, r: Patch) => <ReadyTag status={presentPackageStatus(r.pkg_status)} /> },
      {
        title: t('patchManager.libraryPage.baselineReferences'),
        dataIndex: 'baseline_requirement_count',
        width: 110,
        render: (v: number, r: Patch) => (v ?? 0) > 0
          ? <Button type="link" size="small" className="!px-0" onClick={() => router.push(`/patch-manager/baseline?patch_ids=${r.id}`)}>{v}</Button>
          : <span className="text-[var(--color-text-4)]">0</span>,
      },
      { title: t('patchManager.libraryPage.lastUpdated'), dataIndex: 'last_synced_at', width: 180, render: (v: string | null, r: Patch) => convertToLocalizedTime(v || r.updated_at) || '--' },
      { title: t('patchManager.operation'), dataIndex: 'op', width: 180, fixed: 'right', render: (_: unknown, r: Patch) => {
        const deleteBlocked = (r.baseline_requirement_count ?? 0) > 0;
        const deleteButton = <Button
          type="link"
          size="small"
          danger
          disabled={deleteBlocked || deleting}
          icon={<DeleteOutlined />}
          className="!px-0"
        >
          {t('patchManager.delete')}
        </Button>;
        return <Space size={12}>
          <PermissionWrapper requiredPermissions={['Edit']} permissionPath={LIBRARY_PERMISSION_PATH}><a className="cursor-pointer text-[var(--color-primary)]" onClick={() => setEditingPatch(r)}><EditOutlined /> {t('patchManager.edit')}</a></PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Delete']} permissionPath={LIBRARY_PERMISSION_PATH}>
            {deleteBlocked ? <Tooltip title={t('patchManager.libraryPage.deleteReferenced')}><span>{deleteButton}</span></Tooltip> : <PatchDeletePopconfirm title={t('patchManager.libraryPage.deleteConfirm')} onConfirm={() => handleDelete([r.id])} okText={t('patchManager.delete')} cancelText={t('patchManager.cancel')}>
              {deleteButton}
            </PatchDeletePopconfirm>}
          </PermissionWrapper>
        </Space>;
      }},
    ];
  }, [activeTab, convertToLocalizedTime, deleting, router, t]);

  const handleCreateSubmit = async () => {
    let values;
    try {
      values = await createForm.validateFields();
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(t('patchManager.libraryPage.validationFailed'));
      return;
    }
    const osType = OS_TYPE_MAP[activeTab];
    const patchPayload: Partial<Patch> = {
      title: values.desc?.trim() || values.name,
      os_type: osType,
      severity: values.severity,
      patch_type: 'security',
    };
    if (activeTab === 'win') {
      patchPayload.windows_detail = {
        kb_number: values.name || '',
        product_list: values.version ? [values.version] : [],
        architectures: values.arch ? [values.arch] : [],
        ms_bulletin: '',
      };
    } else {
      patchPayload.linux_detail = {
        pkg_name: values.name || '',
        pkg_version: values.minVer || '',
        distro_name: values.dist || '',
        os_version_range: '',
        architectures: values.arch ? [values.arch] : [],
        repo_type: 'yum',
      };
    }

    const file = values.package_file?.[0]?.originFileObj as File | undefined;
    if (activeTab === 'win' && !file) {
      message.error(t('patchManager.libraryPage.packageFileRequired'));
      return;
    }

    setCreateSaving(true);
    try {
      if (activeTab === 'win') {
        await api.saveManualWindowsPatch(patchPayload, file);
      } else {
        await api.createPatch(patchPayload);
      }
      createForm.resetFields();
      setCreateOpen(false);
      message.success(t('patchManager.libraryPage.created'));
      loadData(1);
    } catch {
      loadData(1);
    } finally {
      setCreateSaving(false);
    }
  };

  const loadSources = async () => {
    const coordinator = sourceRequestCoordinatorRef.current;
    const ticket = coordinator.begin({ visible: false });
    if (!ticket) return;
    try {
      const res = await api.getPatchSourceList(
        { page: 1, page_size: -1, is_enabled: true },
        { signal: ticket.signal },
      );
      if (!coordinator.shouldApply(ticket)) return;
      const items = Array.isArray(res) ? res : (res.items || []);
      const osType = OS_TYPE_MAP[activeTab];
      const filtered = items.filter((s: PatchSource) =>
        s.source_type === 'wsus' ? osType === 'windows' : osType === 'linux'
      );
      setSources(filtered);
      if (filtered.length > 0) {
        handleSourceChange(filtered[0].id);
      } else {
        setSelectedSourceId(null);
        setCandidateData([]);
      }
    } catch {
    } finally {
      coordinator.finish(ticket);
    }
  };

  const loadCandidates = async (sourceId: number, page = 1, pageSize = 20, search = '') => {
    const coordinator = candidateRequestCoordinatorRef.current;
    const ticket = coordinator.begin({ visible: true });
    if (!ticket) return;
    try {
      const res = await api.previewSyncPatchSource(
        sourceId,
        { search, page, page_size: pageSize },
        { signal: ticket.signal },
      );
      if (!coordinator.shouldApply(ticket)) return;
      const items = res.items || [];
      setCandidateData(items);
      setCandidatePagination({ current: res.page || page, pageSize: res.page_size || pageSize, total: res.total || 0 });
      // 初始化严重级别：有值且能识别的用实际值，否则默认「中等」
      const sevMap: Record<string, string> = {};
      const validSeverities = ['critical', 'important', 'moderate', 'low'];
      items.forEach((c: CandidateItem) => {
        if (c.severity) {
          const lower = c.severity.toLowerCase();
          if (validSeverities.includes(lower)) {
            sevMap[c.key] = lower;
          }
        }
        if (!sevMap[c.key]) {
          sevMap[c.key] = 'moderate';
        }
      });
      setCandidateSeverity((previous) => ({ ...previous, ...sevMap }));
    } catch {
      if (!coordinator.shouldApply(ticket)) return;
      setCandidateData([]);
      setCandidatePagination({ current: 1, pageSize: 20, total: 0 });
    } finally {
      coordinator.finish(ticket);
    }
  };

  const closeImportDrawer = () => {
    setImportOpen(false);
    sourceRequestCoordinatorRef.current.invalidate();
    candidateRequestCoordinatorRef.current.invalidate();
  };

  const handleImportSearch = () => {
    setImportOpen(true);
    setCandidateSelection(createCandidateSelection());
    setCandidateSeverity({});
    setCandidateSearch('');
    setCandidateData([]);
    setCandidatePagination({ current: 1, pageSize: 20, total: 0 });
    setSelectedSourceId(null);
    loadSources();
  };

  const handleSourceChange = (id: number) => {
    setSelectedSourceId(id);
    setCandidateSelection(createCandidateSelection());
    setCandidateSeverity({});
    setCandidateSearch('');
    loadCandidates(id, 1, candidatePagination.pageSize);
  };

  const handleCandidateSearch = (value: string) => {
    setCandidateSearch(value);
    if (selectedSourceId) {
      loadCandidates(selectedSourceId, 1, candidatePagination.pageSize, value);
    }
  };

  const isAsyncIngestResult = (res: IngestResult): res is { accepted: true; task_id: string } =>
    'accepted' in res && res.accepted === true;

  const handleImportSubmit = async () => {
    if (!selectedSourceId || candidateSelection.keys.length === 0) return;
    setCandidateActionLoading(true);
    try {
      const severityOverrides: Record<string, string> = {};
      candidateSelection.keys.forEach((key) => {
        const sev = candidateSeverity[key];
        if (sev) severityOverrides[key] = sev;
      });
      const res = await api.ingestPatchSource(selectedSourceId, candidateSelection.keys, severityOverrides);
      if (isAsyncIngestResult(res)) {
        message.success(t('patchManager.libraryPage.ingestSubmitted'));
      } else {
        message.success(t('patchManager.libraryPage.ingestCompleted', undefined, { created: res.created, updated: res.updated }));
      }
      closeImportDrawer();
      setCandidateSelection(createCandidateSelection());
      setCandidateSearch('');
      loadData(1);
    } catch {
    } finally {
      setCandidateActionLoading(false);
    }
  };

  const handleSingleIngest = async (item: CandidateItem) => {
    if (!selectedSourceId) return;
    setCandidateActionLoading(true);
    try {
      const severityOverrides: Record<string, string> = {};
      const sev = candidateSeverity[item.key];
      if (sev) severityOverrides[item.key] = sev;
      const res = await api.ingestPatchSource(selectedSourceId, [item.key], severityOverrides);
      if (isAsyncIngestResult(res)) {
        message.success(t('patchManager.libraryPage.ingestSubmitted'));
      } else {
        message.success(t('patchManager.libraryPage.ingestCompleted', undefined, { created: res.created, updated: res.updated }));
        setCandidateData((prev) => prev.map((c) => c.key === item.key ? { ...c, added: true } : c));
      }
      loadData();
    } catch {
    } finally {
      setCandidateActionLoading(false);
    }
  };

  const candidateColumns: ColumnsType<CandidateItem> = [
    { title: activeTab === 'win' ? t('patchManager.kbNumber') : t('patchManager.packageName'), dataIndex: 'name', width: 130 },
    {
      title: t('patchManager.severity'),
      dataIndex: 'severity',
      width: 130,
      render: (_: unknown, r: CandidateItem) => (
        <Select
          size="small"
          value={candidateSeverity[r.key]}
          onChange={(v) => setCandidateSeverity((prev) => ({ ...prev, [r.key]: v }))}
          options={SEVERITY_SELECT_OPTIONS}
          className="w-[100px]"
        />
      ),
    },
    { title: t('patchManager.libraryPage.description'), dataIndex: 'title', ellipsis: true },
    ...(activeTab === 'win'
      ? [{ title: t('patchManager.libraryPage.applicableVersion'), dataIndex: 'version', width: 100 }, { title: t('patchManager.arch'), dataIndex: 'arch', width: 80, render: (value: string) => formatArchitecture(value) }]
      : [
        { title: t('patchManager.pkgVersion'), dataIndex: 'version', width: 150, ellipsis: true },
        { title: t('patchManager.distro'), dataIndex: 'dist', width: 100 },
        { title: t('patchManager.arch'), dataIndex: 'arch', width: 80, render: (value: string) => formatArchitecture(value) },
      ]),
    { title: t('patchManager.operation'), dataIndex: 'op', width: 90, fixed: 'right', render: (_: unknown, r: CandidateItem) => (
      r.added
        ? <Button type="link" disabled>{t('patchManager.libraryPage.ingested')}</Button>
        : <Button type="link" onClick={() => handleSingleIngest(r)}>{t('patchManager.libraryPage.ingest')}</Button>
    )},
  ];

  return (
    <div className="flex min-h-0 flex-1 flex-col rounded-[10px] border border-[var(--color-border-1)] bg-[var(--color-bg-1)] p-4">
      <FilterToolbar align="between">
        <SearchCombination
          fieldConfigs={activeTab === 'win' ? winFieldConfigs : linuxFieldConfigs}
          onChange={(next) => {
            setSelectedPatchIds([]);
            setFilters(next);
            setPagination((p) => ({ ...p, current: 1 }));
            loadData(1, pagination.pageSize, next);
          }}
          fieldWidth={110}
          selectWidth={360}
        />
        <Space>
          <PermissionWrapper requiredPermissions={['Delete']} permissionPath={LIBRARY_PERMISSION_PATH}>
            <Dropdown
              disabled={selectedPatchIds.length === 0 || deleting}
              menu={{
                items: [{
                  key: 'delete',
                  danger: true,
                  disabled: batchDeleteBlocked || deleting,
                  icon: <DeleteOutlined />,
                  label: (
                    <Tooltip
                      title={batchDeleteBlocked ? t('patchManager.libraryPage.batchDeleteReferenced') : undefined}
                      zIndex={10001}
                    >
                      <span className="block">{t('common.batchDelete')}</span>
                    </Tooltip>
                  ),
                  onClick: confirmBatchDelete,
                }],
              }}
            >
              <Button loading={deleting}>
                {t('common.batchOperation')}{selectedPatchIds.length ? `(${selectedPatchIds.length})` : ''} <DownOutlined />
              </Button>
            </Dropdown>
          </PermissionWrapper>
          <PermissionWrapper requiredPermissions={['Edit']} permissionPath="/patch-manager/settings/sources"><Button icon={<CloudDownloadOutlined />} onClick={handleImportSearch}>{t('patchManager.libraryPage.syncIngest')}</Button></PermissionWrapper>
          {activeTab === 'win' && (
            <PermissionWrapper requiredPermissions={['Add']} permissionPath={LIBRARY_PERMISSION_PATH}><Button type="primary" icon={<PlusOutlined />} onClick={() => { createForm.resetFields(); setCreateOpen(true); }}>{t('common.new')}</Button></PermissionWrapper>
          )}
        </Space>
      </FilterToolbar>

      <div className="min-h-0 flex-1">
        <CustomTable<Patch>
          rowKey="id"
          columns={columns}
          dataSource={data}
          loading={loading}
          scroll={{ x: 1300 }}
          rowSelection={{
            fixed: true,
            selectedRowKeys: selectedPatchIds,
            onChange: (keys) => setSelectedPatchIds(keys.map(Number)),
          }}
          pagination={{
            current: pagination.current,
            pageSize: pagination.pageSize,
            total: pagination.total,
            showSizeChanger: true,
            showTotal: (total: number) => t('patchManager.common.totalItems', undefined, { count: total }),
            style: { marginBottom: 0 },
            onChange: (page, pageSize) => {
              setSelectedPatchIds([]);
              loadData(page, pageSize);
            },
          }}
        />
      </div>

      <OperateDrawer
        title={t('patchManager.libraryPage.addPatch')}
        open={createOpen}
        onClose={() => {
          if (!createSaving) setCreateOpen(false);
        }}
        closable={!createSaving}
        maskClosable={!createSaving}
        keyboard={!createSaving}
        width={520}
        footer={
          <Space>
            <Button disabled={createSaving} onClick={() => { createForm.resetFields(); setCreateOpen(false); }}>{t('patchManager.cancel')}</Button>
            <PermissionWrapper requiredPermissions={['Add']} permissionPath={LIBRARY_PERMISSION_PATH}>
              <Button type="primary" loading={createSaving} onClick={handleCreateSubmit}>{t('patchManager.confirm')}</Button>
            </PermissionWrapper>
          </Space>
        }
      >
        <Form layout="vertical" form={createForm} preserve={false} initialValues={{ arch: 'x86_64' }}>
          <Form.Item label={activeTab === 'win' ? t('patchManager.kbNumber') : t('patchManager.packageName')} name="name" rules={[{ required: true, message: activeTab === 'win' ? t('patchManager.libraryPage.kbRequired') : t('patchManager.libraryPage.packageNameRequired') }]}>
            <Input placeholder={activeTab === 'win' ? t('patchManager.libraryPage.kbPlaceholder') : t('patchManager.libraryPage.packagePlaceholder')} />
          </Form.Item>
          {activeTab === 'win' && (
            <>
              <Form.Item
                label={t('patchManager.libraryPage.patchFile')}
                name="package_file"
                valuePropName="fileList"
                getValueFromEvent={(event) => Array.isArray(event) ? event : event?.fileList}
                rules={[{ required: true, message: t('patchManager.libraryPage.packageFileRequired') }]}
              >
                <Upload.Dragger maxCount={1} beforeUpload={() => false} accept=".msu,.cab">
                  <p><InboxOutlined /></p>
                  <p>{t('patchManager.libraryPage.fileDrop')}</p>
                </Upload.Dragger>
              </Form.Item>
            </>
          )}
          <Form.Item label={t('patchManager.libraryPage.description')} name="desc">
            <Input placeholder={t('patchManager.libraryPage.descriptionPlaceholder')} />
          </Form.Item>
          {activeTab === 'win' && (
            <Form.Item label={t('patchManager.severity')} name="severity" rules={[{ required: true, message: t('patchManager.libraryPage.severityRequired') }]}>
              <Select placeholder={t('patchManager.libraryPage.select')} options={SEVERITY_SELECT_OPTIONS} />
            </Form.Item>
          )}
          {activeTab === 'win' ? (
            <>
              <Form.Item
                label={t('patchManager.libraryPage.applicableVersion')}
                name="version"
                rules={[{ required: true, message: t('patchManager.libraryPage.versionRequired') }]}
              >
                <Select
                  allowClear
                  placeholder={t('patchManager.libraryPage.versionPlaceholder')}
                  options={windowsVersions.map((item) => ({ label: item.label, value: item.label }))}
                />
              </Form.Item>
              <Form.Item label={t('patchManager.arch')} name="arch" rules={[{ required: true, message: t('patchManager.libraryPage.archRequired') }]}>
                <Select placeholder={t('patchManager.libraryPage.select')} options={WINDOWS_ARCHITECTURE_OPTIONS} />
              </Form.Item>
            </>
          ) : (
            <>
              <Form.Item label={t('patchManager.distro')} name="dist" rules={[{ required: true, message: t('patchManager.libraryPage.distroRequired') }]}>
                <Input placeholder={t('patchManager.libraryPage.distroPlaceholder')} />
              </Form.Item>
              <Form.Item label={t('patchManager.libraryPage.minimumVersion')} name="minVer" rules={[{ required: true, message: t('patchManager.libraryPage.minimumVersionRequired') }]}>
                <Input placeholder={t('patchManager.libraryPage.minimumVersionPlaceholder')} />
              </Form.Item>
              <Form.Item label={t('patchManager.arch')} name="arch" rules={[{ required: true, message: t('patchManager.libraryPage.archRequired') }]}>
                <Select placeholder={t('patchManager.libraryPage.select')} options={LINUX_ARCHITECTURE_OPTIONS} />
              </Form.Item>
            </>
          )}
          {activeTab !== 'win' && (
            <Form.Item label={t('patchManager.severity')} name="severity" rules={[{ required: true, message: t('patchManager.libraryPage.severityRequired') }]}>
              <Select placeholder={t('patchManager.libraryPage.select')} options={SEVERITY_SELECT_OPTIONS} />
            </Form.Item>
          )}
        </Form>
      </OperateDrawer>

      <OperateDrawer
        title={t('patchManager.libraryPage.syncIngest')}
        open={importOpen}
        onClose={closeImportDrawer}
        width="min(1100px, calc(100vw - 48px))"
        bodyStyle={{ padding: 0, overflow: 'hidden' }}
        footer={
          <Space>
            <Button onClick={closeImportDrawer}>{t('patchManager.cancel')}</Button>
            <PermissionWrapper requiredPermissions={['Edit']} permissionPath="/patch-manager/settings/sources">
              <Button type="primary" loading={candidateActionLoading} disabled={candidateSelection.keys.length === 0} icon={<CloudDownloadOutlined />} onClick={handleImportSubmit}>{t('patchManager.libraryPage.batchIngest', undefined, { count: candidateSelection.keys.length })}</Button>
            </PermissionWrapper>
          </Space>
        }
      >
        <div className="box-border flex h-full gap-4 p-4">
          <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
            <div className="mb-3">
              <FilterToolbar align="start" spacing="flush" className="w-full" contentClassName="w-full">
                <Select
                  className="w-[220px]"
                  placeholder={t('patchManager.libraryPage.selectSource')}
                  virtual
                  showSearch
                  optionFilterProp="label"
                  value={selectedSourceId ?? undefined}
                  onChange={handleSourceChange}
                  options={sources.map((s) => ({ value: s.id, label: `${s.name} (${s.source_type_display || s.source_type})` }))}
                />
                <KeywordSearch
                  placeholder={activeTab === 'win' ? t('patchManager.kbNumber') : t('patchManager.packageName')}
                  value={candidateSearch}
                  onChange={(e) => setCandidateSearch(e.target.value)}
                  onSearch={(v) => handleCandidateSearch(v)}
                  className="w-60"
                />
              </FilterToolbar>
            </div>
            <div className="min-h-0 flex-1">
              <CustomTable<CandidateItem>
                rowKey="key"
                loading={candidateLoading || candidateActionLoading}
                rowSelection={{
                  fixed: true,
                  selectedRowKeys: candidateSelection.keys,
                  preserveSelectedRowKeys: true,
                  onChange: (selectedRowKeys) => setCandidateSelection((previous) =>
                    reconcileCandidatePageSelection(previous, candidateData, selectedRowKeys)
                  ),
                  getCheckboxProps: (r) => ({ disabled: r.added }),
                }}
                columns={candidateColumns}
                dataSource={candidateData}
                pagination={{
                  current: candidatePagination.current,
                  pageSize: candidatePagination.pageSize,
                  total: candidatePagination.total,
                  showSizeChanger: true,
                  showTotal: (total) => t('patchManager.common.totalItems', undefined, { count: total }),
                  onChange: (p, ps) => {
                    if (selectedSourceId) loadCandidates(selectedSourceId, p, ps, candidateSearch);
                  },
                }}
                size="small"
              />
            </div>
          </div>
          <div className="flex w-[220px] flex-col border-l border-[var(--color-border-1)] pl-4">
            <div className="mb-3 flex items-center justify-between">
              <span className="font-medium">{t('patchManager.libraryPage.selectedCount', undefined, { count: candidateSelection.keys.length })}</span>
              {candidateSelection.keys.length > 0 && (
                <a
                  className="cursor-pointer text-xs text-[var(--color-fail)]"
                  onClick={() => setCandidateSelection(createCandidateSelection())}
                >
                  {t('patchManager.common.clearAll')}
                </a>
              )}
            </div>
            <div className="flex-1 overflow-y-auto">
              {candidateSelection.items.map((c) => (
                <div
                  key={c.key}
                  className="group mb-1 flex items-center justify-between rounded-md bg-[var(--color-fill-1)] px-2 py-1.5 text-[13px]"
                >
                  <span className="truncate">{c.name}</span>
                  <CloseOutlined
                    className="cursor-pointer text-xs text-[var(--color-text-4)] opacity-0 transition-opacity group-hover:opacity-100"
                    onClick={() => setCandidateSelection((previous) => removeCandidateFromSelection(previous, c.key))}
                  />
                </div>
              ))}
              {candidateSelection.keys.length === 0 && (
                <div className="mt-10 text-center text-[13px] text-[var(--color-text-3)]">
                  {t('patchManager.common.noSelection')}
                </div>
              )}
            </div>
          </div>
        </div>
      </OperateDrawer>

      <Modal
        title={t('patchManager.libraryPage.batchSeverity')}
        open={batchSeverityOpen}
        onCancel={() => setBatchSeverityOpen(false)}
        onOk={() => {
          if (!batchSeverityValue) {
            message.warning(t('patchManager.libraryPage.severityRequired'));
            return;
          }
          setCandidateSeverity((prev) => {
            const next = { ...prev };
            candidateData.forEach((c) => { next[c.key] = batchSeverityValue; });
            return next;
          });
          setBatchSeverityOpen(false);
          message.success(t('patchManager.libraryPage.batchSeverityUpdated'));
        }}
        width={360}
      >
        <div className="py-4">
          <span className="mr-3">{t('patchManager.severity')}：</span>
          <Select
            value={batchSeverityValue}
            onChange={setBatchSeverityValue}
            options={SEVERITY_SELECT_OPTIONS}
            className="w-40"
            placeholder={t('patchManager.libraryPage.select')}
          />
          <div className="mt-3 text-xs text-[var(--color-text-3)]">
            {t('patchManager.libraryPage.batchSeverityHelp')}
          </div>
        </div>
      </Modal>

      <Modal
        title={t('patchManager.libraryPage.editPatch')}
        open={!!editingPatch}
        onCancel={() => {
          if (!editSaving) setEditingPatch(null);
        }}
        confirmLoading={editSaving}
        cancelButtonProps={{ disabled: editSaving }}
        closable={!editSaving}
        maskClosable={!editSaving}
        keyboard={!editSaving}
        onOk={async () => {
          let values;
          try {
            values = await editForm.validateFields();
          } catch (err: any) {
            if (err?.errorFields) return;
            message.error(t('patchManager.libraryPage.validationFailed'));
            return;
          }
          if (!editingPatch) return;
          setEditSaving(true);
          try {
            const payload: Partial<Patch> = {
              title: values.title?.trim() || values.name,
              os_type: editingPatch.os_type,
              severity: values.severity,
              team: editingPatch.team,
            };
            if (activeTab === 'win') {
              payload.windows_detail = {
                kb_number: values.name,
                ms_bulletin: editingPatch.windows_detail?.ms_bulletin || '',
                product_list: values.version ? [values.version] : [],
                architectures: values.arch ? [values.arch] : [],
              };
            } else {
              payload.linux_detail = {
                pkg_name: editingPatch.linux_detail?.pkg_name || '',
                pkg_version: values.minVer || '',
                distro_name: values.dist || '',
                os_version_range: editingPatch.linux_detail?.os_version_range || '',
                architectures: values.arch ? [values.arch] : [],
                repo_type: normalizeRepoType(editingPatch.linux_detail?.repo_type),
              };
            }
            const replacement = values.package_file?.[0]?.originFileObj as File | undefined;
            if (activeTab === 'win') {
              await api.saveManualWindowsPatch(payload, replacement, editingPatch.id);
            } else {
              await api.updatePatch(editingPatch.id, payload);
            }
            message.success(t('patchManager.libraryPage.saved'));
            setEditingPatch(null);
            loadData();
          } catch {
          } finally {
            setEditSaving(false);
          }
        }}
        okText={t('patchManager.save')}
        destroyOnClose
      >
        <Form layout="vertical" form={editForm} preserve={false} initialValues={editInitialValues}>
          <Form.Item
            label={activeTab === 'win' ? t('patchManager.kbNumber') : t('patchManager.packageName')}
            name="name"
            rules={[{ required: true, message: activeTab === 'win' ? t('patchManager.libraryPage.kbRequired') : t('patchManager.libraryPage.packageNameRequired') }]}
          >
            <Input disabled={Boolean(activeTab === 'win' ? editingPatch?.windows_detail?.kb_number : editingPatch?.linux_detail?.pkg_name)} />
          </Form.Item>
          {activeTab === 'win' ? (
            <>
              {editPackageUploadState.visible && (
                <Form.Item
                  label={t('patchManager.libraryPage.patchFile')}
                  name="package_file"
                  valuePropName="fileList"
                  getValueFromEvent={(event) => Array.isArray(event) ? event : event?.fileList}
                  extra={editPackageUploadState.disabled
                    ? t('patchManager.libraryPage.packageNotReplaceable')
                    : windowsPackageReplacementSelected(editPackageFileList)
                      ? undefined
                      : editingPatch?.pkg_status === 'download_failed'
                        ? t('patchManager.libraryPage.packageRetryHelp')
                        : t('patchManager.libraryPage.packageAttachHelp')}
                  required={editingPatch?.pkg_status === 'download_failed'}
                  rules={editingPatch?.pkg_status === 'download_failed' ? [
                    {
                      validator: async (_rule, files) => {
                        if (windowsPackageReplacementSelected(files)) return;
                        throw new Error(t('patchManager.libraryPage.packageReuploadRequired'));
                      },
                    },
                  ] : undefined}
                >
                  <Upload
                    maxCount={1}
                    beforeUpload={() => false}
                    accept=".msu,.cab"
                    disabled={editPackageUploadState.disabled}
                    showUploadList={{
                      showPreviewIcon: false,
                      showDownloadIcon: false,
                      showRemoveIcon: editPackageUploadState.showRemoveIcon,
                    }}
                  >
                    {!editPackageUploadState.disabled && (
                      <Button icon={<UploadOutlined />}>{t('patchManager.libraryPage.selectFile')}</Button>
                    )}
                  </Upload>
                </Form.Item>
              )}
              <Form.Item label={t('patchManager.libraryPage.description')} name="title">
                <Input />
              </Form.Item>
              <Form.Item label={t('patchManager.severity')} name="severity" rules={[{ required: true, message: t('patchManager.libraryPage.severityRequired') }]}>
                <Select options={severityFilterOptions.map(({ id, name }) => ({ label: name, value: id }))} />
              </Form.Item>
              <Form.Item
                label={t('patchManager.libraryPage.applicableVersion')}
                name="version"
                rules={editingPatch && editingPatch.sources.length === 0 ? [
                  { required: true, message: t('patchManager.libraryPage.versionRequired') },
                ] : undefined}
              >
                <Select
                  allowClear
                  placeholder={t('patchManager.libraryPage.versionPlaceholder')}
                  options={(() => {
                    const options = windowsVersions.map((item) => ({ label: item.label, value: item.label }));
                    const current = editingPatch?.windows_detail?.product_list?.[0];
                    if (current && !options.some((item) => item.value === current)) {
                      options.unshift({ label: current, value: current });
                    }
                    return options;
                  })()}
                />
              </Form.Item>
              <Form.Item label={t('patchManager.arch')} name="arch" rules={[{ required: true, message: t('patchManager.libraryPage.archRequired') }]}>
                <Select options={WINDOWS_ARCHITECTURE_OPTIONS} />
              </Form.Item>
            </>
          ) : (
            <>
              <Form.Item label={t('patchManager.libraryPage.description')} name="title">
                <Input />
              </Form.Item>
              <Form.Item label={t('patchManager.libraryPage.minimumVersion')} name="minVer">
                <Input />
              </Form.Item>
              <Form.Item label={t('patchManager.distro')} name="dist">
                <Input />
              </Form.Item>
              <Form.Item label={t('patchManager.arch')} name="arch" rules={[{ required: true, message: t('patchManager.libraryPage.archRequired') }]}>
                <Select options={LINUX_ARCHITECTURE_OPTIONS} />
              </Form.Item>
              <Form.Item label={t('patchManager.severity')} name="severity" rules={[{ required: true, message: t('patchManager.libraryPage.severityRequired') }]}>
                <Select options={severityFilterOptions.map(({ id, name }) => ({ label: name, value: id }))} />
              </Form.Item>
            </>
          )}
        </Form>
      </Modal>
    </div>
  );
}
