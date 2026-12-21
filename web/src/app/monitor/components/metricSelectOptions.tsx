'use client';

import React, { useMemo, useState } from 'react';
import { StarFilled } from '@ant-design/icons';
import type { DefaultOptionType } from 'antd/es/select';
import type { IndexViewItem, MetricItem } from '@/app/monitor/types';
import { metricFavoriteKey } from '@/app/monitor/components/metric-views/metricFavorites';
import './metricSelectOptions.scss';

export type MetricSelectGroup = Pick<IndexViewItem, 'name' | 'display_name'> & {
  child?: MetricItem[] | null;
};

/** 分组指标 Select 的叶子选项：展示中文名 + 灰色英文 ID，并支持双字段搜索。 */
export interface MetricSelectLeafOption extends DefaultOptionType {
  value: number;
  name: string;
  displayLabel: string;
}

/** Ant Design 下拉默认单行高度会裁切双行 option，挂到 Select 的 popupClassName。 */
export const METRIC_SELECT_POPUP_CLASSNAME = 'metric-select-popup';

const metricMatchesSearch = (metric: MetricItem, query: string): boolean => {
  if (!query) return true;
  const displayLabel = (metric.display_name || metric.name || '').toLowerCase();
  const name = (metric.name || '').toLowerCase();
  return displayLabel.includes(query) || name.includes(query);
};

/**
 * 自行按关键词过滤分组叶子项。
 * Ant Design 分组 Select 的 filterOption 对 OptGroup 返回 true 时会保留全部子项，
 * 因此禁用内置过滤，改由 options 生成阶段完成中英文匹配。
 */
export const buildGroupedMetricSelectOptions = (
  groups: MetricSelectGroup[],
  search = '',
  favorite?: { pluginId: string; keys: ReadonlySet<string> },
): DefaultOptionType[] => {
  const query = search.trim().toLowerCase();
  return groups
    .map((group) => {
      const options = (group.child || [])
        .filter((metric) => metricMatchesSearch(metric, query))
        .map((metric): MetricSelectLeafOption => {
          const displayLabel = metric.display_name || metric.name || '--';
          const favorited = Boolean(
            favorite?.pluginId
            && favorite.keys.has(metricFavoriteKey(favorite.pluginId, metric.name || '')),
          );
          return {
            value: metric.id,
            name: metric.name,
            displayLabel,
            label: (
              <div className="flex flex-col gap-[2px] py-[2px] leading-[18px]">
                <span className="flex items-center gap-[4px] text-[13px] text-[var(--color-text-1)]">
                  <span>{displayLabel}</span>
                  {favorited ? (
                    <span data-favorite-mark="true" className="inline-flex text-[12px] text-[#2563eb]" aria-hidden="true">
                      <StarFilled />
                    </span>
                  ) : null}
                </span>
                <span className="text-[12px] text-[var(--color-text-3)]">
                  {metric.name}
                </span>
              </div>
            ),
          };
        });
      if (!options.length) return null;
      return {
        label: group.display_name,
        title: group.name,
        options,
      };
    })
    .filter((group): group is NonNullable<typeof group> => group != null);
};

/**
 * 按选中指标 id 过滤分组；空数组表示展示全部。
 * clearViewData 为 true 时清空卡片时序，便于重新懒加载。
 */
export const filterMetricGroupsByIds = (
  groups: IndexViewItem[],
  metricIds: number[],
  options?: { clearViewData?: boolean },
): IndexViewItem[] => {
  const clearViewData = options?.clearViewData ?? true;
  const mapChild = (item: MetricItem) =>
    clearViewData
      ? { ...item, viewData: [], seriesBudget: undefined }
      : { ...item };

  if (!metricIds.length) {
    return groups.map((group) => ({
      ...group,
      child: (group.child || []).map(mapChild),
    }));
  }

  const idSet = new Set(metricIds);
  return groups
    .map((group) => ({
      ...group,
      isLoading: false,
      child: (group.child || [])
        .filter((item) => idSet.has(item.id))
        .map(mapChild),
    }))
    .filter((group) => (group.child || []).length > 0);
};

/**
 * 搜索已经把目录收成关键字结果。清空已选时这份结果不是全量，
 * 必须丢掉关键字再请求。没有关键字时，本地用原目录恢复即可。
 */
export const selectionClearNeedsFullCatalog = (
  nextIds: readonly number[],
  keyword: string,
): boolean => nextIds.length === 0 && keyword.trim().length > 0;

/** 指标筛选 Select：管理搜索词并生成已过滤 options（单选/多选均可）。 */
export const useMetricSelectOptions = (
  groups: MetricSelectGroup[],
  favorite?: { pluginId: string; keys: readonly string[] },
) => {
  const [search, setSearch] = useState('');
  const favoriteSignature = favorite ? `${favorite.pluginId}\0${favorite.keys.join('\0')}` : '';
  const options = useMemo(() => {
    if (!favoriteSignature) {
      return buildGroupedMetricSelectOptions(groups, search);
    }
    const [pluginId = '', ...keys] = favoriteSignature.split('\0');
    return buildGroupedMetricSelectOptions(groups, search, {
      pluginId,
      keys: new Set(keys),
    });
  }, [groups, search, favoriteSignature]);

  return {
    options,
    selectSearchProps: {
      showSearch: true as const,
      filterOption: false as const,
      optionLabelProp: 'displayLabel' as const,
      popupClassName: METRIC_SELECT_POPUP_CLASSNAME,
      onSearch: setSearch,
      onDropdownVisibleChange: (open: boolean) => {
        if (!open) setSearch('');
      },
    },
  };
};
