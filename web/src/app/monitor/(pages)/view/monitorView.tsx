'use client';

import React, { useRef, useState, useEffect } from 'react';
import { Segmented } from 'antd';
import TimeSelector from '@/components/time-selector';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import { TableDataItem, TimeSelectorDefaultValue, TimeValuesProps, MetricItem } from '@/app/monitor/types';
import { ViewModalProps } from '@/app/monitor/types/view';
import { SearchParams } from '@/app/monitor/types/search';
import { renderChart } from '@/app/monitor/utils/common';
import { calculateQueryStep } from '@/app/monitor/utils/queryStep';
import { attachGapIntervals, buildGapDetectionParams } from '@/app/monitor/utils/gapIntervals';
import dayjs, { Dayjs } from 'dayjs';
import { INIT_VIEW_MODAL_FORM } from '@/app/monitor/constants/view';
import { createMetricQueryWindow } from '@/app/monitor/components/metric-views/queryWindow';
import { buildSearchTimeQueryParams } from '@/app/monitor/utils/searchTimeQuery';
import {
  HOST_PROCESS_FILTER_MAX,
  HOST_PROCESS_METRICS_TAB,
  isHostMonitorObject,
  isHostProcessMetricsTab,
  resolveHostProcessMetricsTarget,
  resolveProcessNameFromInstance,
  withHostProcessMetricsTab,
} from '@/app/monitor/dashboards/objects/host/host-process-metrics-tab';
import {
  MAX_CONCURRENT_REQUESTS,
  releaseMetricRequestSlot,
  runMetricRangeQuery,
  waitForAvailableMetricSlot,
} from './metricRequestSlot';
import { useMetricCatalog } from '@/app/monitor/components/metric-views/useMetricCatalog';
import { MetricDirectoryFilters } from '@/app/monitor/components/metric-views/directoryControls';
import { useMetricDirectoryCards } from '@/app/monitor/components/metric-views/useMetricDirectoryCards';

const MonitorView: React.FC<ViewModalProps> = ({
  monitorObject,
  monitorName,
  plugins,
  form = INIT_VIEW_MODAL_FORM,
  preferredMetricKey,
  preferredProcessName,
}) => {
  const { isLoading } = useApiClient();
  const { post } = useApiClient();
  const api = useMonitorApi();
  const { getMonitorObject, getMonitorPlugin, getInstanceList } = api;
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const [timeValues, setTimeValues] = useState<TimeValuesProps>({
    timeRange: [],
    originValue: 15,
  });
  const [activeQueryWindow, setActiveQueryWindow] = useState(() =>
    createMetricQueryWindow({ timeRange: [], originValue: 15 })
  );
  const activeQueryWindowRef = useRef(activeQueryWindow);
  const [timeDefaultValue, setTimeDefaultValue] =
    useState<TimeSelectorDefaultValue>({
      selectValue: 15,
      rangePickerVaule: null,
    });
  const [frequence, setFrequence] = useState<number>(0);
  const [tabOptions, setTabOptions] = useState(plugins);
  const [processFilterOptions, setProcessFilterOptions] = useState<
    { label: string; value: string }[]
  >([]);
  const [processFilterLoading, setProcessFilterLoading] = useState(false);
  const preferredProcessNameRef = useRef(preferredProcessName);
  preferredProcessNameRef.current = preferredProcessName;
  const hostLogicalId = String(form?.instance_id_values?.[0] || '').trim();
  const instanceOperatingSystem = String(
    (form as { operating_system?: string })?.operating_system || ''
  )
    .trim()
    .toLowerCase();

  const isMetricVisibleForInstanceOs = (metric: MetricItem) => {
    const allowed = metric.view_config?.os;
    if (!Array.isArray(allowed) || allowed.length === 0) return true;
    if (!instanceOperatingSystem) return true;
    return allowed.includes(instanceOperatingSystem);
  };

  const catalog = useMetricCatalog({
    view: 'modal',
    api,
    instanceId: form?.instance_id,
    monitorObject,
    isMetricVisibleForInstanceOs,
  });
  const {
    activeTab, setActiveTab, onTabChange, getInitData, emptyCatalog, setLoading,
    processObjectId, setProcessObjectId, processPluginId, setProcessPluginId,
    processFilterNames, setProcessFilterNames, isProcessMetricsView, setHideEmpty,
    metricIds, favoriteObjectId, settleCatalog, beginRequest, refresh, disposeCatalog,
    setNeedsRefreshOnExpand,
    originMetricData, viewInstanceId, handleMetricIdChange, handleProcessFilterChange,
  } = catalog;
  useEffect(() => {
    setHideEmpty(false);
  }, [form?.instance_id, monitorObject]);

  const snapshotActiveQueryWindow = () => {
    const nextQueryWindow = createMetricQueryWindow(timeValues);
    activeQueryWindowRef.current = nextQueryWindow;
    setActiveQueryWindow(nextQueryWindow);
  };

  useEffect(() => {
    if (isLoading) {
      return;
    }
    if (!form?.instance_id_values.length) {
      return;
    }

    let active = true;
    const bootstrap = async () => {
      let nextOptions = plugins;
      let nextProcessObjectId = '';
      let nextProcessPluginId = '';
      if (isHostMonitorObject(monitorName)) {
        const target = await resolveHostProcessMetricsTarget({
          getMonitorObject,
          getMonitorPlugin
        });
        if (target) {
          nextProcessObjectId = target.processObjectId;
          nextProcessPluginId = target.processPluginId;
          nextOptions = withHostProcessMetricsTab(
            plugins,
            true,
            target.processPluginLabel
          );
        }
      }
      if (!active) return;
      setProcessObjectId(nextProcessObjectId);
      setProcessPluginId(nextProcessPluginId);
      setTabOptions(nextOptions);

      const preferredProcess = preferredProcessNameRef.current?.trim();
      const processTabAvailable = nextOptions.some(
        (item) => String(item.value) === HOST_PROCESS_METRICS_TAB,
      );
      const _activeTab = preferredProcess && processTabAvailable
        ? HOST_PROCESS_METRICS_TAB
        : nextOptions[0]?.value || '';
      if (preferredProcess) {
        setProcessFilterNames([preferredProcess]);
      }
      setActiveTab(_activeTab);
      if (!_activeTab) {
        emptyCatalog();
        setLoading(false);
        settleCatalog(`${favoriteObjectId}::${viewInstanceId}`);
        return;
      }
      setNeedsRefreshOnExpand(true);
      getInitData(_activeTab, {
        processObjectId: nextProcessObjectId,
        processPluginId: nextProcessPluginId
      });
    };

    void bootstrap();
    return () => {
      active = false;
    };
  }, [isLoading, form, plugins, monitorName]);

  useEffect(() => {
    clearTimer();
    if (frequence > 0) {
      timerRef.current = setInterval(() => {
        handleSearch('timer');
      }, frequence);
    }
    return () => clearTimer();
  }, [frequence, timeValues, metricIds.join(','), activeTab]);

  useEffect(() => {
    handleSearch('refresh');
  }, [timeValues]);

  // 组件卸载时取消所有请求
  useEffect(() => {
    return () => {
      disposeCatalog();
      clearTimer();
    };
  }, []);

  useEffect(() => {
    if (!isProcessMetricsView || !processObjectId || !hostLogicalId) {
      setProcessFilterOptions([]);
      return;
    }
    let active = true;
    setProcessFilterNames((current) => {
      const preferred = preferredProcessNameRef.current?.trim();
      if (preferred) return [preferred];
      return current.length ? [] : current;
    });
    const loadProcessOptions = async () => {
      setProcessFilterLoading(true);
      try {
        const data = await getInstanceList(processObjectId, {
          page_size: -1,
          vm_params: { instance_id: hostLogicalId },
        });
        if (!active) return;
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
        if (active) setProcessFilterOptions([]);
      } finally {
        if (active) setProcessFilterLoading(false);
      }
    };
    loadProcessOptions();
    return () => {
      active = false;
    };
  }, [isProcessMetricsView, processObjectId, hostLogicalId]);

  const getParams = (item: MetricItem) => {
    const processView = isHostProcessMetricsTab(activeTab);
    const params: SearchParams = {
      monitor_object_id: processView ? processObjectId : monitorObject,
      metric_id: item.id,
      instance_ids: processView ? undefined : [String(form.instance_id)],
      scope: processView
        ? {
          type: 'host_process',
          host_monitor_object_id: monitorObject,
          host_instance_id: form.instance_id,
          process_names: processFilterNames.slice(0, HOST_PROCESS_FILTER_MAX),
        }
        : undefined,
      source_unit: item.unit || '',
    };
    params.card_budget = true;
    const queryWindow = activeQueryWindowRef.current;
    if (queryWindow) {
      params.start = queryWindow.startMs;
      params.end = queryWindow.endMs;
      params.step = calculateQueryStep(
        params.start,
        params.end,
        (form as { interval?: unknown })?.interval
      );
    }
    return buildGapDetectionParams(params, (form as { interval?: unknown })?.interval);
  };

  const fetchSingleMetricData = async (
    metric: MetricItem,
    options?: { force?: boolean }
  ) => {
    const request = beginRequest(metric, options?.force);
    if (!request) return;
    const { slots, isCurrent, finish, onCancelled, onFailed, paint } = request;
    const canOccupy = await waitForAvailableMetricSlot(
      slots, isCurrent, { maxConcurrent: MAX_CONCURRENT_REQUESTS }
    );
    if (!canOccupy) {
      finish();
      return;
    }
    const previousController = slots.get(metric.id);
    if (previousController) {
      previousController.abort();
      releaseMetricRequestSlot(
        slots,
        metric.id,
        previousController
      );
    }
    const abortController = new AbortController();
    const outcome = await runMetricRangeQuery({
      slots,
      metricId: metric.id,
      controller: abortController,
      postQuery: async () => {
        const params = getParams(metric);
        return post(
          `/monitor/api/metrics_instance/query_by_metric_range/`,
          params,
          {
            signal: abortController.signal,
            // 全量指标并行展开时由卡片空态承接失败，避免同类 400 刷 toast。
            suppressErrorNotification: true,
          },
        );
      },
      handleResponse: (response) => {
        try {
          const instanceRow = [
            {
              instance_id_values: form.instance_id_values,
              instance_name: form.instance_name,
              instance_id_keys: isHostProcessMetricsTab(activeTab)
                ? ['instance_id']
                : metric?.instance_id_keys || [],
              dimensions: metric?.dimensions || [],
              title: metric?.display_name || '--',
            },
          ];
          const chartData = response?.data?.result || [];
          const displayUnit = response?.data?.unit || '';
          const seriesBudget = response?.data?.series_budget;
          const viewData = attachGapIntervals(
            renderChart(chartData, instanceRow),
            response?.data?.gaps || []
          );
          paint({ displayUnit, viewData, seriesBudget });
        } catch (error: unknown) {
          const name =
            error && typeof error === 'object' && 'name' in error
              ? (error as { name: unknown }).name
              : '';
          if (name === 'AbortError' || name === 'CanceledError' || name === 'CancelledError') {
            onCancelled();
          } else {
            onFailed();
          }
        }
      },
      onSettled: (released) => {
        if (released) finish(abortController);
      },
    });
    if (outcome === 'failed') onFailed();
  };

  const onTimeChange = (val: number[], originValue: number | null) => {
    setTimeValues({
      timeRange: val,
      originValue,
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
    refresh(type, fetchSingleMetricData, snapshotActiveQueryWindow);
  };

  const preferredMetricKeyRef = useRef(preferredMetricKey);
  preferredMetricKeyRef.current = preferredMetricKey;
  const appliedPreferredMetricRef = useRef('');
  useEffect(() => {
    const key = preferredMetricKeyRef.current?.trim();
    if (!key || !originMetricData.length) return;
    if (appliedPreferredMetricRef.current === key) return;
    const matches: number[] = [];
    originMetricData.forEach((group) => {
      (group.child || []).forEach((metric: MetricItem) => {
        if (metric.name === key || String(metric.id) === key) {
          matches.push(metric.id);
        }
      });
    });
    if (!matches.length) return;
    appliedPreferredMetricRef.current = key;
    handleMetricIdChange(matches);
  }, [originMetricData]);

  useEffect(() => {
    const name = preferredProcessName?.trim();
    if (!name) return;
    const processTabAvailable = tabOptions.some(
      (item) => String(item.value) === HOST_PROCESS_METRICS_TAB,
    );
    if (!processTabAvailable) return;
    if (!isHostProcessMetricsTab(activeTab)) {
      setProcessFilterNames([name]);
      setActiveTab(HOST_PROCESS_METRICS_TAB);
      getInitData(HOST_PROCESS_METRICS_TAB);
      return;
    }
    handleProcessFilterChange([name]);
  }, [preferredProcessName]);

  const onXRangeChange = (arr: [Dayjs, Dayjs]) => {
    // 刷选只改时间。刷新效果会递增 resetCounter，过滤轮次只跟这一下走。
    setTimeDefaultValue((pre) => ({
      ...pre,
      rangePickerVaule: arr,
      selectValue: 0,
    }));
    const _times = arr.map((item) => dayjs(item).valueOf());
    setTimeValues({
      timeRange: _times,
      originValue: 0,
    });
  };

  const linkToSearch = (row: TableDataItem) => {
    const processTab = isHostProcessMetricsTab(activeTab);
    const _row = {
      monitor_object: String(
        processTab ? processObjectId || monitorObject : monitorObject
      ),
      plugin_id: processTab ? processPluginId || activeTab : activeTab,
      instance_id: form?.instance_id || '',
      metric_id: row.id ? String(row.id) : row.name,
      ...buildSearchTimeQueryParams(timeValues),
    };
    const queryString = new URLSearchParams(_row).toString();
    const url = `/monitor/search?${queryString}`;
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const linkToPolicy = (row: TableDataItem) => {
    const _row = {
      monitorName: monitorName,
      monitorObjId: String(monitorObject),
      instanceId: form?.instance_id || '',
      metricId: row.name,
      type: 'add',
    };
    const queryString = new URLSearchParams(_row).toString();
    const url = `/monitor/event/strategy/detail?${queryString}`;
    window.open(url, '_blank', 'noopener,noreferrer');
  };

  const cards = useMetricDirectoryCards({
    catalog: catalog.cards,
    className: 'groupList',
    instanceName: form.instance_name,
    idValues: form.instance_id_values,
    monitorObjectId: String(monitorObject || ''),
    xAxisDomain: activeQueryWindow?.xAxisDomain,
    post, getParams, fetchSingleMetricData, linkToSearch, linkToPolicy, onXRangeChange,
  });
  return (
    <div>
      <MetricDirectoryFilters
        catalog={catalog.controls}
        className="mb-[15px] flex flex-col gap-2"
        processFilterLoading={processFilterLoading}
        processFilterOptions={processFilterOptions}
        timeSelector={
          <TimeSelector
            defaultValue={timeDefaultValue}
            onChange={onTimeChange}
            onFrequenceChange={onFrequenceChange}
            onRefresh={onRefresh}
          />
        }
      />
      <Segmented
        className="mb-[20px]"
        value={activeTab}
        options={tabOptions}
        onChange={onTabChange}
      />
      {cards}
    </div>
  );
};

export default MonitorView;
