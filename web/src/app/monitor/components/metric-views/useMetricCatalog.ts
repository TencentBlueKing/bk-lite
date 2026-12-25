'use client';

import React, { useRef, useState, useCallback } from 'react';
import useMonitorApi from '@/app/monitor/api';
import useMonitorUserHabitApi from '@/app/monitor/api/userHabit';
import { MetricItem, IndexViewItem } from '@/app/monitor/types';
import { favoriteMonitorObjectId, metricNamesByIds } from './metricFavorites';
import { useCatalogGate, useFavoriteDirectory } from './useFavoriteDirectory';
import {
  filterMetricGroupsByIds,
  selectionClearNeedsFullCatalog,
  useMetricSelectOptions,
} from '@/app/monitor/components/metricSelectOptions';
import {
  HOST_PROCESS_FILTER_MAX,
  isHostProcessMetricsTab,
} from '@/app/monitor/dashboards/objects/host/host-process-metrics-tab';
import { applyFilteredPayloads } from './directoryQuery';
import type { FilteredChartPayload } from './useFilteredMetricRound';
import { useCardRequests } from './useCardRequests';
import { shouldSkipPeriodicRefresh } from '@/app/monitor/utils/metricRequestSlot';

interface CatalogOptions {
  view: 'detail' | 'modal';
  monitorObject: React.Key;
  instanceId?: string;
  api: ReturnType<typeof useMonitorApi>;
  isMetricVisibleForInstanceOs: (metric: MetricItem) => boolean;
  getDisplayName?: (item: { name?: string; display_name?: string }) => string;
}

/** 目录按实例、插件和进程隔离。弹窗和详情各自负责插件发现、时间窗与请求调度。 */
export function useMetricCatalog({
  view,
  monitorObject,
  instanceId,
  api: { getMetricsGroup, getMonitorMetrics },
  isMetricVisibleForInstanceOs,
  getDisplayName,
}: CatalogOptions) {
  const { getUserHabit, saveUserHabit } = useMonitorUserHabitApi();
  const metricSearchTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [catalogLoadFailed, setCatalogLoadFailed] = useState(false);
  const [metricIds, setMetricIds] = useState<number[]>([]);
  const [metricData, setMetricData] = useState<IndexViewItem[]>([]);
  const [originMetricData, setOriginMetricData] = useState<IndexViewItem[]>([]);
  const [metricPage, setMetricPage] = useState(1);
  const [metricCount, setMetricCount] = useState(0);
  const [metricKeyword, setMetricKeyword] = useState('');
  const [activeTab, setActiveTab] = useState<string>('');
  const [processObjectId, setProcessObjectId] = useState('');
  const [processPluginId, setProcessPluginId] = useState('');
  const [processFilterNames, setProcessFilterNames] = useState<string[]>([]);
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set());
  const [resetCounter, setResetCounter] = useState(0);
  const [needsRefreshOnExpand, setNeedsRefreshOnExpand] = useState(false);
  const requests = useCardRequests();
  const { cancelAllRequests } = requests;
  const [hideEmpty, setHideEmpty] = useState(false);
  // 跟踪当前可视区域内的指标
  const [visibleMetricIds, setVisibleMetricIds] = useState<Set<number>>(
    new Set()
  );

  const refreshInFlightRef = useRef(false);
  const metricCatalogAbortRef = useRef<AbortController | null>(null);
  const hideEmptyRef = useRef(false);
  const invalidateFilteredRef = useRef<() => void>(() => undefined);
  const refreshFilteredSilentlyRef = useRef<() => boolean>(() => false);
  const filteredPageLoadingRef = useRef(false);
  const filteredPaintedRef = useRef(false);
  hideEmptyRef.current = hideEmpty;
  const visibleMetricIdsRef = useRef<Set<number>>(new Set());
  const metricDataRef = useRef<IndexViewItem[]>([]);

  visibleMetricIdsRef.current = visibleMetricIds;
  metricDataRef.current = metricData;

  const isProcessMetricsView = isHostProcessMetricsTab(activeTab);
  const favoritePluginId = isProcessMetricsView ? processPluginId : activeTab;
  const favoriteObjectId = favoriteMonitorObjectId({
    hostMonitorObjectId: String(monitorObject || ''),
    processMonitorObjectId: processObjectId,
    processTab: isProcessMetricsView,
  });
  const viewInstanceId = String(instanceId || '');
  const catalogIdentity = `${favoriteObjectId}:${favoritePluginId}:${viewInstanceId}`;
  const { catalogPending, settleCatalog } = useCatalogGate(catalogIdentity);
  const catalogBusy = Boolean(viewInstanceId) && (catalogPending || loading);
  const {
    favoriteKeys,
    favoriteKeySet,
    favoritesOn,
    favoritesLoadFailed,
    queriesReady,
    effectiveFavoriteCount,
    handleFavoritesSwitch,
    handleToggleStar,
    releaseFavoritesIfSelectionLeaves,
  } = useFavoriteDirectory({
    favoriteObjectId,
    pluginId: favoritePluginId,
    groups: originMetricData,
    catalogBusy,
    instanceId: viewInstanceId,
    getUserHabit,
    saveUserHabit,
  });
  const metricSelect = useMetricSelectOptions(originMetricData, {
    pluginId: favoritePluginId,
    keys: favoriteKeys,
  });
  const favoriteQueriesReadyRef = useRef(false);
  favoriteQueriesReadyRef.current = queriesReady;
  const resetCardStates = () => {
    requests.reset();
    setVisibleMetricIds(new Set());
  };

  const onTabChange = (val: string) => {
    if (metricSearchTimerRef.current) {
      clearTimeout(metricSearchTimerRef.current);
    }
    setActiveTab(val);
    setMetricIds([]);
    setMetricPage(1);
    setMetricKeyword('');
    setProcessFilterNames([]);
    cancelAllRequests();
    invalidateFilteredRef.current();
    setResetCounter((prev) => prev + 1);
    setNeedsRefreshOnExpand(true);
    setVisibleMetricIds(new Set());

    // 切换tab时重新初始化（需要重新获取该tab下的数据）
    getInitData(val, undefined, 1, '');
  };

  // 新请求会终止旧目录加载。只有最新的请求可以关闭加载状态。
  const getInitData = async (
    tab: string,
    processTarget?: { processObjectId: string; processPluginId: string },
    page = 1,
    keyword = ''
  ) => {
    setCatalogLoadFailed(false);
    const processOid = processTarget?.processObjectId || processObjectId;
    const processPid = processTarget?.processPluginId || processPluginId;
    const processTab = isHostProcessMetricsTab(tab);
    if (processTab && (!processOid || !processPid)) {
      setMetricData([]);
      setOriginMetricData([]);
      setLoading(false);
      settleCatalog(`${favoriteObjectId}:${favoritePluginId}:${viewInstanceId}`);
      return;
    }
    const catalogIdentityAtRequest = `${
      processTab ? String(processOid || '') : String(monitorObject || '')
    }:${processTab ? String(processPid || '') : tab}:${viewInstanceId}`;
    const params = {
      monitor_object_id: String(processTab ? processOid : monitorObject),
      monitor_plugin_id: processTab ? processPid : tab,
      page,
      ...(keyword.trim() ? { keyword: keyword.trim() } : {})
    };
    metricCatalogAbortRef.current?.abort();
    const abortController = new AbortController();
    metricCatalogAbortRef.current = abortController;
    const config = { signal: abortController.signal };
    setLoading(true);
    try {
      const res = await Promise.all([
        getMetricsGroup(params, config),
        getMonitorMetrics(params, config)
      ]);
      if (abortController.signal.aborted) return;
      const groupData: IndexViewItem[] = (
        res[1].metric_groups || res[0].items
      ).map((item) => ({
        ...item,
        id: Number(item.id),
        ...(getDisplayName && { display_name: getDisplayName(item) }),
        isLoading: false,
        child: [],
      }));
      // 详情页拿到总数就更新分页，弹窗只在成功组装目录后更新。
      if (view === 'detail') setMetricCount(res[1].count);
      res[1].items.forEach((metric: MetricItem) => {
        if (!isMetricVisibleForInstanceOs(metric)) return;
        const target = groupData.find((item) => item.id === metric.metric_group);
        if (target) {
          target.child.push({
            ...metric,
            ...(getDisplayName && { display_name: getDisplayName(metric) }),
            viewData: [],
          });
        }
      });
      const nextGroups = groupData.filter((item) => !!item.child?.length);
      if (view === 'modal') setMetricCount(res[1].count);
      setMetricData(nextGroups);
      setOriginMetricData(nextGroups);
      if (nextGroups.length || view === 'modal') {
        setExpandedIds(new Set(nextGroups.map((group) => group.id)));
      }
      resetCardStates();
    } catch {
      if (!abortController.signal.aborted) {
        setMetricData([]);
        setOriginMetricData([]);
        setCatalogLoadFailed(true);
      }
    } finally {
      if (metricCatalogAbortRef.current === abortController) {
        setLoading(false);
        settleCatalog(catalogIdentityAtRequest);
      }
    }
  };

  // 清空所有指标数据，但保留分组结构，并根据当前筛选状态决定显示内容
  const clearAllMetricData = () => {
    const clearedData = filterMetricGroupsByIds(originMetricData, metricIds);

    setMetricData(clearedData);
    setExpandedIds((prev) => {
      if (prev.size > 0) {
        const kept = new Set<number>(
          clearedData
            .map((group) => group.id)
            .filter((id): id is number => typeof id === 'number' && prev.has(id))
        );
        if (kept.size > 0) {
          return kept;
        }
      }
      return new Set<number>(
        clearedData
          .map((group) => group.id)
          .filter((id): id is number => typeof id === 'number')
      );
    });
    resetCardStates();
  };

  const invalidateSelection = () => {
    cancelAllRequests();
    invalidateFilteredRef.current();
    requests.resetSelection();
    setVisibleMetricIds(new Set());
    setResetCounter((prev) => prev + 1);
    setNeedsRefreshOnExpand(true);
  };

  const handleMetricIdChange = (val: number[]) => {
    const nextIds = val || [];
    if (nextIds.length) {
      releaseFavoritesIfSelectionLeaves(metricNamesByIds(originMetricData, nextIds));
    }
    setMetricIds(nextIds);

    invalidateSelection();

    if (selectionClearNeedsFullCatalog(nextIds, metricKeyword)) {
      setMetricKeyword('');
      setMetricPage(1);
      getInitData(activeTab, undefined, 1, '');
      return;
    }

    const filteredData = filterMetricGroupsByIds(originMetricData, nextIds);
    setMetricData(filteredData);
    if (!nextIds.length) {
      setOriginMetricData(filteredData);
    }
    setExpandedIds(
      new Set(
        filteredData
          .map((group: IndexViewItem) => group.id)
          .filter((id): id is number => typeof id === 'number')
      )
    );
  };

  const handleMetricKeywordChange = (value: string) => {
    setMetricKeyword(value);
    if (metricSearchTimerRef.current) {
      clearTimeout(metricSearchTimerRef.current);
    }
    metricSearchTimerRef.current = setTimeout(() => {
      setMetricPage(1);
      setMetricIds([]);
      cancelAllRequests();
      invalidateFilteredRef.current();
      getInitData(activeTab, undefined, 1, value);
    }, 300);
  };

  const handleMetricPageChange = (page: number) => {
    setMetricPage(page);
    setMetricIds([]);
    cancelAllRequests();
    invalidateFilteredRef.current();
    setResetCounter((prev) => prev + 1);
    getInitData(activeTab, undefined, page, metricKeyword);
  };

  const handleProcessFilterChange = (names: string[]) => {
    setProcessFilterNames(names.slice(0, HOST_PROCESS_FILTER_MAX));
    invalidateSelection();
    clearAllMetricData();
  };

  const handleVisibilityChange = useCallback(
    (metricId: number, isVisible: boolean) => {
      setVisibleMetricIds((prev) => {
        const newSet = new Set(prev);
        if (isVisible) {
          newSet.add(metricId);
        } else {
          newSet.delete(metricId);
        }
        return newSet;
      });
    },
    []
  );

  const toggleGroup = (expanded: boolean, groupId: number) => {
    if (expanded) {
      setExpandedIds((prev) => new Set(prev).add(groupId));

      if (needsRefreshOnExpand && !hideEmptyRef.current) {
        const groupMetrics =
          metricData.find((group) => group.id === groupId)?.child || [];
        requests.forget(groupMetrics);

        setMetricData((prevData) =>
          prevData.map((group) =>
            group.id === groupId
              ? {
                ...group,
                child: (group.child || []).map((item) => ({
                  ...item,
                  viewData: [],
                })),
              }
              : group
          )
        );
      }
    } else {
      setExpandedIds((prev) => {
        const newSet = new Set(prev);
        newSet.delete(groupId);
        return newSet;
      });
    }
  };

  function updateCharts(payloads: Map<number, FilteredChartPayload>) {
    const apply = (groups: IndexViewItem[]) => applyFilteredPayloads(groups, payloads);
    setMetricData(apply);
    setOriginMetricData(apply);
  }

  function paintFiltered(payloads: Map<number, FilteredChartPayload>) {
    updateCharts(payloads);
    requests.markLoaded(payloads.keys());
  }

  function beginRequest(metric: MetricItem, force?: boolean) {
    if (!favoriteQueriesReadyRef.current || hideEmptyRef.current || !viewInstanceId.trim()) return;
    const request = requests.begin(metric.id, force);
    if (!request) return;
    const paint = (payload: FilteredChartPayload) => {
      updateCharts(new Map([[metric.id, payload]]));
      request.onLoaded();
      if (needsRefreshOnExpand) setNeedsRefreshOnExpand(false);
    };
    return { ...request, paint };
  }

  function disposeCatalog() {
    cancelAllRequests();
    metricCatalogAbortRef.current?.abort();
    if (metricSearchTimerRef.current) clearTimeout(metricSearchTimerRef.current);
  }

  function emptyCatalog() {
    setCatalogLoadFailed(false);
    setMetricData([]);
    setOriginMetricData([]);
  }

  function refresh(
    type: 'refresh' | 'timer',
    fetchSingleMetricData: (metric: MetricItem, options: { force: boolean }) => Promise<void>,
    snapshotActiveQueryWindow?: () => void,
  ) {
    if (type === 'refresh') {
      snapshotActiveQueryWindow?.();
      cancelAllRequests();
      invalidateFilteredRef.current();
      setResetCounter((prev) => prev + 1);
      setNeedsRefreshOnExpand(true);
      clearAllMetricData();
      return;
    }
    if (type === 'timer') {
      if (hideEmptyRef.current) {
        // 首轮还没画出来时不要整页作废重查；画出来之后只在后台换数。
        if (filteredPageLoadingRef.current || !filteredPaintedRef.current) {
          return;
        }
        if (shouldSkipPeriodicRefresh(false)) {
          return;
        }
        snapshotActiveQueryWindow?.();
        refreshFilteredSilentlyRef.current();
        return;
      }
      if (
        shouldSkipPeriodicRefresh(
          refreshInFlightRef.current || requests.isBusy()
        )
      ) {
        return;
      }
      const visibleIds = Array.from(visibleMetricIdsRef.current);
      if (!visibleIds.length) {
        return;
      }
      snapshotActiveQueryWindow?.();
      const visibleIdSet = new Set(visibleIds);
      const jobs: Promise<unknown>[] = [];
      refreshInFlightRef.current = true;
      metricDataRef.current.forEach((group) => {
        (group.child || []).forEach((metric: MetricItem) => {
          if (visibleIdSet.has(metric.id)) {
            jobs.push(fetchSingleMetricData(metric, { force: true }));
          }
        });
      });
      void Promise.allSettled(jobs).finally(() => {
        refreshInFlightRef.current = false;
      });
    }
  }

  return {
    activeTab, setActiveTab, onTabChange, getInitData, emptyCatalog, setLoading,
    processObjectId, setProcessObjectId, processPluginId, setProcessPluginId,
    processFilterNames, setProcessFilterNames, isProcessMetricsView, setHideEmpty,
    metricIds, metricData, originMetricData, favoriteObjectId, settleCatalog, viewInstanceId,
    beginRequest, refresh, disposeCatalog, setNeedsRefreshOnExpand,
    handleMetricIdChange, handleProcessFilterChange,
    controls: {
      metricIds, originMetricData, processFilterNames, hideEmpty, setHideEmpty,
      isProcessMetricsView, favoriteObjectId, favoritesOn, favoritesLoadFailed, queriesReady,
      effectiveFavoriteCount, handleFavoritesSwitch, metricSelect, cancelAllRequests,
      handleMetricIdChange, handleMetricKeywordChange, handleProcessFilterChange,
    },
    cards: {
      catalogLoadFailed,
      retryCatalog: () => getInitData(activeTab, undefined, metricPage, metricKeyword),
      loading, metricIds, metricData, metricPage, metricCount, activeTab, processFilterNames,
      expandedIds, resetCounter, hideEmpty, visibleMetricIds, isProcessMetricsView,
      favoritePluginId, viewInstanceId, catalogBusy, favoriteKeys, favoriteKeySet, favoritesOn,
      queriesReady, handleToggleStar, handleMetricPageChange, handleVisibilityChange, toggleGroup,
      paintFiltered, requests, invalidateFilteredRef, refreshFilteredSilentlyRef,
      filteredPageLoadingRef, filteredPaintedRef,
    },
  };
}

export type MetricCatalog = ReturnType<typeof useMetricCatalog>;
