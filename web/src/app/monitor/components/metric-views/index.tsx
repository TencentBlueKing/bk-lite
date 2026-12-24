'use client';

import React, { useRef, useState, useEffect } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Segmented } from 'antd';
import TimeSelector from '@/components/time-selector';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import {
  TableDataItem,
  TimeSelectorDefaultValue,
  TimeValuesProps,
  IntegrationItem,
  MetricItem,
} from '@/app/monitor/types';
import { ViewDetailProps } from '@/app/monitor/types/view';
import { SearchParams } from '@/app/monitor/types/search';
import { renderChart, getRecentTimeRange } from '@/app/monitor/utils/common';
import { loadMonitorPluginsByObjectCached } from '@/app/monitor/utils/monitorPluginCache';
import { formatMonitorViewPluginTabs } from '@/app/monitor/utils/monitorViewPlugins';
import { calculateQueryStep } from '@/app/monitor/utils/queryStep';
import { attachGapIntervals, buildGapDetectionParams } from '@/app/monitor/utils/gapIntervals';
import dayjs, { Dayjs } from 'dayjs';
import { buildSearchTimeQueryParams } from '@/app/monitor/utils/searchTimeQuery';
import {
  MAX_CONCURRENT_METRIC_REQUESTS,
  executeMetricViewRequest,
} from '@/app/monitor/components/metric-views/metricRequestSlot';
import { useAiPageContext } from '@/components/ai-page-context';
import { buildMetricCatalogLines, metricCatalogSections } from '@/components/ai-page-context/metricCatalog';
import {
  HOST_PROCESS_FILTER_MAX,
  isHostMonitorObject,
  isHostProcessMetricsTab,
  resolveHostProcessMetricsTarget,
  resolveProcessNameFromInstance,
  withHostProcessMetricsTab,
} from '@/app/monitor/dashboards/objects/host/host-process-metrics-tab';
import { useMetricCatalog } from './useMetricCatalog';
import { MetricDirectoryFilters } from './directoryControls';
import { useMetricDirectoryCards } from './useMetricDirectoryCards';

const MYSQL_GROUP_NAME_MAP: Record<string, string> = {
  ConnStatus: '连接状态',
  KeyCache: '键缓存',
  TempTable: '临时表',
  InnoDBPerf: 'InnoDB 性能',
  Replication: '复制状态'
};

const MYSQL_METRIC_NAME_MAP: Record<string, string> = {
  mysql_process_list_threads_idle: '空闲线程数',
  mysql_process_list_threads_executing: '执行线程数',
  mysql_process_list_threads_sending_data: '发送数据线程数',
  mysql_process_list_threads_waiting_for_lock: '锁等待线程数',
  mysql_queries_rate: '查询吞吐速率',
  mysql_questions_rate: '请求语句速率',
  mysql_com_select_rate: '查询语句速率',
  mysql_com_insert_rate: '插入语句速率',
  mysql_com_update_rate: '更新语句速率',
  mysql_com_delete_rate: '删除语句速率',
  mysql_innodb_os_log_fsyncs_rate: 'Redo 刷盘',
  mysql_innodb_buffer_pool_read_requests_rate: '缓冲池读请求速率',
  mysql_innodb_buffer_pool_reads_rate: '缓冲池磁盘读取速率',
  mysql_buffer_pool_hit_ratio: '缓冲池命中率',
  mysql_buffer_pool_used_ratio: '缓冲池使用率',
  mysql_innodb_buffer_pool_pages_total: '缓冲池总页数',
  mysql_innodb_buffer_pool_pages_dirty: '缓冲池脏页数',
  mysql_innodb_buffer_pool_pages_free: '缓冲池空闲页数',
  mysql_key_reads_rate: '键缓存磁盘读取速率',
  mysql_key_read_requests_rate: '键缓存读取请求速率',
  mysql_key_cache_hit_ratio: '键缓存命中率',
  mysql_variables_innodb_buffer_pool_size: '缓冲池配置大小',
  mysql_variables_read_only: '只读状态',
  mysql_variables_super_read_only: '超级只读状态',
  mysql_variables_log_bin: '二进制日志状态',
  mysql_variables_log_slave_updates: '复制回放写入日志状态',
  mysql_innodb_data_fsyncs_rate: 'InnoDB 数据文件刷盘速率'
};

const normalizeMysqlDisplayName = (name = '') => name
  .replace(/QPS\s*\(Queries\)/gi, '查询吞吐速率')
  .replace(/Questions/gi, '请求语句')
  .replace(/Sending data/gi, '发送数据')
  .replace(/Locked/gi, '锁等待')
  .replace(/Sleep/gi, '空闲')
  .replace(/Query/gi, '执行')
  .replace(/SELECT/gi, '查询语句')
  .replace(/INSERT/gi, '插入语句')
  .replace(/UPDATE/gi, '更新语句')
  .replace(/DELETE/gi, '删除语句')
  .replace(/Buffer Pool/gi, '缓冲池')
  .replace(/Key Cache/gi, '键缓存')
  .replace(/Redo\s+Fsync/gi, 'Redo 刷盘')
  .replace(/Fsync/gi, '刷盘')
  .replace(/Read Only/gi, '只读状态')
  .replace(/Super Read Only/gi, '超级只读状态')
  .replace(/Log Bin/gi, '二进制日志状态')
  .replace(/Log Slave Updates/gi, '复制回放写入日志状态')
  .replace(/\s+/g, ' ')
  .trim();

const findPluginTabByCollectType = (
  responseData: IntegrationItem[],
  preferredCollectType?: 'snmp' | 'netflow' | 'sflow' | null,
): string | undefined => {
  if (!preferredCollectType) return undefined;
  if (preferredCollectType === 'snmp') {
    const snmpPlugin = responseData.find((item) => {
      const collectType = String(item.collect_type || '').trim().toLowerCase();
      const name = String(item.name || '').trim().toUpperCase();
      return collectType.startsWith('snmp') || name.includes('SNMP');
    });
    return snmpPlugin?.id != null ? String(snmpPlugin.id) : undefined;
  }
  const matched = responseData.find(
    (item) => String(item.collect_type || '').trim() === preferredCollectType,
  );
  return matched?.id != null ? String(matched.id) : undefined;
};

const MetricViews: React.FC<ViewDetailProps> = ({
  monitorObjectId,
  monitorObjectName,
  monitorObjectDisplayName,
  instanceId,
  instanceName,
  idValues,
  queryInstanceIdKeys,
  externalTimeValues,
  externalTimeDefaultValue,
  externalFrequence,
  externalRefreshSignal,
  collectionInterval,
  hideTimeSelector = false,
  onExternalXRangeChange,
  preferredCollectType,
}) => {
  const { isLoading } = useApiClient();
  const api = useMonitorApi();
  const {
    getEffectivePlugins,
    getMonitorObject,
    getMonitorPlugin,
    getInstanceList,
    lookupInstance
  } = api;
  const { post } = useApiClient();
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const [timeValues, setTimeValues] = useState<TimeValuesProps>({
    timeRange: [],
    originValue: 15
  });
  const [timeDefaultValue, setTimeDefaultValue] =
    useState<TimeSelectorDefaultValue>({
      selectValue: 15,
      rangePickerVaule: null
    });
  const [frequence, setFrequence] = useState<number>(0);
  const [plugins, setPlugins] = useState<{ label: string; value: string }[]>([]);
  const [processFilterOptions, setProcessFilterOptions] = useState<
    { label: string; value: string }[]
  >([]);
  const [processFilterLoading, setProcessFilterLoading] = useState(false);
  const lastExternalRefreshSignalRef = useRef<number | undefined>(externalRefreshSignal);
  const MAX_CONCURRENT_REQUESTS = MAX_CONCURRENT_METRIC_REQUESTS;
  const isMysqlView = String(monitorObjectName || '').toLowerCase() === 'mysql';
  const isHostView = isHostMonitorObject(monitorObjectName);
  const activeTimeValues = externalTimeValues || timeValues;
  const activeTimeDefaultValue = externalTimeDefaultValue || timeDefaultValue;
  const activeFrequence = typeof externalFrequence === 'number' ? externalFrequence : frequence;
  const hostLogicalId = String(idValues?.[0] || '').trim();
  const instanceOperatingSystemRef = useRef('');

  const isMetricVisibleForInstanceOs = (metric: MetricItem) => {
    const allowed = metric.view_config?.os;
    if (!Array.isArray(allowed) || allowed.length === 0) return true;
    const current = instanceOperatingSystemRef.current;
    if (!current) return true;
    return allowed.includes(current);
  };

  const getDisplayName = (item: { name?: string; display_name?: string }) => {
    const displayName = item.display_name || item.name || '--';
    if (!isMysqlView) {
      return displayName;
    }
    return MYSQL_METRIC_NAME_MAP[item.name || ''] || MYSQL_GROUP_NAME_MAP[displayName] || normalizeMysqlDisplayName(displayName);
  };

  const catalog = useMetricCatalog({
    view: 'detail',
    api,
    instanceId,
    monitorObject: monitorObjectId,
    isMetricVisibleForInstanceOs,
    getDisplayName,
  });
  const {
    activeTab, setActiveTab, onTabChange, getInitData, emptyCatalog, setLoading,
    processObjectId, setProcessObjectId, processPluginId, setProcessPluginId,
    processFilterNames, setProcessFilterNames, isProcessMetricsView, setHideEmpty,
    metricIds, favoriteObjectId, settleCatalog, beginRequest, refresh, disposeCatalog,
    setNeedsRefreshOnExpand,
    metricData,
  } = catalog;
  useEffect(() => {
    setHideEmpty(false);
  }, [instanceId]);

  const resolveQueryInstanceIdKeys = (metricKeys?: string[]) => {
    if (isProcessMetricsView) return ['instance_id'];
    if (queryInstanceIdKeys?.length) return queryInstanceIdKeys;
    return metricKeys || [];
  };

  useCurrentEffect(({ isCurrent }) => {
    if (!isProcessMetricsView || !processObjectId || !hostLogicalId) {
      setProcessFilterOptions([]);
      return;
    }
    setProcessFilterNames([]);
    const loadProcessOptions = async () => {
      setProcessFilterLoading(true);
      try {
        const data = await getInstanceList(processObjectId, {
          page_size: -1,
          vm_params: { instance_id: hostLogicalId }
        });
        if (!isCurrent()) return;
        const options: { label: string; value: string }[] = [];
        const seen = new Set<string>();
        (data?.results || []).forEach((item: Parameters<typeof resolveProcessNameFromInstance>[0]) => {
          const name = resolveProcessNameFromInstance(item);
          if (!name || seen.has(name)) return;
          seen.add(name);
          options.push({ label: name, value: name });
        });
        options.sort((a, b) => a.label.localeCompare(b.label));
        setProcessFilterOptions(options);
      } catch {
        if (isCurrent()) setProcessFilterOptions([]);
      } finally {
        if (isCurrent()) setProcessFilterLoading(false);
      }
    };
    loadProcessOptions();
    // getInstanceList 来自 hook，身份不稳定；仅随主机/进程对象/页签变化重载。
  }, [isProcessMetricsView, processObjectId, hostLogicalId]);

  useEffect(() => {
    if (isLoading) {
      return;
    }
    initPage();
  }, [isLoading, monitorObjectId, instanceId, preferredCollectType]);

  useEffect(() => {
    clearTimer();
    if (activeFrequence > 0) {
      timerRef.current = setInterval(() => {
        handleSearch('timer');
      }, activeFrequence);
    }
    return () => clearTimer();
  }, [activeFrequence, activeTimeValues, metricIds.join(','), activeTab]);

  useEffect(() => {
    handleSearch('refresh');
  }, [activeTimeValues]);

  // 组件卸载时取消所有请求
  useEffect(() => {
    return () => {
      disposeCatalog();
      clearTimer();
    };
  }, []);

  const initPage = async () => {
    if (!monitorObjectId || !instanceId) {
      setPlugins([]);
      setActiveTab('');
      emptyCatalog();
      setProcessObjectId('');
      setProcessPluginId('');
      setLoading(false);
      return;
    }

    setLoading(true);
    try {
      let responseData: IntegrationItem[] = [];

      // 外部已指定 queryInstanceIdKeys 时（纯进程对象视图）直接拉插件列表。
      if (queryInstanceIdKeys?.length && !isHostView) {
        try {
          const list = await loadMonitorPluginsByObjectCached(
            monitorObjectId,
            () =>
              getMonitorPlugin({
                monitor_object_id: monitorObjectId
              })
          );
          responseData = list as IntegrationItem[];
        } catch {
          responseData = [];
        }
      } else {
        try {
          const effective = await getEffectivePlugins(monitorObjectId, {
            instance_id: instanceId
          });
          responseData = Array.isArray(effective) ? effective : [];
        } catch {
          responseData = [];
        }
      }

      let _plugins: { label: string; value: string }[] =
        formatMonitorViewPluginTabs(responseData, {
          objectDisplayName:
            monitorObjectDisplayName || monitorObjectName || '',
        });

      let nextProcessObjectId = '';
      let nextProcessPluginId = '';
      if (isHostView) {
        const target = await resolveHostProcessMetricsTarget({
          getMonitorObject,
          getMonitorPlugin
        });
        if (target) {
          nextProcessObjectId = target.processObjectId;
          nextProcessPluginId = target.processPluginId;
          _plugins = withHostProcessMetricsTab(
            _plugins,
            true,
            target.processPluginLabel
          );
        }
      }
      setProcessObjectId(nextProcessObjectId);
      setProcessPluginId(nextProcessPluginId);

      let instanceOs = '';
      if (isHostView) {
        try {
          const lookup = await lookupInstance({ instance_id: String(instanceId) });
          const os = String(
            (lookup?.instance as { operating_system?: string } | undefined)?.operating_system || ''
          )
            .trim()
            .toLowerCase();
          if (os === 'linux' || os === 'windows') instanceOs = os;
        } catch {
          instanceOs = '';
        }
      }
      instanceOperatingSystemRef.current = instanceOs;

      setPlugins(_plugins);
      const preferredTab = findPluginTabByCollectType(responseData, preferredCollectType);
      const _activeTab = (preferredTab && _plugins.some((item) => item.value === preferredTab))
        ? preferredTab
        : (_plugins[0]?.value || '');
      setActiveTab(_activeTab);
      if (!_activeTab) {
        emptyCatalog();
        settleCatalog(`${favoriteObjectId}::${String(instanceId || '')}`);
        return;
      }
      await getInitData(_activeTab, {
        processObjectId: nextProcessObjectId,
        processPluginId: nextProcessPluginId
      });
    } catch {
      setPlugins([]);
      setActiveTab('');
      emptyCatalog();
      setProcessObjectId('');
      setProcessPluginId('');
    } finally {
      setLoading(false);
    }
  };

  const getParams = (item: MetricItem) => {
    const params: SearchParams = {
      monitor_object_id: isProcessMetricsView ? processObjectId : monitorObjectId,
      metric_id: item.id,
      instance_ids: isProcessMetricsView ? undefined : [String(instanceId)],
      scope: isProcessMetricsView
        ? {
          type: 'host_process',
          host_monitor_object_id: monitorObjectId,
          host_instance_id: instanceId,
          process_names: processFilterNames.slice(0, HOST_PROCESS_FILTER_MAX),
        }
        : undefined,
      source_unit: item.unit || ''
    };
    // 完整明细仍由搜索页查询（不带 card_budget）。
    params.card_budget = true;
    const recentTimeRange = getRecentTimeRange(activeTimeValues);
    const startTime = recentTimeRange.at(0);
    const endTime = recentTimeRange.at(1);
    if (Number.isFinite(startTime) && Number.isFinite(endTime)) {
      params.start = startTime;
      params.end = endTime;
      params.step = calculateQueryStep(params.start, params.end, collectionInterval);
    }
    return buildGapDetectionParams(params, collectionInterval);
  };

  const fetchSingleMetricData = async (
    metric: MetricItem,
    options?: { force?: boolean }
  ) => {
    const request = beginRequest(metric, options?.force);
    if (!request) return;
    const { slots, isCurrent, finish, onCancelled, onFailed, paint } = request;
    // 不再取消最早请求。超出并发上限的可视卡片在这里排队，直到有空槽。
    while (slots.size >= MAX_CONCURRENT_REQUESTS) {
      await new Promise((resolve) => window.setTimeout(resolve, 30));
      if (!isCurrent()) {
        finish();
        return;
      }
    }
    if (!isCurrent()) {
      finish();
      return;
    }
    // force 刷新时中止同指标旧请求，避免竞态覆盖。
    const previousController = slots.get(metric.id);
    if (previousController) {
      previousController.abort();
      slots.delete(metric.id);
    }
    const abortController = new AbortController();
    await executeMetricViewRequest({
      slots,
      metricId: metric.id,
      controller: abortController,
      post: () => {
        const params = getParams(metric);
        return post(
          `/monitor/api/metrics_instance/query_by_metric_range/`,
          params,
          {
            signal: abortController.signal,
            metricRequestSlot: true,
            // 全量指标并行展开时由卡片空态承接失败，避免同类 400 刷 toast。
            suppressErrorNotification: true,
          },
        );
      },
      handleResponse: (response) => {
        const instanceRow = [
          {
            instance_id_values: idValues,
            instance_name: instanceName,
            instance_id_keys: resolveQueryInstanceIdKeys(
              metric?.instance_id_keys || []
            ),
            dimensions: metric?.dimensions || [],
            title: metric?.display_name || '--'
          }
        ];
        const chartData = response?.data?.result || [];
        const displayUnit = response?.data?.unit || '';
        const seriesBudget = response?.data?.series_budget;
        const viewData = attachGapIntervals(
          renderChart(chartData, instanceRow),
          response?.data?.gaps || []
        );
        paint({ displayUnit, viewData, seriesBudget });
      },
      onCancelled,
      onFailed,
      onCurrentSettled: () => finish(abortController),
    });
  };

  const onTimeChange = (val: number[], originValue: number | null) => {
    setTimeValues({
      timeRange: val,
      originValue
    });
  };

  const clearTimer = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
  };

  const onFrequenceChange = (val: number) => {
    setFrequence(val);
  };

  const onRefresh = () => {
    setNeedsRefreshOnExpand(true);
    handleSearch('refresh');
  };

  const handleSearch = (type: 'refresh' | 'timer') => {
    refresh(type, fetchSingleMetricData);
  };

  useEffect(() => {
    if (externalRefreshSignal === undefined) {
      return;
    }

    if (lastExternalRefreshSignalRef.current === externalRefreshSignal) {
      return;
    }

    lastExternalRefreshSignalRef.current = externalRefreshSignal;
    handleSearch('refresh');
  }, [externalRefreshSignal]);

  const onXRangeChange = (arr: [Dayjs, Dayjs]) => {
    // 刷选只改时间。刷新效果会递增 resetCounter，过滤轮次只跟这一下走。
    if (externalTimeValues && onExternalXRangeChange) {
      onExternalXRangeChange(arr);
      return;
    }

    setTimeDefaultValue((pre) => ({
      ...pre,
      rangePickerVaule: arr,
      selectValue: 0
    }));
    const _times = arr.map((item) => dayjs(item).valueOf());
    setTimeValues({
      timeRange: _times,
      originValue: 0
    });
  };

  const linkToSearch = (row: TableDataItem) => {
    const processTab = isHostProcessMetricsTab(activeTab);
    const _row = {
      monitor_object: String(
        processTab ? processObjectId || monitorObjectId : monitorObjectId
      ),
      plugin_id: processTab ? processPluginId || activeTab : activeTab,
      instance_id: instanceId as string,
      metric_id: row.id ? String(row.id) : row.name,
      ...buildSearchTimeQueryParams(timeValues)
    };
    const queryString = new URLSearchParams(_row).toString();
    const url = `/monitor/search?${queryString}`;
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const linkToPolicy = (row: TableDataItem) => {
    const _row = {
      monitorName: monitorObjectName,
      monitorObjId: String(monitorObjectId),
      instanceId: instanceId as string,
      metricId: row.name,
      type: 'add'
    };
    const queryString = new URLSearchParams(_row).toString();
    const url = `/monitor/event/strategy/detail?${queryString}`;
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  useAiPageContext(() => {
    const built = buildMetricCatalogLines(metricData);
    const pluginLabel = plugins.find((item) => item.value === activeTab)?.label || '';
    return {
      app: 'monitor',
      url: window.location.href,
      title: document.title,
      sections: metricCatalogSections(built, [
        '正在查看全量指标',
        monitorObjectName ? `对象: ${monitorObjectName}` : '',
        instanceName ? `实例: ${instanceName}` : '',
        pluginLabel ? `插件: ${pluginLabel}` : '',
      ]),
      images: [],
    };
  });

  const cards = useMetricDirectoryCards({
    catalog: catalog.cards,
    className: 'groupList h-[calc(100vh-240px)] overflow-y-auto',
    instanceName,
    idValues,
    queryInstanceIdKeys,
    post, getParams, fetchSingleMetricData, linkToSearch, linkToPolicy, onXRangeChange,
  });
  return (
    <div className="w-full h-full">
      <Segmented
        className="mb-[16px]"
        value={activeTab}
        options={plugins}
        onChange={onTabChange}
      />
      <MetricDirectoryFilters
        catalog={catalog.controls}
        className={hideTimeSelector
          ? 'mb-[16px] flex w-full flex-wrap items-center gap-x-3 gap-y-2'
          : 'mb-[16px] flex flex-col gap-2'}
        processFilterLoading={processFilterLoading}
        processFilterOptions={processFilterOptions}
        timeSelector={!hideTimeSelector && (
          <TimeSelector
            defaultValue={activeTimeDefaultValue}
            onChange={onTimeChange}
            onFrequenceChange={onFrequenceChange}
            onRefresh={onRefresh}
          />
        )}
      />
      {cards}
    </div>
  );
};

export default MetricViews;
