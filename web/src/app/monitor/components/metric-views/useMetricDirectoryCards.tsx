'use client';

import React, { useCallback } from 'react';
import { Spin, Pagination } from 'antd';
import Collapse from '@/components/collapse';
import useApiClient from '@/utils/request';
import { MetricItem, GapInterval, ChartDataItem } from '@/app/monitor/types';
import { SearchParams } from '@/app/monitor/types/search';
import { renderChart } from '@/app/monitor/utils/common';
import { attachGapIntervals } from '@/app/monitor/utils/gapIntervals';
import { Dayjs } from 'dayjs';
import LazyMetricItem from './lazyMetricItem';
import { metricFavoriteKey } from './metricFavorites';
import {
  countDirectoryMetrics,
  countDirectoryOutcomes,
  directoryEmptyKind,
  selectDirectoryGroups,
} from './directoryQuery';
import { DirectoryRoundNotice } from './directoryStatus';
import { toFilteredQueryResult, withFilteredMetricSlot } from './filteredMetricQuery';
import { useFavoriteKeyRoundSync, useFilteredMetricRound } from './useFilteredMetricRound';
import { buildFilteredRoundKey } from './filteredPageRound';
import { metricHasViewData, shouldShowMetricQueryFailure } from './metricQueryState';
import type { MetricCatalog } from './useMetricCatalog';

function ignoreDirectoryMetric() {}

interface MetricCardsOptions {
  catalog: MetricCatalog['cards'];
  className: string;
  monitorObjectId?: string;
  instanceName: string;
  idValues: string[];
  queryInstanceIdKeys?: string[];
  post: ReturnType<typeof useApiClient>['post'];
  getParams: (metric: MetricItem) => SearchParams;
  fetchSingleMetricData: (metric: MetricItem, options?: { force?: boolean }) => Promise<void>;
  linkToSearch: (item: MetricItem) => void;
  linkToPolicy: (item: MetricItem) => void;
  onXRangeChange: (range: [Dayjs, Dayjs]) => void;
  xAxisDomain?: [number, number];
}

export function useMetricDirectoryCards({
  catalog, className, monitorObjectId, instanceName, idValues, queryInstanceIdKeys,
  post, getParams, fetchSingleMetricData, linkToSearch, linkToPolicy, onXRangeChange, xAxisDomain,
}: MetricCardsOptions) {
  const {
    catalogLoadFailed, retryCatalog,
    loading, metricIds, metricData, metricPage, metricCount, activeTab,
    processFilterNames, expandedIds, resetCounter, paintFiltered, requests,
    hideEmpty, visibleMetricIds, invalidateFilteredRef, refreshFilteredSilentlyRef,
    filteredPageLoadingRef, filteredPaintedRef, isProcessMetricsView, favoritePluginId,
    viewInstanceId, catalogBusy, favoriteKeys, favoriteKeySet, favoritesOn, queriesReady,
    handleToggleStar, handleMetricPageChange, handleVisibilityChange, toggleGroup,
  } = catalog;
  const { loadedMetricIds, loadingMetricIds, failedMetricIds, cancelledMetricIds } = requests;
  const handleMetricVisible = useCallback(
    (metric: MetricItem) => {
      fetchSingleMetricData(metric);
    },
    [
      loadedMetricIds,
      loadingMetricIds,
      cancelledMetricIds,
      fetchSingleMetricData,
    ]
  );

  const filteredRoundKey = buildFilteredRoundKey({
    activeTab,
    favoritePluginId,
    metricPage,
    metricIds,
    processFilterNames,
    favoritesOn,
    resetCounter,
    instanceId: viewInstanceId,
    monitorObjectId,
  });
  const filteredRound = useFilteredMetricRound({
    enabled: hideEmpty,
    favoritesOn,
    favoriteKeys,
    pluginId: favoritePluginId,
    groups: metricData,
    metricIds,
    instanceReady: Boolean(viewInstanceId.trim()),
    catalogVersion: resetCounter,
    favoritesReady: queriesReady,
    catalogLoading: catalogBusy,
    roundKey: filteredRoundKey,
    query: async (metric, context) => {
      const response = await withFilteredMetricSlot(context, (signal) => post(
        '/monitor/api/metrics_instance/query_by_metric_range/',
        getParams(metric),
        {
          signal,
          suppressErrorNotification: true,
          // 外层已经占了全站槽，这里不再占第二次。
          skipMetricRequestSlot: true,
          metricRequestSlot: true,
        },
      ));
      const body = response as {
        data?: {
          result?: ChartDataItem[];
          unit?: string;
          series_budget?: MetricItem['seriesBudget'];
          gaps?: GapInterval[];
        };
      };
      const viewData = attachGapIntervals(
        renderChart(body?.data?.result || [], [{
          instance_id_values: idValues,
          instance_name: instanceName,
          instance_id_keys: isProcessMetricsView
            ? ['instance_id']
            : queryInstanceIdKeys?.length ? queryInstanceIdKeys : metric?.instance_id_keys || [],
          dimensions: metric?.dimensions || [],
          title: metric?.display_name || '--',
        }]),
        body?.data?.gaps || [],
      );
      return toFilteredQueryResult(
        body?.data?.result,
        viewData,
        body?.data?.unit || '',
        body?.data?.series_budget,
      );
    },
    onPaint: paintFiltered,
  });
  invalidateFilteredRef.current = filteredRound.invalidate;
  refreshFilteredSilentlyRef.current = filteredRound.refreshSilently;
  filteredPageLoadingRef.current = filteredRound.pageLoading;
  filteredPaintedRef.current = filteredRound.painted;
  useFavoriteKeyRoundSync({
    enabled: hideEmpty,
    ready: queriesReady,
    paused: catalogBusy,
    favoriteKeys,
    onFavoriteKeysChanged: filteredRound.onFavoriteKeysChanged,
  });
  const selection = {
    groups: metricData,
    metricIds,
    favoritesOn: false,
    favoriteKeys: favoriteKeySet,
    pluginId: favoritePluginId,
    hideEmpty: false,
    painted: false,
    outcomes: filteredRound.outcomes,
  };
  const directorySelection = selectDirectoryGroups(selection);
  const matching = { ...selection, favoritesOn: queriesReady && favoritesOn };
  const directoryMatched = selectDirectoryGroups(matching);
  const displayedMetricData = hideEmpty
    ? selectDirectoryGroups({
      ...matching,
      hideEmpty: true,
      painted: filteredRound.painted,
      keepIds: filteredRound.loadingIds,
    })
    : directoryMatched;
  const outcomeCounts = countDirectoryOutcomes(filteredRound.outcomes);
  const emptyKind = directoryEmptyKind({
    favoritesReady: queriesReady,
    loadFailed: catalogLoadFailed,
    catalogLoading: catalogBusy,
    favoritesOn: queriesReady && favoritesOn,
    favoriteCount: favoriteKeys.length,
    metricIds,
    pageCount: countDirectoryMetrics(metricData),
    favoriteMatchCount: countDirectoryMetrics(directoryMatched),
    selectionMatchCount: countDirectoryMetrics(directorySelection),
    hideEmpty,
    painted: filteredRound.painted,
    pending: filteredRound.pageLoading,
    dataCount: outcomeCounts.dataCount,
    failedCount: outcomeCounts.failedCount,
    targetCount: countDirectoryMetrics(directoryMatched),
  });
  const holdFilteredPage = hideEmpty && (
    emptyKind === 'loading' || !filteredRound.painted || filteredRound.pageLoading
  );
  const showLoadingNotice = emptyKind !== 'loadFailed' && (holdFilteredPage || !queriesReady);
  const showDirectoryCards = !showLoadingNotice && (
    emptyKind === 'none' || (!hideEmpty && emptyKind === 'loading')
  );
  const showEmptyNotice = !showLoadingNotice && emptyKind !== 'none' && emptyKind !== 'loading';
  const showHidden = hideEmpty
    && filteredRound.painted
    && !filteredRound.pageLoading
    && filteredRound.hiddenCount > 0
    && !showLoadingNotice;

  return (
    <>
      <div className={className}>
        <Spin spinning={!hideEmpty && loading && queriesReady}>
          {showLoadingNotice || showEmptyNotice || showHidden ? (
            <DirectoryRoundNotice
              kind={showLoadingNotice ? 'loading' : emptyKind}
              hiddenCount={filteredRound.hiddenCount}
              showHidden={showHidden}
              onRetry={retryCatalog}
            />
          ) : null}
          {showDirectoryCards ? displayedMetricData.map((metricItem) => (
            <div className="w-full" key={metricItem.id}>
              <Collapse
                className="mb-[10px]"
                title={metricItem.display_name || ''}
                isOpen={expandedIds.has(metricItem.id)}
                onToggle={(expanded) => toggleGroup(expanded, metricItem.id)}
              >
                <div className="flex flex-wrap justify-between">
                  {(metricItem.child || []).map((item) => (
                    <LazyMetricItem
                      key={`${item.id}-${resetCounter}`}
                      item={item}
                      isLoading={hideEmpty
                        ? filteredRound.loadingIds.has(item.id)
                        : loadingMetricIds.has(item.id)}
                      onVisible={hideEmpty ? ignoreDirectoryMetric : handleMetricVisible}
                      onSearchClick={linkToSearch}
                      onPolicyClick={linkToPolicy}
                      onXRangeChange={onXRangeChange}
                      resetKey={resetCounter}
                      isLoaded={hideEmpty
                        ? filteredRound.outcomes.get(item.id) === 'data'
                        : loadedMetricIds.has(item.id)}
                      isCancelled={hideEmpty ? false : cancelledMetricIds.has(item.id)}
                      onVisibilityChange={handleVisibilityChange}
                      isInViewport={hideEmpty ? true : visibleMetricIds.has(item.id)}
                      xAxisDomain={xAxisDomain}
                      queryFailed={hideEmpty
                        ? filteredRound.outcomes.get(item.id) === 'failed'
                          && !filteredRound.loadingIds.has(item.id)
                        : shouldShowMetricQueryFailure({
                          failed: failedMetricIds.has(item.id),
                          loading: loadingMetricIds.has(item.id),
                          loaded: loadedMetricIds.has(item.id),
                          hasViewData: metricHasViewData(item.viewData),
                        })}
                      onRetry={hideEmpty
                        ? () => filteredRound.retry(item)
                        : () => {
                          void fetchSingleMetricData(item, { force: true });
                        }}
                      starred={favoriteKeySet.has(metricFavoriteKey(favoritePluginId, item.name || ''))}
                      onToggleStar={handleToggleStar}
                    />
                  ))}
                </div>
              </Collapse>
            </div>
          )) : null}
        </Spin>
      </div>
      {metricCount > 100 && (
        <div className="mt-4 flex justify-end">
          <Pagination
            current={metricPage}
            pageSize={100}
            showSizeChanger={false}
            total={metricCount}
            onChange={handleMetricPageChange}
          />
        </div>
      )}
    </>
  );
}
