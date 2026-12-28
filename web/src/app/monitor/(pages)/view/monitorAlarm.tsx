'use client';
import { createPagination } from '@/utils/pagination';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useEffect, useState, useRef } from 'react';
import { Alert as AntAlert, Button, Tag, message, Segmented, Popconfirm } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import { useTranslation } from '@/utils/i18n';
import {
  ColumnItem,
  ModalRef,
  Pagination,
  TableDataItem,
  UserItem,
  TimeSelectorDefaultValue,
  TimeValuesProps
} from '@/app/monitor/types';
import { getRecentTimeRange } from '@/app/monitor/utils/common';
import { ViewModalProps } from '@/app/monitor/types/view';
import TimeSelector from '@/components/time-selector';
import Permission from '@/components/permission';
import AlertDetail from '@/app/monitor/(pages)/event/alert/alertDetail';
import CustomTable from '@/components/custom-table';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import dayjs from 'dayjs';
import { useCommon } from '@/app/monitor/context/common';
import { useLevelList, useStateMap } from '@/app/monitor/hooks';
import { LEVEL_MAP } from '@/app/monitor/constants';
import { INIT_VIEW_MODAL_FORM } from '@/app/monitor/constants/view';
import {
  applyProcessHostAlertScope,
  processNameFromAlertRow,
} from '@/app/monitor/utils/processHostAlertQuery';

const Alert: React.FC<ViewModalProps & { processHostId?: string }> = ({
  monitorObject,
  metrics,
  objects = [],
  form = INIT_VIEW_MODAL_FORM,
  readOnly = false,
  fillContainer = false,
  processHostId,
}) => {
  const { isLoading } = useApiClient();
  const { getMonitorAlert, patchMonitorAlert } = useMonitorApi();
  const { t } = useTranslation();
  const STATE_MAP = useStateMap();
  const LEVEL_LIST = useLevelList();
  const { convertToLocalizedTime } = useLocalizedTime();
  const commonContext = useCommon();
  const detailRef = useRef<ModalRef>(null);
  const userList: UserItem[] = commonContext?.userList || [];
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [pagination, setPagination] = useState<Pagination>(createPagination(20));
  const [timeValues, setTimeValues] = useState<TimeValuesProps>({
    timeRange: [],
    originValue: 10080
  });
  const timeDefaultValue = (useRef<TimeSelectorDefaultValue>({
    selectValue: 10080,
    rangePickerVaule: null
  })?.current || {}) as any;
  const abortControllerRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef<number>(0);
  const [activeTab, setActiveTab] = useState<string>('activeAlarms');
  const [frequence, setFrequence] = useState<number>(0);
  const [confirmLoading, setConfirmLoading] = useState(false);

  const columns: ColumnItem[] = [
    {
      ...tableColumn('level', t('monitor.events.level')),
      width: 100,
      render: (_, { level }) => (
        <Tag color={LEVEL_MAP[level] as string}>
          {LEVEL_LIST.find((item) => item.value === level)?.label || '--'}
        </Tag>
      )
    },
    ...(processHostId
      ? [{
        title: t('monitor.views.processName'),
        dataIndex: 'instance_id_values',
        key: 'process_name',
        width: 140,
        render: (_: unknown, row: TableDataItem) => <>{processNameFromAlertRow(row) || '--'}</>,
      }]
      : []),
    {
      ...tableColumn('updated_at', t('common.time')),
      width: 160,
      sorter: (a: any, b: any) => a.id - b.id,
      render: (_, { updated_at }) => (
        <>{updated_at ? convertToLocalizedTime(updated_at) : '--'}</>
      )
    },
    {
      ...tableColumn('content', t('monitor.events.alertName')),
      width: 120
    },
    {
      ...tableColumn('status', t('monitor.events.state')),
      width: 80,
      render: (_, { status }) => (
        <Tag color={status === 'new' ? 'blue' : 'var(--color-text-4)'}>
          {STATE_MAP[status]}
        </Tag>
      )
    },
    {
      title: t('common.action'),
      key: 'action',
      dataIndex: 'action',
      width: 120,
      fixed: 'right',
      render: (_, record) => (
        <>
          <Button
            className="mr-[10px]"
            type="link"
            onClick={() => openAlertDetail(record)}
          >
            {t('common.detail')}
          </Button>
          {!readOnly && (
            <Permission
              requiredPermissions={['Detail']}
              instPermissions={record.permission}
            >
              <Popconfirm
                title={t('monitor.events.closeTitle')}
                description={t('monitor.events.closeContent')}
                okText={t('common.confirm')}
                cancelText={t('common.cancel')}
                okButtonProps={{ loading: confirmLoading }}
                onConfirm={() => handleCloseConfirm(record)}
              >
                <Button type="link" disabled={record.status !== 'new'}>
                  {t('common.close')}
                </Button>
              </Popconfirm>
            </Permission>
          )}
        </>
      )
    }
  ];

  useEffect(() => {
    if (!frequence) {
      clearTimer();
      return;
    }
    timerRef.current = setInterval(() => {
      getAssetInsts('timer');
    }, frequence);
    return () => {
      clearTimer();
    };
  }, [
    frequence,
    timeValues,
    activeTab,
    appliedSearch,
    pagination.current,
    pagination.pageSize
  ]);

  useEffect(() => {
    if (isLoading) return;
    getAssetInsts('refresh');
  }, [
    isLoading,
    timeValues,
    activeTab,
    pagination.current,
    pagination.pageSize,
    processHostId,
  ]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
      clearTimer();
    };
  }, []);

  const clearTimer = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
  };

  const changeTab = (val: string) => {
    abortControllerRef.current?.abort();
    setActiveTab(val);
  };

  const handleCloseConfirm = async (row: TableDataItem) => {
    setConfirmLoading(true);
    try {
      await patchMonitorAlert(row.id as string, {
        status: 'closed'
      });
      message.success(t('monitor.events.successfullyClosed'));
      onRefresh();
    } finally {
      setConfirmLoading(false);
    }
  };

  const getParams = () => {
    const recentTimeRange = getRecentTimeRange(timeValues);
    return applyProcessHostAlertScope({
      monitor_instance_id: form.instance_id,
      content: appliedSearch,
      page: pagination.current,
      page_size: pagination.pageSize,
      monitor_object_id: monitorObject,
      created_at_after: dayjs(recentTimeRange[0]).toISOString(),
      created_at_before: dayjs(recentTimeRange[1]).toISOString()
    }, processHostId);
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getAssetInsts = async (type: string, text?: string, keyword?: string) => {
    abortControllerRef.current?.abort();
    const abortController = new AbortController();
    abortControllerRef.current = abortController;
    const currentRequestId = ++requestIdRef.current;
    const params: any = getParams();
    if (text) {
      params.content = '';
    } else if (typeof keyword === 'string') {
      params.content = keyword;
    }
    if (activeTab === 'activeAlarms') {
      params.created_at_before = '';
      params.created_at_after = '';
      params.status_in = 'new';
    } else {
      params.status_in = 'recovered,closed';
    }
    try {
      setTableLoading(type !== 'timer');
      const data = await getMonitorAlert(params, {
        signal: abortController.signal
      });
      if (currentRequestId !== requestIdRef.current) return;
      setTableData(data.results);
      setListLoadError(false);
      setPagination((pre) => ({
        ...pre,
        total: data.count
      }));
    } catch (error: unknown) {
      const name = error && typeof error === 'object' && 'name' in error
        ? String((error as { name?: unknown }).name || '')
        : '';
      const code = error && typeof error === 'object' && 'code' in error
        ? String((error as { code?: unknown }).code || '')
        : '';
      if (name === 'CanceledError' || name === 'AbortError' || code === 'ERR_CANCELED' || abortController.signal.aborted) {
        return;
      }
      if (currentRequestId !== requestIdRef.current) return;
      setListLoadError(true);
    } finally {
      if (currentRequestId === requestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  const onTimeChange = (val: number[], originValue: number | null) => {
    timeDefaultValue.selectValue = originValue ?? 0;
    timeDefaultValue.rangePickerVaule =
      originValue == null || originValue === 0
        ? [dayjs(val[0]), dayjs(val[1])]
        : null;
    setTimeValues({
      timeRange: val,
      originValue
    });
  };

  const onRefresh = () => {
    getAssetInsts('refresh');
  };

  const openAlertDetail = (row: TableDataItem) => {
    const metricInfo =
      (metrics || []).find(
        (item) => item.id === row.policy?.query_condition?.metric_id
      ) || {};
    detailRef.current?.showModal({
      title: t('monitor.events.alertDetail'),
      type: 'add',
      form: {
        ...row,
        metric: metricInfo
      }
    });
  };

  const submitSearch = (value: string) => {
    setSearchText(value);
    setAppliedSearch(value);
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    getAssetInsts('refresh', value ? undefined : 'clear', value);
  };

  const onFrequenceChange = (val: number) => {
    setFrequence(val);
  };

  return (
    <div className={fillContainer ? 'flex h-full min-h-0 w-full flex-col' : 'w-full'}>
      <Segmented
        className="mb-4"
        value={activeTab}
        options={[
          {
            label: t('monitor.events.activeAlarms'),
            value: 'activeAlarms'
          },
          {
            label: t('monitor.events.historicalAlarms'),
            value: 'historicalAlarms'
          }
        ]}
        onChange={changeTab}
      />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <KeywordSearch
            allowClear
            className="w-60"
            placeholder={t('monitor.events.searchAlertContent')}
            aria-label={t('monitor.events.searchAlertContent')}
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            onSearch={submitSearch}
          />
          {activeTab === 'historicalAlarms' ? (
            <TimeSelector
              onlyTimeSelect
              defaultValue={timeDefaultValue}
              onChange={onTimeChange}
            />
          ) : null}
        </div>
        <TimeSelector
          onlyRefresh
          defaultValue={timeDefaultValue}
          onFrequenceChange={onFrequenceChange}
          onRefresh={onRefresh}
        />
      </div>
      <div className={fillContainer ? 'min-h-0 flex-1' : ''}>
        {listLoadError ? (
          <AntAlert
            className="mb-3"
            type="error"
            showIcon
            message={t('common.loadListFailed')}
            action={(
              <Button size="small" onClick={() => getAssetInsts('refresh')}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {listLoadError && !tableData.length ? null : (
        <CustomTable
          scroll={fillContainer ? { x: 890 } : { y: 'calc(100vh - 401px)', x: 890 }}
          columns={columns}
          dataSource={tableData}
          pagination={pagination}
          loading={tableLoading}
          rowKey="id"
          onChange={handleTableChange}
        />
        )}
      </div>
      <AlertDetail
        ref={detailRef}
        metrics={metrics}
        objects={objects}
        userList={userList}
        onSuccess={() => getAssetInsts('refresh')}
      />
    </div>
  );
};

export default Alert;
