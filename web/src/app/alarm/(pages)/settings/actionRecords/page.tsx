'use client';

import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import CustomTable from '@/components/custom-table';
import TopSection from '@/components/top-section';
import ToolbarSplitShell from '@/components/toolbar-split-shell';
import { ActionExecutionItem } from '@/app/alarm/types/settings';
import { useSettingApi } from '@/app/alarm/api/settings';
import { Select, Tag } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { ACTION_EXEC_STATUS, ACTION_TRIGGER_EVENTS } from '@/app/alarm/constants/settings';

interface Pagination {
  current: number;
  total: number;
  pageSize: number;
}

const ActionRecords: React.FC = () => {
  const { t } = useTranslation();
  const { getActionExecutions } = useSettingApi();

  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [dataList, setDataList] = useState<ActionExecutionItem[]>([]);
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20,
  });

  const triggerEventLabelMap = useMemo(
    () => Object.fromEntries(ACTION_TRIGGER_EVENTS.map(({ value, labelKey }) => [value, t(labelKey)])),
    [t]
  );

  const statusOptions = useMemo(
    () => [
      { label: t('settings.actionRecordsAll'), value: '' },
      ...Object.entries(ACTION_EXEC_STATUS).map(([key, { textKey }]) => ({
        label: t(textKey),
        value: key,
      })),
    ],
    [t]
  );

  const fetchList = useCallback(
    async (params: { current?: number; pageSize?: number; status?: string }) => {
      try {
        setTableLoading(true);
        const queryParams: Record<string, unknown> = {
          page: params.current ?? pagination.current,
          page_size: params.pageSize ?? pagination.pageSize,
        };
        const statusVal = params.status !== undefined ? params.status : statusFilter;
        if (statusVal) {
          queryParams.status = statusVal;
        }
        const data = await getActionExecutions(queryParams);
        setDataList(data?.items ?? []);
        setPagination((prev) => ({
          ...prev,
          current: params.current ?? prev.current,
          pageSize: params.pageSize ?? prev.pageSize,
          total: data?.count ?? 0,
        }));
      } catch {
        // error handled by request interceptor
      } finally {
        setTableLoading(false);
      }
    },
    [getActionExecutions, pagination.current, pagination.pageSize, statusFilter]
  );

  useEffect(() => {
    fetchList({});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleStatusChange = useCallback(
    (value: string) => {
      const newStatus = value || undefined;
      setStatusFilter(newStatus);
      setPagination((prev) => ({ ...prev, current: 1 }));
      fetchList({ current: 1, status: value });
    },
    [fetchList]
  );

  const handleTableChange = useCallback(
    (newPagination: Pagination) => {
      setPagination(newPagination);
      fetchList({ current: newPagination.current, pageSize: newPagination.pageSize });
    },
    [fetchList]
  );

  const columns = useMemo(
    () => [
      tableColumn('rule_name', t('settings.actionRecordsRuleName'), {
        width: 160,
        render: (val: string | null) => val || '-',
      }),
      tableColumn('alert_title', t('settings.actionRecordsAlert'), {
        width: 200,
        render: (val: string | null) => val || '-',
      }),
      tableColumn('trigger_type', t('settings.actionRecordsTriggerType'), {
        width: 100,
        render: (val: ActionExecutionItem['trigger_type']) => (
          <Tag color={val === 'auto' ? 'blue' : 'default'}>
            {val === 'auto' ? t('settings.actionAuto') : t('settings.actionManual')}
          </Tag>
        ),
      }),
      tableColumn('trigger_event', t('settings.actionTriggerEvent'), {
        width: 120,
        render: (val: string) =>
          triggerEventLabelMap[val] ?? val ?? '-',
      }),
      tableColumn('status', t('settings.actionRecordsStatus'), {
        width: 100,
        render: (val: ActionExecutionItem['status']) => {
          const statusConf = ACTION_EXEC_STATUS[val];
          if (statusConf) {
            return <Tag color={statusConf.color}>{t(statusConf.textKey)}</Tag>;
          }
          return <Tag>{val}</Tag>;
        },
      }),
      tableColumn('job_detail_url', t('settings.actionTypeJob'), {
        width: 100,
        render: (url: string | null) =>
          url ? (
            <a href={url} target="_blank" rel="noopener noreferrer">
              {t('settings.actionViewJob')}
            </a>
          ) : (
            '-'
          ),
      }),
      tableColumn('created_at', t('settings.actionRecordsTime'), {
        width: 180,
        // TODO(timezone): 与全站 convertToLocalizedTime 约定不一致——当前原样显示后端 DRF 输出的用户时区串，
        // 数值恰好正确，但属隐式依赖。后续统一为 convertToLocalizedTime 以消除约定分裂。
        // 注意：告警详情 actionTimeline.tsx 对同一数据源已用 convertToLocalizedTime，两处显示路径不同。
      }),
    ],
    [t, triggerEventLabelMap]
  );

  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col">
      <TopSection
        className="mb-4"
        title={t('settings.actionRecordsTitle')}
        content={t('settings.actionRecordsTitle')}
      />
      <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] p-4">
        <ToolbarSplitShell
          trailing={(
            <Select
              className="w-40"
              value={statusFilter ?? ''}
              options={statusOptions}
              onChange={handleStatusChange}
            />
          )}
        />
        <div className="min-h-0 flex-1 overflow-hidden">
          <CustomTable
            size="middle"
            rowKey="id"
            loading={tableLoading}
            columns={columns}
            dataSource={dataList}
            pagination={pagination}
            onChange={handleTableChange}
          />
        </div>
      </div>
    </div>
  );
};

export default ActionRecords;
