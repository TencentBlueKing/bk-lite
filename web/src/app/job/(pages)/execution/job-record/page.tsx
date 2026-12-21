'use client';

import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import {
  Segmented,
  Button,
  Spin,
  App,
  Input,
  Drawer,
  DatePicker,
  Tabs,
  Table,
  Modal,
  Alert,
  Tag,
} from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import {
  ArrowLeftOutlined,
  CopyOutlined,
  FileTextOutlined,
  EditOutlined,
  ReloadOutlined,
  SearchOutlined,
  DownloadOutlined,
  ArrowDownOutlined,
  CheckCircleFilled,
  CloseCircleFilled,
  FolderOutlined,
  FileOutlined,
  ProfileOutlined,
  StopOutlined,
} from '@ant-design/icons';
import CustomTable from '@/components/custom-table';
import Permission from '@/components/permission';
import MarkdownRenderer from '@/components/markdown';
import ExecutionStatusBadge from '@/components/execution-status-badge';
import { SourcePullResults, SourceWriteDetails } from '@/app/job/components/source-pull-results';
import OrganizationTags, { getOrganizationColumnWidth } from '@/app/job/components/organization-tags';
import VersionBadge from '@/components/version-badge';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import { useAuth } from '@/context/auth';
import useJobApi from '@/app/job/api';
import { useExecutionStream } from '@/app/job/hooks/useExecutionStream';
import { JobRecord, JobRecordStatus, JobRecordSource, JobRecordDetail, ExecutionTarget, Playbook, FileTreeNode, PlaybookFilePreview } from '@/app/job/types';
import { normalizeExecutionTargets } from '@/app/job/utils/execution-targets';
import {
  formatExecutionParams,
  isActiveExecutionStatus,
  shouldPollExecutionList,
} from '@/app/job/utils/execution-record';
import { recordBackHref } from '@/app/job/utils/record-return';
import { ColumnItem } from '@/types';
import SearchActionBar from '@/components/search-action-bar';
import TopSection from '@/components/top-section';
import { useRouter, useSearchParams } from 'next/navigation';
import dayjs, { Dayjs } from 'dayjs';

const { RangePicker } = DatePicker;
type JobRecordTimeRange = 'today' | '7days' | '30days' | 'custom' | 'all';
const QUICK_EXEC_REPLAY_STORAGE_KEY = 'job.quick-exec.replay';
const FILE_DIST_REPLAY_STORAGE_KEY = 'job.file-dist.replay';

const JobRecordPage = () => {
  const { t } = useTranslation();
  const { message, modal } = App.useApp();
  const router = useRouter();
  const searchParams = useSearchParams();
  const recordId = searchParams.get('id');
  const scheduledTaskQuery = searchParams.get('scheduled_task');
  const scopedTaskId = scheduledTaskQuery && /^\d+$/.test(scheduledTaskQuery) ? scheduledTaskQuery : '';
  const taskName = scopedTaskId ? searchParams.get('task_name') || '' : '';
  const { isLoading: isApiReady } = useApiClient();
  const { getJobRecordList, getJobRecordDetail, getPlaybookDetail, previewPlaybookFile, cancelExecution } = useJobApi();

  // List state
  const [data, setData] = useState<JobRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchKey, setSearchKey] = useState('');
  const [timeRange, setTimeRange] = useState<JobRecordTimeRange>(scopedTaskId ? 'all' : 'today');
  const [customRange, setCustomRange] = useState<[Dayjs, Dayjs] | null>(null);
  const [pagination, setPagination] = useState({
    current: 1,
    total: 0,
    pageSize: 20,
  });

  // Detail state
  const [detail, setDetail] = useState<JobRecordDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [selectedTargetId, setSelectedTargetId] = useState<string | number | null>(null);
  const [logSearch, setLogSearch] = useState('');
  const [autoScroll, setAutoScroll] = useState(false);
  const [scriptDrawerOpen, setScriptDrawerOpen] = useState(false);
  const [lastDetailRefreshAt, setLastDetailRefreshAt] = useState<number | null>(null);
  const [playbookDrawerOpen, setPlaybookDrawerOpen] = useState(false);
  const [viewingPlaybook, setViewingPlaybook] = useState<Playbook | null>(null);
  const [viewingPlaybookRevision, setViewingPlaybookRevision] = useState('');
  const [viewingPlaybookAsOf, setViewingPlaybookAsOf] = useState('');
  const [playbookDetailLoading, setPlaybookDetailLoading] = useState(false);
  const [filePreviewModalOpen, setFilePreviewModalOpen] = useState(false);
  const [filePreviewLoading, setFilePreviewLoading] = useState(false);
  const [filePreviewData, setFilePreviewData] = useState<PlaybookFilePreview | null>(null);
  const [filePreviewError, setFilePreviewError] = useState<string | null>(null);
  const logContainerRef = useRef<HTMLDivElement>(null);
  const getJobRecordDetailRef = useRef(getJobRecordDetail);
  getJobRecordDetailRef.current = getJobRecordDetail;

  const formatFilterTime = useCallback((value: Dayjs) => value.format('YYYY-MM-DD HH:mm:ss'), []);

  const getTimeFilter = useCallback(() => {
    const now = dayjs();
    switch (timeRange) {
      case 'today':
        return {
          created_at_after: formatFilterTime(now.startOf('day')),
          created_at_before: formatFilterTime(now.endOf('day')),
        };
      case '7days':
        return {
          created_at_after: formatFilterTime(now.subtract(7, 'day')),
          created_at_before: formatFilterTime(now),
        };
      case '30days':
        return {
          created_at_after: formatFilterTime(now.subtract(30, 'day')),
          created_at_before: formatFilterTime(now),
        };
      case 'custom':
        if (!customRange) {
          return {};
        }
        return {
          created_at_after: formatFilterTime(customRange[0].startOf('day')),
          created_at_before: formatFilterTime(customRange[1].endOf('day')),
        };
      case 'all':
        return {};
      default:
        return {};
    }
  }, [customRange, formatFilterTime, timeRange]);

  const fetchData = useCallback(
    async (
      params: { keyword?: string; current?: number; pageSize?: number } = {},
      silent = false
    ) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const keyword = (params.keyword ?? searchKey).trim();
        const timeFilter = getTimeFilter();
        const queryParams: Record<string, unknown> = {
          page: params.current ?? pagination.current,
          page_size: params.pageSize ?? pagination.pageSize,
          ...timeFilter,
        };
        if (keyword) {
          queryParams.name = keyword;
        }
        if (scopedTaskId) {
          queryParams.scheduled_task = Number(scopedTaskId);
        }
        const res = await getJobRecordList(queryParams as any);
        setData(res.items || res.results || []);
        setPagination((prev) => ({
          ...prev,
          total: res.count || 0,
        }));
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [searchKey, pagination.current, pagination.pageSize, getTimeFilter, scopedTaskId]
  );

  const fetchDetail = useCallback(async (id: number, silent = false) => {
    if (!silent) {
      setDetailLoading(true);
    }
    try {
      const res = await getJobRecordDetailRef.current(id);
      setDetail(normalizeExecutionTargets(res));
      setLastDetailRefreshAt(Date.now());
    } finally {
      if (!silent) {
        setDetailLoading(false);
      }
    }
  }, []);

  const handleCancelExecution = useCallback(() => {
    if (!detail) return;
    modal.confirm({
      title: t('job.cancelExecution'),
      content: t('job.cancelExecutionConfirm'),
      okText: t('job.confirm'),
      cancelText: t('job.cancel'),
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const res = await cancelExecution(detail.id);
          // 后端按 CAS 分流：cancelled=确实未执行；cancelling=已开始执行，等待远端结果回写
          if (res?.status === 'cancelling') {
            message.warning(t('job.cancelRequested'));
          } else {
            message.success(t('job.cancelSuccess'));
          }
        } finally {
          fetchDetail(detail.id, true);
        }
      },
    });
  }, [detail, cancelExecution, fetchDetail, modal, t]);

  const handleReExecute = useCallback(async () => {
    if (!detail) return;

    const isFileDistributionJob =
      detail.job_type === 'file' ||
      !!detail.target_path ||
      !!detail.files?.length;

    const mappedHosts = ((detail.target_list as Array<{ target_id?: number; node_id?: string; name?: string; ip?: string; os?: string; cloud_region_id?: number }> | undefined) || []).map((target) => ({
      key: String(target.target_id || target.node_id || ''),
      hostName: target.name || '',
      ipAddress: target.ip || '',
      cloudRegion: '-',
      cloudRegionId: target.cloud_region_id,
      osType: target.os || '-',
      currentDriver: '-',
    }));

    if (detail.playbook && !String(detail.playbook_version || '').trim()) {
      message.warning(t('job.playbookSnapshotMissing'));
      return;
    }

    if (isFileDistributionJob) {
      const fileReplayPayload = {
        jobName: detail.name,
        timeout: String(detail.timeout || 600),
        targetSource: (detail as any).target_source === 'node_mgmt' ? 'node_manager' : 'target_manager',
        selectedHosts: mappedHosts,
        targetPath: detail.target_path || '',
        overwriteStrategy: (detail as any).overwrite_strategy || 'overwrite',
        files: detail.files || [],
      };

      if (typeof window !== 'undefined') {
        window.sessionStorage.setItem(FILE_DIST_REPLAY_STORAGE_KEY, JSON.stringify(fileReplayPayload));
      }

      router.push('/job/execution/file-dist?mode=reexecute');
      return;
    }

    const replayPayload = {
      jobName: detail.name,
      timeout: String(detail.timeout || 600),
      targetSource: (detail as any).target_source === 'node_mgmt' ? 'node_manager' : 'target_manager',
      selectedHosts: mappedHosts,
      contentSource: detail.script || detail.playbook ? 'template' : 'manual',
      templateType: detail.playbook ? 'playbook' : 'scriptLibrary',
      scriptId: detail.script || undefined,
      playbookId: detail.playbook || undefined,
      playbookVersion: detail.playbook_version || undefined,
      playbookAsOf: detail.created_at,
      params: detail.params || {},
      scriptType: detail.script_type,
      scriptContent: detail.script || detail.playbook ? undefined : detail.script_content,
    };

    if (typeof window !== 'undefined') {
      window.sessionStorage.setItem(QUICK_EXEC_REPLAY_STORAGE_KEY, JSON.stringify(replayPayload));
    }

    if (detail.playbook) {
      router.push(`/job/execution/quick-exec?playbook_id=${detail.playbook}&mode=reexecute`);
      return;
    }

    if (detail.script) {
      router.push(`/job/execution/quick-exec?script_id=${detail.script}&mode=reexecute`);
      return;
    }

    router.push('/job/execution/quick-exec?mode=reexecute');
  }, [detail, message, router, t]);

  const handleOpenPlaybook = useCallback(async () => {
    if (!detail?.playbook) {
      return;
    }

    setPlaybookDrawerOpen(true);
    setPlaybookDetailLoading(true);
    setViewingPlaybookRevision(detail.playbook_version || '');
    setViewingPlaybookAsOf(detail.created_at || '');
    try {
      if (!detail.playbook_version) {
        const meta = await getPlaybookDetail(detail.playbook);
        setViewingPlaybook({ ...meta, file_list: [], readme: '', params: [] });
        return;
      }
      const playbookDetail = await getPlaybookDetail(detail.playbook, {
        params: { revision: detail.playbook_version, as_of: detail.created_at },
      });
      setViewingPlaybook(playbookDetail);
    } catch {
      message.error(t('job.loadPlaybookDetailFailed'));
      setPlaybookDrawerOpen(false);
    } finally {
      setPlaybookDetailLoading(false);
    }
  }, [detail?.playbook, detail?.playbook_version, getPlaybookDetail, t]);

  useEffect(() => {
    if (!isApiReady) {
      if (recordId) {
        fetchDetail(Number(recordId));
      } else {
        fetchData();
      }
    }
  }, [isApiReady, timeRange, customRange, recordId, scopedTaskId]);

  useEffect(() => {
    if (!isApiReady && !recordId) {
      fetchData();
    }
  }, [pagination.current, pagination.pageSize]);

  // 列表中只要仍有等待中、执行中或取消中的记录，就静默刷新权威状态。
  useEffect(() => {
    if (recordId || !shouldPollExecutionList(data)) {
      return;
    }

    const timer = window.setInterval(() => {
      void fetchData({}, true);
    }, 5000);

    return () => {
      window.clearInterval(timer);
    };
  }, [data, fetchData, recordId]);

  // 详情状态刷新不依赖 SSE 是否有日志；取消中同样属于非终态。
  useEffect(() => {
    if (!recordId || !isActiveExecutionStatus(detail?.status)) {
      return;
    }

    const timer = window.setInterval(() => {
      void fetchDetail(Number(recordId), true);
    }, 5000);

    return () => {
      window.clearInterval(timer);
    };
  }, [detail?.status, fetchDetail, recordId]);

  const handleSearch = useCallback((value: string) => {
    setSearchKey(value);
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchData({ keyword: value, current: 1 });
  }, [fetchData]);

  const handleTableChange = (pag: any) => {
    setPagination(pag);
  };

  const buildRecordPath = (id?: number) => {
    const params = new URLSearchParams();
    if (id) {
      params.set('id', String(id));
    }
    if (scopedTaskId) {
      params.set('scheduled_task', scopedTaskId);
      if (taskName) {
        params.set('task_name', taskName);
      }
    }
    const query = params.toString();
    return query ? `/job/execution/job-record?${query}` : '/job/execution/job-record';
  };

  const handleViewDetail = (record: JobRecord) => {
    router.push(buildRecordPath(record.id));
  };

  const handleBack = () => {
    router.push(recordBackHref(searchParams.get('from'), buildRecordPath(), scopedTaskId));
  };

  const formatDuration = (duration: number | null | undefined): string => {
    if (duration === null || duration === undefined) return '-';
    if (duration < 60) return `${duration}s`;
    const minutes = Math.floor(duration / 60);
    const seconds = duration % 60;
    if (minutes < 60) return seconds > 0 ? `${minutes}m ${seconds}s` : `${minutes}m`;
    const hours = Math.floor(minutes / 60);
    const remainMinutes = minutes % 60;
    return `${hours}h ${remainMinutes}m`;
  };

  const getStatusLabel = (status: JobRecordStatus | string) => {
    const labels: Record<JobRecordStatus, string> = {
      pending: t('job.statusPending'),
      running: t('job.statusRunning'),
      success: t('job.statusSuccess'),
      failed: t('job.statusFailed'),
      timeout: t('job.statusTimeout'),
      cancelled: t('job.statusCanceled'),
      cancelling: t('job.statusCancelling'),
    };
    return labels[status as JobRecordStatus] || labels.pending;
  };

  const getSourceConfig = (source: JobRecordSource | string | undefined) => {
    const configs: Record<string, { color: string; label: string }> = {
      manual: { color: 'blue', label: t('job.manual') },
      scheduled: { color: 'orange', label: t('job.scheduled') },
      api: { color: 'default', label: 'API' },
    };
    return configs[source || 'manual'] || configs.manual;
  };

  const columns: ColumnItem[] = [
    {
      title: t('job.jobId'),
      dataIndex: 'id',
      key: 'id',
      width: 100,
      render: (value: number) => <span>{`#${value}`}</span>,
    },
    {
      title: t('job.jobName'),
      dataIndex: 'name',
      key: 'name',
      width: 200,
    },
    {
      title: t('job.jobType'),
      dataIndex: 'job_type_display',
      key: 'job_type',
      width: 120,
      render: (text: string, record: JobRecord) => {
        const colorMap: Record<string, string> = {
          script: 'blue',
          playbook: 'purple',
          file: 'green',
        };
        return <Tag color={colorMap[record.job_type] || 'default'}>{text}</Tag>;
      },
    },
    {
      title: t('job.triggerSource'),
      dataIndex: 'trigger_source',
      key: 'trigger_source',
      width: 120,
      render: (_: unknown, record: JobRecord) => {
        const source = record.trigger_source || record.source;
        const config = getSourceConfig(source);
        const label = record.trigger_source_display || record.source_display || config.label;
        return <Tag color={config.color}>{label}</Tag>;
      },
    },
    {
      title: t('job.organization'),
      dataIndex: 'team_name',
      key: 'team_name',
      width: getOrganizationColumnWidth(data),
      render: (_: unknown, record: JobRecord) => <OrganizationTags names={record.team_name} />,
    },
    {
      title: t('job.executionStatus'),
      dataIndex: 'status',
      key: 'status',
      width: 120,
      render: (value: JobRecordStatus) => (
        <ExecutionStatusBadge status={value} label={getStatusLabel(value)} />
      ),
    },
    {
      title: t('job.initiator'),
      dataIndex: 'created_by',
      key: 'created_by',
      width: 120,
    },
    {
      title: t('job.startTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 180,
      render: (text: string) =>
        <span>{text ? dayjs(text).format('YYYY-MM-DD HH:mm:ss') : '-'}</span>,
    },
    {
      title: t('job.duration'),
      dataIndex: 'duration',
      key: 'duration',
      width: 100,
      render: (value: number | null) => <span>{formatDuration(value)}</span>,
    },
    {
      title: t('job.operation'),
      dataIndex: 'action',
      key: 'action',
      fixed: 'right',
      width: 120,
      render: (_: unknown, record: JobRecord) => (
        <a
          className="text-(--color-primary) cursor-pointer"
          onClick={() => handleViewDetail(record)}
        >
          {t('job.viewDetail')}
        </a>
      ),
    },
  ];

  const copyToClipboard = async (text: string) => {
    if (!text) {
      message.warning(t('common.noContentToCopy'));
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      message.success(t('common.copySuccess'));
    } catch {
      // Fallback for older browsers or when clipboard API fails
      const textArea = document.createElement('textarea');
      textArea.value = text;
      textArea.style.position = 'fixed';
      textArea.style.left = '-9999px';
      textArea.style.top = '-9999px';
      document.body.appendChild(textArea);
      textArea.focus();
      textArea.select();
      try {
        document.execCommand('copy');
        message.success(t('common.copySuccess'));
      } catch {
        message.error(t('common.copyFailed'));
      }
      document.body.removeChild(textArea);
    }
  };

  // Get selected target for detail view
  const rawSelectedTarget = useMemo(() => {
    if (!detail?.execution_targets?.length) return null;
    if (selectedTargetId === null) return detail.execution_targets[0];
    return detail.execution_targets.find(t => t.id === selectedTargetId) || detail.execution_targets[0];
  }, [detail, selectedTargetId]);

  // 实时流式输出：非终态订阅 SSE，按 target 累积 stdout/stderr
  const authContext = useAuth();
  const isExecuting = isActiveExecutionStatus(detail?.status);
  const { liveOutput, streaming } = useExecutionStream({
    executionId: recordId ? Number(recordId) : null,
    enabled: !!recordId && isExecuting,
    token: authContext?.token || null,
    onAllDone: () => {
      if (recordId) fetchDetail(Number(recordId), true);
    },
  });

  // 用实时输出覆盖选中目标的内容：
  // - 仅执行中（pending/running）覆盖；终态回落到权威 execution_results。
  // - 优先该目标自己的流（SSH/本地按 target_key）；无则回退 ansible 合并流（key='ansible'）。
  const selectedTarget = useMemo(() => {
    if (!rawSelectedTarget) return null;
    if (!isExecuting) return rawSelectedTarget;
    const perTarget = rawSelectedTarget.target_key ? liveOutput[rawSelectedTarget.target_key] : undefined;
    const live = perTarget && (perTarget.stdout || perTarget.stderr) ? perTarget : liveOutput['ansible'];
    if (!live || (!live.stdout && !live.stderr)) return rawSelectedTarget;
    return {
      ...rawSelectedTarget,
      stdout: live.stdout || rawSelectedTarget.stdout,
      stderr: live.stderr || rawSelectedTarget.stderr,
    };
  }, [rawSelectedTarget, liveOutput, isExecuting]);

  // Auto-select first target when detail loads
  useEffect(() => {
    if (detail?.execution_targets?.length && selectedTargetId === null) {
      setSelectedTargetId(detail.execution_targets[0].id);
    }
  }, [detail, selectedTargetId]);

  // Parse and format log lines with timestamps
  const logLines = useMemo(() => {
    if (!selectedTarget?.stdout) return [];
    const lines = selectedTarget.stdout.split('\n').filter(line => line.trim());
    return lines.map((line, index) => ({ index, content: line }));
  }, [selectedTarget]);

  // Filter log lines by search
  const filteredLogLines = useMemo(() => {
    if (!logSearch.trim()) return logLines;
    const searchLower = logSearch.toLowerCase();
    return logLines.filter(line => line.content.toLowerCase().includes(searchLower));
  }, [logLines, logSearch]);

  // Auto-scroll to bottom when enabled and log changes
  useEffect(() => {
    if (autoScroll && logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
    }
  }, [autoScroll, filteredLogLines]);

  // Get last log timestamp
  const lastLogTime = useMemo(() => {
    if (!selectedTarget?.finished_at && !selectedTarget?.started_at) return null;
    return selectedTarget.finished_at || selectedTarget.started_at;
  }, [selectedTarget]);

  // Calculate target duration
  const getTargetDuration = (target: ExecutionTarget): number | null => {
    if (!target.started_at || !target.finished_at) return null;
    return Math.floor((new Date(target.finished_at).getTime() - new Date(target.started_at).getTime()) / 1000);
  };

  // Get script line count
  const scriptLineCount = useMemo(() => {
    if (!detail?.script_content) return 0;
    return detail.script_content.split('\n').length;
  }, [detail?.script_content]);

  // Execution parameters text (脚本执行为按顺序拼接的位置参数字符串)
  const executeParamsText = useMemo(() => {
    return formatExecutionParams(detail?.params);
  }, [detail?.params]);

  const handlePreviewPlaybookFile = useCallback(async (filePath: string, parentPaths: string[] = []) => {
    if (!viewingPlaybook) {
      return;
    }

    const fullPath = [...parentPaths, filePath].join('/');
    setFilePreviewLoading(true);
    setFilePreviewError(null);
    setFilePreviewData(null);
    setFilePreviewModalOpen(true);

    try {
      const result = await previewPlaybookFile(viewingPlaybook.id, fullPath, viewingPlaybookRevision, viewingPlaybookAsOf);
      setFilePreviewData(result);
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string }; status?: number } };
      const detailMessage = err?.response?.data?.detail;
      const status = err?.response?.status;

      if (status === 413) {
        setFilePreviewError(t('job.filePreviewTooLarge'));
      } else if (status === 404) {
        setFilePreviewError(t('job.filePreviewNotFound'));
      } else if (detailMessage) {
        setFilePreviewError(detailMessage);
      } else {
        setFilePreviewError(t('job.filePreviewError'));
      }
    } finally {
      setFilePreviewLoading(false);
    }
  }, [previewPlaybookFile, t, viewingPlaybook, viewingPlaybookAsOf, viewingPlaybookRevision]);

  const renderPlaybookFileTree = useCallback((nodes: FileTreeNode[], depth = 0, parentPaths: string[] = []) => {
    return nodes.map((node, idx) => (
      <div key={`${depth}-${idx}-${node.name}`}>
        <div
          className="flex items-center justify-between rounded px-2 py-1.5 hover:bg-(--color-fill-2)"
          style={{ paddingLeft: `${depth * 20 + 8}px` }}
        >
          <div className="flex items-center gap-2">
            {node.type === 'directory' ? (
              <FolderOutlined className="text-[#faad14]" />
            ) : (
              <FileOutlined className="text-[var(--color-text-3)]" />
            )}
            <span className="text-sm text-[var(--color-text-1)]">
              {node.name}
            </span>
          </div>
          {node.type === 'file' && (
            <a
              className="cursor-pointer text-sm text-[var(--color-primary)]"
              onClick={() => handlePreviewPlaybookFile(node.name, parentPaths)}
            >
              {t('job.preview')}
            </a>
          )}
        </div>
        {node.type === 'directory' && node.children && renderPlaybookFileTree(node.children, depth + 1, [...parentPaths, node.name])}
      </div>
    ));
  }, [handlePreviewPlaybookFile, t]);

  const playbookViewTabs = useMemo(() => {
    if (!viewingPlaybook) {
      return [];
    }

    const basicInfoItems = [
      { label: t('job.executionVersion'), value: detail?.playbook ? (detail.playbook_version || '-') : null },
      { label: t('job.playbookName'), value: viewingPlaybook.name },
      { label: t('job.playbookDescription'), value: viewingPlaybook.description || '-' },
      { label: t('job.currentVersion'), value: viewingPlaybook.current_revision_label || '--' },
      { label: t('job.recentUpdateTime'), value: viewingPlaybook.updated_at ? dayjs(viewingPlaybook.updated_at).format('YYYY-MM-DD HH:mm:ss') : '-' },
      { label: t('job.uploader'), value: viewingPlaybook.created_by || '-' },
    ].filter((item): item is { label: string; value: string | null } => item.value !== null);

    return [
      {
        key: 'basicInfo',
        label: t('job.basicInfoTab'),
        children: (
          <div className="space-y-4 py-2">
            {basicInfoItems.map((item, idx) => (
              <div key={idx} className="flex">
                <span className="w-32 shrink-0 text-sm text-[var(--color-text-3)]">
                  {item.label}
                </span>
                <span className="text-sm text-[var(--color-text-1)]">
                  {item.value}
                </span>
              </div>
            ))}
          </div>
        ),
      },
      {
        key: 'params',
        label: t('job.paramsDescriptionTab'),
        children:
          viewingPlaybook.params && viewingPlaybook.params.length > 0 ? (
            <Table
              dataSource={viewingPlaybook.params}
              rowKey="name"
              pagination={false}
              size="small"
              columns={[
                {
                  title: t('job.parameterName'),
                  dataIndex: 'name',
                  key: 'name',
                  render: (text: string) => (
                    <span className="font-mono text-[var(--color-primary)]">{text}</span>
                  ),
                },
                {
                  title: t('job.defaultVal'),
                  dataIndex: 'default',
                  key: 'default',
                  render: (text: string) => text || '-',
                },
                {
                  title: t('job.paramDesc'),
                  dataIndex: 'description',
                  key: 'description',
                  render: (text: string) => text || '-',
                },
              ]}
            />
          ) : (
            <CompactEmptyState description={t('job.noParams')} />
          ),
      },
      {
        key: 'fileList',
        label: t('job.fileListTab'),
        children:
          viewingPlaybook.file_list && viewingPlaybook.file_list.length > 0 ? (
            <div className="rounded-md border border-(--color-border-1) p-2">
              {renderPlaybookFileTree(viewingPlaybook.file_list)}
            </div>
          ) : (
            <CompactEmptyState description={t('job.noFiles')} />
          ),
      },
      {
        key: 'readme',
        label: t('job.readmeTab'),
        children: viewingPlaybook.readme ? (
          <MarkdownRenderer content={viewingPlaybook.readme} />
        ) : (
          <CompactEmptyState description={t('job.noReadme')} />
        ),
      },
    ];
  }, [detail?.playbook, detail?.playbook_version, renderPlaybookFileTree, t, viewingPlaybook]);

  // Download log as file
  const handleDownloadLog = () => {
    const content = selectedTarget?.stdout || selectedTarget?.stderr || '';
    if (!content) return;
    const blob = new Blob([content], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${detail?.name || 'job'}_${selectedTarget?.target_name || 'target'}_log.txt`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  // Highlight log keywords
  const highlightLog = (content: string) => {
    // Match timestamp at start: HH:mm:ss or YYYY-MM-DD HH:mm:ss
    const timestampMatch = content.match(/^(\d{2}:\d{2}:\d{2}|\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s*/);
    let timestamp = '';
    let rest = content;
    if (timestampMatch) {
      timestamp = timestampMatch[0];
      rest = content.slice(timestampMatch[0].length);
    }

    // Determine color based on keywords
    let colorClass = 'text-gray-300';
    if (rest.includes('[SUCCESS]') || rest.includes('[EXIT]') || /成功|success/i.test(rest)) {
      colorClass = 'text-green-400';
    } else if (rest.includes('[ERROR]') || rest.includes('[FAIL]') || /失败|fail/i.test(rest)) {
      colorClass = 'text-red-400';
    } else if (rest.includes('[WARN]') || rest.includes('[WARNING]')) {
      colorClass = 'text-yellow-400';
    } else if (rest.includes('[INFO]')) {
      colorClass = 'text-gray-300';
    }

    return (
      <>
        {timestamp && <span className="text-gray-500">{timestamp}</span>}
        <span className={colorClass}>{rest}</span>
      </>
    );
  };

  // Render detail view
  if (recordId) {
    if (detailLoading) {
      return (
        <div className="w-full h-full flex items-center justify-center">
          <Spin size="large" />
        </div>
      );
    }

    if (!detail) {
      return (
        <div className="w-full h-full flex items-center justify-center">
          <span>{t('common.noData')}</span>
        </div>
      );
    }

    return (
      <div className="w-full h-full flex flex-col overflow-hidden">
        <p className="mb-2 shrink-0 px-1 text-xs leading-snug text-[var(--color-text-3)]">
          {t('job.includeSubgroupsPageNote')}
        </p>
        {/* Header Card */}
        <div className="mb-4 shrink-0 rounded-lg border border-(--color-border-1) bg-(--color-bg-1) px-6 py-4">
          {/* Title Row */}
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-3">
              <Button
                type="text"
                icon={<ArrowLeftOutlined />}
                onClick={handleBack}
                className="p-1!"
              />
              <h2 className="m-0 text-lg font-medium text-[var(--color-text-1)]">
                {detail.name}
              </h2>
              <span className="text-sm text-[var(--color-text-3)]">
                #{detail.id}
              </span>
              <ExecutionStatusBadge
                status={detail.status}
                label={getStatusLabel(detail.status)}
              />
            </div>
            <div className="flex items-center gap-2">
              {['pending', 'running', 'cancelling'].includes(detail.status) && (
                <Permission requiredPermissions={['Edit']}>
                  <Button
                    danger
                    icon={<StopOutlined />}
                    disabled={detail.status === 'cancelling'}
                    onClick={handleCancelExecution}
                  >
                    {detail.status === 'cancelling' ? t('job.statusCancelling') : t('job.cancelExecution')}
                  </Button>
                </Permission>
              )}
              <Permission requiredPermissions={['Edit']}>
                <Button
                  icon={<ReloadOutlined />}
                  onClick={handleReExecute}
                >
                  {t('job.reExecute')}
                </Button>
              </Permission>
            </div>
          </div>

          {/* Cancelling Tip */}
          {detail.status === 'cancelling' && (
            <Alert
              message={t('job.cancellingTip')}
              type="warning"
              showIcon
              className="mb-4"
            />
          )}

          {/* Meta Info Row */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-6 flex-wrap text-sm">
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.jobType')}</span>
                <span className="ml-2 text-[var(--color-text-1)]">
                  {detail.job_type_display}
                </span>
              </div>
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.triggerSource')}</span>
                <Tag color={getSourceConfig(detail.trigger_source || detail.source).color} className="ml-2">
                  {detail.trigger_source_display || detail.source_display || '-'}
                </Tag>
              </div>
              <div className="flex items-center">
                <span className="text-[var(--color-text-3)]">{t('job.organization')}</span>
                <span className="ml-2">
                  <OrganizationTags names={detail.team_name} />
                </span>
              </div>
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.initiator')}</span>
                <span className="ml-2 text-[var(--color-text-1)]">
                  {detail.created_by}
                </span>
              </div>
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.startTime')}</span>
                <span className="ml-2 text-[var(--color-text-1)]">
                  {detail.started_at ? dayjs(detail.started_at).format('YYYY-MM-DD HH:mm:ss') : '-'}
                </span>
              </div>
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.duration')}</span>
                <span className="ml-2 text-[var(--color-text-1)]">
                  {formatDuration(detail.duration)}
                </span>
              </div>
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.targetHosts')}</span>
                <span className="ml-2 text-[var(--color-text-1)]">
                  {detail.total_count || detail.target_count || 0} {t('job.hostsUnit')}
                </span>
              </div>
              {detail.executor_user && (
                <div>
                  <span className="text-[var(--color-text-3)]">{t('job.executeUser')}</span>
                  <span className="ml-2 text-[var(--color-text-1)]">
                    {detail.executor_user}
                  </span>
                </div>
              )}
              <div>
                <span className="text-[var(--color-text-3)]">{t('job.timeout')}</span>
                <span className="ml-2 text-[var(--color-text-1)]">
                  {detail.timeout || 300}{t('job.seconds')}
                </span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {detail.playbook && (
                <Button icon={<FileTextOutlined />} onClick={handleOpenPlaybook}>
                  {t('job.viewVersion')}
                </Button>
              )}
              {detail.job_type === 'script' && detail.script_content && (
                <Button
                  icon={<FileTextOutlined />}
                  onClick={() => setScriptDrawerOpen(true)}
                >
                  {t('job.viewScriptBtn')}
                </Button>
              )}
            </div>
          </div>
        </div>

        {/* Main Content: Host List + Log Panel */}
        <SourcePullResults detail={detail} />
        <div className="flex gap-4 flex-1 min-h-0">
          {/* Left: Target Host List */}
          <div className="flex w-80 shrink-0 flex-col rounded-lg border border-(--color-border-1) bg-(--color-bg-1)">
            {/* Host List Header */}
            <div className="border-b border-(--color-border-1) px-4 py-3">
              <div className="flex items-center justify-between">
                <span className="font-medium text-[var(--color-text-1)]">
                  {t('job.targetHosts')}
                </span>
                <div className="flex items-center gap-2 text-sm">
                  <span className="flex items-center gap-1 text-green-500">
                    <CheckCircleFilled />
                    {detail.success_count}
                  </span>
                  <span className="flex items-center gap-1 text-red-500">
                    <CloseCircleFilled />
                    {detail.failed_count}
                  </span>
                </div>
              </div>
            </div>

            {/* Host List */}
            <div className="flex-1 overflow-auto">
              {detail.execution_targets?.map((target) => {
                const isSelected = selectedTargetId === target.id;
                const duration = getTargetDuration(target);
                return (
                  <div
                    key={target.target_key || target.id}
                    className={`cursor-pointer border-b border-(--color-border-1) px-4 py-3 transition-colors ${
                      isSelected ? 'bg-(--color-primary-bg)' : 'hover:bg-(--color-fill-2)'
                    }`}
                    onClick={() => setSelectedTargetId(target.id)}
                  >
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="font-medium text-[var(--color-text-1)]">
                          {target.target_name}
                        </div>
                        <div className="mt-1 text-xs text-[var(--color-text-3)]">
                          {target.target_ip}
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="text-sm text-[var(--color-text-3)]">
                          {duration !== null ? `${duration}s` : '-'}
                        </span>
                        <ExecutionStatusBadge
                          status={target.status}
                          label={getStatusLabel(target.status)}
                          className="m-0"
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right: Execution Log Panel */}
          <div className="flex min-w-0 flex-1 flex-col rounded-lg border border-(--color-border-1) bg-(--color-bg-1)">
            <SourceWriteDetails detail={detail} targetKey={selectedTarget?.target_key} />
            {/* Log Header */}
            <div className="flex items-center justify-between border-b border-(--color-border-1) px-4 py-3">
              <div className="flex items-center gap-2">
                <span className="font-medium text-[var(--color-text-1)]">
                  {t('job.executionLog')}
                </span>
                {streaming && (
                  <Tag color="processing" className="m-0">
                    <span className="inline-block w-2 h-2 rounded-full bg-current mr-1 animate-neutral-pulse align-middle" />
                    {t('job.streamingLive')}
                  </Tag>
                )}
                {selectedTarget && (
                  <span className="text-sm text-[var(--color-text-3)]">
                    {selectedTarget.target_name} ({selectedTarget.target_ip})
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Input
                  placeholder={t('job.searchLog')}
                  suffix={<SearchOutlined className="text-[var(--color-text-3)]" />}
                  value={logSearch}
                  onChange={(e) => setLogSearch(e.target.value)}
                  className="w-48"
                  allowClear
                />
                <Button
                  type={autoScroll ? 'primary' : 'default'}
                  icon={<ArrowDownOutlined />}
                  onClick={() => setAutoScroll(!autoScroll)}
                  title={t('job.autoScroll')}
                />
                <Button
                  icon={<CopyOutlined />}
                  onClick={() => {
                    const content = selectedTarget?.stdout || selectedTarget?.stderr || '';
                    copyToClipboard(content);
                  }}
                  title={t('common.copy')}
                />
                <Button
                  icon={<DownloadOutlined />}
                  onClick={handleDownloadLog}
                  title={t('common.download')}
                />
              </div>
            </div>

            {/* Log Content */}
            <div
              ref={logContainerRef}
              className="flex-1 overflow-auto bg-[#1e1e1e] p-4 font-mono text-sm leading-6"
            >
              {filteredLogLines.length > 0 ? (
                filteredLogLines.map((line) => (
                  <div key={line.index} className="whitespace-pre-wrap break-all">
                    {highlightLog(line.content)}
                  </div>
                ))
              ) : selectedTarget?.stderr ? (
                <div className="text-red-400 whitespace-pre-wrap">
                  {selectedTarget.stderr}
                </div>
              ) : (
                <div className="text-gray-500">
                  {isExecuting ? t('job.waitingForExecutionLog') : t('common.noData')}
                </div>
              )}
            </div>

            {/* Log Footer */}
            <div className="flex items-center justify-between border-t border-(--color-border-1) px-4 py-2 text-xs text-[var(--color-text-3)]">
              <span>
                {t('job.totalLines').replace('{count}', String(filteredLogLines.length))}
              </span>
              {(lastDetailRefreshAt || lastLogTime) && (
                <span>
                  {t('job.lastUpdate')}: {dayjs(lastDetailRefreshAt || lastLogTime).format('HH:mm:ss')}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Script Detail Drawer */}
        <Drawer
          title={t('job.scriptDetail')}
          placement="right"
          width={720}
          open={scriptDrawerOpen}
          onClose={() => setScriptDrawerOpen(false)}
          styles={{
            body: {
              display: 'flex',
              flexDirection: 'column',
              overflow: 'hidden',
              padding: 24,
            },
          }}
        >
          <div className="mb-4 shrink-0 rounded-lg border border-(--color-border-1) bg-(--color-bg-1)">
            <div className="flex items-center gap-2 border-b border-(--color-border-1) px-4 py-3">
              <FileTextOutlined className="text-[var(--color-primary)]" />
              <span className="font-medium text-[var(--color-text-1)]">
                {t('job.scriptInfo')}
              </span>
            </div>
            <div className="p-4">
              <div className="grid grid-cols-2 gap-y-4 text-sm">
                <div>
                  <div className="mb-1 text-[var(--color-text-3)]">{t('job.contentSource')}</div>
                  <div className="text-[var(--color-text-1)]">{t('job.manualInput')}</div>
                </div>
                <div>
                  <div className="mb-1 text-[var(--color-text-3)]">{t('job.scriptLanguage')}</div>
                  <div className="text-[var(--color-text-1)]">
                    {detail.script_type_display || detail.script_type || 'Shell (Bash)'}
                  </div>
                </div>
                <div>
                  <div className="mb-1 text-[var(--color-text-3)]">{t('job.executeUser')}</div>
                  <div className="text-[var(--color-text-1)]">{t('job.defaultExecuteUser')}</div>
                </div>
                <div>
                  <div className="mb-1 text-[var(--color-text-3)]">{t('job.codeLines')}</div>
                  <div className="text-[var(--color-text-1)]">
                    {scriptLineCount} {t('job.lines')}
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border border-(--color-border-1) bg-(--color-bg-1)">
            <div className="flex shrink-0 items-center justify-between border-b border-(--color-border-1) px-4 py-3">
              <div className="flex items-center gap-2">
                <EditOutlined className="text-[var(--color-primary)]" />
                <span className="font-medium text-[var(--color-text-1)]">
                  {t('job.scriptContent')}
                </span>
              </div>
              <Button
                type="text"
                size="small"
                icon={<CopyOutlined />}
                onClick={() => copyToClipboard(detail.script_content || '')}
              >
                {t('common.copy')}
              </Button>
            </div>
            <pre className="m-0 min-h-0 flex-1 overflow-auto bg-[#1e1e1e] p-0 font-mono text-sm">
              {detail.script_content?.split('\n').map((line, index) => (
                <div key={index} className="flex px-4 py-0.5 leading-6">
                  <span className="mr-4 w-8 shrink-0 select-none text-right text-[#6e7681]">
                    {index + 1}
                  </span>
                  <code
                    className="flex-1"
                    style={{ color: line.trim().startsWith('#') ? '#6a9955' : line.includes('echo') || line.includes('find') ? '#569cd6' : '#ce9178' }}
                  >
                    {line || ' '}
                  </code>
                </div>
              ))}
            </pre>
          </div>

          {/* Execution Parameters */}
          <div className="mt-4 shrink-0 overflow-hidden rounded-lg border border-(--color-border-1) bg-(--color-bg-1)">
            <div className="flex items-center gap-2 border-b border-(--color-border-1) px-4 py-3">
              <ProfileOutlined className="text-[var(--color-primary)]" />
              <span className="font-medium text-[var(--color-text-1)]">
                {t('job.executeParams')}
              </span>
            </div>
            <div className="p-4">
              {executeParamsText ? (
                <pre className="m-0 max-h-[20vh] overflow-auto break-all font-mono text-sm whitespace-pre-wrap text-[var(--color-text-1)]">
                  {executeParamsText}
                </pre>
              ) : (
                <span className="text-sm text-[var(--color-text-3)]">
                  {t('job.noExecuteParams')}
                </span>
              )}
            </div>
          </div>
        </Drawer>

        <Drawer
          open={playbookDrawerOpen}
          onClose={() => {
            setPlaybookDrawerOpen(false);
            setViewingPlaybook(null);
            setFilePreviewModalOpen(false);
            setFilePreviewData(null);
            setFilePreviewError(null);
          }}
          placement="right"
          width={600}
          title={
            viewingPlaybook ? (
              <div className="flex items-center gap-3">
                <span>{viewingPlaybook.name}</span>
                <VersionBadge value={viewingPlaybook.current_revision_label} fallback="--" />
              </div>
            ) : null
          }
          loading={playbookDetailLoading}
          styles={{
            body: {
              padding: '0 24px 24px',
            },
          }}
        >
          {viewingPlaybook && (
            <Tabs
              items={playbookViewTabs}
              className="h-full [&_.ant-tabs-content]:h-full [&_.ant-tabs-tabpane]:h-full [&_.ant-tabs-tabpane]:overflow-auto"
            />
          )}
        </Drawer>

        <Modal
          title={filePreviewData ? `${t('job.preview')}: ${filePreviewData.file_name}` : t('job.preview')}
          open={filePreviewModalOpen}
          onCancel={() => {
            setFilePreviewModalOpen(false);
            setFilePreviewData(null);
            setFilePreviewError(null);
          }}
          footer={null}
          width={800}
          styles={{ body: { maxHeight: '70vh', overflow: 'auto' } }}
        >
          {filePreviewLoading ? (
            <div className="flex items-center justify-center py-12">
              <Spin tip={t('job.loading')} />
            </div>
          ) : filePreviewError ? (
            <Alert
              message={t('job.filePreviewFailed')}
              description={filePreviewError}
              type="error"
              showIcon
            />
          ) : filePreviewData ? (
            <div>
              <div className="mb-2 text-xs text-[var(--color-text-3)]">
                {filePreviewData.file_path} ({filePreviewData.file_size} bytes)
              </div>
              <pre className="max-h-[60vh] overflow-auto rounded border border-(--color-border) bg-(--color-bg-1) p-4 text-sm whitespace-pre-wrap break-words">
                <code>{filePreviewData.content}</code>
              </pre>
            </div>
          ) : null}
        </Modal>
      </div>
    );
  }

  // Render list view
  return (
    <div className="w-full h-full flex flex-col overflow-hidden">
      <TopSection
        title={scopedTaskId ? (taskName || t('job.executionRecords')) : t('job.jobRecord')}
        content={scopedTaskId ? t('job.scheduledTaskRecordsDesc') : t('job.jobRecordDesc')}
        className="mb-2 shrink-0"
      />
      <p className="mb-4 shrink-0 px-1 text-xs leading-snug text-[var(--color-text-3)]">
        {t('job.includeSubgroupsPageNote')}
      </p>

      {/* Table Section */}
      <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-(--color-border-1) bg-(--color-bg-1) px-6 py-6">
        <SearchActionBar
          filters={(
            <>
              {timeRange === 'custom' && (
                <RangePicker
                  value={customRange}
                  onChange={(value) => {
                    setCustomRange(value ? [value[0] as Dayjs, value[1] as Dayjs] : null);
                  }}
                  allowClear
                />
              )}
              <Segmented
                className="w-fit"
                options={[
                  ...(scopedTaskId ? [{ label: t('job.allRecords'), value: 'all' }] : []),
                  { label: t('job.today'), value: 'today' },
                  { label: t('job.last7Days'), value: '7days' },
                  { label: t('job.last30Days'), value: '30days' },
                  { label: t('common.timeSelector.custom'), value: 'custom' },
                ]}
                value={timeRange}
                onChange={(value) => setTimeRange(value as JobRecordTimeRange)}
              />
            </>
          )}
          searchProps={{
            placeholder: t('common.search'),
            allowClear: true,
            value: searchKey,
            onChange: (event) => setSearchKey(event.target.value),
            onSearch: handleSearch,
          }}
        />

        {/* Table */}
        <div className="flex-1 min-h-0">
          <CustomTable
            columns={columns}
            dataSource={data}
            loading={loading}
            rowKey="id"
            pagination={pagination}
            onChange={handleTableChange}
          />
        </div>
      </div>
    </div>
  );
};

export default JobRecordPage;
