'use client';

import React from 'react';
import { Select } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { metricNamesByIds } from './metricFavorites';
import { DirectoryFilterChecks } from './directoryFilterChecks';
import { HOST_PROCESS_FILTER_MAX } from '@/app/monitor/dashboards/objects/host/host-process-metrics-tab';
import type { MetricCatalog } from './useMetricCatalog';

interface FilterProps {
  catalog: MetricCatalog['controls'];
  processFilterLoading: boolean;
  processFilterOptions: { label: string; value: string }[];
  timeSelector?: React.ReactNode;
  className: string;
}

export function MetricDirectoryFilters({
  catalog, processFilterLoading, processFilterOptions, timeSelector, className,
}: FilterProps) {
  const { t } = useTranslation();
  const {
    metricIds, originMetricData, processFilterNames, hideEmpty, setHideEmpty,
    isProcessMetricsView, favoriteObjectId, favoritesOn, favoritesLoadFailed, queriesReady,
    effectiveFavoriteCount, handleFavoritesSwitch, metricSelect, cancelAllRequests,
    handleMetricIdChange, handleMetricKeywordChange, handleProcessFilterChange,
  } = catalog;
  const processFilter = isProcessMetricsView ? (
    <Select
      className="min-w-[220px] max-w-[360px] shrink-0"
      mode="multiple"
      allowClear
      showSearch
      optionFilterProp="label"
      maxTagCount="responsive"
      maxCount={HOST_PROCESS_FILTER_MAX}
      loading={processFilterLoading}
      placeholder={t('monitor.views.filterProcessPlaceholder')}
      value={processFilterNames}
      options={processFilterOptions}
      onChange={handleProcessFilterChange}
      aria-label={t('monitor.views.filterProcess')}
    />
  ) : null;
  const favoriteChecks = (
    <div className="ml-auto shrink-0">
      <DirectoryFilterChecks
        favoritesOn={favoritesOn}
        favoritesDisabled={!queriesReady || favoritesLoadFailed || !favoriteObjectId}
        favoriteCount={effectiveFavoriteCount}
        hideEmpty={hideEmpty}
        onFavoritesChange={(on) => {
          const selectedNames = metricNamesByIds(originMetricData, metricIds);
          if (handleFavoritesSwitch(on, selectedNames)) {
            handleMetricIdChange([]);
          }
        }}
        onHideEmptyChange={(next) => {
          if (next) {
            cancelAllRequests();
          }
          setHideEmpty(next);
        }}
      />
    </div>
  );

  const metricPicker = (
    <Select
      className={timeSelector
        ? 'min-w-0 w-full max-w-[360px] flex-1'
        : 'min-w-[250px] max-w-[360px] shrink-0'}
      mode="multiple"
      maxTagCount="responsive"
      placeholder={t('common.searchPlaceHolder')}
      value={metricIds}
      allowClear
      {...metricSelect.selectSearchProps}
      options={metricSelect.options}
      onSearch={handleMetricKeywordChange}
      onChange={handleMetricIdChange}
    />
  );
  if (!timeSelector) {
    return (
      <div className={className}>
        {metricPicker}
        {processFilter}
        {favoriteChecks}
      </div>
    );
  }
  return (
    <div className={className}>
      <div className="flex items-center gap-3">
        {metricPicker}
        <div className="shrink-0">{timeSelector}</div>
      </div>
      <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-2">
        {processFilter}
        {favoriteChecks}
      </div>
    </div>
  );
}
