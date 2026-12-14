import type { ParamItem } from '@/app/ops-analysis/types/dataSource';
import type { FilterBindings, ValueConfig } from '@/app/ops-analysis/types/dashBoard';
import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';

import {
  COMPOSED_LINE_BAR_CHART_TYPE,
  parseComposedLineBarConfig,
  type ComposedLineBarConfig,
  type ComposedSourceSlot,
} from './config';

export type WidgetQuerySlot = 'only' | ComposedSourceSlot;

export interface WidgetQuerySource {
  slot: WidgetQuerySlot;
  chartType?: string;
  dataSource?: string | number;
  dataSourceParams?: ParamItem[];
  filterBindings?: FilterBindings;
  mergeTitle?: string;
}

export interface QuerySourcePatch {
  slot: WidgetQuerySlot;
  dataSourceParams?: ParamItem[];
  filterBindings?: FilterBindings;
}

export interface ComposedQueryGroupState {
  settled: boolean;
  failed: boolean;
  hasData: boolean;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

const readDataSource = (value: unknown): string | number | undefined => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) return value;
  return undefined;
};

const readParams = (value: unknown): ParamItem[] | undefined => (
  Array.isArray(value) ? value as ParamItem[] : undefined
);

const readBindings = (value: unknown): FilterBindings | undefined => (
  isRecord(value) ? value as FilterBindings : undefined
);

const onlySource = (value: Record<string, unknown>): WidgetQuerySource => ({
  slot: 'only',
  chartType: typeof value.chartType === 'string' ? value.chartType : undefined,
  dataSource: readDataSource(value.dataSource),
  dataSourceParams: readParams(value.dataSourceParams),
  filterBindings: readBindings(value.filterBindings),
});

/** The only walk of what a widget queries. A broken composed config is not fetched as a line. */
export const readWidgetQuerySources = (valueConfig: unknown): WidgetQuerySource[] => {
  const parsed = parseComposedLineBarConfig(valueConfig);
  if (parsed) {
    return parsed.sources.map((source, index) => ({
      slot: index as ComposedSourceSlot,
      chartType: source.chartType,
      dataSource: source.dataSource,
      dataSourceParams: source.dataSourceParams,
      filterBindings: source.filterBindings,
      mergeTitle: source.mergeTitle,
    }));
  }
  if (isRecord(valueConfig) && valueConfig.chartType === COMPOSED_LINE_BAR_CHART_TYPE) {
    return [];
  }
  if (!isRecord(valueConfig)) return [];
  return [onlySource(valueConfig)];
};

export const applyQuerySourcePatch = <T extends ValueConfig | undefined>(
  valueConfig: T,
  patches: readonly QuerySourcePatch[],
): T => {
  if (!isRecord(valueConfig)) return valueConfig;
  const only = patches.find((patch) => patch.slot === 'only');
  if (only) {
    return {
      ...valueConfig,
      ...(Object.prototype.hasOwnProperty.call(only, 'dataSourceParams')
        ? { dataSourceParams: only.dataSourceParams }
        : {}),
      ...(Object.prototype.hasOwnProperty.call(only, 'filterBindings')
        ? { filterBindings: only.filterBindings }
        : {}),
    } as T;
  }
  const parsed = parseComposedLineBarConfig(valueConfig);
  if (!parsed) return valueConfig;
  const sources = parsed.sources.map((source, index) => {
    const patch = patches.find((item) => item.slot === index);
    if (!patch) return source;
    return {
      ...source,
      ...(Object.prototype.hasOwnProperty.call(patch, 'dataSourceParams')
        ? { dataSourceParams: patch.dataSourceParams }
        : {}),
      ...(Object.prototype.hasOwnProperty.call(patch, 'filterBindings')
        ? { filterBindings: patch.filterBindings }
        : {}),
    };
  }) as ComposedLineBarConfig['sources'];
  return {
    ...parsed,
    sources,
  } as unknown as T;
};

export const groupQuerySourcesBySignature = <T extends { requestSignature: string }>(
  items: readonly T[],
): T[][] => {
  const groups: T[][] = [];
  const indexBySignature = new Map<string, number>();
  items.forEach((item) => {
    const existing = indexBySignature.get(item.requestSignature);
    if (existing === undefined) {
      indexBySignature.set(item.requestSignature, groups.length);
      groups.push([item]);
      return;
    }
    groups[existing].push(item);
  });
  return groups;
};

export const queryPayloadHasData = (value: unknown): boolean => {
  if (value == null) return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === 'object') return Object.keys(value).length > 0;
  return true;
};

/**
 * One shared request failure does not fail the card when another group returned rows.
 * buildDashboardRenderSignal treats only `failed` as a report failure.
 */
export const composedRenderStatus = (
  widgetId: string,
  groups: readonly ComposedQueryGroupState[],
): DashboardWidgetRenderResult => {
  if (groups.length === 0 || groups.some((group) => !group.settled)) {
    return { widgetId, status: 'loading' };
  }
  if (groups.every((group) => group.failed)) {
    return { widgetId, status: 'failed' };
  }
  if (groups.some((group) => group.hasData)) {
    return { widgetId, status: 'ready' };
  }
  return { widgetId, status: 'empty' };
};

export const loadGroupedQuerySources = async <T>(
  signed: ReadonlyArray<{ source: WidgetQuerySource; requestSignature: string }>,
  load: (source: WidgetQuerySource) => Promise<T>,
  isAbort?: (error: unknown) => boolean,
): Promise<{
  bySlot: Map<WidgetQuerySlot, { failed: boolean; data?: T }>;
  groups: ComposedQueryGroupState[];
}> => {
  const grouped = groupQuerySourcesBySignature(signed);
  const bySlot = new Map<WidgetQuerySlot, { failed: boolean; data?: T }>();
  const groups: ComposedQueryGroupState[] = [];
  await Promise.all(grouped.map(async (group) => {
    try {
      const data = await load(group[0].source);
      group.forEach((item) => bySlot.set(item.source.slot, { failed: false, data }));
      groups.push({ settled: true, failed: false, hasData: queryPayloadHasData(data) });
    } catch (error) {
      if (isAbort?.(error)) throw error;
      group.forEach((item) => bySlot.set(item.source.slot, { failed: true }));
      groups.push({ settled: true, failed: true, hasData: false });
    }
  }));
  return { bySlot, groups };
};
