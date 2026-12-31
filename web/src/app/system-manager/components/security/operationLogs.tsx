'use client';

import { useAuditLogTable } from '@/app/system-manager/hooks/useAuditLogTable';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useState, useEffect, useRef } from 'react';
import { Input, Select, Button, message, Drawer, Descriptions, Tag } from 'antd';
import { DownloadOutlined, SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import ReactDiffViewer from 'react-diff-viewer-continued';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useClientData } from '@/context/client';
import { useUserInfoContext } from '@/context/userInfo';
import { useSecurityApi } from '@/app/system-manager/api/security';
import { buildOperationLogParams } from '@/app/system-manager/utils/operationLogParams';
import {
  UNRECORDED,
  buildOperationLogDetailView,
  type OperationLogDetailView,
  type OperationOutcome,
} from '@/app/system-manager/utils/operationLogDetail';
import {
  AUDIT_LOG_DEFAULT_RANGE_MINUTES,
  countAppliedMoreFilters,
  freshAuditLogDefaultRange,
  resolveAuditLogTimeRange,
  type TimeSelectorHandle,
} from '@/app/system-manager/utils/auditLogQuery';
import CustomTable from '@/components/custom-table';
import FilterToolbar from '@/components/filter-toolbar';
import SystemManagerFillTable from '@/app/system-manager/components/system-manager-fill-table';
import TimeSelector from '@/components/time-selector';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import AuditLogMoreFilters from './auditLogMoreFilters';
import AuditLogQuickFilterCell from './auditLogQuickFilterCell';
import AuditLogStatusTooltip from './auditLogStatusTooltip';

const EMPTY_FILTERS = {
  username: '',
  app: '',
  actionType: '',
  target: '',
  outcome: '',
};

const MORE_FILTER_KEYS = ['actionType', 'outcome'] as const;

interface OperationLog {
  id: number;
  username: string;
  source_ip: string;
  app: string;
  app_name?: string;
  action_type: string;
  action_type_display: string;
  summary: string;
  domain: string;
  operation_time: string;
  created_at: string;
  target_type?: string;
  target_name?: string;
  target_id?: string;
  outcome?: string;
  failure_reason?: string;
  detail?: Record<string, any>;
}

const OperationLogs: React.FC = () => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { clientData } = useClientData();
  const { selectedGroup } = useUserInfoContext();
  const timeSelectorRef = useRef<TimeSelectorHandle>(null);
  const table = useAuditLogTable<OperationLog>(20, t);
  const { pagination, detailRecord } = table;
  const [draftFilters, setDraftFilters] = useState(EMPTY_FILTERS);
  const [appliedFilters, setAppliedFilters] = useState(EMPTY_FILTERS);
  const [draftTimeRange, setDraftTimeRange] = useState<number[]>(freshAuditLogDefaultRange);
  const [appliedTimeRange, setAppliedTimeRange] = useState<number[]>(freshAuditLogDefaultRange);
  const [timeSelectorKey, setTimeSelectorKey] = useState(0);

  const { getOperationLogs, exportOperationLogs } = useSecurityApi();

  const fetchOperationLogs = (
    page = 1,
    pageSize = pagination.pageSize,
    nextFilters = appliedFilters,
    nextTimeRange = appliedTimeRange,
  ) => table.loadPage(
    page,
    pageSize,
    () => getOperationLogs(buildOperationLogParams(nextFilters, nextTimeRange, page, pageSize)),
    (error) => {
      message.error(t('common.fetchFailed'));
      console.error('Failed to fetch operation logs:', error);
    },
  );

  useEffect(() => {
    if (!selectedGroup?.id) {
      return;
    }
    fetchOperationLogs(1, pagination.pageSize, EMPTY_FILTERS, appliedTimeRange);
  }, [selectedGroup?.id]);

  const applyQuery = (
    nextFilters = draftFilters,
    nextTimeRange = resolveAuditLogTimeRange(timeSelectorRef.current?.getValue?.(), draftTimeRange),
  ) => {
    setDraftFilters(nextFilters);
    setAppliedFilters(nextFilters);
    setDraftTimeRange(nextTimeRange);
    setAppliedTimeRange(nextTimeRange);
    fetchOperationLogs(1, pagination.pageSize, nextFilters, nextTimeRange);
  };

  const handleSearch = () => {
    applyQuery();
  };

  const handleReset = () => {
    const range = freshAuditLogDefaultRange();
    setDraftFilters(EMPTY_FILTERS);
    setAppliedFilters(EMPTY_FILTERS);
    setDraftTimeRange(range);
    setAppliedTimeRange(range);
    setTimeSelectorKey((key) => key + 1);
    fetchOperationLogs(1, pagination.pageSize, EMPTY_FILTERS, range);
  };

  const handleMoreFilterReset = () => {
    const nextFilters = {
      ...appliedFilters,
      actionType: '',
      outcome: '',
    };
    applyQuery(nextFilters, appliedTimeRange);
  };

  const handleQuickFilter = (patch: Partial<typeof EMPTY_FILTERS>) => {
    applyQuery({ ...appliedFilters, ...patch }, appliedTimeRange);
  };

  const handleTimeChange = (range: number[]) => {
    setDraftTimeRange(range);
  };

  const buildExportFilters = () => {
    const params = buildOperationLogParams(
      appliedFilters,
      appliedTimeRange,
      pagination.current,
      pagination.pageSize,
    );
    delete params.page;
    delete params.page_size;
    return params;
  };

  const handleExport = () =>
    table.exportRows(exportOperationLogs, buildExportFilters, 'operation_logs');

  const formatRecorded = (value: string) =>
    value === UNRECORDED ? t('system.security.outcomeUnrecorded') : value;

  const formatAppName = (record: { app?: string; app_name?: string }) => {
    const label = resolveAppDisplayName(
      { name: record.app, display_name: record.app_name },
      t,
    ).trim();
    return label || UNRECORDED;
  };

  const formatOutcome = (outcome: OperationOutcome) => {
    if (outcome === 'success') return t('system.security.outcomeSuccess');
    if (outcome === 'failure') return t('system.security.outcomeFailure');
    if (outcome === 'accepted') return t('system.security.outcomeAccepted');
    return t('system.security.outcomeUnrecorded');
  };

  const actionTypeLabel = (value: string) => {
    if (value === 'create') return t('common.create');
    if (value === 'update') return t('common.update');
    if (value === 'delete') return t('common.delete');
    if (value === 'execute') return t('common.execute');
    return value;
  };

  const moreFilterCount = countAppliedMoreFilters(appliedFilters, [...MORE_FILTER_KEYS]);
  const moreFilterSummaries = [
    appliedFilters.actionType
      ? { label: t('system.security.operationType'), value: actionTypeLabel(appliedFilters.actionType) }
      : null,
    appliedFilters.outcome
      ? { label: t('system.security.executionResult'), value: formatOutcome(appliedFilters.outcome as OperationOutcome) }
      : null,
  ].filter((item): item is { label: string; value: string } => Boolean(item));

  const renderChangeSection = (view: OperationLogDetailView) => {
    const { changes } = view;
    if (changes.kind === 'unrecorded') {
      return (
        <div className="rounded-md border border-dashed border-[var(--color-border-2)] p-4 text-center text-xs text-[var(--color-text-3)]">
          {t('system.security.noChangeRecorded')}
        </div>
      );
    }
    if (changes.kind === 'hidden' || changes.kind === 'none') {
      return (
        <div className="rounded-md border border-dashed border-[var(--color-border-2)] p-4 text-center text-xs text-[var(--color-text-3)]">
          {t('system.security.noChangeContent')}
        </div>
      );
    }
    let diffContent: React.ReactNode = null;
    if (changes.kind === 'create') {
      diffContent = (
        <ReactDiffViewer
          oldValue=""
          newValue={JSON.stringify(changes.after, null, 2)}
          splitView
        />
      );
    } else if (changes.kind === 'delete') {
      diffContent = (
        <ReactDiffViewer
          oldValue={JSON.stringify(changes.before, null, 2)}
          newValue=""
          splitView
        />
      );
    } else {
      const beforeObj: Record<string, unknown> = {};
      const afterObj: Record<string, unknown> = {};
      changes.fields.forEach((field) => {
        beforeObj[field.key] = field.before;
        afterObj[field.key] = field.after;
      });
      diffContent = (
        <ReactDiffViewer
          oldValue={JSON.stringify(beforeObj, null, 2)}
          newValue={JSON.stringify(afterObj, null, 2)}
          splitView
        />
      );
    }
    return (
      <div className="overflow-hidden rounded-md border border-[var(--color-border-2)] max-h-[460px] overflow-y-auto">
        {diffContent}
      </div>
    );
  };

  const columns = [
    tableColumn('operation_time', t('system.security.operationTime'), {
      width: 170,
      render: (time: string) => convertToLocalizedTime(time),
    }),
    tableColumn('username', t('system.security.operator'), {
      width: 130,
      render: (username: string) => (
        <AuditLogQuickFilterCell
          display={username}
          filterValue={username}
          label={t('system.security.quickFilter')}
          onFilter={(value) => handleQuickFilter({ username: value })}
        />
      ),
    }),
    tableColumn('source_ip', t('system.security.sourceIp'), {
      width: 130,
    }),
    tableColumn('app_name', t('system.security.appName'), {
      width: 140,
      render: (_: string, record: OperationLog) => (
        <AuditLogQuickFilterCell
          display={formatRecorded(formatAppName(record))}
          filterValue={record.app}
          label={t('system.security.quickFilter')}
          onFilter={(value) => handleQuickFilter({ app: value })}
        />
      ),
    }),
    tableColumn('action_type_display', t('system.security.operationType'), {
      width: 120,
    }),
    {
      title: t('system.security.operationObject'),
      key: 'target',
      width: 150,
      ellipsis: true,
      render: (_: unknown, record: OperationLog) => {
        const targetName = buildOperationLogDetailView(record).targetName;
        const filterValue = record.target_name || record.target_id || '';
        return (
          <AuditLogQuickFilterCell
            display={formatRecorded(targetName)}
            filterValue={targetName === UNRECORDED ? '' : filterValue}
            label={t('system.security.quickFilter')}
            onFilter={(value) => handleQuickFilter({ target: value })}
          />
        );
      },
    },
    {
      title: t('system.security.executionResult'),
      key: 'outcome',
      width: 110,
      render: (_: unknown, record: OperationLog) => {
        const detail = buildOperationLogDetailView(record);
        const colorMap: Record<OperationOutcome, string> = {
          success: 'success',
          failure: 'error',
          accepted: 'processing',
          unrecorded: 'default',
        };
        return (
          <AuditLogStatusTooltip
            enabled={detail.outcome === 'failure'}
            title={detail.failureReason || t('system.security.outcomeUnrecorded')}
          >
            <Tag color={colorMap[detail.outcome] || 'default'} className="m-0">
              {formatOutcome(detail.outcome)}
            </Tag>
          </AuditLogStatusTooltip>
        );
      },
    },
    tableColumn('summary', t('system.security.operationDetail'), {
      ellipsis: true,
    }),
    {
      title: t('common.actions'),
      key: 'detail',
      width: 80,
      fixed: 'right' as const,
      render: (_: unknown, record: OperationLog) => (
        <Button type="link" size="small" onClick={() => table.openDetail(record)}>
          {t('common.detail')}
        </Button>
      ),
    },
  ];

  const detailView = detailRecord ? buildOperationLogDetailView(detailRecord) : null;

  return (
    <div className="flex flex-col h-full w-full">
      <FilterToolbar align="between" className="w-full" contentClassName="w-full">
        <div className="flex flex-wrap items-center gap-3">
          <Input
            placeholder={t('system.security.operatorPlaceholder')}
            aria-label={t('system.security.operatorPlaceholder')}
            value={draftFilters.username}
            onChange={(e) => setDraftFilters({ ...draftFilters, username: e.target.value })}
            onPressEnter={handleSearch}
            allowClear
            className="w-48"
          />
          <Input
            placeholder={t('system.security.targetPlaceholder')}
            aria-label={t('system.security.targetPlaceholder')}
            value={draftFilters.target}
            onChange={(e) => setDraftFilters({ ...draftFilters, target: e.target.value })}
            onPressEnter={handleSearch}
            allowClear
            className="w-48"
          />
          <Select
            placeholder={t('system.security.operationModulePlaceholder')}
            value={draftFilters.app || undefined}
            onChange={(value) => setDraftFilters({ ...draftFilters, app: value || '' })}
            allowClear
            className="w-40"
            options={clientData.map((item) => ({
              label: resolveAppDisplayName(item, t),
              value: item.name,
            }))}
          />
          <TimeSelector
            key={timeSelectorKey}
            ref={timeSelectorRef}
            showTime
            clearable
            onlyTimeSelect
            onChange={handleTimeChange}
            defaultValue={{
              selectValue: AUDIT_LOG_DEFAULT_RANGE_MINUTES,
              rangePickerVaule: null
            }}
          />
          <AuditLogMoreFilters
            count={moreFilterCount}
            summaries={moreFilterSummaries}
            onConfirm={handleSearch}
            onReset={handleMoreFilterReset}
          >
            <Select
              placeholder={t('system.security.operationTypePlaceholder')}
              value={draftFilters.actionType || undefined}
              onChange={(value) => setDraftFilters({ ...draftFilters, actionType: value || '' })}
              allowClear
              className="w-full"
              options={[
                { label: t('common.create'), value: 'create' },
                { label: t('common.update'), value: 'update' },
                { label: t('common.delete'), value: 'delete' },
                { label: t('common.execute'), value: 'execute' },
              ]}
            />
            <Select
              placeholder={t('system.security.outcomePlaceholder')}
              value={draftFilters.outcome || undefined}
              onChange={(value) => setDraftFilters({ ...draftFilters, outcome: value || '' })}
              allowClear
              className="w-full"
              options={[
                { label: t('system.security.outcomeSuccess'), value: 'success' },
                { label: t('system.security.outcomeFailure'), value: 'failure' },
                { label: t('system.security.outcomeAccepted'), value: 'accepted' },
                { label: t('system.security.outcomeUnrecorded'), value: 'unrecorded' },
              ]}
            />
          </AuditLogMoreFilters>
          <Button icon={<SearchOutlined />} onClick={handleSearch}>
            {t('common.search')}
          </Button>
          <Button icon={<ReloadOutlined />} onClick={handleReset}>
            {t('common.reset')}
          </Button>
        </div>
        <Button icon={<DownloadOutlined />} loading={table.exporting} onClick={handleExport}>
          {t('common.export')}
        </Button>
      </FilterToolbar>

      <SystemManagerFillTable>
        <CustomTable
          columns={columns}
          dataSource={table.rows}
          loading={table.loading}
          rowKey="id"
          rowSelection={table.rowSelection}
          pagination={{
            ...pagination,
            onChange: (page: number, pageSize?: number) => {
              const nextPageSize = pageSize || pagination.pageSize;
              table.setPage(page, nextPageSize);
              fetchOperationLogs(page, nextPageSize);
            },
          }}
          scroll={{ x: 1300 }}
        />
      </SystemManagerFillTable>

      <Drawer
        title={t('common.detail')}
        width={720}
        open={detailRecord !== null}
        onClose={table.closeDetail}
        destroyOnHidden
      >
        {detailRecord && detailView && (
          <div className="flex flex-col gap-4">
            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.basicInfo')}
              </div>
              <Descriptions column={1} bordered size="small">
                <Descriptions.Item label={t('system.security.operator')}>
                  {formatRecorded(detailView.operator)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.operationTime')}>
                  {detailRecord.operation_time
                    ? convertToLocalizedTime(detailRecord.operation_time)
                    : t('system.security.outcomeUnrecorded')}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.appName')}>
                  {formatRecorded(formatAppName(detailRecord))}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.sourceIp')}>
                  {formatRecorded(detailView.sourceIp)}
                </Descriptions.Item>
              </Descriptions>
            </div>

            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.operationObject')}
              </div>
              <Descriptions column={1} bordered size="small">
                <Descriptions.Item label={t('system.security.targetType')}>
                  {formatRecorded(detailView.targetType)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.targetName')}>
                  {formatRecorded(detailView.targetName)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.targetId')}>
                  {formatRecorded(detailView.targetId)}
                </Descriptions.Item>
              </Descriptions>
            </div>

            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.executionResult')}
              </div>
              <Descriptions column={1} bordered size="small">
                <Descriptions.Item label={t('system.security.executionResult')}>
                  {formatOutcome(detailView.outcome)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.failureReason')}>
                  {detailView.outcome === 'failure'
                    ? (detailView.failureReason || t('system.security.outcomeUnrecorded'))
                    : '-'}
                </Descriptions.Item>
              </Descriptions>
              {detailView.showAcceptedHint && (
                <div className="mt-2.5 rounded border border-blue-200 bg-blue-50/50 dark:border-blue-900/50 dark:bg-blue-950/20 px-3 py-1.5 text-xs text-blue-600 dark:text-blue-400">
                  {t('system.security.outcomeAcceptedHint')}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.beforeAfter')}
              </div>
              {renderChangeSection(detailView)}
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
};

export default OperationLogs;
