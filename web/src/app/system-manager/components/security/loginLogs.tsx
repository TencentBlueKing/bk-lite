'use client';

import { useAuditLogTable } from '@/app/system-manager/hooks/useAuditLogTable';
import { recordColumn } from '@/components/custom-table/tableColumn';
import React, { useState, useEffect, useRef } from 'react';
import { message, Select, Button, Tag, Input, Drawer, Descriptions } from 'antd';
import { SearchOutlined, DownloadOutlined, ReloadOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useUserInfoContext } from '@/context/userInfo';
import CustomTable from '@/components/custom-table';
import FilterToolbar from '@/components/filter-toolbar';
import SystemManagerFillTable from '@/app/system-manager/components/system-manager-fill-table';
import TimeSelector from '@/components/time-selector';
import { useSecurityApi } from '@/app/system-manager/api/security';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import {
  AUDIT_LOG_DEFAULT_RANGE_MINUTES,
  freshAuditLogDefaultRange,
  resolveAuditLogTimeRange,
  type TimeSelectorHandle,
} from '@/app/system-manager/utils/auditLogQuery';
import AuditLogQuickFilterCell from './auditLogQuickFilterCell';
import AuditLogStatusTooltip from './auditLogStatusTooltip';

const EMPTY_FILTERS: {
  status?: 'success' | 'failed';
  username?: string;
  source_ip?: string;
} = {};

interface UserLoginLog {
  id: number;
  username: string;
  login_time?: string;
  created_at?: string;
  login_method?: string;
  login_method_display?: string;
  used_otp?: boolean;
  os_info?: string;
  browser_info?: string;
  client_display?: string;
  source_ip?: string;
  status: string;
  status_display?: string;
  failure_reason?: string;
}

const UserLoginLogs: React.FC = () => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { selectedGroup } = useUserInfoContext();
  const { getUserLoginLogs, exportUserLoginLogs } = useSecurityApi();
  const timeSelectorRef = useRef<TimeSelectorHandle>(null);
  const table = useAuditLogTable<UserLoginLog>(10, t);
  const { pagination, detailRecord } = table;
  const [draftFilters, setDraftFilters] = useState(EMPTY_FILTERS);
  const [appliedFilters, setAppliedFilters] = useState(EMPTY_FILTERS);
  const [draftTimeRange, setDraftTimeRange] = useState<number[]>(freshAuditLogDefaultRange);
  const [appliedTimeRange, setAppliedTimeRange] = useState<number[]>(freshAuditLogDefaultRange);
  const [timeSelectorKey, setTimeSelectorKey] = useState(0);

  useEffect(() => {
    if (!selectedGroup?.id) {
      return;
    }
    fetchLogs(1, pagination.pageSize, EMPTY_FILTERS, appliedTimeRange);
  }, [selectedGroup?.id]);

  const unrecorded = t('system.security.outcomeUnrecorded');

  const formatRecorded = (value?: string) => value || unrecorded;

  const buildLoginFilters = (
    nextFilters = appliedFilters,
    nextTimeRange = appliedTimeRange,
  ) => {
    const params: Record<string, string> = {};
    if (nextFilters.status) {
      params.status = nextFilters.status;
    }
    if (nextFilters.username) {
      params.username = nextFilters.username;
    }
    if (nextFilters.source_ip) {
      params.source_ip = nextFilters.source_ip;
    }
    if (nextTimeRange && nextTimeRange.length === 2) {
      params.login_time_start = dayjs(nextTimeRange[0]).format('YYYY-MM-DD HH:mm:ss');
      params.login_time_end = dayjs(nextTimeRange[1]).format('YYYY-MM-DD HH:mm:ss');
    }
    return params;
  };

  const fetchLogs = (
    page = 1,
    pageSize = 10,
    nextFilters = appliedFilters,
    nextTimeRange = appliedTimeRange,
  ) => table.loadPage(
    page,
    pageSize,
    () => getUserLoginLogs({ page, page_size: pageSize, ...buildLoginFilters(nextFilters, nextTimeRange) }),
    (error) => {
      console.error('Failed to fetch user logs:', error);
      message.error(t('common.fetchFailed'));
    },
  );

  const applyQuery = (
    nextFilters = draftFilters,
    nextTimeRange = resolveAuditLogTimeRange(timeSelectorRef.current?.getValue?.(), draftTimeRange),
  ) => {
    setDraftFilters(nextFilters);
    setAppliedFilters(nextFilters);
    setDraftTimeRange(nextTimeRange);
    setAppliedTimeRange(nextTimeRange);
    fetchLogs(1, pagination.pageSize, nextFilters, nextTimeRange);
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
    fetchLogs(1, pagination.pageSize, EMPTY_FILTERS, range);
  };

  const handleQuickFilter = (patch: Partial<typeof EMPTY_FILTERS>) => {
    applyQuery({ ...appliedFilters, ...patch }, appliedTimeRange);
  };

  const handleTimeChange = (range: number[]) => {
    setDraftTimeRange(range);
  };

  const handleTableChange = (page: number, pageSize: number) => {
    fetchLogs(page, pageSize);
  };

  const handleExport = () =>
    table.exportRows(exportUserLoginLogs, buildLoginFilters, 'login_logs');

  const columns: ColumnsType<UserLoginLog> = [
    recordColumn('login_time', t('system.security.loginTime'), {
      width: 170,
      render: (text: string) => convertToLocalizedTime(text)
    }),
    recordColumn('username', t('system.security.loginAccount'), {
      width: 140,
      render: (username: string) => (
        <AuditLogQuickFilterCell
          display={username}
          filterValue={username}
          label={t('system.security.quickFilter')}
          onFilter={(value) => handleQuickFilter({ username: value })}
        />
      ),
    }),
    {
      title: t('system.security.loginMethod'),
      dataIndex: 'login_method_display',
      key: 'login_method',
      width: 130,
      render: (text: string) => formatRecorded(text)
    },
    {
      title: t('system.security.client'),
      dataIndex: 'client_display',
      key: 'client',
      width: 220,
      ellipsis: true,
      render: (text: string, record) =>
        formatRecorded(
          text || [record.os_info, record.browser_info].filter(Boolean).join(' ')
        )
    },
    recordColumn('source_ip', t('system.security.loginHost'), {
      width: 140,
      render: (sourceIp: string) => (
        <AuditLogQuickFilterCell
          display={sourceIp}
          filterValue={sourceIp}
          label={t('system.security.quickFilter')}
          onFilter={(value) => handleQuickFilter({ source_ip: value })}
        />
      ),
    }),
    recordColumn('status', t('system.security.loginStatus'), {
      width: 110,
      render: (status: string, record) => (
        <AuditLogStatusTooltip
          enabled={status === 'failed'}
          title={record.failure_reason || unrecorded}
        >
          <Tag color={status === 'success' ? 'green' : 'red'} className="m-0">
            {record.status_display}
          </Tag>
        </AuditLogStatusTooltip>
      ),
    }),
    {
      title: t('common.detail'),
      key: 'detail',
      width: 80,
      fixed: 'right' as const,
      render: (_: unknown, record) => (
        <Button type="link" size="small" onClick={() => table.openDetail(record)}>
          {t('common.detail')}
        </Button>
      )
    }
  ];

  return (
    <div className="flex flex-col h-full w-full">
      <FilterToolbar align="between" className="w-full" contentClassName="w-full">
        <div className="flex flex-wrap items-center gap-3">
          <Input
            placeholder={t('system.security.loginAccountPlaceholder')}
            aria-label={t('system.security.loginAccountPlaceholder')}
            className="w-48"
            allowClear
            value={draftFilters.username}
            onChange={(e) => setDraftFilters({ ...draftFilters, username: e.target.value })}
            onPressEnter={handleSearch}
          />
          <Input
            placeholder={t('system.security.sourceIpPlaceholder')}
            aria-label={t('system.security.sourceIpPlaceholder')}
            className="w-48"
            allowClear
            value={draftFilters.source_ip}
            onChange={(e) => setDraftFilters({ ...draftFilters, source_ip: e.target.value })}
            onPressEnter={handleSearch}
          />
          <Select
            placeholder={t('system.security.loginStatus')}
            className="w-36"
            allowClear
            value={draftFilters.status}
            onChange={(value) => setDraftFilters({ ...draftFilters, status: value })}
            options={[
              { label: t('system.security.loginStatusSuccess'), value: 'success' },
              { label: t('system.security.loginStatusFailed'), value: 'failed' }
            ]}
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
          scroll={{ x: 1000 }}
          pagination={{
            ...pagination,
            onChange: handleTableChange,
            onShowSizeChange: handleTableChange
          }}
        />
      </SystemManagerFillTable>

      <Drawer
        title={t('common.detail')}
        width={560}
        open={detailRecord !== null}
        onClose={table.closeDetail}
        destroyOnHidden
      >
        {detailRecord && (
          <div className="flex flex-col gap-4">
            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.loginStatus')}
              </div>
              <Descriptions column={1} bordered size="small">
                <Descriptions.Item label={t('system.security.loginStatus')}>
                  <Tag color={detailRecord.status === 'success' ? 'green' : 'red'} className="m-0">
                    {formatRecorded(detailRecord.status_display)}
                  </Tag>
                </Descriptions.Item>
                {detailRecord.status === 'failed' && (
                  <Descriptions.Item label={t('system.security.failureReason')}>
                    <span className="text-red-500 font-medium">
                      {formatRecorded(detailRecord.failure_reason)}
                    </span>
                  </Descriptions.Item>
                )}
              </Descriptions>
            </div>

            <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
              <div className="flex items-center gap-2 mb-2.5 font-medium text-[var(--color-text-1)] text-sm">
                <span className="w-1 h-3.5 bg-[var(--color-primary)] rounded-full inline-block" />
                {t('system.security.basicInfo')}
              </div>
              <Descriptions column={1} bordered size="small">
                <Descriptions.Item label={t('system.security.loginTime')}>
                  {detailRecord.login_time
                    ? convertToLocalizedTime(detailRecord.login_time)
                    : unrecorded}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.loginAccount')}>
                  {formatRecorded(detailRecord.username)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.loginMethod')}>
                  {formatRecorded(detailRecord.login_method_display)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.loginHost')}>
                  {formatRecorded(detailRecord.source_ip)}
                </Descriptions.Item>
                <Descriptions.Item label={t('system.security.client')}>
                  {formatRecorded(
                    detailRecord.client_display
                    || [detailRecord.os_info, detailRecord.browser_info].filter(Boolean).join(' ')
                  )}
                </Descriptions.Item>
              </Descriptions>
            </div>
          </div>
        )}
      </Drawer>

    </div>
  );
};

export default UserLoginLogs;
