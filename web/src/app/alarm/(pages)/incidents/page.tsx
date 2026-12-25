'use client';
import './register-incidents-pilot';
import React, { useState, useEffect } from 'react';
import AlarmStatusText from '@/app/alarm/components/alarm-status-text';
import EventLevelTag from '@/app/alarm/components/event-level-tag';
import LevelIcon from '@/app/alarm/components/levelIcon';
import AlarmFilters from '@/app/alarm/components/alarm-filters';
import ResizableSidebar from '@/components/resizable-sidebar';
import CustomTable from '@/components/custom-table';
import alertStyle from './index.module.scss';
import TimeSelector from '@/components/time-selector';
import UserAvatar from '@/components/user-avatar';
import type { ColumnsType } from 'antd/es/table';
import { useIncidentsApi } from '@/app/alarm/api/incidents';
import { Button } from 'antd';
import SearchActionBar from '@/components/search-action-bar';
import { Pagination, TimeSelectorDefaultValue } from '@/app/alarm/types/types';
import { IncidentTableDataItem } from '@/app/alarm/types/incidents';
import { FiltersConfig } from '@/app/alarm/types/alarms';
import { useTranslation } from '@/utils/i18n';
import { incidentStates } from '@/app/alarm/constants/alarm';
import { useScreenAwareRouter } from '@/console-layout';
import { useCommon } from '@/app/alarm/context/common';
import { toIncidentLevelFilterOptions } from '@/app/alarm/utils/incidentLevelFilters';
import { getIncidentDetailTriggerCellProps } from '@/app/alarm/utils/incidentTableColumns';
import { KeepAlive, useActivate } from 'react-activation';

const IncidentsPage: React.FC = () => {
  const { getIncidentList } = useIncidentsApi();
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const { levelListIncident, levelMapIncident } = useCommon();
  const [searchText, setSearchText] = useState('');
  const [data, setData] = useState<IncidentTableDataItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [filters, setFilters] = useState<FiltersConfig>({
    level: [],
    state: [],
    alarm_source: [],
    push_source_ids: [],
    resource_names: [],
  });
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20,
  });

  const timeDefaultValue: TimeSelectorDefaultValue = {
    selectValue: 0,
    rangePickerVaule: null,
  };

  const stateOptions = incidentStates.map((val) => ({
    value: val,
    label: t(`alarms.${val}`),
  }));

  const handleRefresh = () => {
    fetchIncidentList();
  };

  const onOpenDetail = (record: IncidentTableDataItem) => {
    router.push(
      `/alarm/incidents/detail?id=${record.id}&incident_id=${record.incident_id}`
    );
  };

  const columns: ColumnsType<IncidentTableDataItem> = [
    {
      title: t('alarms.level'),
      dataIndex: 'level',
      key: 'level',
      width: 100,
      onCell: (record) =>
        getIncidentDetailTriggerCellProps(record, 'level', onOpenDetail),
      render: (_: any, { level }: IncidentTableDataItem) => {
        const target = levelListIncident.find(
          (item) => item.level_id === Number(level)
        );
        return (
          <EventLevelTag
            color={levelMapIncident[level || '']}
            label={target?.level_display_name || '--'}
            icon={<LevelIcon icon={target?.icon || ''} className="h-3.5 w-3.5" />}
          />
        );
      },
    },
    {
      title: t('alarms.createTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 170,
      // TODO(timezone): 与全站 convertToLocalizedTime 约定不一致——当前原样显示后端 DRF 输出的用户时区串，
      // 数值恰好正确，但属隐式依赖。后续统一为 convertToLocalizedTime 以消除约定分裂。
    },
    {
      title: t('alarms.incidentName'),
      dataIndex: 'title',
      key: 'title',
      width: 180,
      onCell: (record) =>
        getIncidentDetailTriggerCellProps(record, 'title', onOpenDetail),
    },
    {
      title: t('alarms.source'),
      dataIndex: 'sources',
      key: 'sources',
      width: 140,
    },
    {
      title: t('incidents.alarmCount'),
      dataIndex: 'alert_count',
      key: 'alert_count',
      width: 140,
      onCell: (record) =>
        getIncidentDetailTriggerCellProps(record, 'alert_count', onOpenDetail),
    },
    {
      title: t('alarms.state'),
      dataIndex: 'status',
      key: 'status',
      width: 120,
      onCell: (record) =>
        getIncidentDetailTriggerCellProps(record, 'status', onOpenDetail),
      render: (val: string) => (
        <AlarmStatusText quiet status={val} label={val ? t(`alarms.${val}`) : '--'} />
      ),
    },
    {
      title: t('alarms.duration'),
      dataIndex: 'duration',
      key: 'duration',
      width: 120,
      onCell: (record) =>
        getIncidentDetailTriggerCellProps(record, 'duration', onOpenDetail),
    },
    {
      title: t('alarms.assignee'),
      dataIndex: 'operator_users',
      key: 'operator_users',
      width: 200,
      shouldCellUpdate: (
        prev: IncidentTableDataItem,
        next: IncidentTableDataItem
      ) => prev?.operator_users !== next?.operator_users,
      render: (_: any, { operator_users }: IncidentTableDataItem) =>
        operator_users ? <UserAvatar userName={operator_users} /> : '--',
    },
    {
      title: t('alarmCommon.action'),
      key: 'action',
      fixed: 'right',
      width: 100,
      render: (_: any, record: IncidentTableDataItem) => (
        <div className="flex items-center">
          <Button type="link" onClick={() => onOpenDetail(record)}>
            {t('common.detail')}
          </Button>
        </div>
      ),
    },
  ];

  const fetchIncidentList = async (
    page?: number,
    pageSize?: number,
    titleSearch?: string
  ) => {
    try {
      setLoading(true);
      const res: any = await getIncidentList({
        title: titleSearch !== undefined ? titleSearch : searchText,
        page: page ?? pagination.current,
        page_size: pageSize ?? pagination.pageSize,
        level: filters.level.join(','),
        status: filters.state.join(','),
      });
      setData(res.items);
      setPagination((p) => ({
        ...p,
        total: res.count,
        current: page ?? p.current,
        pageSize: pageSize ?? p.pageSize,
      }));
      setLoading(false);
    } catch (error) {
      console.error('Error fetching incident list:', error);
      setLoading(false);
    }
  };

  useEffect(() => {
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchIncidentList(1, pagination.pageSize);
  }, [filters]);

  useActivate(() => {
    if (loading) return;
    fetchIncidentList();
  });

  const onFilterChange = (vals: string[], field: keyof FiltersConfig) => {
    setFilters((prev) => ({ ...prev, [field]: vals }));
  };
  const clearFilters = (field: keyof FiltersConfig) => {
    setFilters((prev) => ({ ...prev, [field]: [] }));
  };
  const onTableChange = (pag: any) =>
    fetchIncidentList(pag.current, pag.pageSize);

  const handleSearch = (value?: unknown) => {
    const keyword = typeof value === 'string' ? value : searchText;
    setSearchText(keyword);
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchIncidentList(1, pagination.pageSize, keyword);
  };

  const handleSearchClear = () => {
    setSearchText('');
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchIncidentList(1, pagination.pageSize, '');
  };

  return (
    <div className={alertStyle.container}>
      <ResizableSidebar
        storageKey="alarm.filters.width"
        collapseStorageKey="alarm.filters.collapsed"
        defaultWidth={210}
        minWidth={180}
        maxWidth={420}
      >
        <AlarmFilters
          fill
          filterSource={false}
          stateOptions={stateOptions}
          levelOptions={toIncidentLevelFilterOptions(levelListIncident)}
          filters={filters}
          onFilterChange={onFilterChange}
          clearFilters={clearFilters}
        />
      </ResizableSidebar>
      <div className={alertStyle.content}>
        <SearchActionBar
          searchProps={{
            placeholder: t('common.search'),
            allowClear: true,
            value: searchText,
            onChange: (e) => setSearchText(e.target.value),
            onPressEnter: handleSearch,
            onSearch: handleSearch,
            onClear: handleSearchClear,
          }}
          actions={(
            <TimeSelector
              defaultValue={timeDefaultValue}
              onlyRefresh
              onRefresh={handleRefresh}
            />
          )}
        />
        <div className="min-h-0 flex-1 overflow-hidden">
        <CustomTable
          rowKey="id"
          scroll={{ x: 'max-content' }}
          columns={columns}
          dataSource={data}
          pagination={pagination}
          loading={loading}
          onChange={onTableChange}
        />
        </div>
      </div>
    </div>
  );
};

const Incidents = () => {
  return (
    <KeepAlive
      id="/alarm/incidents"
      name="/alarm/incidents"
      wrapperProps={{ className: 'flex h-full min-h-0 w-full flex-1 flex-col' }}
      contentProps={{ className: 'flex h-full min-h-0 w-full flex-1 flex-col' }}
    >
      <IncidentsPage />
    </KeepAlive>
  );
};

export default Incidents;
