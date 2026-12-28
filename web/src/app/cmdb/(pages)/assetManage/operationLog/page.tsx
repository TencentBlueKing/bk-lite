'use client';

import { useOperationLogTable, type OperationLogFilters } from '@/hooks/useOperationLogTable';
import { triggerBlobDownload } from '@/utils/downloadBlob';

import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useState, useEffect } from 'react';
import styles from './index.module.scss';
import dayjs from 'dayjs';
import type { Pagination } from '@/types';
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

interface Filters extends OperationLogFilters {
  scenarios: string[];
}

// 操作日志默认筛除模型管理变更，保持实例主线视图
const DEFAULT_SCENARIOS = [
  'device_lifecycle',
  'relation_change',
  'ordinary_attribute_change',
  'collect_automation_change',
  'owner_handover',
];

const buildQueryParams = (allParams: Filters & Pagination) => ({
  page: allParams.current,
  page_size: allParams.pageSize,
  operator: allParams.operator,
  type: allParams.type,
  scenarios: allParams.scenarios?.length ? allParams.scenarios.join(',') : undefined,
  message: allParams.message,
  created_at_after: allParams.dateRange?.[0]?.format('YYYY-MM-DD HH:mm:ss'),
  created_at_before: allParams.dateRange?.[1]?.format('YYYY-MM-DD HH:mm:ss'),
});

const OperationLog: React.FC = () => {
  const { t } = useTranslation();
  const userList = useCmdbUserList();
  const { getChangeRecords, getChangeRecordScenarioEnum, exportChangeRecords } =
    useChangeRecordApi();
  const [exporting, setExporting] = useState<boolean>(false);
  const [columns, setColumns] = useState<any[]>([]);
  const [scenarioEnum, setScenarioEnum] = useState<Record<string, string>>({});
  const { filters, handleFilterChange, load, loadError, tableProps, searchProps } =
    useOperationLogTable<ListItem, Filters>(
      {
        operator: undefined,
        type: undefined,
        scenarios: DEFAULT_SCENARIOS,
        message: '',
        dateRange: null,
      },
      params => getChangeRecords(buildQueryParams(params))
    );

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
    void load();
  }, []);

  useEffect(() => {
    setColumns(buildColumns());
  }, [scenarioEnum]);

  const initScenarioEnum = async () => {
    try {
      const data = await getChangeRecordScenarioEnum();
      setScenarioEnum(data || {});
    } catch {
      // ignore
    }
  };

  const handleExport = async () => {
    try {
      setExporting(true);
      const params = buildQueryParams({ ...tableProps.pagination, ...filters });
      // 导出不分页
      delete (params as any).page;
      delete (params as any).page_size;
      const blob = await exportChangeRecords(params);
      triggerBlobDownload(blob, () => `change_record_${dayjs().format('YYYYMMDD_HHmmss')}.xlsx`);
      message.success(t('OperationLog.exportSuccess'));
    } catch {
      message.error(t('OperationLog.exportFailed'));
    } finally {
      setExporting(false);
    }
  };

  const buildColumns = () => {
    return [
      tableColumn('operator', t('OperationLog.operator'), {
        width: 160,
      }),
      tableColumn('model_object', t('OperationLog.operationObject'), {
        width: 160,
        render: (value: string) => localizedModelObject(t, value),
      }),
      tableColumn('type', t('OperationLog.operationType'), {
        width: 120,
        render: (type: string) => t(`OperationLog.operationOpts.${type}`),
      }),
      tableColumn('scenario', t('OperationLog.scenario'), {
        width: 140,
        render: (scenario: string) =>
          scenario
            ? localizedEnumLabel(t, 'OperationLog.scenarioOpts', scenario, scenarioEnum)
            : '--',
      }),
      tableColumn('created_at', t('OperationLog.operationTime'), {
        width: 240,
        render: (time: string) => dayjs(time).format('YYYY-MM-DD HH:mm:ss'),
      }),
      tableColumn('message', t('OperationLog.summary'), {
        width: 300,
      }),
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
              <KeywordSearch
                allowClear
                className="w-60"
                placeholder={t('OperationLog.searchPlaceholder')}
                aria-label={t('OperationLog.searchPlaceholder')}
                {...searchProps}
              />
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
              <Button size="small" onClick={() => void load()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {loadError && tableProps.dataSource.length === 0 ? null : (
          <CustomTable
            size="middle"
            rowKey="id"
            columns={columns}
            {...tableProps}
            scroll={{ y: 'calc(100vh - 471px)' }}
          />
        )}
      </div>
    </div>
  );
};

export default OperationLog;
