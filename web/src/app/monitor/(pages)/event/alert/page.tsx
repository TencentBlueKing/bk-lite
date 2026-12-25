'use client';
import './register-alert-pilot';
import React, { useEffect, useState, useRef, useMemo, useCallback } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import {
  Alert as AntAlert,
  Button,
  Select,
  Tabs,
  Spin,
  Tooltip,
  Checkbox,
  Switch
} from 'antd';
import SearchActionBar from '@/components/search-action-bar';
import { StatusToneBadge, type StatusTone } from '@/app/monitor/utils/statusTone';
import useApiClient from '@/utils/request';
import { useTranslation } from '@/utils/i18n';
import Icon from '@/components/icon';
import { getRecentTimeRange } from '@/app/monitor/utils/common';
import { readAlertCreatedRange } from '@/app/monitor/utils/alertCreatedRange';
import { buildMonitorAlertListParams } from './alertListParams';
import { AlertCreatedRangeTag, formatAlertCreatedStamp, stripAlertCreatedRange } from './createdRangeTag';
import {
  ColumnItem,
  ModalRef,
  Pagination,
  TableDataItem,
  UserItem,
  TabItem,
  TimeSelectorDefaultValue,
  TimeValuesProps,
  TreeItem,
  ObjectItem
} from '@/app/monitor/types';
import { FiltersConfig } from '@/app/monitor/types/event';
import CustomTable from '@/components/custom-table';
import TimeSelector from '@/components/time-selector';
import StackedBarChart from '@/app/monitor/components/charts/stackedBarChart';
import AlertDetail from './alertDetail';
import AlertHandlerActions from './alertHandlerActions';
import { formatAlertHandlers } from './alertHandlerUtils';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useAlarmTabs, useStateList } from '@/app/monitor/hooks/event';
import {
  useLevelList,
  useStateMap,
  useAlertTypeMap
} from '@/app/monitor/hooks';
import dayjs, { Dayjs } from 'dayjs';
import { useCommon } from '@/app/monitor/context/common';
import alertStyle from './index.module.scss';
import { LEVEL_MAP } from '@/app/monitor/constants';
import useMonitorApi from '@/app/monitor/api/index';
import TreeSelector from '@/app/monitor/components/treeSelector';
import ResizableSidebar from '@/components/resizable-sidebar';
import { cloneDeep } from 'lodash';
import UserAvatar from '@/components/user-avatar';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { useHabitExpanded } from '@/hooks/useHabitExpanded';
import useMonitorUserHabitApi, {
  MONITOR_ALERT_CHART_HABIT_KEY
} from '@/app/monitor/api/userHabit';
import { useMonitorObjectQuery } from '@/app/monitor/hooks/useMonitorObjectQuery';
import {
  resolveMonitorObjectQueryId,
  resolveMonitorObjectTreeKey
} from '@/app/monitor/utils/monitorObjectQuery';
import { buildMonitorObjectSidebarTree } from '@/app/monitor/utils/monitorObject';
const { Option } = Select;

const alertLevelTone = (level: string): StatusTone => {
  if (level === 'critical' || level === 'error') return 'fail';
  if (level === 'warning') return 'warning';
  if (level === 'info') return 'primary';
  return 'neutral';
};

const alertStatusTone = (status: string): StatusTone => {
  if (status === 'new') return 'primary';
  if (status === 'recovered') return 'success';
  return 'neutral';
};

const Alert: React.FC = () => {
  const { isLoading, get } = useApiClient();
  const { getMonitorAlert, getMonitorObject } =
    useMonitorApi();
  const { getUserHabit, saveUserHabit } = useMonitorUserHabitApi();
  const { t } = useTranslation();
  const STATE_MAP = useStateMap();
  const ALERT_TYPE_MAP = useAlertTypeMap();
  const LEVEL_LIST = useLevelList();
  const stateList = useStateList();
  const tabs: TabItem[] = useAlarmTabs();
  const { convertToLocalizedTime } = useLocalizedTime();
  const commonContext = useCommon();
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const detailRef = useRef<ModalRef>(null);
  const userList: UserItem[] = commonContext?.userList || [];
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [chartLoading, setChartLoading] = useState<boolean>(false);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const [frequence, setFrequence] = useState<number>(0);
  const router = useRouter();
  const pathname = usePathname();
  const { syncObjectId, searchParams } = useMonitorObjectQuery();
  const [dismissedCreatedRange, setDismissedCreatedRange] = useState(false);
  const createdFromUrl = dismissedCreatedRange ? null : readAlertCreatedRange(searchParams);
  const [timeValues, setTimeValues] = useState<TimeValuesProps>(() => (
    createdFromUrl
      ? { timeRange: [createdFromUrl.startMs, createdFromUrl.endMs], originValue: null }
      : { timeRange: [], originValue: 10080 }
  ));
  const timeDefaultValue = (useRef<TimeSelectorDefaultValue>(
    createdFromUrl
      ? {
        selectValue: 0,
        rangePickerVaule: [dayjs(createdFromUrl.startMs), dayjs(createdFromUrl.endMs)]
      }
      : { selectValue: 10080, rangePickerVaule: null }
  )?.current || {}) as any;
  const alertAbortControllerRef = useRef<AbortController | null>(null);
  const alertRequestIdRef = useRef<number>(0);
  const chartAbortControllerRef = useRef<AbortController | null>(null);
  const chartRequestIdRef = useRef<number>(0);
  const [filters, setFilters] = useState<FiltersConfig>({
    level: [],
    state: []
  });
  const [activeTab, setActiveTab] = useState<string>('activeAlarms');
  const [chartData, setChartData] = useState<Record<string, any>[]>([]);
  const loadChartHabit = useCallback(
    () => getUserHabit(MONITOR_ALERT_CHART_HABIT_KEY),
    [getUserHabit]
  );
  const saveChartHabit = useCallback(
    (value: { expanded: boolean }) =>
      saveUserHabit(MONITOR_ALERT_CHART_HABIT_KEY, value),
    [saveUserHabit]
  );
  const [chartExpanded, onChartToggle] = useHabitExpanded({
    enabled: !isLoading,
    load: loadChartHabit,
    save: saveChartHabit
  });
  const [treeLoading, setTreeLoading] = useState<boolean>(false);
  const [treeLoadError, setTreeLoadError] = useState(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [objects, setObjects] = useState<ObjectItem[]>([]);
  const [treeData, setTreeData] = useState<TreeItem[]>([]);
  const [objectId, setObjectId] = useState<React.Key>('');
  const [defaultSelectObj, setDefaultSelectObj] = useState<React.Key>('');
  const [myAlert, setMyAlert] = useState(false);
  const [noticeFailedOnly, setNoticeFailedOnly] = useState(false);
  const noticeFailedRef = useRef(false);
  const instanceIdFilter = String(searchParams.get('instanceId') || '').trim();

  const columns: ColumnItem[] = [
    {
      title: t('monitor.events.level'),
      dataIndex: 'level',
      key: 'level',
      width: 90,
      lockWidth: true,
      render: (_, { level }) => (
        <StatusToneBadge
          tone={alertLevelTone(level)}
          label={LEVEL_LIST.find((item) => item.value === level)?.label || '--'}
        />
      )
    },
    {
      title: t('common.time'),
      dataIndex: 'updated_at',
      key: 'updated_at',
      width: 180,
      lockWidth: true,
      sorter: (a: any, b: any) => a.id - b.id,
      render: (_, { updated_at }) => (
        <>{updated_at ? convertToLocalizedTime(updated_at) : '--'}</>
      )
    },
    {
      title: t('monitor.events.alertName'),
      dataIndex: 'content',
      key: 'content',
      width: 220
    },
    {
      title: t('monitor.events.alertType'),
      dataIndex: 'alert_type',
      key: 'alert_type',
      width: 100,
      lockWidth: true,
      render: (_, { alert_type }) => (
        <StatusToneBadge tone="neutral" label={ALERT_TYPE_MAP[alert_type] || '--'} />
      )
    },
    {
      title: t('monitor.asset'),
      dataIndex: 'monitor_instance_name',
      key: 'monitor_instance_name',
      width: 180,
      render: (_, record) => (
        <Button
          type="link"
          className="h-auto max-w-full px-0"
          onClick={() => {
            const params = new URLSearchParams({
              object_id: String(record.policy?.monitor_object || ''),
              chain_instance: String(record.monitor_instance_id || ''),
              chain_hop: 'notice',
              alert_id: String(record.id || '')
            });
            router.push(`/monitor/view?${params.toString()}`);
          }}
        >
          <EllipsisWithTooltip
            text={record.monitor_instance_name || '--'}
            className="min-w-0 truncate"
          />
        </Button>
      )
    },
    {
      title: t('monitor.events.assetType'),
      dataIndex: 'assetType',
      key: 'assetType',
      width: 120,
      lockWidth: true,
      render: (_, record) => <>{showObjName(record)}</>
    },
    {
      title: t('monitor.events.state'),
      dataIndex: 'status',
      key: 'status',
      width: 130,
      lockWidth: true,
      render: (_, { status }) => (
        <StatusToneBadge tone={alertStatusTone(status)} label={STATE_MAP[status]} />
      )
    },
    {
      title: t('monitor.events.noticeSetting'),
      dataIndex: 'notify',
      key: 'notify',
      width: 100,
      lockWidth: true,
      render: (_, record) => (
        <>
          {t(
            `monitor.events.${
              record.policy?.notice ? 'notified' : 'unnotified'
            }`
          )}
        </>
      )
    },
    {
      title: t('monitor.events.noticeResult'),
      dataIndex: 'notice_result',
      key: 'notice_result',
      width: 140,
      render: (_, record) => {
        const result = record.notice_result as
          | { state?: string; failed?: number; total?: number; failed_channels?: string[] }
          | undefined;
        if (!result?.state) return <>--</>;
        const total = result.total ?? 0;
        const failed = result.failed ?? 0;
        if (result.state === 'partial_failed') {
          const channels = result.failed_channels?.length ? ` · ${result.failed_channels.join('、')}` : '';
          return <StatusToneBadge tone="warning" label={`${failed}/${total}${channels}`} />;
        }
        if (result.state === 'all_failed' || result.state === 'all_success') {
          return (
            <StatusToneBadge
              tone={result.state === 'all_failed' ? 'fail' : 'success'}
              label={`${t(`monitor.events.noticeState.${result.state}`)} ${result.state === 'all_failed' ? failed : total}/${total}`}
            />
          );
        }
        return <StatusToneBadge tone="neutral" label={t(`monitor.events.noticeState.${result.state}`)} />;
      }
    },
    {
      title: t('monitor.events.handler'),
      dataIndex: 'handlers',
      key: 'handlers',
      width: 120,
      lockWidth: true,
      render: (_: unknown, record: TableDataItem) => {
        const text = formatAlertHandlers(
          record.handlers,
          record.handlers_display,
          userList
        );
        return text !== '--' ? (
          <UserAvatar userName={text} size="small" />
        ) : (
          <>--</>
        );
      }
    },
    {
      title: t('common.action'),
      key: 'action',
      dataIndex: 'action',
      width: 220,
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
          <AlertHandlerActions
            record={record}
            closeText={t('common.close')}
            onSuccess={onRefresh}
          />
        </>
      )
    }
  ];

  const isActiveAlarm = useMemo(() => {
    return activeTab === 'activeAlarms';
  }, [activeTab]);

  const activeStateList = useMemo(() => {
    const filterArr = isActiveAlarm ? ['new'] : ['recovered', 'closed'];
    return stateList.filter((item) => filterArr.includes(item.value));
  }, [stateList, isActiveAlarm]);

  useEffect(() => {
    if (!frequence) {
      clearTimer();
      return;
    }
    timerRef.current = setInterval(() => {
      if (objectId) {
        getAssetInsts('timer');
        getChartData('timer');
      }
    }, frequence);
    return () => {
      clearTimer();
    };
  }, [
    frequence,
    timeValues,
    objectId,
    appliedSearch,
    pagination.current,
    pagination.pageSize,
    instanceIdFilter,
    dismissedCreatedRange
  ]);

  useEffect(() => {
    if (isLoading || !objectId) return;
    getAssetInsts('refresh');
  }, [
    isLoading,
    timeValues,
    objectId,
    pagination.current,
    pagination.pageSize,
    instanceIdFilter,
    dismissedCreatedRange
  ]);

  useEffect(() => {
    if (isLoading || !objectId) return;
    getChartData('refresh');
  }, [isLoading, timeValues, objectId, instanceIdFilter, dismissedCreatedRange]);

  useEffect(() => {
    if (isLoading) return;
    getObjects();
  }, [isLoading]);

  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  const changeTab = (val: string) => {
    setActiveTab(val);
    const filtersConfig = {
      level: [],
      state: []
    };
    setFilters(filtersConfig);
    setSearchText('');
    setAppliedSearch('');
    getAssetInsts('refresh', { tab: val, filtersConfig, text: 'clear' });
    getChartData('refresh', { tab: val, filtersConfig });
  };

  const getObjects = async () => {
    setTreeLoading(true);
    setTreeLoadError(false);
    try {
      const data: ObjectItem[] = await getMonitorObject({
        add_policy_count: true
      });
      setObjects(data);
      const _treeData = getTreeData(cloneDeep(data));
      setTreeData(_treeData);
      setDefaultSelectObj(
        resolveMonitorObjectTreeKey(
          data,
          resolveMonitorObjectQueryId({
            searchParams,
            objects: data,
            allowAll: true,
            fallback: 'all'
          }),
          'all'
        )
      );
    } catch {
      setTreeLoadError(true);
      setObjects([]);
      setTreeData([]);
    } finally {
      setTreeLoading(false);
    }
  };

  const getTreeData = (data: ObjectItem[]): TreeItem[] => {
    const tree = buildMonitorObjectSidebarTree(data, (item) => ({
      title: item.display_name || '--',
      label: item.name || '--',
      key: item.id,
      icon: item.icon,
      children: []
    }));
    return [
      {
        title: t('common.all'),
        key: 'all',
        children: []
      },
      ...tree
    ];
  };

  const clearTimer = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
  };

  const getParams = (tab: string, filtersMap: FiltersConfig, mine = myAlert) => (
    buildMonitorAlertListParams({
      tab,
      filters: filtersMap,
      mine: mine ?? myAlert,
      recentTimeRange: getRecentTimeRange(timeValues),
      objectId,
      searchText: appliedSearch,
      page: pagination.current,
      pageSize: pagination.pageSize,
      instanceId: instanceIdFilter,
      createdFromUrl: Boolean(createdFromUrl),
      noticeFailed: noticeFailedRef.current
    })
  );

  const showObjName = (row: TableDataItem) => {
    return (
      objects.find((item) => item.id === row.policy?.monitor_object)
        ?.display_name || '--'
    );
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const getAssetInsts = async (
    type: string,
    extra?: {
      text?: string;
      tab?: string;
      filtersConfig?: FiltersConfig;
      myAlert?: boolean;
    }
  ) => {
    alertAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    alertAbortControllerRef.current = abortController;
    const currentRequestId = ++alertRequestIdRef.current;
    const params: any = getParams(
      extra?.tab || activeTab,
      extra?.filtersConfig || filters,
      extra?.myAlert
    );
    if (extra?.text === 'clear') {
      params.content = '';
    } else if (typeof extra?.text === 'string') {
      params.content = extra.text;
    }
    try {
      setTableLoading(type !== 'timer');
      if (type !== 'timer') setListLoadError(false);
      const data = await getMonitorAlert(params, {
        signal: abortController.signal
      });
      if (currentRequestId !== alertRequestIdRef.current) return;
      setTableData(data.results || []);
      setListLoadError(false);
      setPagination((pre) => ({
        ...pre,
        total: data.count || 0
      }));
    } catch (error: any) {
      if (currentRequestId !== alertRequestIdRef.current) return;
      if (
        error?.name === 'CanceledError' ||
        error?.code === 'ERR_CANCELED' ||
        abortController.signal.aborted
      ) {
        return;
      }
      setListLoadError(true);
    } finally {
      if (currentRequestId === alertRequestIdRef.current) {
        setTableLoading(false);
      }
    }
  };

  const getChartData = async (
    type: string,
    extra?: {
      tab?: string;
      filtersConfig?: FiltersConfig;
      myAlert?: boolean;
    }
  ) => {
    chartAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    chartAbortControllerRef.current = abortController;
    const currentRequestId = ++chartRequestIdRef.current;
    const params = getParams(
      extra?.tab || activeTab,
      extra?.filtersConfig || filters,
      extra?.myAlert
    );
    const chartParams: any = cloneDeep(params);
    delete chartParams.page;
    delete chartParams.page_size;
    chartParams.content = '';
    chartParams.type = 'count';
    try {
      setChartLoading(type !== 'timer');
      const data = await getMonitorAlert(chartParams, {
        signal: abortController.signal
      });
      if (currentRequestId !== chartRequestIdRef.current) return;
      setChartData(
        processDataForStackedBarChart(
          (data.results || []).filter((item: TableDataItem) => !!item.level)
        ) as any
      );
    } finally {
      if (currentRequestId === chartRequestIdRef.current) {
        setChartLoading(false);
      }
    }
  };

  const onFrequenceChange = (val: number) => {
    setFrequence(val);
  };

  const onRefresh = () => {
    getAssetInsts('refresh');
    getChartData('refresh');
  };

  const openAlertDetail = async (row: TableDataItem) => {
    let detail = row;
    try {
      const loaded = await get(`/monitor/api/monitor_alert/${String(row.id)}/`);
      if (loaded && typeof loaded === 'object') {
        detail = { ...row, ...loaded };
      }
    } catch {
      detail = row;
    }
    detailRef.current?.showModal({
      title: t('monitor.events.alertDetail'),
      type: 'add',
      form: {
        ...detail,
        alertTitle: showObjName(row)
      }
    });
  };

  const onTimeChange = (val: number[], originValue: number | null) => {
    setTimeValues({
      timeRange: val,
      originValue
    });
  };

  const processDataForStackedBarChart = (
    data: TableDataItem,
    desiredSegments = 12
  ) => {
    if (!data?.length) return [];
    // 1. 找到最早时间和最晚时间
    const timestamps = data.map((item: TableDataItem) =>
      dayjs(item.created_at)
    );
    const minTime = timestamps.reduce(
      (min: Dayjs, curr: Dayjs) => (curr.isBefore(min) ? curr : min),
      timestamps[0]
    ); // 最早时间
    const maxTime = timestamps.reduce(
      (max: Dayjs, curr: Dayjs) => (curr.isAfter(max) ? curr : max),
      timestamps[0]
    ); // 最晚时间
    // 2. 计算时间跨度（以分钟为单位）
    const totalMinutes = maxTime.diff(minTime, 'minute');
    // 3. 动态计算时间区间（每段的分钟数）
    const intervalMinutes = Math.max(
      Math.ceil(totalMinutes / desiredSegments),
      1
    ); // 确保 intervalMinutes 至少为 1
    // 4. 按动态时间区间划分数据
    const groupedData = data.reduce(
      (acc: TableDataItem, curr: TableDataItem) => {
        // 根据 created_at 时间戳，计算所属时间区间
        const timestamp = dayjs(curr.created_at).startOf('minute'); // 转为分钟级别时间戳
        const roundedTime = convertToLocalizedTime(
          minTime.add(
            Math.floor(timestamp.diff(minTime, 'minute') / intervalMinutes) *
              intervalMinutes,
            'minute'
          )
        );
        if (!acc[roundedTime]) {
          acc[roundedTime] = {
            time: roundedTime,
            critical: 0,
            error: 0,
            warning: 0
          };
        }
        // 根据 level 统计数量
        if (curr.level === 'critical') {
          acc[roundedTime].critical += 1;
        } else if (curr.level === 'error') {
          acc[roundedTime].error += 1;
        } else if (curr.level === 'warning') {
          acc[roundedTime].warning += 1;
        }
        return acc;
      },
      {}
    );
    // 5. 将分组后的对象转为数组
    return Object.values(groupedData).sort(
      (a: any, b: any) => dayjs(b.time).valueOf() - dayjs(a.time).valueOf()
    );
  };

  const onFilterChange = (
    checkedValues: string[],
    field: keyof FiltersConfig
  ) => {
    const filtersConfig = cloneDeep(filters);
    filtersConfig[field] = checkedValues;
    setFilters(filtersConfig);
    getAssetInsts('refresh', { filtersConfig });
    getChartData('refresh', { filtersConfig });
  };

  const clearCreatedRange = () => {
    setDismissedCreatedRange(true);
    timeDefaultValue.selectValue = 10080;
    timeDefaultValue.rangePickerVaule = null;
    setTimeValues({ timeRange: [], originValue: 10080 });
    const next = stripAlertCreatedRange(searchParams);
    const query = next.toString();
    router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
  };

  const handleSearch = (text: string) => {
    setSearchText(text);
    setAppliedSearch(text);
    if (pagination.current !== 1) {
      setPagination((prev) => ({ ...prev, current: 1 }));
      return;
    }
    getAssetInsts('refresh', { text: text || 'clear' });
  };

  const cancelAllRequests = () => {
    alertAbortControllerRef.current?.abort();
    chartAbortControllerRef.current?.abort();
  };

  const handleObjectChange = async (id: string) => {
    cancelAllRequests();
    setObjectId(id);
    syncObjectId(id);
  };

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 max-w-full flex-1 flex-col">
      <div className={alertStyle.alert}>
        <ResizableSidebar collapseStorageKey="monitor.event.alert.sidebarCollapsed">
          <div className={alertStyle.filters}>
            <TreeSelector
              loading={treeLoading}
              showAllMenu
              data={treeData}
              defaultSelectedKey={defaultSelectObj as string}
              onNodeSelect={handleObjectChange}
            />
          </div>
        </ResizableSidebar>
        <div className={alertStyle.alarmList}>
          <div className={alertStyle.searchPanel}>
          <Tabs className="shrink-0" activeKey={activeTab} items={tabs} onChange={changeTab} />
          <div className={alertStyle.searchCondition}>
            <div className={alertStyle.condition}>
              <ul className="flex min-w-0 flex-1 items-center">
                <li className="mr-3 shrink-0 font-medium">
                  {t('monitor.search.searchCriteria')}
                </li>
                <li className="mr-[8px] flex items-center">
                  <span className="mr-[8px] text-[12px] text-[var(--color-text-3)]">
                    {t('monitor.events.level')}
                  </span>
                  <Select
                    style={{ width: 200 }}
                    dropdownStyle={{ width: 130 }}
                    showSearch
                    allowClear
                    mode="multiple"
                    optionFilterProp="label"
                    maxTagCount="responsive"
                    value={filters.level}
                    onChange={(val) => onFilterChange(val, 'level')}
                  >
                    {LEVEL_LIST.map((item) => (
                      <Option
                        key={item.value}
                        value={item.value}
                        label={item.label}
                      >
                        <StatusToneBadge
                          tone={alertLevelTone(String(item.value))}
                          label={
                            LEVEL_LIST.find((tex) => tex.value === item.value)
                              ?.label || '--'
                          }
                        />
                      </Option>
                    ))}
                  </Select>
                </li>
                <li className="mr-[8px] flex items-center">
                  <span className="mr-[8px] text-[12px] text-[var(--color-text-3)]">
                    {t('monitor.events.state')}
                  </span>
                  <Select
                    style={{ width: 200 }}
                    showSearch
                    allowClear
                    mode="multiple"
                    optionFilterProp="label"
                    maxTagCount="responsive"
                    value={filters.state}
                    onChange={(val) => onFilterChange(val, 'state')}
                    options={activeStateList}
                  ></Select>
                </li>
                <li className="mr-[8px] flex items-center">
                  <Checkbox
                    checked={noticeFailedOnly}
                    onChange={(event) => {
                      noticeFailedRef.current = event.target.checked;
                      setNoticeFailedOnly(event.target.checked);
                      getAssetInsts('refresh');
                      getChartData('refresh');
                    }}
                  >
                    {t('monitor.events.noticeFailedOnly')}
                  </Checkbox>
                </li>
                {createdFromUrl ? (
                  <li className="flex items-center">
                    <AlertCreatedRangeTag
                      window={createdFromUrl}
                      text={t('monitor.events.createdRangeTag', '时间范围：{start} 至 {end}', {
                        start: formatAlertCreatedStamp(createdFromUrl.startMs),
                        end: formatAlertCreatedStamp(createdFromUrl.endMs)
                      })}
                      onClear={clearCreatedRange}
                    />
                  </li>
                ) : null}
              </ul>
              <TimeSelector
                defaultValue={timeDefaultValue}
                onlyRefresh={isActiveAlarm}
                onChange={onTimeChange}
                onFrequenceChange={onFrequenceChange}
                onRefresh={onRefresh}
              />
            </div>
          </div>
          </div>
          <Spin spinning={chartLoading} wrapperClassName="shrink-0">
            <div className={alertStyle.chartWrapper}>
              <div className={alertStyle.chartHeader}>
                <span className="inline-flex items-center gap-1 text-[14px] text-[var(--color-text-1)]">
                  <span className="font-semibold">{t('monitor.events.distributionMap')}</span>
                  <Tooltip
                    placement="top"
                    title={t(`monitor.events.${activeTab}MapTips`)}
                  >
                    <button
                      type="button"
                      className="inline-flex cursor-pointer items-center border-0 bg-transparent p-0 leading-none text-[var(--color-text-3)]"
                      aria-label={t(`monitor.events.${activeTab}MapTips`)}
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
                  aria-label={t('monitor.events.distributionMap')}
                  checked={chartExpanded}
                  onChange={onChartToggle}
                />
              </div>
              {chartExpanded ? (
                <div className={alertStyle.chart}>
                  <StackedBarChart data={chartData} colors={LEVEL_MAP as any} />
                </div>
              ) : null}
            </div>
          </Spin>
          <div className={alertStyle.tablePanel}>
          <div className={alertStyle.table}>
            <SearchActionBar
              layout="split"
              spacing="flush"
              className="mb-4"
              searchProps={{
                allowClear: true,
                placeholder: t('monitor.events.searchAlertContent'),
                value: searchText,
                onChange: (e) => setSearchText(e.target.value),
                onSearch: handleSearch,
              }}
              filters={(
                <Checkbox
                  checked={myAlert}
                  onChange={(event) => {
                    const checked = event.target.checked;
                    setMyAlert(checked);
                    getAssetInsts('refresh', { myAlert: checked });
                    getChartData('refresh', { myAlert: checked });
                  }}
                >
                  {t('monitor.events.myAlert')}
                </Checkbox>
              )}
            />
            <div className="min-h-0 flex-1 overflow-hidden">
            {treeLoadError ? (
              <AntAlert
                type="error"
                showIcon
                message={t('common.loadFailed')}
                action={(
                  <Button size="small" onClick={() => void getObjects()}>
                    {t('common.retry')}
                  </Button>
                )}
              />
            ) : (
            <>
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
              className="w-full"
              columns={columns}
              dataSource={tableData}
              pagination={pagination}
              loading={tableLoading}
              rowKey="id"
              onChange={handleTableChange}
            />
            )}
            </>
            )}
            </div>
          </div>
          </div>
        </div>
      </div>
      <AlertDetail
        ref={detailRef}
        objects={objects}
        userList={userList}
        onSuccess={() => getAssetInsts('refresh')}
      />
    </div>
  );
};

export default Alert;
