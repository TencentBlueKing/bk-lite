import type { ChartData, IndexViewItem, MetricItem } from '@/app/monitor/types';
import { metricFavoriteKey } from './metricFavorites';

export type DirectoryOutcome = 'data' | 'empty' | 'failed';

export type DirectoryEmptyKind =
  | 'loading'
  | 'loadFailed'
  | 'noFavorites'
  | 'pageMiss'
  | 'intersection'
  | 'noData'
  | 'none';

export function isDiscardedQueryError(error: unknown): boolean {
  if (!error || typeof error !== 'object') {
    return false;
  }
  const name = 'name' in error ? String((error as { name?: unknown }).name || '') : '';
  if (name === 'AbortError' || name === 'CanceledError' || name === 'CancelledError') {
    return true;
  }
  return 'code' in error && (error as { code?: unknown }).code === 'ERR_CANCELED';
}

/** 0 也算有数。不看采集配置，只看这次查回来的点。 */
export function seriesHasPoints(result: unknown): boolean {
  if (!Array.isArray(result)) {
    return false;
  }
  return result.some((series) => {
    if (!series || typeof series !== 'object') {
      return false;
    }
    const values = (series as { values?: unknown }).values;
    if (!Array.isArray(values)) {
      return false;
    }
    return values.some((pair) => {
      if (!Array.isArray(pair) || pair.length < 2) {
        return false;
      }
      return Number.isFinite(Number.parseFloat(String(pair[1])));
    });
  });
}

export function selectDirectoryGroups(input: {
  groups: IndexViewItem[];
  metricIds: number[];
  favoritesOn: boolean;
  favoriteKeys: Set<string>;
  pluginId: string;
  hideEmpty: boolean;
  painted: boolean;
  outcomes: Map<number, DirectoryOutcome>;
  /** 重试中的卡留在原位，不要因为结果暂时拿掉就从列表消失。 */
  keepIds?: ReadonlySet<number>;
}): IndexViewItem[] {
  const selected = new Set(input.metricIds);
  return input.groups
    .map((group) => {
      let child = group.child || [];
      if (selected.size > 0) {
        child = child.filter((item) => selected.has(item.id));
      }
      if (input.favoritesOn) {
        child = child.filter((item) =>
          input.favoriteKeys.has(metricFavoriteKey(input.pluginId, item.name || ''))
        );
      }
      if (input.hideEmpty && input.painted) {
        child = child.filter((item) => {
          if (input.keepIds?.has(item.id)) {
            return true;
          }
          const outcome = input.outcomes.get(item.id);
          return outcome === 'data' || outcome === 'failed';
        });
      }
      return { ...group, child };
    })
    .filter((group) => (group.child || []).length > 0);
}

export function directoryEmptyKind(input: {
  favoritesReady: boolean;
  loadFailed: boolean;
  catalogLoading: boolean;
  favoritesOn: boolean;
  favoriteCount: number;
  metricIds: number[];
  pageCount: number;
  favoriteMatchCount: number;
  selectionMatchCount: number;
  hideEmpty: boolean;
  painted: boolean;
  pending: boolean;
  dataCount: number;
  failedCount: number;
  targetCount: number;
}): DirectoryEmptyKind {
  if (input.loadFailed) {
    return 'loadFailed';
  }
  if (!input.favoritesReady || input.catalogLoading) {
    return 'loading';
  }
  if (input.hideEmpty && (input.pending || !input.painted) && input.targetCount > 0) {
    return 'loading';
  }
  if (input.favoritesOn && input.favoriteCount === 0) {
    return 'noFavorites';
  }
  if (input.favoritesOn && input.metricIds.length > 0 && input.selectionMatchCount === 0) {
    return 'intersection';
  }
  if (input.favoritesOn && input.favoriteCount > 0 && input.favoriteMatchCount === 0) {
    return 'pageMiss';
  }
  if (
    input.hideEmpty &&
    input.painted &&
    input.targetCount > 0 &&
    input.failedCount === 0 &&
    input.dataCount === 0
  ) {
    return 'noData';
  }
  if (!input.hideEmpty && input.pageCount === 0 && !input.catalogLoading) {
    return 'none';
  }
  return 'none';
}

export function countDirectoryMetrics(groups: IndexViewItem[]): number {
  return groups.reduce((total, group) => total + (group.child?.length || 0), 0);
}

export function countDirectoryOutcomes(outcomes: Map<number, DirectoryOutcome>): {
  dataCount: number;
  failedCount: number;
} {
  let dataCount = 0;
  let failedCount = 0;
  outcomes.forEach((outcome) => {
    if (outcome === 'data') {
      dataCount += 1;
    } else if (outcome === 'failed') {
      failedCount += 1;
    }
  });
  return { dataCount, failedCount };
}

export function applyFilteredPayloads(
  groups: IndexViewItem[],
  payloads: Map<number, {
    viewData: ChartData[];
    displayUnit?: string;
    seriesBudget?: MetricItem['seriesBudget'];
  }>,
): IndexViewItem[] {
  if (payloads.size === 0) {
    return groups;
  }
  return groups.map((group) => ({
    ...group,
    child: (group.child || []).map((item: MetricItem) => {
      const payload = payloads.get(item.id);
      return payload ? overlayChartPayload(item, payload) : item;
    }),
  }));
}

export function overlayChartPayload(
  item: MetricItem,
  payload?: { viewData: ChartData[]; displayUnit?: string; seriesBudget?: MetricItem['seriesBudget'] }
): MetricItem {
  if (!payload) {
    return item;
  }
  return {
    ...item,
    viewData: payload.viewData,
    displayUnit: payload.displayUnit,
    seriesBudget: payload.seriesBudget,
  };
}
