'use client';

import { useAuditLogTable } from '@/app/system-manager/hooks/useAuditLogTable';
import { recordColumn } from '@/components/custom-table/tableColumn';
import React, { useEffect, useRef, useState } from 'react';
import { Button, Descriptions, Drawer, Input, Select, Tag, Typography, message } from 'antd';
import { DownloadOutlined, SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import type { ColumnsType } from 'antd/es/table';
import CustomTable from '@/components/custom-table';
import FilterToolbar from '@/components/filter-toolbar';
import SystemManagerFillTable from '@/app/system-manager/components/system-manager-fill-table';
import HttpMethodBadge from '@/components/http-method-badge';
import TimeSelector from '@/components/time-selector';
import { useSecurityApi } from '@/app/system-manager/api/security';
import {
  formatOpenApiCallResult,
  formatOpenApiCallTokenKind,
  formatOpenApiCallTokenSystemId,
  openApiCallErrorCode,
  openApiCallResultPositive,
  type OpenApiCallLogRow,
} from '@/app/system-manager/utils/openapiCallLogs';
import {
  AUDIT_LOG_DEFAULT_RANGE_MINUTES,
  countAppliedMoreFilters,
  freshAuditLogDefaultRange,
  resolveAuditLogTimeRange,
  type TimeSelectorHandle,
} from '@/app/system-manager/utils/auditLogQuery';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useTranslation } from '@/utils/i18n';
import AuditLogMoreFilters from './auditLogMoreFilters';
import AuditLogQuickFilterCell from './auditLogQuickFilterCell';
import AuditLogStatusTooltip from './auditLogStatusTooltip';

const TOKEN_KIND_OPTIONS = [
  { value: 'api_token', labelKey: 'system.security.credentialApiToken' },
  { value: 'system_token', labelKey: 'system.security.credentialSystemToken' },
];

const API_KIND_OPTIONS = [
  { value: 'internal', labelKey: 'system.security.apiKindInternal' },
  { value: 'external', labelKey: 'system.security.apiKindExternal' },
];

const OUTCOME_OPTIONS = [
  { value: 'success', labelKey: 'system.security.loginStatusSuccess' },
  { value: 'failure', labelKey: 'system.security.loginStatusFailed' },
];

const EMPTY_FILTERS = {
  username: '',
  path: '',
  token_name: '',
  source_ip: '',
  http_status: '',
  credential_type: undefined as string | undefined,
  api_kind: undefined as string | undefined,
  outcome: undefined as string | undefined,
};

const MORE_FILTER_KEYS = ['token_name', 'source_ip', 'http_status', 'credential_type', 'api_kind'] as const;

const OpenApiCallLogs: React.FC = () => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getOpenApiCallLogs, exportOpenApiCallLogs } = useSecurityApi();
  const timeSelectorRef = useRef<TimeSelectorHandle>(null);
  const table = useAuditLogTable<OpenApiCallLogRow>(10, t);
  const { pagination, detailRecord } = table;
  const [draftFilters, setDraftFilters] = useState(EMPTY_FILTERS);
  const [appliedFilters, setAppliedFilters] = useState(EMPTY_FILTERS);
  const [draftTimeRange, setDraftTimeRange] = useState<number[]>(freshAuditLogDefaultRange);
  const [appliedTimeRange, setAppliedTimeRange] = useState<number[]>(freshAuditLogDefaultRange);
  const [timeSelectorKey, setTimeSelectorKey] = useState(0);

  const apiKindLabel = (value?: string) => {
    const option = API_KIND_OPTIONS.find((item) => item.value === value);
    return option ? t(option.labelKey) : '--';
  };

  const resultLabels = {
    success: t('system.security.loginStatusSuccess'),
    authPassed: t('system.security.apiCallResultAuthPassed'),
    authDenied: t('system.security.apiCallResultAuthDenied'),
    failure: t('system.security.loginStatusFailed'),
  };

  const tokenKindLabels = {
    apiToken: t('system.security.credentialApiToken'),
    systemToken: t('system.security.credentialSystemToken'),
  };

  const buildParams = (
    page = 1,
    pageSize = pagination.pageSize,
    nextFilters = appliedFilters,
    nextRange = appliedTimeRange,
  ) => {
    const params: Record<string, string | number> = {
      page,
      page_size: pageSize,
    };
    (Object.keys(nextFilters) as Array<keyof typeof nextFilters>).forEach((key) => {
      const value = nextFilters[key];
      if (value) {
        params[key] = value;
      }
    });
    if (nextRange?.length === 2) {
      params.created_at_start = dayjs(nextRange[0]).format('YYYY-MM-DD HH:mm:ss');
      params.created_at_end = dayjs(nextRange[1]).format('YYYY-MM-DD HH:mm:ss');
    }
    return params;
  };

  const fetchLogs = (
    page = 1,
    pageSize = pagination.pageSize,
    next?: { filters?: typeof EMPTY_FILTERS; timeRange?: number[] },
  ) => {
    const nextFilters = next?.filters ?? appliedFilters;
    const nextRange = next?.timeRange ?? appliedTimeRange;
    return table.loadPage(
      page,
      pageSize,
      () => getOpenApiCallLogs(buildParams(page, pageSize, nextFilters, nextRange)),
      (error) => {
        console.error('Failed to fetch openapi call logs:', error);
        message.error(t('common.fetchFailed'));
      },
    );
  };

  useEffect(() => {
    fetchLogs();
  }, []);

  const applyQuery = (
    nextFilters = draftFilters,
    nextTimeRange = resolveAuditLogTimeRange(timeSelectorRef.current?.getValue?.(), draftTimeRange),
  ) => {
    setDraftFilters(nextFilters);
    setAppliedFilters(nextFilters);
    setDraftTimeRange(nextTimeRange);
    setAppliedTimeRange(nextTimeRange);
    fetchLogs(1, pagination.pageSize, { filters: nextFilters, timeRange: nextTimeRange });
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
    fetchLogs(1, pagination.pageSize, { filters: EMPTY_FILTERS, timeRange: range });
  };

  const handleMoreFilterReset = () => {
    applyQuery({
      ...appliedFilters,
      token_name: '',
      source_ip: '',
      http_status: '',
      credential_type: undefined,
      api_kind: undefined,
    }, appliedTimeRange);
  };

  const handleQuickFilter = (patch: Partial<typeof EMPTY_FILTERS>) => {
    applyQuery({ ...appliedFilters, ...patch }, appliedTimeRange);
  };

  const handleExport = () =>
    table.exportRows(exportOpenApiCallLogs, buildParams, 'openapi_call_logs');

  const moreFilterCount = countAppliedMoreFilters(appliedFilters, [...MORE_FILTER_KEYS]);
  const moreFilterSummaries = [
    appliedFilters.token_name
      ? { label: t('system.security.secretName'), value: appliedFilters.token_name }
      : null,
    appliedFilters.source_ip
      ? { label: t('system.security.sourceIp'), value: appliedFilters.source_ip }
      : null,
    appliedFilters.http_status
      ? { label: t('system.security.httpStatus'), value: appliedFilters.http_status }
      : null,
    appliedFilters.credential_type
      ? {
        label: t('system.security.tokenKind'),
        value: t(TOKEN_KIND_OPTIONS.find((item) => item.value === appliedFilters.credential_type)?.labelKey || ''),
      }
      : null,
    appliedFilters.api_kind
      ? { label: t('system.security.apiKind'), value: apiKindLabel(appliedFilters.api_kind) }
      : null,
  ].filter((item): item is { label: string; value: string } => Boolean(item));

  const columns: ColumnsType<OpenApiCallLogRow> = [
    recordColumn('created_at', t('system.security.operationTime'), {
      width: 180,
      render: (text: string) => convertToLocalizedTime(text),
    }),
    recordColumn('username', t('system.security.callAccount'), {
      width: 140,
      render: (text: string) => (
        <AuditLogQuickFilterCell
          display={text || ''}
          filterValue={text}
          label={t('system.security.quickFilter')}
          onFilter={(value) => handleQuickFilter({ username: value })}
        />
      ),
    }),
    recordColumn('source_ip', t('system.security.sourceIp'), {
      width: 108,
      render: (text: string) => (
        <AuditLogQuickFilterCell
          display={text || '--'}
          filterValue={text}
          label={t('system.security.quickFilter')}
          onFilter={(value) => handleQuickFilter({ source_ip: value })}
        />
      ),
    }),
    recordColumn('method', t('system.security.apiCallMethod'), {
      width: 88,
      render: (method: string) => (method ? <HttpMethodBadge method={method} /> : '--'),
    }),
    recordColumn('path', t('system.security.apiCallRequest'), {
      width: 520,
      ellipsis: true,
      render: (path: string) =>
        path ? (
          <AuditLogQuickFilterCell
            display={(
              <Typography.Text
                className="max-w-full"
                copyable
                onClick={(event) => event.stopPropagation()}
              >
                {path}
              </Typography.Text>
            )}
            filterValue={path}
            label={t('system.security.quickFilter')}
            onFilter={(value) => handleQuickFilter({ path: value })}
          />
        ) : (
          '--'
        ),
    }),
    {
      title: t('system.security.apiCallResult'),
      key: 'result',
      width: 120,
      render: (_: unknown, record: OpenApiCallLogRow) => {
        const failed = record.call_result === 'failure' || record.call_result === 'auth_denied';
        const reason = [
          record.http_status == null ? null : `${t('system.security.httpStatus')}: ${record.http_status}`,
          openApiCallErrorCode(record) ? `${t('system.security.errorCode')}: ${openApiCallErrorCode(record)}` : null,
        ].filter(Boolean).join(' / ') || t('system.security.outcomeUnrecorded');
        return (
          <AuditLogStatusTooltip enabled={failed} title={reason}>
            <Tag className="m-0" color={openApiCallResultPositive(record) ? 'green' : 'red'}>
              {formatOpenApiCallResult(record, resultLabels)}
            </Tag>
          </AuditLogStatusTooltip>
        );
      },
    },
    recordColumn('http_status', t('system.security.httpStatus'), {
      width: 120,
      render: (status?: number) =>
        status == null ? (
          '--'
        ) : (
          <span className="font-mono text-xs">{status}</span>
        ),
    }),
    {
      title: t('system.security.errorCode'),
      key: 'error_code',
      width: 160,
      render: (_: unknown, record: OpenApiCallLogRow) => {
        const code = openApiCallErrorCode(record);
        return code ? <span className="font-mono text-xs">{code}</span> : '';
      },
    },
    {
      title: t('common.actions'),
      key: 'detail',
      width: 100,
      fixed: 'right',
      render: (_: unknown, record: OpenApiCallLogRow) => (
        <Button type="link" size="small" onClick={() => table.openDetail(record)}>
          {t('common.detail')}
        </Button>
      ),
    },
  ];

  return (
    <div className="flex flex-col h-full w-full">
      <FilterToolbar align="between" className="w-full" contentClassName="w-full">
        <div className="flex flex-wrap items-center gap-3">
          <Input
            placeholder={t('system.security.callAccount')}
            aria-label={t('system.security.callAccount')}
            className="w-40"
            allowClear
            value={draftFilters.username}
            onChange={(e) => setDraftFilters({ ...draftFilters, username: e.target.value })}
            onPressEnter={handleSearch}
          />
          <Input
            placeholder={t('system.security.apiCallRequest')}
            aria-label={t('system.security.apiCallRequest')}
            className="w-48"
            allowClear
            value={draftFilters.path}
            onChange={(e) => setDraftFilters({ ...draftFilters, path: e.target.value })}
            onPressEnter={handleSearch}
          />
          <Select
            placeholder={t('system.security.apiCallResult')}
            className="w-32"
            allowClear
            value={draftFilters.outcome}
            onChange={(value) => setDraftFilters({ ...draftFilters, outcome: value })}
            options={OUTCOME_OPTIONS.map((item) => ({
              value: item.value,
              label: t(item.labelKey),
            }))}
          />
          <TimeSelector
            key={timeSelectorKey}
            ref={timeSelectorRef}
            showTime
            clearable
            onlyTimeSelect
            onChange={setDraftTimeRange}
            defaultValue={{
              selectValue: AUDIT_LOG_DEFAULT_RANGE_MINUTES,
              rangePickerVaule: null,
            }}
          />
          <AuditLogMoreFilters
            count={moreFilterCount}
            summaries={moreFilterSummaries}
            onConfirm={handleSearch}
            onReset={handleMoreFilterReset}
          >
            <Input
              placeholder={t('system.security.secretName')}
              aria-label={t('system.security.secretName')}
              allowClear
              value={draftFilters.token_name}
              onChange={(e) => setDraftFilters({ ...draftFilters, token_name: e.target.value })}
            />
            <Input
              placeholder={t('system.security.sourceIp')}
              aria-label={t('system.security.sourceIp')}
              allowClear
              value={draftFilters.source_ip}
              onChange={(e) => setDraftFilters({ ...draftFilters, source_ip: e.target.value })}
            />
            <Input
              placeholder={t('system.security.httpStatus')}
              aria-label={t('system.security.httpStatus')}
              allowClear
              value={draftFilters.http_status}
              onChange={(e) => setDraftFilters({ ...draftFilters, http_status: e.target.value })}
            />
            <Select
              placeholder={t('system.security.tokenKind')}
              className="w-full"
              allowClear
              value={draftFilters.credential_type}
              onChange={(value) => setDraftFilters({ ...draftFilters, credential_type: value })}
              options={TOKEN_KIND_OPTIONS.map((item) => ({
                value: item.value,
                label: t(item.labelKey),
              }))}
            />
            <Select
              placeholder={t('system.security.apiKind')}
              className="w-full"
              allowClear
              value={draftFilters.api_kind}
              onChange={(value) => setDraftFilters({ ...draftFilters, api_kind: value })}
              options={API_KIND_OPTIONS.map((item) => ({
                value: item.value,
                label: t(item.labelKey),
              }))}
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
          scroll={{ x: 'max-content' }}
          pagination={{
            ...pagination,
            onChange: fetchLogs,
            onShowSizeChange: fetchLogs,
          }}
        />
      </SystemManagerFillTable>
      <Drawer
        title={t('common.detail')}
        width={600}
        open={detailRecord !== null}
        onClose={table.closeDetail}
        destroyOnHidden
      >
        {detailRecord && (
          <div className="flex flex-col gap-4">
            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.apiCallDetailInfo')}
              </div>
              <Descriptions
                column={1}
                bordered
                size="small"
              >
                <Descriptions.Item label={t('system.security.operationTime')}>
                  {detailRecord.created_at ? convertToLocalizedTime(detailRecord.created_at) : '--'}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.apiCallMethod')}>
                  {detailRecord.method ? (
                    <HttpMethodBadge method={detailRecord.method} />
                  ) : (
                    '--'
                  )}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.apiCallRequest')}>
                  {detailRecord.path ? (
                    <Typography.Text copyable>{detailRecord.path}</Typography.Text>
                  ) : (
                    '--'
                  )}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.apiKind')}>
                  {apiKindLabel(detailRecord.api_kind)}
                </Descriptions.Item>
              </Descriptions>
            </div>

            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.apiCallDetailIdentity')}
              </div>
              <Descriptions
                column={1}
                bordered
                size="small"
              >
                <Descriptions.Item label={t('system.security.callAccount')}>
                  {detailRecord.username || ''}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.secretName')}>
                  {detailRecord.token_name || '--'}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.tokenKind')}>
                  {formatOpenApiCallTokenKind(detailRecord, tokenKindLabels)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.systemIdPrefix')}>
                  {formatOpenApiCallTokenSystemId(detailRecord) || '--'}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.teamName')}>
                  {detailRecord.team_name || '--'}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.sourceIp')}>
                  {detailRecord.source_ip || '--'}
                </Descriptions.Item>
              </Descriptions>
            </div>

            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.apiCallDetailResult')}
              </div>
              <Descriptions
                column={1}
                bordered
                size="small"
              >
                <Descriptions.Item label={t('system.security.apiCallResult')}>
                  {formatOpenApiCallResult(detailRecord, resultLabels)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.httpStatus')}>
                  {detailRecord.http_status == null ? '--' : detailRecord.http_status}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.errorCode')}>
                  {openApiCallErrorCode(detailRecord) ? (
                    <Typography.Text copyable>{openApiCallErrorCode(detailRecord)}</Typography.Text>
                  ) : (
                    ''
                  )}
                </Descriptions.Item>
              </Descriptions>
            </div>

            {detailRecord.call_result === 'auth_passed' ? (
              <div className="rounded border border-blue-200 bg-blue-50/50 dark:border-blue-900/50 dark:bg-blue-950/20 px-3.5 py-2 text-xs text-blue-600 dark:text-blue-400">
                {t('system.security.apiCallResultAuthPassedHint')}
              </div>
            ) : null}
          </div>
        )}
      </Drawer>
    </div>
  );
};

export default OpenApiCallLogs;
