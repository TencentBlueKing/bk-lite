'use client';

import { DownloadOutlined, FileOutlined, ReloadOutlined } from '@ant-design/icons';
import { Button, Empty, Tabs, Tag } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import CustomTable from '@/components/custom-table';
import StandardEmptyState from '@/components/standard-empty-state';
import OperateDrawer from '@/components/operate-drawer';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import Icon from '@/components/icon';
import { useUserInfoContext } from '@/context/userInfo';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import { downloadExecutionArtifact } from '../lib/download-artifact';
import { executionOrganizationText } from '../lib/organization-display';
import { executionStatusPresentation, formatDuration, formatStartedBy, formatTriggerTypeLabel } from '../lib/presentation';
import { useAutoRequest, useRequestCoordinator } from '../lib/use-request-coordinator';
import type { DownloadableArtifact, ExecutionRecord, ExecutionStatus, PaginatedResponse, WorkflowTriggerType } from '../lib/types';
import { ExecutionDetailDrawer } from './execution-detail-drawer';
import { WorkflowTablePanel } from './workflow-table-panel';
import { WorkflowPermission } from './workflow-permission';
import KeywordSearch from '@/components/keyword-search';

const API = '/workflow/api';
function ArtifactIcon({ format }: { format: string }) {
  const className = 'mt-0.5 shrink-0 text-2xl';
  if (format === 'docx') return <Icon type="word" className={className} />;
  if (format === 'xlsx') return <Icon type="congExcelbiaogezhongshengcheng" className={className} />;
  return <FileOutlined className={className} />;
}

function artifactValidityText(expiresAt: string, t: (key: string, fallback: string, values?: Record<string, string | number>) => string) {
  const remainingMs = new Date(expiresAt).getTime() - Date.now();
  if (!Number.isFinite(remainingMs) || remainingMs <= 0) return t('workflowOrchestration.execution.artifactExpiresSoon', '有效期：不足 1 天');
  const days = Math.ceil(remainingMs / (24 * 60 * 60 * 1000));
  if (days < 1) return t('workflowOrchestration.execution.artifactExpiresSoon', '有效期：不足 1 天');
  return t('workflowOrchestration.execution.artifactExpiresIn', '有效期：剩余 {count} 天', { count: days });
}

function ExecutionArtifactDrawer({
  workflowName,
  files,
  open,
  downloadingId,
  onClose,
  onDownload,
}: {
  workflowName?: string;
  files: DownloadableArtifact[];
  open: boolean;
  downloadingId?: string;
  onClose: () => void;
  onDownload: (artifact: DownloadableArtifact) => void;
}) {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const [keyword, setKeyword] = useState('');
  const query = keyword.trim().toLowerCase();
  const visible = query ? files.filter((file) => file.filename.toLowerCase().includes(query)) : files;
  return (
    <OperateDrawer
      title={workflowName}
      subTitle={t('workflowOrchestration.execution.artifacts', '产物')}
      width={560}
      open={open}
      onClose={onClose}
      destroyOnClose
      afterOpenChange={(next) => {
        if (!next) setKeyword('');
      }}
    >
      <div className="flex flex-col gap-3">
        <KeywordSearch
          live
          allowClear
          value={keyword}
          placeholder={t('workflowOrchestration.execution.artifactSearch', '搜索文件')}
          onChange={(event) => setKeyword(event.target.value)}
          className="w-60"
        />
        {visible.length ? (
          <div className="grid grid-cols-2 gap-3">
            {visible.map((file) => (
              <div key={file.id} className="flex min-w-0 items-start gap-2 rounded-md border border-[var(--color-border-1)] p-3">
                <ArtifactIcon format={file.format} />
                <div className="min-w-0 flex-1">
                  <div className="flex min-w-0 items-start gap-1">
                    <EllipsisWithTooltip text={file.filename} className="min-w-0 flex-1 truncate font-medium text-[var(--color-text-1)]" />
                    <WorkflowPermission operation="View" area="executions">
                      <Button
                        type="text"
                        size="small"
                        className="shrink-0"
                        aria-label={t('workflowOrchestration.execution.artifactDownload', '下载 {filename}', { filename: file.filename })}
                        icon={<DownloadOutlined />}
                        loading={downloadingId === file.id}
                        onClick={() => onDownload(file)}
                      />
                    </WorkflowPermission>
                  </div>
                  <div className="text-xs text-[var(--color-text-3)]">{t('workflowOrchestration.execution.artifactGeneratedAt', '生成时间：{time}', { time: file.created_at ? convertToLocalizedTime(file.created_at) : '--' })}</div>
                  <div className="mt-1 text-xs text-[var(--color-text-3)]">{file.expires_at ? artifactValidityText(file.expires_at, t) : '--'}</div>
                </div>
              </div>
            ))}
          </div>
        ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('common.noResult', '无结果')} />}
      </div>
    </OperateDrawer>
  );
}

interface AppliedFilters {
  query?: string;
  status?: ExecutionStatus;
  triggerType?: WorkflowTriggerType;
  mode?: ExecutionRecord['mode'];
  mine?: boolean;
}

function filterQuery(filters: AppliedFilters) {
  const params = new URLSearchParams();
  if (filters.query) params.set('query', filters.query);
  if (filters.status) params.set('status', filters.status);
  if (filters.triggerType) params.set('trigger_type', filters.triggerType);
  if (filters.mode) params.set('mode', filters.mode);
  if (filters.mine) params.set('scope', 'mine');
  const query = params.toString();
  return query ? `?${query}` : '';
}

interface ExecutionListPageProps {
  initialExecutionId?: string;
  initialNodeReference?: string;
  initialInstanceId?: string;
}

export function ExecutionListPage({ initialExecutionId, initialNodeReference, initialInstanceId }: ExecutionListPageProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { get } = useApiClient();
  const { t } = useTranslation();
  const { flatGroups } = useUserInfoContext();
  const { convertToLocalizedTime } = useLocalizedTime();
  const initialQuery = searchParams.get('query')?.trim() || undefined;
  const rawStatus = searchParams.get('status');
  const initialStatus = rawStatus && Object.hasOwn(executionStatusPresentation, rawStatus) ? rawStatus as ExecutionStatus : undefined;
  const rawTriggerType = searchParams.get('trigger_type');
  const initialTriggerType = ['FORM', 'SCHEDULE', 'WEBHOOK', 'NATS'].includes(rawTriggerType || '') ? rawTriggerType as WorkflowTriggerType : undefined;
  const rawMode = searchParams.get('mode');
  const initialMode = rawMode === 'PRODUCTION' || rawMode === 'DEBUG' ? rawMode : undefined;
  const initialMine = searchParams.get('scope') === 'mine';
  const lastRouteMine = useRef(initialMine);
  const [filters, setFilters] = useState<AppliedFilters>({
    query: initialQuery,
    status: initialMine ? undefined : initialStatus,
    triggerType: initialTriggerType,
    mode: initialMine ? undefined : initialMode,
    mine: initialMine,
  });
  const [queryDraft, setQueryDraft] = useState(initialQuery || '');
  const [executions, setExecutions] = useState<ExecutionRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [pagination, setPagination] = useState({ current: 1, pageSize: 20 });
  const [selectedExecutionId, setSelectedExecutionId] = useState(initialExecutionId);
  const [artifactTarget, setArtifactTarget] = useState<{ workflowName: string; files: DownloadableArtifact[] } | null>(null);
  const [downloadingArtifactId, setDownloadingArtifactId] = useState<string>();
  const listRequestCoordinator = useRequestCoordinator(setLoading);
  const triggerLabels: Record<WorkflowTriggerType, string> = {
    FORM: formatTriggerTypeLabel('FORM', t),
    SCHEDULE: formatTriggerTypeLabel('SCHEDULE', t),
    WEBHOOK: formatTriggerTypeLabel('WEBHOOK', t),
    NATS: formatTriggerTypeLabel('NATS', t),
  };
  const modeLabels: Record<ExecutionRecord['mode'], string> = {
    PRODUCTION: t('workflowOrchestration.execution.production', '正式'),
    DEBUG: t('workflowOrchestration.execution.debug', '调试'),
  };

  const loadExecutions = useCallback(async (quiet = false) => {
    const ticket = listRequestCoordinator.begin({ visible: !quiet });
    if (!ticket) return;
    try {
      const params = new URLSearchParams({ page: String(pagination.current), page_size: String(pagination.pageSize) });
      if (filters.query) params.set('query', filters.query);
      if (filters.status) params.set('status', filters.status);
      if (filters.triggerType) params.set('trigger_type', filters.triggerType);
      if (filters.mode) params.set('mode', filters.mode);
      if (filters.mine) params.set('mine', '1');
      const executionResponse = await get<PaginatedResponse<ExecutionRecord>>(`${API}/executions/?${params.toString()}`, { signal: ticket.signal });
      if (!listRequestCoordinator.shouldApply(ticket)) return;
      setExecutions(executionResponse?.items || []);
      setTotal(executionResponse?.count || 0);
    } catch {
      if (!listRequestCoordinator.shouldApply(ticket)) return;
      setExecutions([]);
      setTotal(0);
    } finally {
      listRequestCoordinator.finish(ticket);
    }
  }, [filters, get, listRequestCoordinator, pagination.current, pagination.pageSize]);

  const listRequestKey = useMemo(() => JSON.stringify([pagination.current, pagination.pageSize, filters]), [filters, pagination.current, pagination.pageSize]);
  useAutoRequest(listRequestKey, loadExecutions);
  useEffect(() => {
    setSelectedExecutionId(initialExecutionId);
  }, [initialExecutionId]);
  useEffect(() => {
    if (lastRouteMine.current === initialMine) return;
    lastRouteMine.current = initialMine;
    setSelectedExecutionId(undefined);
    setPagination((current) => ({ ...current, current: 1 }));
    setQueryDraft('');
    setFilters({ mine: initialMine });
  }, [initialMine]);
  useEffect(() => {
    if (!executions.some((execution) => ['QUEUED', 'RUNNING', 'WAITING_APPROVAL', 'TERMINATING'].includes(execution.status))) return;
    const poll = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadExecutions(true);
    }, 10_000);
    return () => window.clearInterval(poll);
  }, [executions, loadExecutions]);

  const switchScope = (scope: 'all' | 'mine') => {
    const mine = scope === 'mine';
    setSelectedExecutionId(undefined);
    setPagination((current) => ({ ...current, current: 1 }));
    setQueryDraft('');
    setFilters({ mine });
    router.replace(`/workflow/executions${mine ? '?scope=mine' : ''}`);
  };

  const columns: ColumnsType<ExecutionRecord> = [
    {
      title: t('workflowOrchestration.workflow.name', '流程名称'),
      dataIndex: 'workflow_name',
      key: 'workflow_name',
      width: 260,
      render: (name: string, record) => {
        const value = name ? `${name}${record.workflow_deleted ? t('workflowOrchestration.workflow.deletedSuffix', '（已删除）') : ''}` : '--';
        return <EllipsisWithTooltip text={value} className="w-full overflow-hidden text-ellipsis whitespace-nowrap font-medium text-[var(--color-text-1)]" />;
      },
    },
    { title: t('common.status', '状态'), dataIndex: 'status', key: 'status', width: 120, filters: Object.entries(executionStatusPresentation).map(([value, item]) => ({ value, text: t(`workflowOrchestration.execution.status.${value}`, item.label) })), filterMultiple: false, filteredValue: filters.status ? [filters.status] : null, render: (value: ExecutionStatus) => {
      const presentation = executionStatusPresentation[value] || { color: 'default', label: '--' };
      return <Tag color={presentation.color}>{t(`workflowOrchestration.execution.status.${value}`, presentation.label)}</Tag>;
    } },
    { title: t('workflowOrchestration.execution.mode', '模式'), dataIndex: 'mode', key: 'mode', width: 90, filters: Object.entries(modeLabels).map(([value, text]) => ({ value, text })), filterMultiple: false, filteredValue: filters.mode ? [filters.mode] : null, render: (value: ExecutionRecord['mode']) => modeLabels[value] || '--' },
    { title: t('workflowOrchestration.trigger.title', '触发器'), dataIndex: 'trigger_type', key: 'trigger_type', width: 110, filters: Object.entries(triggerLabels).map(([value, text]) => ({ value, text })), filterMultiple: false, filteredValue: filters.triggerType ? [filters.triggerType] : null, render: (value: WorkflowTriggerType) => triggerLabels[value] || '--' },
    { title: t('workflowOrchestration.execution.startedBy', '发起人'), dataIndex: 'started_by', key: 'started_by', width: 120, render: (value: string) => <EllipsisWithTooltip text={formatStartedBy(value, t)} className="w-full overflow-hidden text-ellipsis whitespace-nowrap" /> },
    {
      title: t('workflowOrchestration.execution.organization', '执行组织'), dataIndex: 'execution_team_id', key: 'execution_team_id', width: 140,
      render: (id: ExecutionRecord['execution_team_id']) => <EllipsisWithTooltip text={executionOrganizationText(id, flatGroups)} className="w-full truncate" />,
    },
    { title: t('workflowOrchestration.execution.startedAt', '开始时间'), dataIndex: 'created_at', key: 'created_at', width: 180, render: (value: string) => <span className="whitespace-nowrap tabular-nums">{value ? convertToLocalizedTime(value) : '--'}</span> },
    { title: t('workflowOrchestration.execution.duration', '耗时'), dataIndex: 'duration_ms', key: 'duration_ms', width: 100, render: (value: number | null) => <span className="tabular-nums">{formatDuration(value)}</span> },
    { title: t('common.actions', '操作'), key: 'actions', width: 140, fixed: 'right', render: (_, record) => {
      const actionable = record.actionable_approval_ids.length > 0;
      const actionLabel = actionable
        ? t('workflowOrchestration.approval.action', '审批')
        : t('common.view', '查看');
      const files = record.downloadable_artifacts ?? [];
      return (
        <div className="flex items-center gap-3">
          <WorkflowPermission operation={actionable ? 'Approve' : 'View'} area="executions" instancePermissions={record.permission}><Button type="link" size="small" className="px-0" onClick={() => setSelectedExecutionId(record.id)}>{actionLabel}</Button></WorkflowPermission>
          {files.length ? <WorkflowPermission operation="View" area="executions" instancePermissions={record.permission}><Button type="link" size="small" className="px-0" onClick={() => setArtifactTarget({ workflowName: record.workflow_name, files })}>{t('workflowOrchestration.execution.artifacts', '产物')}</Button></WorkflowPermission> : null}
        </div>
      );
    } },
  ];

  return (
    <main className="flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-[var(--color-bg-1)] p-4">
      <Tabs
        className="shrink-0 [&_.ant-tabs-nav]:mb-3"
        activeKey={filters.mine ? 'mine' : 'all'}
        onChange={(key) => switchScope(key as 'all' | 'mine')}
        items={[
          { key: 'all', label: t('workflowOrchestration.execution.all', '全部执行') },
          { key: 'mine', label: t('workflowOrchestration.approval.mine', '待我审批') },
        ]}
      />
      <WorkflowTablePanel
        layout="grouped"
        filters={(
          <>
            <KeywordSearch
              allowClear
              className="w-60"
              placeholder={t('workflowOrchestration.workflow.searchPlaceholder', '搜索流程名称')}
              value={queryDraft}
              onChange={(event) => {
                const value = event.target.value;
                setQueryDraft(value);
                if (!value) {
                  setPagination((current) => ({ ...current, current: 1 }));
                  setFilters((current) => ({ ...current, query: undefined }));
                }
              }}
              onSearch={(value) => {
                setPagination((current) => ({ ...current, current: 1 }));
                setFilters((current) => ({ ...current, query: value.trim() || undefined }));
              }}
            />
          </>
        )}
        actions={<WorkflowPermission operation="View" area="executions"><Button aria-label={t('workflowOrchestration.execution.refresh', '刷新执行记录')} icon={<ReloadOutlined />} onClick={() => void loadExecutions()} /></WorkflowPermission>}
      >
        <CustomTable<ExecutionRecord>
          rowKey="id"
          loading={loading}
          columns={columns}
          dataSource={executions}
          className="[&_.ant-table-cell]:whitespace-nowrap"
          locale={{ emptyText: <StandardEmptyState description={t('workflowOrchestration.execution.empty', '暂无匹配的执行记录')} /> }}
          onChange={(_, tableFilters, __, extra) => {
            if (extra.action !== 'filter') return;
            setFilters((current) => ({
              ...current,
              status: tableFilters.status?.[0] as ExecutionStatus | undefined,
              triggerType: tableFilters.trigger_type?.[0] as WorkflowTriggerType | undefined,
              mode: tableFilters.mode?.[0] as ExecutionRecord['mode'] | undefined,
            }));
            setPagination((current) => ({ ...current, current: 1 }));
          }}
          pagination={{
            current: pagination.current,
            pageSize: pagination.pageSize,
            total,
            showSizeChanger: true,
            pageSizeOptions: [10, 20, 50, 100],
            onChange: (current, pageSize) => setPagination({ current, pageSize }),
          }}
        />
      </WorkflowTablePanel>
      <ExecutionArtifactDrawer
        workflowName={artifactTarget?.workflowName}
        files={artifactTarget?.files ?? []}
        open={artifactTarget !== null}
        downloadingId={downloadingArtifactId}
        onClose={() => setArtifactTarget(null)}
        onDownload={(artifact) => {
          setDownloadingArtifactId(artifact.id);
          void downloadExecutionArtifact(get, artifact).finally(() => setDownloadingArtifactId(undefined));
        }}
      />
      <ExecutionDetailDrawer
        executionId={selectedExecutionId}
        initialNodeReference={selectedExecutionId === initialExecutionId ? initialNodeReference : undefined}
        initialInstanceId={selectedExecutionId === initialExecutionId ? initialInstanceId : undefined}
        open={Boolean(selectedExecutionId)}
        onClose={() => {
          setSelectedExecutionId(undefined);
          if (initialExecutionId) router.replace(`/workflow/executions${filterQuery(filters)}`);
        }}
        onExecutionChanged={() => {
          void loadExecutions(true);
        }}
        onRerunStarted={setSelectedExecutionId}
      />
    </main>
  );
}
