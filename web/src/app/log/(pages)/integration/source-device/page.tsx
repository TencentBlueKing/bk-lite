'use client';

import React, { useEffect, useState } from 'react';
import { Alert, Button, Tag } from 'antd';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import useLogApi from '@/app/log/api/integration';
import CustomTable from '@/components/custom-table';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import SearchActionBar from '@/components/search-action-bar';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { ColumnItem } from '@/types';
import { SyslogSourceDeviceRow } from '@/app/log/types/syslogSourceDevice';
import { buildSourceDeviceSearchUrl } from './sourceDeviceSearch';

interface SourceDeviceQuery {
  keyword: string;
  status?: 'active' | 'silent';
}

const EMPTY_QUERY: SourceDeviceQuery = {
  keyword: ''
};

const SourceDevice = () => {
  const { t } = useTranslation();
  const { isLoading } = useApiClient();
  const { getSyslogSourceDevices } = useLogApi();
  const { convertToLocalizedTime } = useLocalizedTime();
  const [keywordDraft, setKeywordDraft] = useState('');
  const [applied, setApplied] = useState<SourceDeviceQuery>(EMPTY_QUERY);
  const [tableData, setTableData] = useState<SyslogSourceDeviceRow[]>([]);
  const [tableLoading, setTableLoading] = useState(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [pagination, setPagination] = useState({
    current: 1,
    total: 0,
    pageSize: 20
  });

  useEffect(() => {
    if (isLoading) return;
    let cancelled = false;
    const load = async () => {
      setTableLoading(true);
      setListLoadError(false);
      try {
        const data = await getSyslogSourceDevices({
          page: pagination.current,
          page_size: pagination.pageSize,
          ...(applied.keyword ? { keyword: applied.keyword } : {}),
          ...(applied.status ? { status: applied.status } : {})
        });
        if (cancelled) return;
        setTableData(data?.items || []);
        setListLoadError(false);
        setPagination((prev) => ({ ...prev, total: data?.count || 0 }));
      } catch {
        if (!cancelled) setListLoadError(true);
      } finally {
        if (!cancelled) setTableLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [applied, isLoading, pagination.current, pagination.pageSize, reloadKey]);

  const resetPage = () => {
    setPagination((prev) => ({ ...prev, current: 1 }));
  };

  const applyKeyword = (value: string) => {
    const keyword = value.trim();
    setKeywordDraft(value);
    setApplied((prev) => ({ ...prev, keyword }));
    resetPage();
  };

  const applyStatus = (status?: SourceDeviceQuery['status']) => {
    setApplied((prev) => ({ ...prev, status }));
    resetPage();
  };

  const renderStatus = (status: SyslogSourceDeviceRow['status']) => (
    <Tag className="m-0" color={status === 'active' ? 'success' : 'default'}>
      {t(
        status === 'active'
          ? 'log.sourceDevice.active'
          : 'log.sourceDevice.silent'
      )}
    </Tag>
  );

  const columns: ColumnItem[] = [
    {
      title: t('log.sourceDevice.receiveType'),
      dataIndex: 'receive_type',
      key: 'receive_type',
      render: () => t('log.sourceDevice.syslog')
    },
    {
      title: t('log.sourceDevice.cloudRegion'),
      dataIndex: 'cloud_region_id',
      key: 'cloud_region_id',
      render: (_, record: SyslogSourceDeviceRow) => (
        <EllipsisWithTooltip
          className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
          text={record.cloud_region_name || record.cloud_region_id}
        />
      )
    },
    {
      title: t('log.sourceDevice.sourceIp'),
      dataIndex: 'source_ip',
      key: 'source_ip',
      render: (value: string) => (
        <EllipsisWithTooltip
          className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
          text={value}
        />
      )
    },
    {
      title: t('log.sourceDevice.hostname'),
      dataIndex: 'hostname',
      key: 'hostname',
      render: (value: string) => (
        <EllipsisWithTooltip
          className="w-full overflow-hidden text-ellipsis whitespace-nowrap"
          text={value}
        />
      )
    },
    {
      title: t('log.sourceDevice.firstSeen'),
      dataIndex: 'first_seen',
      key: 'first_seen',
      render: (value: string) =>
        convertToLocalizedTime(value, 'YYYY-MM-DD HH:mm:ss')
    },
    {
      title: t('log.sourceDevice.lastSeen'),
      dataIndex: 'last_seen',
      key: 'last_seen',
      render: (value: string) =>
        convertToLocalizedTime(value, 'YYYY-MM-DD HH:mm:ss')
    },
    {
      title: t('log.sourceDevice.status'),
      dataIndex: 'status',
      key: 'status',
      filters: [
        { text: renderStatus('active'), value: 'active' },
        { text: renderStatus('silent'), value: 'silent' }
      ],
      filterMultiple: false,
      filteredValue: applied.status ? [applied.status] : null,
      render: renderStatus
    }
  ];

  return (
    <div className="h-full min-w-0 w-full bg-[var(--color-bg)] p-5">
      <SearchActionBar
        searchProps={{
          allowClear: true,
          placeholder: t('log.sourceDevice.searchPlaceholder'),
          value: keywordDraft,
          onChange: (event) => {
            const value = event.target.value;
            setKeywordDraft(value);
            if (!value) applyKeyword('');
          },
          onSearch: applyKeyword
        }}
      />
      {listLoadError ? (
        <Alert
          className="mb-3"
          type="error"
          showIcon
          message={t('common.loadListFailed')}
          action={(
            <Button size="small" onClick={() => setReloadKey((value) => value + 1)}>
              {t('common.retry')}
            </Button>
          )}
        />
      ) : null}
      {listLoadError && !tableData.length ? null : (
      <CustomTable
        rowKey={(record: SyslogSourceDeviceRow) =>
          `${record.cloud_region_id}\u0000${record.source_ip}\u0000${record.hostname}`
        }
        columns={columns}
        dataSource={tableData}
        loading={tableLoading}
        scroll={{ y: 'calc(100vh - 301px)', x: 'max-content' }}
        pagination={{
          ...pagination,
          showSizeChanger: true,
          pageSizeOptions: ['10', '20', '50', '100']
        }}
        onChange={(pager, tableFilters, _sorter, extra) => {
          if (extra?.action === 'filter') {
            const value = tableFilters?.status?.[0];
            applyStatus(
              value === 'active' || value === 'silent' ? value : undefined
            );
            return;
          }
          setPagination((prev) => ({
            ...prev,
            current: pager.current || 1,
            pageSize: pager.pageSize || prev.pageSize
          }));
        }}
        onRow={(record: SyslogSourceDeviceRow) => ({
          onClick: () => {
            window.open(
              buildSourceDeviceSearchUrl(record),
              '_blank',
              'noopener,noreferrer'
            );
          }
        })}
        rowClassName="cursor-pointer"
      />
      )}
    </div>
  );
};

export default SourceDevice;
