'use client';

import React, { useState, useEffect } from 'react';
import styles from './index.module.scss';
import type { Dayjs } from 'dayjs';
import dayjs from 'dayjs';
import CustomTable from '@/components/custom-table';
import TopSection from '@/components/top-section';
import KeywordSearch from '@/components/keyword-search';
import ToolbarSplitShell from '@/components/toolbar-split-shell';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { Select, DatePicker, message, Button, Alert } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useCmdbUserList } from '@/app/cmdb/context/common';
import { UserItem } from '@/app/cmdb/types/assetManage';
import { useChangeRecordApi } from '@/app/cmdb/api';
import { localizedEnumLabel, localizedModelObject } from '@/app/cmdb/utils/changeRecordLabel';

interface ListItem {
  id: string;
  oid: string;
  model: string;
  brand: string;
  device_type: string;
  built_in: boolean;
}

interface Filters {
  operator: undefined | string;
  type: undefined | string;
  scenarios: string[];
  message: string;
  dateRange: [Dayjs | null, Dayjs | null] | null;
}

// 操作日志默认筛除模型管理变更，保持实例主线视图
const DEFAULT_SCENARIOS = [
  'device_lifecycle',
  'relation_change',
  'ordinary_attribute_change',
  'collect_automation_change',
  'owner_handover',
];

const OperationLog: React.FC = () => {
  const { t } = useTranslation();
  const userList = useCmdbUserList();
  const { getChangeRecords, getChangeRecordScenarioEnum, exportChangeRecords } =
    useChangeRecordApi();
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState(false);
  const [exporting, setExporting] = useState<boolean>(false);
  const [dataList, setDataList] = useState<ListItem[]>([]);
  const [columns, setColumns] = useState<any[]>([]);
  const [inputValue, setInputValue] = useState('');
  const [scenarioEnum, setScenarioEnum] = useState<Record<string, string>>({});
  const [pagination, setPagination] = useState({
    current: 1,
    total: 0,
    pageSize: 20,
  });
  const [filters, setFilters] = useState<Filters>({
    operator: undefined,
    type: undefined,
    scenarios: DEFAULT_SCENARIOS,
    message: '',
    dateRange: null,
  });

  const operationTypes = [
    {
      label: t('OperationLog.operationOpts.create_entity'),
      value: 'create_entity',
    },
    {
      label: t('OperationLog.operationOpts.update_entity'),
      value: 'update_entity',
    },
    {
      label: t('OperationLog.operationOpts.delete_entity'),
      value: 'delete_entity',
    },
    { label: t('OperationLog.operationOpts.execute'), value: 'execute' },
    {
      label: t('OperationLog.operationOpts.create_edge'),
      value: 'create_edge',
    },
    {
      label: t('OperationLog.operationOpts.delete_edge'),
      value: 'delete_edge',
    },
  ];

  const scenarioOptions = Object.keys(scenarioEnum).map((key) => ({
    label: scenarioEnum[key],
    value: key,
  }));

  const operators = userList.map((user: UserItem) => {
    const labelText = `${user.display_name}(${user.username})`;
    return {
      value: user.username,
      label: (
        <EllipsisWithTooltip
          text={labelText}
          className="whitespace-nowrap overflow-hidden text-ellipsis break-all"
        />
      ),
    };
  });

  useEffect(() => {
    setColumns(buildColumns());
    initScenarioEnum();
    getTableList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setColumns(buildColumns());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenarioEnum]);

  const initScenarioEnum = async () => {
    try {
      const data = await getChangeRecordScenarioEnum();
      setScenarioEnum(data || {});
    } catch {
      // ignore
    }
  };

  const buildQueryParams = (allParams: any) => ({
    page: allParams.current,
    page_size: allParams.pageSize,
    operator: allParams.operator,
    type: allParams.type,
    scenarios: allParams.scenarios?.length ? allParams.scenarios.join(',') : undefined,
    message: allParams.message,
    created_at_after: allParams.dateRange?.[0]?.format('YYYY-MM-DD HH:mm:ss'),
    created_at_before: allParams.dateRange?.[1]?.format('YYYY-MM-DD HH:mm:ss'),
  });

  const getTableList = async (params: any = {}) => {
    try {
      setTableLoading(true);
      const allParams = {
        ...pagination,
        ...filters,
        ...params,
      };
      const data = await getChangeRecords(buildQueryParams(allParams));
      setDataList(data.items || []);
      setLoadError(false);
      setPagination((prev) => ({
        ...prev,
        total: data.count || 0,
      }));
    } catch {
      setLoadError(true);
      return { data: [], total: 0, success: false };
    } finally {
      setTableLoading(false);
    }
  };

  const handleFilterChange = (key: string, value: any) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPagination((prev) => ({ ...prev, current: 1 }));
    getTableList({
      ...filters,
      ...pagination,
      [key]: value,
      current: 1,
    });
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setInputValue(e.target.value);
  };

  const handleInputSearch = (value = inputValue) => {
    handleFilterChange('message', value);
  };

  const handleInputClear = () => {
    setInputValue('');
  };

  const handleTableChange = (newPagination: any) => {
    setPagination(newPagination);
    getTableList({
      ...newPagination,
    });
  };

  const handleExport = async () => {
    try {
      setExporting(true);
      const params = buildQueryParams({ ...pagination, ...filters });
      // 导出不分页
      delete (params as any).page;
      delete (params as any).page_size;
      const blob = await exportChangeRecords(params);
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `change_record_${dayjs().format('YYYYMMDD_HHmmss')}.xlsx`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      window.URL.revokeObjectURL(url);
      message.success(t('OperationLog.exportSuccess'));
    } catch {
      message.error(t('OperationLog.exportFailed'));
    } finally {
      setExporting(false);
    }
  };

  const buildColumns = () => {
    return [
      {
        title: t('OperationLog.operator'),
        dataIndex: 'operator',
        key: 'operator',
        width: 160,
      },
      {
        title: t('OperationLog.operationObject'),
        dataIndex: 'model_object',
        key: 'model_object',
        width: 160,
        render: (value: string) => localizedModelObject(t, value),
      },
      {
        title: t('OperationLog.operationType'),
        dataIndex: 'type',
        key: 'type',
        width: 120,
        render: (type: string) => t(`OperationLog.operationOpts.${type}`),
      },
      {
        title: t('OperationLog.scenario'),
        dataIndex: 'scenario',
        key: 'scenario',
        width: 140,
        render: (scenario: string) =>
          scenario
            ? localizedEnumLabel(t, 'OperationLog.scenarioOpts', scenario, scenarioEnum)
            : '--',
      },
      {
        title: t('OperationLog.operationTime'),
        dataIndex: 'created_at',
        key: 'created_at',
        width: 240,
        render: (time: string) => dayjs(time).format('YYYY-MM-DD HH:mm:ss'),
      },
      {
        title: t('OperationLog.summary'),
        dataIndex: 'message',
        key: 'message',
        width: 300,
      },
    ];
  };

  return (
    <div className={styles.container}>
      <TopSection
        className="mb-3"
        title={t('OperationLog.title')}
        content={t('OperationLog.description')}
      />
      <div className={styles.content}>
        <ToolbarSplitShell
          leadingClassName="gap-2"
          leading={(
            <>
              <Select
                allowClear
                showSearch
                style={{ width: 180 }}
                placeholder={t('OperationLog.operator')}
                options={operators}
                value={filters.operator}
                onChange={(value) => handleFilterChange('operator', value)}
                filterOption={(input, opt: any) => {
                  if (typeof opt?.label?.props?.text === 'string') {
                    return opt?.label?.props?.text
                      ?.toLowerCase()
                      .includes(input.toLowerCase());
                  }
                  return true;
                }}
              />
              <Select
                style={{ width: 160 }}
                placeholder={t('OperationLog.operationType')}
                options={operationTypes}
                value={filters.type}
                onChange={(value) => handleFilterChange('type', value)}
                allowClear
              />
              <Select
                mode="multiple"
                style={{ minWidth: 220, maxWidth: 360 }}
                placeholder={t('OperationLog.scenario')}
                options={scenarioOptions}
                value={filters.scenarios}
                onChange={(value) =>
                  handleFilterChange('scenarios', value || [])
                }
                allowClear
                maxTagCount="responsive"
              />
              <DatePicker.RangePicker
                style={{ width: 280 }}
                showTime
                value={filters.dateRange}
                onChange={(dates) => handleFilterChange('dateRange', dates)}
              />
              <KeywordSearch
                allowClear
                className="w-60"
                placeholder={t('OperationLog.searchPlaceholder')}
                aria-label={t('OperationLog.searchPlaceholder')}
                value={inputValue}
                onChange={handleInputChange}
                onSearch={handleInputSearch}
                onClear={handleInputClear}
              />
            </>
          )}
          trailing={(
            <Button
              icon={<DownloadOutlined />}
              loading={exporting}
              onClick={handleExport}
            >
              {t('OperationLog.export')}
            </Button>
          )}
        />
        {loadError ? (
          <Alert
            className="mb-3"
            type="error"
            showIcon
            message={t('common.loadListFailed')}
            action={(
              <Button size="small" onClick={() => void getTableList()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {loadError && dataList.length === 0 ? null : (
          <CustomTable
            size="middle"
            rowKey="id"
            loading={tableLoading}
            columns={columns}
            dataSource={dataList}
            pagination={pagination}
            onChange={handleTableChange}
            scroll={{ y: 'calc(100vh - 471px)' }}
          />
        )}
      </div>
    </div>
  );
};

export default OperationLog;
