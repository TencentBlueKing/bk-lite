'use client';

import { useOperationLogTable } from '@/hooks/useOperationLogTable';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useState, useEffect, useRef } from 'react';
import styles from './index.module.scss';
import CustomTable from '@/components/custom-table';
import TopSection from '@/components/top-section';
import SearchActionBar from '@/components/search-action-bar';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useSettingApi } from '@/app/alarm/api/settings';
import { Select, DatePicker } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useCommon } from '@/app/alarm/context/common';
import { UserItem, AlarmLogItem } from '@/app/alarm/types/types';

const OperationLog: React.FC = () => {
  const { t } = useTranslation();
  const { getLogList } = useSettingApi();
  const commonContext = useCommon();
  const users = useRef(commonContext?.userList || []);
  const userList: UserItem[] = users.current;
  const [columns, setColumns] = useState<any[]>([]);
  const { filters, handleFilterChange, load, tableProps, searchProps } =
    useOperationLogTable<AlarmLogItem>(
      {
        operator: undefined,
        type: undefined,
        message: '',
        dateRange: null,
      },
      allParams => getLogList({
        page: allParams.current,
        page_size: allParams.pageSize,
        operator: allParams.operator,
        action: allParams.type,
        overview: allParams.message,
        created_at_after: allParams.dateRange?.[0]?.toISOString(),
        created_at_before: allParams.dateRange?.[1]?.toISOString(),
      })
    );

  const operationTypes = [
    { label: t('settings.operationLog.operationOpts.add'), value: 'add' },
    { label: t('settings.operationLog.operationOpts.modify'), value: 'modify' },
    { label: t('settings.operationLog.operationOpts.delete'), value: 'delete' },
    {
      label: t('settings.operationLog.operationOpts.execute'),
      value: 'execute',
    },
  ];

  const operators = userList.map((user: UserItem) => {
    const labelText = `${user.display_name} (${user.username})`;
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
    void load();
  }, []);

  const buildColumns = () => {
    return [
      tableColumn('operator', t('OperationLog.operator'), {
        width: 160,
      }),
      tableColumn('operator_object', t('OperationLog.operationObject'), {
        width: 160,
      }),
      tableColumn('action', t('OperationLog.operationType'), {
        width: 120,
        render: (action: string) =>
          t(`settings.operationLog.operationOpts.${action}`),
      }),
      tableColumn('created_at', t('OperationLog.operationTime'), {
        width: 200,
        // TODO(timezone): 与全站 convertToLocalizedTime 约定不一致——当前原样显示后端 DRF 输出的用户时区串，
        // 数值恰好正确，但属隐式依赖。后续统一为 convertToLocalizedTime 以消除约定分裂。
      }),
      tableColumn('overview', t('OperationLog.summary'), {
        width: 300,
      }),
    ];
  };

  return (
    <div className={`${styles.container} flex min-h-0 flex-1 flex-col`}>
      <TopSection
        className="mb-4"
        title={t('OperationLog.title')}
        content={t('OperationLog.description')}
      />
      <div className={`${styles.content} flex min-h-0 flex-1 flex-col`}>
        <SearchActionBar
          filters={(
            <>
              <Select
                allowClear
                showSearch
                className="w-[180px]"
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
                className="w-40"
                placeholder={t('OperationLog.operationType')}
                options={operationTypes}
                value={filters.type}
                onChange={(value) => handleFilterChange('type', value)}
                allowClear
              />
              <DatePicker.RangePicker
                className="w-[380px]"
                showTime
                value={filters.dateRange}
                onChange={(dates) => handleFilterChange('dateRange', dates)}
              />
            </>
          )}
          searchProps={{
            placeholder: t('OperationLog.summary'),
            allowClear: true,
            ...searchProps,
            onPressEnter: searchProps.onSearch,
          }}
        />
        <div className="min-h-0 flex-1 overflow-hidden">
          <CustomTable
            size="middle"
            rowKey="id"
            columns={columns}
            {...tableProps}
          />
        </div>
      </div>
    </div>
  );
};

export default OperationLog;
