'use client';
import './register-alarms-pilot';
import React, { useEffect, useState, useRef, useMemo, useCallback } from 'react';
import Icon from '@/components/icon';
import useApiClient from '@/utils/request';
import dayjs from 'dayjs';
import { useSearchParams } from 'next/navigation';
import TimeSelector from '@/components/time-selector';
import StackedBarChart from '@/app/alarm/components/stackedBarChart';
import alertStyle from './index.module.scss';
import AlarmFilters from '@/app/alarm/components/alarmFilters';
import ResizableSidebar from '@/components/resizable-sidebar';
import AlarmTable from '@/app/alarm/(pages)/alarms/components/alarmTable';
import SearchFilter from '../../components/searchFilter';
import AlarmAction from './components/alarmAction';
import DeclareIncident from './components/declareIncident';
import { SearchFilterCondition } from '@/app/alarm/types/alarms';
import { useAlarmApi } from '@/app/alarm/api/alarms';
import { useTranslation } from '@/utils/i18n';
import { AlarmTableDataItem, FiltersConfig } from '@/app/alarm/types/alarms';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { deepClone } from '@/app/alarm/utils/common';
import { useCommon } from '@/app/alarm/context/common';
import { baseStates, allStates } from '@/app/alarm/constants/alarm';
import { useAlarmFrequencyList } from '@/app/alarm/constants/refresh';
import { withAlarmSearchCondition } from './alarmListQuery';
import { applyAlarmLocateParams } from './alarmDetailLink';
import { Checkbox, Tabs, Spin, Tooltip, Switch, message } from 'antd';
import { chartColorsByLevelName, processDataForStackedBarChart } from '@/app/alarm/utils/alarmChart';
import {
  Pagination,
  TabItem,
  TimeSelectorDefaultValue,
} from '@/app/alarm/types/types';

interface TimeFilterValue {
  timeRange: number[];
  originValue: number | null;
}

const DEFAULT_TIME_RANGE_MINUTES = 10080;

const getRelativeTimeRange = (minutes: number): number[] => {
  const lastTime = dayjs();
  const beginTime = lastTime.subtract(minutes, 'minute').valueOf();
  return [beginTime, lastTime.valueOf()];
};

const getSettings = () => {
  try {
    return JSON.parse(localStorage.getItem('alarmSettings') || '{}');
  } catch {
    return {};
  }
};

const Alert: React.FC = () => {
  const { isLoading } = useApiClient();
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const initialResourceType = searchParams.get('resource_type') || '';
  const initialResourceId = searchParams.get('resource_id') || '';
  const initialActivate = searchParams.get('activate') || '';
  const initialStatus = searchParams.get('status') || '';
  const locateAlertId = (searchParams.get('alert_id') || '').trim();
  const { levelList } = useCommon();
  const { getAlarmList } = useAlarmApi();
  const { convertToLocalizedTime } = useLocalizedTime();
  const alarmFrequencyList = useAlarmFrequencyList();
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const tableRequestIdRef = useRef(0);
  const chartRequestIdRef = useRef(0);
  const [locatingAlert, setLocatingAlert] = useState<boolean>(Boolean(locateAlertId));
  const locateMissNotifiedRef = useRef(false);
  const [searchCondition, setSearchCondition] =
    useState<SearchFilterCondition | null>(() => {
      if (locateAlertId) {
        return { field: 'alert_id', type: 'str', value: locateAlertId };
      }
      return initialResourceId
        ? { field: 'resource_id', type: 'str', value: initialResourceId }
        : null;
    });
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [chartLoading, setChartLoading] = useState<boolean>(false);
  const [tableData, setTableData] = useState<AlarmTableDataItem[]>([]);
  const [frequency, setFrequency] = useState<number>(0);
  const [timeFilter, setTimeFilter] = useState<TimeFilterValue>(() => ({
    timeRange: getRelativeTimeRange(DEFAULT_TIME_RANGE_MINUTES),
    originValue: DEFAULT_TIME_RANGE_MINUTES,
  }));
  const [activeTab, setActiveTab] = useState<string>(
    locateAlertId ? 'historicalAlarms' : 'activeAlarms',
  );
  const [chartData, setChartData] = useState<Record<string, any>[]>([]);
  const [myAlarms, setMyAlarms] = useState<boolean>(() => {
    const { myAlarms } = getSettings();
    return myAlarms !== undefined ? myAlarms : true;
  });
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);

  const saveSettings = (
    settings: Partial<{
      pageSize: number;
      showChart: boolean;
      myAlarms: boolean;
      stateFilters: string[];
    }>
  ) => {
    localStorage.setItem(
      'alarmSettings',
      JSON.stringify({ ...getSettings(), ...settings })
    );
  };

  const [pagination, setPagination] = useState<Pagination>(() => {
    const { pageSize } = getSettings();
    return {
      current: 1,
      total: 0,
      pageSize: pageSize || 20,
    };
  });

  const tabList: TabItem[] = useMemo(() => [
    {
      label: t('alarms.activeAlarms'),
      key: 'activeAlarms',
    },
    {
      label: t('alarms.historicalAlarms'),
      key: 'historicalAlarms',
    },
  ], [t]);

  const timeDefaultValue =
    (useRef<TimeSelectorDefaultValue>({
      selectValue: DEFAULT_TIME_RANGE_MINUTES,
      rangePickerVaule: null,
    })?.current || {}) as any;

  const [filters, setFilters] = useState<FiltersConfig>(() => {
    const { stateFilters } = getSettings();
    return {
      level: [],
      state: initialStatus
        ? initialStatus.split(',').filter(Boolean)
        : stateFilters || ['pending', 'processing'],
      alarm_source: [],
      push_source_ids: [],
      resource_names: [],
    };
  });

  const [showChart, setShowChart] = useState<boolean>(() => {
    const { showChart } = getSettings();
    return showChart !== undefined ? showChart : true;
  });

  const isActiveAlarms = activeTab === 'activeAlarms';

  const stateOptions = useMemo(() => (isActiveAlarms ? baseStates : allStates).map((val) => ({
    value: val,
    label: t(`alarms.${val}`),
  })), [isActiveAlarms, t]);

  useEffect(() => {
    return () => {
      clearTimer();
      abortControllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!frequency) {
      clearTimer();
      return;
    }
    timerRef.current = setInterval(() => {
      getAlarmTableData('timer');
      showChart && getChartData('timer');
    }, frequency);
    return () => {
      clearTimer();
    };
  }, [
    frequency,
    timeFilter,
    activeTab,
    showChart,
    levelList,
    filters.level,
    filters.state,
    filters.alarm_source,
    filters.push_source_ids,
    filters.resource_names,
    pagination.current,
    pagination.pageSize,
    myAlarms,
    searchCondition,
    locatingAlert,
  ]);

  useEffect(() => {
    if (isLoading) return;
    getAlarmTableData('refresh');
  }, [
    isLoading,
    timeFilter,
    activeTab,
    filters.level,
    filters.state,
    filters.alarm_source,
    filters.push_source_ids,
    filters.resource_names,
    pagination.current,
    pagination.pageSize,
    myAlarms,
    locatingAlert,
  ]);

  useEffect(() => {
    if (isLoading || levelList.length === 0) return;
    showChart && getChartData('refresh');
  }, [
    isLoading,
    levelList,
    timeFilter,
    activeTab,
    filters.state,
    filters.level,
    filters.alarm_source,
    filters.push_source_ids,
    filters.resource_names,
    myAlarms,
    searchCondition,
    locatingAlert,
  ]);

  const changeTab = useCallback((val: string) => {
    setLocatingAlert(false);
    setPagination((prev) => ({ ...prev, current: 1 }));
    setChartData([]);
    setActiveTab(val);
  }, []);

  const clearTimer = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
  };

  const getParams = (condition = null, locate = locatingAlert) => {
    const conditionValue = condition || searchCondition;
    const queryTimeRange = timeFilter.originValue
      ? getRelativeTimeRange(timeFilter.originValue)
      : timeFilter.timeRange;
    const params: any = {
      status: filters.state.join(','),
      level: filters.level.join(','),
      source_names: filters.alarm_source.length ? JSON.stringify(filters.alarm_source) : undefined,
      push_source_ids: filters.push_source_ids.length ? JSON.stringify(filters.push_source_ids) : undefined,
      resource_names: filters.resource_names.length ? JSON.stringify(filters.resource_names) : undefined,
      page: pagination.current,
      page_size: pagination.pageSize,
      created_at_after: queryTimeRange[0]
        ? dayjs(queryTimeRange[0]).toISOString()
        : '',
      created_at_before: queryTimeRange[1]
        ? dayjs(queryTimeRange[1]).toISOString()
        : '',
      activate: initialActivate || (isActiveAlarms ? 1 : ''),
      my_alert: initialResourceId
        ? ''
        : isActiveAlarms ? (myAlarms ? 1 : '') : undefined,
      has_incident: '',
      resource_type: initialResourceType,
    };
    const queried = withAlarmSearchCondition(params, conditionValue);
    if (locate && locateAlertId) {
      return applyAlarmLocateParams(queried, locateAlertId);
    }
    return queried;
  };

  const handleTableChange = useCallback((pag: any) => {
    saveSettings({ pageSize: pag.pageSize });
    setPagination(pag);
  }, []);

  const getAlarmTableData = async (type: string, condition?: any, locate = locatingAlert) => {
    const requestId = ++tableRequestIdRef.current;
    const params: any = getParams(condition, locate);
    try {
      setTableLoading(type !== 'timer');
      if (activeTab === 'activeAlarms') {
        params.created_at_after = '';
        params.created_at_before = '';
      }
      const data = await getAlarmList(params);
      if (requestId !== tableRequestIdRef.current) return;
      setTableData(data.items);
      setPagination((pre) => ({
        ...pre,
        total: data.count,
      }));
      if (
        locate
        && locateAlertId
        && type !== 'timer'
        && !locateMissNotifiedRef.current
        && !data.items?.some((item: AlarmTableDataItem) => item.alert_id === locateAlertId)
      ) {
        locateMissNotifiedRef.current = true;
        message.warning(t('alarms.detailLinkNotFound'));
      }
    } finally {
      if (requestId === tableRequestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  const lastChartParamsRef = useRef<string>('');

  const getChartData = async (type: string) => {
    // 级别元数据未到时分桶没有系列，图会只剩一条贴在顶部的 0 刻度。
    if (levelList.length === 0) return;
    const params = getParams();
    const chartParams = deepClone(params);
    delete chartParams.page;
    delete chartParams.page_size;
    // 可见性与当前列表相同（含 my_alert）。去掉 page 后走接口默认「不分页」，在前端聚合成趋势。
    chartParams.search = '';
    if (activeTab === 'activeAlarms') {
      chartParams.created_at_after = '';
      chartParams.created_at_before = '';
    }
    // 参数序列化对比，若无变化则跳过
    const key = JSON.stringify(chartParams);
    if (type === 'toggle' && key === lastChartParamsRef.current) {
      return;
    }
    lastChartParamsRef.current = key;
    const requestId = ++chartRequestIdRef.current;

    try {
      setChartLoading(type !== 'timer');
      const data = await getAlarmList(chartParams);
      if (requestId !== chartRequestIdRef.current) return;
      setChartData(
        processDataForStackedBarChart(
          (data || []).filter((item: AlarmTableDataItem) => !!item.level),
          levelList,
          convertToLocalizedTime
        ) as any
      );
    } finally {
      if (requestId === chartRequestIdRef.current) {
        setChartLoading(false);
      }
    }
  };

  const onFrequencyChange = useCallback((val: number) => {
    setFrequency(val);
  }, []);

  const onRefresh = () => {
    setSelectedRowKeys([]);
    getAlarmTableData('refresh');
    showChart && getChartData('refresh');
  };

  const onTimeChange = useCallback(
    (val: number[], originValue: number | null) => {
      setLocatingAlert(false);
      setTimeFilter({
        timeRange: val,
        originValue,
      });
    },
    []
  );

  const onFilterChange = useCallback((
    checkedValues: string[],
    field: keyof FiltersConfig
  ) => {
    setLocatingAlert(false);
    setFilters((prev) => ({
      ...prev,
      [field]: checkedValues,
    }));

    if (field === 'state') {
      saveSettings({ stateFilters: checkedValues });
    }
  }, []);

  const clearFilters = useCallback((field: keyof FiltersConfig) => {
    setLocatingAlert(false);
    setFilters((prev: any) => ({ ...prev, [field]: [] }));
  }, []);

  const onFilterSearch = (condition: SearchFilterCondition) => {
    setLocatingAlert(false);
    setSearchCondition(condition);
    setPagination((prev) => ({ ...prev, current: 1 }));
    getAlarmTableData('search', condition, false);
  };

  const alarmAttrList = useMemo(() => [
    {
      attr_id: 'alert_id',
      attr_name: t('alarms.alertId'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'title',
      attr_name: t('alarms.alertName'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'content',
      attr_name: t('alarms.alertContent'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'resource_name',
      attr_name: t('alarms.alertObject'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'owner',
      attr_name: t('alarms.owners'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'status',
      attr_name: t('alarms.state'),
      attr_type: 'enum',
      option: stateOptions.map((item) => ({ id: item.value, name: item.label })),
    },
  ], [t, stateOptions]);

  const selectedRowData = useMemo(() =>
    tableData?.filter((item) => selectedRowKeys.includes(item.id)) || [],
  [tableData, selectedRowKeys]
  );

  return (
    <div className="flex h-full min-h-0 min-w-0 w-full flex-1 flex-col">
      <div className={alertStyle.alert}>
        <ResizableSidebar
          storageKey="alarm.filters.width"
          collapseStorageKey="alarm.filters.collapsed"
          defaultWidth={210}
          minWidth={180}
          maxWidth={420}
        >
          <AlarmFilters
            filters={filters}
            onFilterChange={onFilterChange}
            clearFilters={clearFilters}
            stateOptions={stateOptions}
          />
        </ResizableSidebar>
        <div className={alertStyle.alertContent}>
          <Spin spinning={chartLoading}>
            <div className={alertStyle.chartWrapper}>
              <div
                className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 pb-[12px]"
              >
                <div className="flex min-w-0 flex-wrap items-center gap-y-1 text-[14px] text-[var(--color-text-1)]">
                  <div className="flex items-center gap-x-3">
                    <span className="inline-flex items-center gap-1">
                      <span className="font-semibold">{t('alarms.distributionMap')}</span>
                      <Tooltip
                        placement="top"
                        title={t(`alarms.${activeTab}MapTips`)}
                      >
                        <button
                          type="button"
                          className="inline-flex cursor-pointer items-center border-0 bg-transparent p-0 leading-none text-[var(--color-text-3)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]"
                          aria-label={t(`alarms.${activeTab}MapTips`)}
                        >
                          <Icon
                            type="a-shuoming2"
                            className="text-[14px]"
                          />
                        </button>
                      </Tooltip>
                    </span>
                    <Switch
                      size="small"
                      aria-label={t('alarms.distributionMap')}
                      checked={showChart}
                      onChange={(checked) => {
                        saveSettings({ showChart: checked });
                        setShowChart(checked);
                        if (checked) {
                          getChartData('toggle');
                        }
                      }}
                    />
                  </div>
                  {showChart && levelList.length > 0 && (
                    <div className="ml-5 flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1">
                      {levelList.map((level) => (
                        <span
                          key={level.level_id}
                          className="inline-flex items-center gap-1.5 text-[13px] text-[var(--color-text-2)]"
                        >
                          <span
                            className="inline-block h-2 w-2 rounded-[2px]"
                            style={{ backgroundColor: level.color }}
                          />
                          {level.level_display_name}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
                <TimeSelector
                  className="shrink-0"
                  defaultValue={timeDefaultValue}
                  onlyRefresh={isActiveAlarms}
                  customFrequencyList={alarmFrequencyList}
                  onChange={onTimeChange}
                  onFrequenceChange={onFrequencyChange}
                  onRefresh={onRefresh}
                />
              </div>
              {showChart && (
                <div className={alertStyle.chart}>
                  <StackedBarChart
                    data={chartData}
                    colors={chartColorsByLevelName(levelList.map((level) => ({
                      level_display_name: level.level_display_name,
                      color: level.color,
                    })))}
                  />
                </div>
              )}
            </div>
          </Spin>
          <div className={alertStyle.table}>
            <Tabs
              className={`${alertStyle.listTabs} shrink-0`}
              activeKey={activeTab}
              items={tabList}
              onChange={changeTab}
              tabBarExtraContent={{
                right: (
                  <div className="flex h-8 flex-nowrap items-center gap-3">
                    {isActiveAlarms && (
                      <Checkbox
                        checked={myAlarms}
                        onChange={(e) => {
                          const checked = e.target.checked;
                          setMyAlarms(checked);
                          saveSettings({ myAlarms: checked });
                        }}
                      >
                        {t('alarms.myAlarms')}
                      </Checkbox>
                    )}
                    <SearchFilter
                      attrList={alarmAttrList}
                      condition={searchCondition || undefined}
                      fieldStorageKey="alarm.list.searchField"
                      onSearch={onFilterSearch}
                    />
                    <DeclareIncident
                      rowData={selectedRowData}
                      onSuccess={onRefresh}
                    />
                    <AlarmAction
                      rowData={selectedRowData}
                      displayMode="dropdown"
                      showAll
                      onAction={onRefresh}
                    />
                  </div>
                ),
              }}
            />
            <div className="min-h-0 flex-1 overflow-hidden">
            <AlarmTable
              dataSource={tableData}
              pagination={pagination}
              loading={tableLoading}
              selectedRowKeys={selectedRowKeys}
              openAlertId={locatingAlert ? locateAlertId : ''}
              onSelectionChange={setSelectedRowKeys}
              onChange={handleTableChange}
              onRefresh={onRefresh}
            />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Alert;
