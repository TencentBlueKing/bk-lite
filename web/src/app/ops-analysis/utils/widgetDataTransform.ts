import type {
  FilterValue,
  FilterBindings,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { InputOption, ParamItem } from '@/app/ops-analysis/types/dataSource';
import { isTransportCanceled } from '@/utils/requestCancellation';
import { isPromqlRowList, promqlRequestValue } from '@/app/ops-analysis/utils/promqlRows';
import { supportsComponentSwitch } from '@/app/ops-analysis/utils/componentParamSwitch';
import { formatOpsRequestTime } from '@/app/ops-analysis/utils/dateTime';
import { buildTableQueryParams } from '@/app/ops-analysis/utils/tablePagination';
import {
  isBindableDataSourceParamType,
  type BindableDataSourceParamType,
} from '@/app/ops-analysis/utils/dataSourceParamContract';
import {
  coerceRequestValueForMultiple,
  isMultipleSelectInputConfig,
  migrateFilterBindings,
  migrateParamItemsFromStringList,
} from '@/app/ops-analysis/utils/stringParamMultipleMigrate';
import {
  DateRangeResolutionContext,
  getDateRangeTimezone,
  resolveDateRange,
} from '@/app/ops-analysis/utils/dateRange';
import {
  isOrganizationControl,
  ORGANIZATION_PARAM_RUNTIME_KEY,
} from '@/app/ops-analysis/utils/paramInputConfigUtils';
import {
  rewriteBareQueryRefsToDefinitionIds,
  rewriteDefinitionQueryRefs,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import {
  assignFilterDefinitionIds,
  filterMergeKey,
  groupFilterParams,
  matchFilterDefinitionForParam,
  type FilterParamScanInput,
} from '@/app/ops-analysis/utils/scanUnifiedFilterParams';
import {
  datasourceSourceHandle,
  legacyFilterId,
  parseDatasourceFilterId,
} from '@/app/ops-analysis/utils/filterSourceIdentity';
import {
  collectVariableIds,
  DataVariableBlocked,
  isDataVariableRef,
  missingRequiredParam,
  resolveParamRecord,
  type ColumnBlockReason,
  type ColumnResult,
  type DataVariable,
} from '@/app/ops-analysis/utils/dataVariable';

export type BindableParamType = BindableDataSourceParamType;
export type UnifiedFilterInputMode = 'input' | 'select' | 'radio' | 'organization';

const UNIFIED_FILTER_INPUT_MODES: UnifiedFilterInputMode[] = [
  'input',
  'select',
  'radio',
  'organization',
];
const OPTION_INPUT_MODES: UnifiedFilterInputMode[] = ['select', 'radio'];

export const normalizeUnifiedFilterInputMode = (
  inputMode?: string,
): UnifiedFilterInputMode =>
  UNIFIED_FILTER_INPUT_MODES.includes(inputMode as UnifiedFilterInputMode)
    ? (inputMode as UnifiedFilterInputMode)
    : 'input';

export const isOptionInputMode = (inputMode?: string): boolean =>
  OPTION_INPUT_MODES.includes(normalizeUnifiedFilterInputMode(inputMode));

export const sanitizeUnifiedFilterDefinition = <T extends UnifiedFilterDefinition>(
  definition: T,
): T => {
  if (
    definition.type === 'timeRange'
    || definition.type === 'dateRange'
    || definition.type === 'number'
  ) {
    const next = { ...definition };
    delete next.inputMode;
    delete next.options;
    delete next.inputConfig;
    return next;
  }

  if (isOrganizationControl(definition)) {
    const next = { ...definition };
    delete next.inputMode;
    delete next.options;
    return {
      ...next,
      inputConfig: { control: 'organization' },
    };
  }

  const inputMode = normalizeUnifiedFilterInputMode(definition.inputMode);
  if (!isOptionInputMode(inputMode)) {
    const next = { ...definition };
    delete next.options;
    return { ...next, inputMode };
  }

  let staticOptions: InputOption[] | undefined;
  if (
    definition.inputConfig?.control === 'select' ||
    definition.inputConfig?.control === 'radio'
  ) {
    if (definition.inputConfig.optionsSource.type === 'static') {
      staticOptions = definition.inputConfig.optionsSource.staticItems;
    }
  } else if (Array.isArray(definition.options)) {
    staticOptions = definition.options;
  }

  const multiple =
    definition.type === 'string'
    && isMultipleSelectInputConfig(definition.inputConfig);

  const defaultValue = sanitizeFilterDefaultValue(
    definition.defaultValue,
    staticOptions,
    multiple,
  );

  return {
    ...definition,
    inputMode,
    options: Array.isArray(definition.options) ? definition.options : undefined,
    defaultValue,
  };
};

const isScalarFilterValue = (value: unknown): value is string | number =>
  typeof value === 'string' || typeof value === 'number';

const sanitizeFilterDefaultValue = (
  defaultValue: FilterValue | undefined,
  staticOptions?: InputOption[],
  multiple = false,
): FilterValue | undefined => {
  if (multiple) {
    const asList = Array.isArray(defaultValue)
      ? defaultValue.filter(isScalarFilterValue)
      : isScalarFilterValue(defaultValue)
        ? [defaultValue]
        : defaultValue == null
          ? defaultValue
          : null;
    if (!Array.isArray(asList)) {
      return asList;
    }
    if (!staticOptions) {
      return asList;
    }
    const allowed = asList.filter((item) =>
      staticOptions.some((option) => option.value === item),
    );
    return allowed.length === asList.length ? asList : allowed.length ? allowed : null;
  }

  if (!staticOptions) {
    return defaultValue;
  }
  return staticOptions.some((item) => item.value === defaultValue)
    ? defaultValue
    : null;
};

export const getFilterDefinitionId = (
  key: string,
  type: BindableParamType,
): string => `${key}__${type}`;

export const getBindableFilterParams = (
  params?: ParamItem[],
): Array<ParamItem & { type: BindableParamType }> => {
  const { params: migratedParams } = migrateParamItemsFromStringList(params);
  return migratedParams.filter(
    (param): param is ParamItem & { type: BindableParamType } =>
      param.filterType === 'filter' &&
      isBindableDataSourceParamType(param.type),
  );
};

/** 缺省绑定视为跟随；只有显式 false 表示该组件不跟随这个画布筛选。 */
export const widgetFollowsCanvasFilter = (
  filterBindings: FilterBindings | null | undefined,
  filterId: string,
): boolean => filterBindings?.[filterId] !== false;

export type DiscoveredFilterParam = ParamItem & {
  type: BindableParamType;
  suggestedName?: string;
  sourceHint?: string;
  dataSourceIds?: number[];
};

const sourceParamKey = (dataSourceId: number, name: string, type: string) =>
  `${dataSourceId}::${name}::${type}`;

/**
 * 筛选项芯片只在仍有组件跟随时出现。
 * 同画布同名同类型并成一行。同一数据源仍用目录 params 锁定身份，避免快照漂移变成先到的那份配置。
 * 已有定义的 inputConfig 在分配 id 时优先于这次扫描。
 */
export const discoverFollowedFilterParams = (
  widgets: Array<{
    params?: ParamItem[];
    filterBindings?: FilterBindings | null;
    sourceLabel?: string;
    dataSourceId?: number;
    sourceHandle?: string;
    catalogParams?: ParamItem[];
  }>,
  previousDefinitions: Array<Pick<
    UnifiedFilterDefinition,
    'id' | 'key' | 'type' | 'inputConfig' | 'inputMode'
  >> = [],
): Map<string, DiscoveredFilterParam> => {
  const canonical = new Map<string, ParamItem['inputConfig']>();
  const catalogLocked = new Set<string>();
  widgets.forEach((widget) => {
    if (widget.dataSourceId == null || !Number.isFinite(widget.dataSourceId)) return;
    const catalog = getBindableFilterParams(widget.catalogParams);
    getBindableFilterParams(widget.params).forEach((param) => {
      const key = sourceParamKey(widget.dataSourceId as number, param.name, param.type);
      const fromCatalog = catalog.find((item) => item.name === param.name && item.type === param.type);
      if (widget.catalogParams && fromCatalog) {
        canonical.set(key, fromCatalog.inputConfig);
        catalogLocked.add(key);
        return;
      }
      if (!catalogLocked.has(key) && !canonical.has(key)) {
        canonical.set(key, param.inputConfig);
      }
    });
  });

  const occurrences: Array<{
    param: ParamItem & { type: BindableParamType };
    identityConfig?: ParamItem['inputConfig'];
    filterBindings?: FilterBindings | null;
    sourceLabel?: string;
    dataSourceId?: number;
    sourceHandle?: string;
  }> = [];
  widgets.forEach((widget) => {
    const hasSource = widget.dataSourceId != null && Number.isFinite(widget.dataSourceId);
    getBindableFilterParams(widget.params).forEach((param) => {
      const key = hasSource
        ? sourceParamKey(widget.dataSourceId as number, param.name, param.type)
        : undefined;
      occurrences.push({
        param,
        identityConfig: key && canonical.has(key) ? canonical.get(key) : param.inputConfig,
        filterBindings: widget.filterBindings,
        sourceLabel: widget.sourceLabel,
        dataSourceId: hasSource ? widget.dataSourceId : undefined,
        sourceHandle: widget.sourceHandle,
      });
    });
  });
  const sourcesByMergeKey = new Map<string, number[]>();
  const inputs: FilterParamScanInput[] = occurrences.map((item) => {
    const mergeKey = filterMergeKey({
      name: item.param.name,
      type: item.param.type,
      inputConfig: item.identityConfig,
      inputMode: item.param.inputMode,
      sourceHandle: item.sourceHandle,
    });
    if (item.dataSourceId != null) {
      const list = sourcesByMergeKey.get(mergeKey) ?? [];
      if (!list.includes(item.dataSourceId)) list.push(item.dataSourceId);
      sourcesByMergeKey.set(mergeKey, list);
    }
    return {
      name: item.param.name,
      type: item.param.type,
      alias: item.param.alias_name || item.param.name,
      defaultValue: (item.param.value as FilterValue) ?? null,
      inputConfig: item.identityConfig,
      inputMode: item.param.inputMode,
      dataSourceLabel: item.sourceLabel,
      sourceHandle: item.sourceHandle,
    };
  });
  const assigned = assignFilterDefinitionIds(groupFilterParams(inputs), previousDefinitions);
  const followed = new Set<string>();
  const mergeKeyOf = (item: (typeof occurrences)[number]) => filterMergeKey({
    name: item.param.name,
    type: item.param.type,
    inputConfig: item.identityConfig,
    inputMode: item.param.inputMode,
    sourceHandle: item.sourceHandle,
  });
  const followsSplitFilter = (
    bindings: FilterBindings | null | undefined,
    targetId: string,
    paramName: string,
    paramType: string,
  ) => {
    if (bindings && targetId in bindings) return bindings[targetId] !== false;
    const previousId = legacyFilterId(paramName, paramType);
    if (targetId !== previousId && bindings && previousId in bindings) {
      return bindings[previousId] !== false;
    }
    return widgetFollowsCanvasFilter(bindings, targetId);
  };
  occurrences.forEach((item) => {
    const target = assigned.find((candidate) => candidate.mergeKey === mergeKeyOf(item));
    if (!target) return;
    if (followsSplitFilter(item.filterBindings, target.id, item.param.name, item.param.type)) {
      followed.add(target.id);
    }
  });

  const discovered = new Map<string, DiscoveredFilterParam>();
  assigned.forEach((group) => {
    if (!followed.has(group.id)) return;
    const sample = occurrences.find((item) => mergeKeyOf(item) === group.mergeKey)?.param;
    if (!sample) return;
    discovered.set(group.id, {
      ...sample,
      inputConfig: group.sampleInputConfig,
      suggestedName: group.suggestedName,
      sourceHint: group.sourceHint,
      dataSourceIds: sourcesByMergeKey.get(group.mergeKey),
    });
  });
  return discovered;
};

/** 布局同步产出的筛定义：摘要 id 先收成 name__type，再把能唯一对应的裸名写成 definition.id。 */
export const bindDiscoveredQueryRefs = <T extends UnifiedFilterDefinition>(
  definitions: T[],
  discovered: Map<string, { dataSourceIds?: number[] }>,
): T[] => {
  const origins = new Map<string, number[]>();
  discovered.forEach((param, id) => {
    if (param.dataSourceIds?.length) origins.set(id, param.dataSourceIds);
  });
  const liveIds = new Set(definitions.map((definition) => definition.id));
  return rewriteBareQueryRefsToDefinitionIds(
    rewriteDefinitionQueryRefs(definitions, liveIds),
    origins,
  );
};

/**
 * 发现先于同步时，无人跟随的筛选项会从定义里消失。
 * 同步若据此剪掉显式 false，下一轮缺省又会被当成跟随，芯片会回来。
 * 组件仍声明该参数时，把显式关闭的绑定补回去。
 */
export const preserveUnfollowedFilterBindings = (
  existingBindings: FilterBindings | null | undefined,
  params: ParamItem[] | undefined,
  nextBindings: FilterBindings | undefined,
): FilterBindings | undefined => {
  const migratedExisting = existingBindings
    ? migrateFilterBindings(existingBindings)
    : undefined;
  const prefixes = getBindableFilterParams(params).map((param) =>
    `${param.name}__${param.type}`,
  );
  const preserved: FilterBindings = { ...(nextBindings || {}) };
  Object.entries(migratedExisting || {}).forEach(([filterId, enabled]) => {
    const parsed = parseDatasourceFilterId(filterId);
    const matchesParam = prefixes.some((prefix) =>
      filterId === prefix
      || filterId.startsWith(`${prefix}__`)
      || parsed?.legacyId === prefix);
    if (enabled === false && matchesParam && !(filterId in preserved)) {
      preserved[filterId] = false;
    }
  });
  return Object.keys(preserved).length ? preserved : undefined;
};

export const buildDefaultFilterBindings = (
  params: ParamItem[] | undefined,
  definitions: UnifiedFilterDefinition[],
  existingBindings?: FilterBindings,
  sourceHandle?: string,
): FilterBindings | undefined => {
  const migratedExisting = existingBindings
    ? migrateFilterBindings(existingBindings)
    : undefined;
  const bindableParams = getBindableFilterParams(params);
  if (!bindableParams.length || !definitions.length) {
    return migratedExisting ?? existingBindings;
  }

  const autoBindings = definitions.reduce<FilterBindings>((acc, definition) => {
    const matched = bindableParams.some((param) =>
      matchFilterDefinitionForParam(definitions, param, sourceHandle)?.id === definition.id);
    if (!matched) return acc;
    const previousId = legacyFilterId(definition.key, definition.type);
    if (migratedExisting && definition.id in migratedExisting) {
      acc[definition.id] = migratedExisting[definition.id] !== false;
      return acc;
    }
    if (migratedExisting && previousId in migratedExisting) {
      acc[definition.id] = migratedExisting[previousId] !== false;
      return acc;
    }
    acc[definition.id] = true;
    return acc;
  }, {});

  const merged = !Object.keys(autoBindings).length
    ? (migratedExisting ?? existingBindings)
    : {
      ...autoBindings,
      ...Object.entries(migratedExisting || {}).reduce<FilterBindings>(
        (bindings, [filterId, enabled]) => {
          if (filterId in autoBindings) bindings[filterId] = enabled;
          return bindings;
        },
        {},
      ),
    };

  // 全局行已经消失时，显式 false 不在 autoBindings 里。打开配置要留住它，
  // 否则面板把缺省当成跟随。没有明确关过的参数不补 false。
  return preserveUnfollowedFilterBindings(existingBindings, params, merged) ?? merged;
};

/**
 * 已有 bindings：仅 remap legacy `__stringList` → `__string`，保留显式 enabled/disabled。
 * 无 bindings：才按定义生成默认绑定。
 */
export const resolveEffectiveFilterBindings = (
  params: ParamItem[] | undefined,
  definitions: UnifiedFilterDefinition[],
  existingBindings?: FilterBindings | null,
): FilterBindings | undefined => {
  if (existingBindings && Object.keys(existingBindings).length > 0) {
    return migrateFilterBindings(existingBindings);
  }
  return buildDefaultFilterBindings(params, definitions, undefined);
};

const getRelativeTimeRangeMinutes = (timeParams: unknown): number | null => {
  if (typeof timeParams === 'number' && Number.isFinite(timeParams) && timeParams > 0) {
    return timeParams;
  }
  if (!timeParams || typeof timeParams !== 'object' || Array.isArray(timeParams)) {
    return null;
  }
  const selectValue = (timeParams as { selectValue?: unknown }).selectValue;
  if (typeof selectValue === 'number' && Number.isFinite(selectValue) && selectValue > 0) {
    return selectValue;
  }
  return null;
};

export const formatTimeRange = (timeParams: any): unknown => {
  const relativeMinutes = getRelativeTimeRangeMinutes(timeParams);
  if (relativeMinutes !== null) {
    return { selectValue: relativeMinutes };
  }

  if (timeParams && Array.isArray(timeParams) && timeParams.length === 2) {
    return [
      formatOpsRequestTime(timeParams[0]),
      formatOpsRequestTime(timeParams[1]),
    ];
  }

  if (timeParams && timeParams.start && timeParams.end) {
    return {
      start: formatOpsRequestTime(timeParams.start),
      end: formatOpsRequestTime(timeParams.end),
    };
  }

  return timeParams;
};

const formatTimeRangeForSignature = (timeParams: any): unknown => {
  const relativeMinutes = getRelativeTimeRangeMinutes(timeParams);
  if (relativeMinutes !== null) {
    return { mode: 'relative', value: relativeMinutes };
  }

  if (timeParams && Array.isArray(timeParams) && timeParams.length === 2) {
    return [
      formatOpsRequestTime(timeParams[0]),
      formatOpsRequestTime(timeParams[1]),
    ];
  }

  if (timeParams && timeParams.start && timeParams.end) {
    return {
      start: formatOpsRequestTime(timeParams.start),
      end: formatOpsRequestTime(timeParams.end),
    };
  }

  return { mode: 'relative', value: 10080 };
};

export const OMIT_DATA_SOURCE_PARAM = Symbol('omit-data-source-param');

const createDateRangeResolutionContext = (): DateRangeResolutionContext => ({
  referenceNow: Date.now(),
  timezone: getDateRangeTimezone(),
});

export const formatDataSourceParamValue = (
  type: string,
  value: unknown,
  resolutionContext: DateRangeResolutionContext,
  timeRangeFormatter: (timeParams: any) => unknown = formatTimeRange,
): unknown | typeof OMIT_DATA_SOURCE_PARAM => {
  if (value === null || value === undefined || value === '') {
    return OMIT_DATA_SOURCE_PARAM;
  }
  if (Array.isArray(value) && value.length === 0) {
    return OMIT_DATA_SOURCE_PARAM;
  }
  if (type === 'dateRange') {
    return resolveDateRange(value, resolutionContext) ?? OMIT_DATA_SOURCE_PARAM;
  }
  return type === 'timeRange' ? timeRangeFormatter(value) : value;
};

type WidgetMessage = (id: string, defaultMessage?: string) => string;

export const fetchWidgetData = async ({
  config,
  dataSource,
  extraParams,
  getSourceDataByApiId,
  unifiedFilterValues,
  filterBindings,
  filterDefinitions,
  throwError = false,
  chartType,
  t,
}: {
  config: any;
  dataSource?: any;
  extraParams?: Record<string, any>;
  getSourceDataByApiId: (dataSource: any, params: any) => Promise<any>;
  unifiedFilterValues?: Record<string, FilterValue>;
  filterBindings?: FilterBindings;
  filterDefinitions?: UnifiedFilterDefinition[];
  throwError?: boolean;
  chartType?: string;
  t?: WidgetMessage;
}) => {
  if (!config?.dataSource) {
    return null;
  }

  try {
    const finalRequestParams = buildWidgetRequestParams({
      config,
      dataSource,
      extraParams,
      unifiedFilterValues,
      filterBindings,
      filterDefinitions,
      chartType: chartType || config?.chartType,
      t,
    });
    if (!finalRequestParams) return null;

    const result = await getSourceDataByApiId(config.dataSource, finalRequestParams);
    return result.data;
  } catch (err: any) {
    if (isTransportCanceled(err)) {
      if (throwError) throw err;
      return null;
    }
    console.error('获取数据失败:', err);
    if (throwError) {
      throw err;
    }
    return null;
  }
};

export const buildWidgetExtraParams = ({
  namespaceId,
  isTableLikeChart,
  tableQueryParams,
  runtimeParams,
  dataSourceParams,
}: {
  namespaceId?: number;
  isTableLikeChart: boolean;
  tableQueryParams: Record<string, unknown>;
  runtimeParams: Record<string, unknown>;
  dataSourceParams?: ParamItem[];
}) => ({
  ...(namespaceId !== undefined ? { namespace_id: namespaceId } : {}),
  ...(isTableLikeChart
    ? buildTableQueryParams({ dataSourceParams, queryParams: tableQueryParams })
    : {}),
  ...runtimeParams,
});

export interface WidgetRequestHistory {
  signature: string | null;
  filterSearchVersion: number;
  namespaceSearchVersion: number;
  reloadVersion: string;
  tableQueryKey: string;
  hasRequested: boolean;
}

export interface WidgetRequestSnapshot {
  requestEnabled: boolean;
  requestSignature: string | null;
  hasRequestParams: boolean;
  hasRequestKey: boolean;
  filterSearchVersion: number;
  namespaceSearchVersion: number;
  reloadVersion: string;
  tableQueryKey: string;
  hasEnabledFilterBindings: boolean;
  widgetUsesNamespace: boolean;
  isTableLikeChart: boolean;
}

export const createWidgetRequestHistory = (
  current: WidgetRequestSnapshot,
): WidgetRequestHistory => ({
  signature: null,
  filterSearchVersion: current.filterSearchVersion,
  namespaceSearchVersion: current.namespaceSearchVersion,
  reloadVersion: current.reloadVersion,
  tableQueryKey: current.tableQueryKey,
  hasRequested: false,
});

export const decideWidgetRequest = ({
  history,
  current,
}: {
  history: WidgetRequestHistory;
  current: WidgetRequestSnapshot;
}): { shouldFetch: boolean; nextHistory: WidgetRequestHistory } => {
  const requestAvailable =
    current.requestEnabled &&
    Boolean(current.requestSignature) &&
    current.hasRequestParams &&
    current.hasRequestKey;

  if (!requestAvailable) {
    return {
      shouldFetch: false,
      nextHistory: {
        signature: current.requestSignature,
        filterSearchVersion: current.filterSearchVersion,
        namespaceSearchVersion: current.namespaceSearchVersion,
        reloadVersion: current.reloadVersion,
        tableQueryKey: current.tableQueryKey,
        hasRequested: false,
      },
    };
  }

  const shouldFetchForFilterSearch =
    history.filterSearchVersion !== current.filterSearchVersion &&
    current.hasEnabledFilterBindings;
  const shouldFetchForNamespaceSearch =
    history.namespaceSearchVersion !== current.namespaceSearchVersion &&
    current.widgetUsesNamespace;
  const shouldFetchForTableQuery =
    current.isTableLikeChart &&
    history.tableQueryKey !== current.tableQueryKey;
  const shouldFetch =
    !history.hasRequested ||
      history.signature !== current.requestSignature ||
      history.reloadVersion !== current.reloadVersion ||
      shouldFetchForFilterSearch ||
      shouldFetchForNamespaceSearch ||
      shouldFetchForTableQuery;

  return {
    shouldFetch,
    nextHistory: {
      signature: current.requestSignature,
      filterSearchVersion: current.filterSearchVersion,
      namespaceSearchVersion: current.namespaceSearchVersion,
      reloadVersion: current.reloadVersion,
      tableQueryKey: current.tableQueryKey,
      hasRequested: history.hasRequested || shouldFetch,
    },
  };
};

export const shouldShowInitialWidgetLoading = ({
  loading,
  hasRawPayload,
  hasSettledRequest,
}: {
  loading: boolean;
  isTableLikeChart: boolean;
  hasRawPayload: boolean;
  hasSettledRequest: boolean;
}): boolean =>
  loading && !hasRawPayload && !hasSettledRequest;

export const hasActiveWidgetRuntimeParams = (
  chartType: string | undefined,
  runtimeParams: Record<string, unknown>,
): boolean => supportsComponentSwitch(chartType) && Object.keys(runtimeParams).length > 0;

const requiredCatalogFor = (
  sourceParams: ParamItem[],
  definitionParams?: ParamItem[],
): Array<{ name?: string; required?: boolean }> => {
  const names = new Set(sourceParams.map((param) => param.name));
  const catalog = Array.isArray(definitionParams) ? definitionParams : [];
  const flagged = catalog.filter((param) => param.required === true && names.has(param.name));
  return flagged.length > 0 ? flagged : sourceParams;
};

const widgetSourceParams = (
  config: { dataSourceParams?: ParamItem[] } | null | undefined,
  dataSource: { params?: ParamItem[] } | null | undefined,
): ParamItem[] => {
  const rawParams = Array.isArray(config?.dataSourceParams) && config.dataSourceParams.length > 0
    ? config.dataSourceParams
    : dataSource?.params;
  return Array.isArray(rawParams) ? rawParams : [];
};

const applyDataVariableParams = (
  userParams: Record<string, unknown>,
  columns: Record<string, ColumnResult> | undefined,
): { params: Record<string, unknown>; preserveArrayNames: Set<string> } | null => {
  if (!columns) {
    // 取值列还没到就发出去，请求体里会留下 { dataVariableId }。
    if (collectVariableIds(userParams).length > 0) return null;
    return { params: userParams, preserveArrayNames: new Set() };
  }
  const preserveArrayNames = new Set(
    Object.entries(userParams)
      .filter(([, value]) => isDataVariableRef(value))
      .map(([name]) => name),
  );
  const resolved = resolveParamRecord(userParams, columns);
  if (resolved.blocked) return null;
  return { params: (resolved as { blocked: false; params: Record<string, unknown> }).params, preserveArrayNames };
};

export const widgetDataVariableBlockReason = ({
  config,
  dataSource,
  extraParams,
  dataVariableColumns,
  unifiedFilterValues,
  filterBindings,
  filterDefinitions,
  resolutionContext,
  chartType,
  t,
}: {
  config: { dataSourceParams?: ParamItem[]; filterBindings?: FilterBindings; chartType?: string } | null | undefined;
  dataSource?: { params?: ParamItem[] } | null;
  extraParams?: Record<string, unknown>;
  dataVariableColumns?: Record<string, ColumnResult>;
  unifiedFilterValues?: Record<string, FilterValue>;
  filterBindings?: FilterBindings;
  filterDefinitions?: UnifiedFilterDefinition[];
  resolutionContext?: DateRangeResolutionContext;
  chartType?: string;
  t?: WidgetMessage;
}): ColumnBlockReason | null => {
  if (!dataVariableColumns) return null;
  const sourceParams = widgetSourceParams(config, dataSource);
  const userParams: Record<string, unknown> = {};
  sourceParams.forEach((param) => {
    userParams[param.name] = param.value;
  });
  Object.assign(userParams, extraParams ?? {});
  const resolved = resolveParamRecord(userParams, dataVariableColumns);
  if (resolved.blocked) return resolved.reason;
  const readyParams = (resolved as { blocked: false; params: Record<string, unknown> }).params;
  const preserveArrayNames = new Set(
    Object.entries(userParams)
      .filter(([, value]) => isDataVariableRef(value))
      .map(([name]) => name),
  );
  const requestParams = processDataSourceParams({
    sourceParams,
    definitionParams: Array.isArray(dataSource?.params) ? dataSource.params : undefined,
    userParams: readyParams,
    unifiedFilterValues,
    filterBindings: filterBindings ?? config?.filterBindings,
    filterDefinitions,
    resolutionContext,
    chartType: chartType || config?.chartType,
    preserveArrayNames,
    t,
  });
  if (missingRequiredParam(
    requiredCatalogFor(sourceParams, Array.isArray(dataSource?.params) ? dataSource.params : undefined),
    requestParams,
  )) return 'empty';
  return null;
};

export const buildWidgetRequestParams = ({
  config,
  dataSource,
  extraParams,
  unifiedFilterValues,
  filterBindings,
  filterDefinitions,
  resolutionContext = createDateRangeResolutionContext(),
  chartType,
  dataVariableColumns,
  t,
}: {
  config: any;
  dataSource?: any;
  extraParams?: Record<string, any>;
  unifiedFilterValues?: Record<string, FilterValue>;
  filterBindings?: FilterBindings;
  filterDefinitions?: UnifiedFilterDefinition[];
  resolutionContext?: DateRangeResolutionContext;
  chartType?: string;
  dataVariableColumns?: Record<string, ColumnResult>;
  t?: WidgetMessage;
}) => {
  const sourceParams = widgetSourceParams(config, dataSource);

  const userParams: Record<string, unknown> = {};
  sourceParams.forEach((param: any) => {
    userParams[param.name] = param.value;
  });
  Object.assign(userParams, extraParams || {});
  const applied = applyDataVariableParams(userParams, dataVariableColumns);
  if (!applied) return null;

  const requestParams = processDataSourceParams({
    sourceParams,
    definitionParams: Array.isArray(dataSource?.params) ? dataSource.params : undefined,
    userParams: applied.params,
    unifiedFilterValues,
    filterBindings,
    filterDefinitions,
    resolutionContext,
    chartType: chartType || config?.chartType,
    preserveArrayNames: applied.preserveArrayNames,
    t,
  });
  if (
    collectVariableIds(userParams).length > 0
    && missingRequiredParam(
      requiredCatalogFor(sourceParams, Array.isArray(dataSource?.params) ? dataSource.params : undefined),
      requestParams,
    )
  ) {
    return null;
  }

  return requestParams;
};

export const buildWidgetRequestSignatureParams = ({
  config,
  dataSource,
  extraParams,
  unifiedFilterValues,
  filterBindings,
  filterDefinitions,
  resolutionContext = createDateRangeResolutionContext(),
  chartType,
  dataVariableColumns,
  t,
}: {
  config: any;
  dataSource?: any;
  extraParams?: Record<string, any>;
  unifiedFilterValues?: Record<string, FilterValue>;
  filterBindings?: FilterBindings;
  filterDefinitions?: UnifiedFilterDefinition[];
  resolutionContext?: DateRangeResolutionContext;
  chartType?: string;
  dataVariableColumns?: Record<string, ColumnResult>;
  t?: WidgetMessage;
}) => {
  const sourceParams = widgetSourceParams(config, dataSource);

  const userParams: Record<string, unknown> = {};
  sourceParams.forEach((param: any) => {
    userParams[param.name] = param.value;
  });
  Object.assign(userParams, extraParams || {});
  const applied = applyDataVariableParams(userParams, dataVariableColumns);
  if (!applied) return null;

  const requestParams = processDataSourceParams({
    sourceParams,
    definitionParams: Array.isArray(dataSource?.params) ? dataSource.params : undefined,
    userParams: applied.params,
    unifiedFilterValues,
    filterBindings,
    filterDefinitions,
    resolutionContext,
    timeRangeFormatter: formatTimeRangeForSignature,
    chartType: chartType || config?.chartType,
    preserveArrayNames: applied.preserveArrayNames,
    t,
  });
  if (
    collectVariableIds(userParams).length > 0
    && missingRequiredParam(
      requiredCatalogFor(sourceParams, Array.isArray(dataSource?.params) ? dataSource.params : undefined),
      requestParams,
    )
  ) {
    return null;
  }

  return requestParams;
};

/** 数据变量请求走和组件同一条参数整形：筛选联动覆盖对应参数，取值列保持数组。 */
export const buildDataVariableRequestParams = ({
  variable,
  resolvedParams,
  dataSource,
  filterValues,
  filterDefinitions,
}: {
  variable: DataVariable;
  resolvedParams: Record<string, unknown>;
  dataSource?: { params?: ParamItem[] } | null;
  filterValues?: Record<string, FilterValue>;
  filterDefinitions?: UnifiedFilterDefinition[];
}): Record<string, unknown> => {
  const catalog = Array.isArray(dataSource?.params) ? dataSource.params : [];
  if (catalog.length === 0) return resolvedParams;
  const sourceParams = catalog.map((param) => ({
    ...param,
    value: Object.prototype.hasOwnProperty.call(variable.params, param.name)
      ? variable.params[param.name]
      : param.value,
    ...(variable.paramInputs?.[param.name]
      ? { inputConfig: variable.paramInputs[param.name] }
      : {}),
  }));
  const preserveArrayNames = new Set(
    Object.entries(variable.params)
      .filter(([, value]) => isDataVariableRef(value))
      .map(([name]) => name),
  );
  const shaped = processDataSourceParams({
    sourceParams,
    definitionParams: catalog,
    userParams: resolvedParams,
    unifiedFilterValues: filterValues,
    filterBindings: variable.filterBindings,
    filterDefinitions,
    preserveArrayNames,
  });
  if (missingRequiredParam(catalog, shaped)) {
    throw new DataVariableBlocked('empty');
  }
  return shaped;
};

export const dataVariableFilterSources = (
  variables: DataVariable[],
  dataSources: Array<{
    id: number;
    name?: string;
    rest_api?: string;
    params?: ParamItem[];
    is_build_in?: boolean;
    build_in_key?: string | null;
    portable_key?: string | null;
  }>,
) => variables.flatMap((variable) => {
  const dataSource = dataSources.find((source) => source.id === variable.dataSourceId);
  if (!dataSource) return [];
  return [{
    params: dataSource.params,
    filterBindings: variable.filterBindings,
    sourceLabel: dataSource.name || dataSource.rest_api,
    dataSourceId: variable.dataSourceId,
    sourceHandle: datasourceSourceHandle(dataSource),
    catalogParams: dataSource.params,
  }];
});

export const processDataSourceParams = ({
  sourceParams,
  definitionParams,
  userParams = {},
  unifiedFilterValues,
  filterBindings,
  filterDefinitions,
  resolutionContext = createDateRangeResolutionContext(),
  timeRangeFormatter = formatTimeRange,
  preserveArrayNames,
  t: translate,
}: {
  sourceParams: any;
  definitionParams?: ParamItem[];
  userParams?: Record<string, any>;
  unifiedFilterValues?: Record<string, FilterValue>;
  filterBindings?: FilterBindings;
  filterDefinitions?: UnifiedFilterDefinition[];
  resolutionContext?: DateRangeResolutionContext;
  timeRangeFormatter?: (timeParams: any) => unknown;
  chartType?: string;
  preserveArrayNames?: Set<string>;
  t?: WidgetMessage;
}) => {
  const t: WidgetMessage =
    translate ?? ((id, defaultMessage) => defaultMessage ?? id);

  if (!sourceParams || !Array.isArray(sourceParams)) {
    return Object.fromEntries(
      Object.entries(userParams).filter(
        ([, value]) => value !== null && value !== undefined && value !== '',
      ),
    );
  }

  const processedParams: Record<string, unknown> = { ...userParams };
  delete processedParams[ORGANIZATION_PARAM_RUNTIME_KEY];
  const migratedSourceParams = migrateParamItemsFromStringList(sourceParams).params;
  const definitionByName = new Map(
    migrateParamItemsFromStringList(definitionParams).params.map((param) => [param.name, param]),
  );
  const setProcessedParam = (name: string, type: string, value: unknown) => {
    const formatted = formatDataSourceParamValue(
      type,
      value,
      resolutionContext,
      timeRangeFormatter,
    );
    if (formatted === OMIT_DATA_SOURCE_PARAM) {
      delete processedParams[name];
    } else {
      processedParams[name] = formatted;
    }
  };

  // 构建统一筛选定义映射：filterId -> definition
  const definitionsMap = new Map(
    (filterDefinitions || []).map((d) => [d.id, d]),
  );

  // 构建参数名到绑定的统一筛选ID的映射
  // 返回值：
  // - hasBinding: 组件是否绑定了统一筛选
  // - bindingDisabled: 绑定的统一筛选是否被禁用
  // - value: 统一筛选的当前值
  // - definition: 匹配到的筛选项（用于 multiple 形状）
  const getUnifiedFilterValue = (
    param: ParamItem,
  ): {
    hasBinding: boolean;
    bindingDisabled: boolean;
    value: FilterValue | undefined;
    definition?: UnifiedFilterDefinition;
  } => {
    if (!filterBindings || !unifiedFilterValues) {
      return { hasBinding: false, bindingDisabled: false, value: undefined };
    }

    const candidates = Object.entries(filterBindings).flatMap(([filterId, isEnabled]) => {
      const def = definitionsMap.get(filterId);
      if (!def || def.key !== param.name || def.type !== param.type) return [];
      return [{ filterId, isEnabled, def }];
    });
    if (!candidates.length) {
      return { hasBinding: false, bindingDisabled: false, value: undefined };
    }
    const preferred = matchFilterDefinitionForParam(
      candidates.map((item) => item.def),
      param,
    );
    const chosen = candidates.find((item) => item.def.id === preferred?.id);
    if (!chosen) {
      return { hasBinding: false, bindingDisabled: false, value: undefined };
    }
    if (!chosen.isEnabled || !chosen.def.enabled) {
      return {
        hasBinding: true,
        bindingDisabled: true,
        value: undefined,
        definition: chosen.def,
      };
    }
    return {
      hasBinding: true,
      bindingDisabled: false,
      value: unifiedFilterValues[chosen.filterId],
      definition: chosen.def,
    };
  };

  const resolveConsumerMultiple = (
    param: ParamItem,
    boundDefinition?: UnifiedFilterDefinition,
  ): boolean => {
    if (boundDefinition) {
      return isMultipleSelectInputConfig(boundDefinition.inputConfig);
    }
    return isMultipleSelectInputConfig(param.inputConfig);
  };

  const setShapedParam = (
    name: string,
    type: string,
    value: unknown,
    multiple: boolean,
  ) => {
    // 仅字符串侧按 multiple 规范形状；timeRange/dateRange 等保持原协议
    if (name === 'query' && isPromqlRowList(value)) {
      const promqlValue = promqlRequestValue(value);
      if (promqlValue === undefined) {
        delete processedParams[name];
        return;
      }
      setProcessedParam(name, type, promqlValue);
      return;
    }
    if (type === 'string' && !(preserveArrayNames?.has(name) && Array.isArray(value))) {
      const shaped = coerceRequestValueForMultiple(value, multiple);
      if (shaped === null) {
        delete processedParams[name];
        return;
      }
      setProcessedParam(name, type, shaped);
      return;
    }
    if (
      value === null ||
      value === undefined ||
      value === '' ||
      (Array.isArray(value) && value.length === 0)
    ) {
      delete processedParams[name];
      return;
    }
    setProcessedParam(name, type, value);
  };

  const organizationNames: string[] = [];
  const seenOrgNames = new Set<string>();
  const hitsOrganizationSemantic = (
    param: ParamItem,
    boundDefinition?: UnifiedFilterDefinition,
    hasBinding = false,
    bindingDisabled = false,
  ): boolean => {
    if (bindingDisabled) return false;
    if (hasBinding && isOrganizationControl(boundDefinition)) return true;
    if (isOrganizationControl(param)) return true;
    return isOrganizationControl(definitionByName.get(param.name));
  };
  const noteOrganizationParam = (name: string, isOrg: boolean) => {
    if (!name || !isOrg || seenOrgNames.has(name)) return;
    seenOrgNames.add(name);
    organizationNames.push(name);
  };

  migratedSourceParams.forEach((param: any) => {
    const { name, filterType, value: defaultValue, type } = param;

    // 优先级：fixed > 统一筛选 > params > 默认值
    switch (filterType) {
      case 'fixed':
        // 固定参数：直接使用配置值（形状仍按参数自身 multiple）
        noteOrganizationParam(name, hitsOrganizationSemantic(param));
        setShapedParam(
          name,
          type,
          defaultValue,
          resolveConsumerMultiple(param),
        );
        break;

      case 'filter': {
        // 筛选参数：检查统一筛选绑定
        const {
          hasBinding,
          bindingDisabled,
          value: unifiedValue,
          definition,
        } = getUnifiedFilterValue(param);

        noteOrganizationParam(
          name,
          hitsOrganizationSemantic(param, definition, hasBinding, bindingDisabled),
        );
        if (hasBinding) {
          if (bindingDisabled) {
            // 绑定的统一筛选被禁用：不传该参数
            delete processedParams[name];
          } else {
            // 有绑定：按筛选项 multiple 决定形状；空则省略
            setShapedParam(
              name,
              type,
              unifiedValue,
              resolveConsumerMultiple(param, definition),
            );
          }
        } else {
          // 无绑定：使用默认值，按参数自身 multiple
          setShapedParam(
            name,
            type,
            defaultValue,
            resolveConsumerMultiple(param),
          );
        }
        break;
      }

      case 'params':
        noteOrganizationParam(name, hitsOrganizationSemantic(param));
        // 私有参数：使用用户传入的参数值，按组件参数/覆盖的 multiple
        if (Object.prototype.hasOwnProperty.call(processedParams, name)) {
          setShapedParam(
            name,
            type,
            processedParams[name],
            resolveConsumerMultiple(param),
          );
        } else {
          setShapedParam(
            name,
            type,
            defaultValue,
            resolveConsumerMultiple(param),
          );
        }
        break;

      default:
        // 没标 filterType。普通参数仍用配置值；数据变量用已经解析好的取值列。
        noteOrganizationParam(name, hitsOrganizationSemantic(param));
        if (isDataVariableRef(defaultValue)) {
          if (Object.prototype.hasOwnProperty.call(processedParams, name)) {
            setShapedParam(
              name,
              type,
              processedParams[name],
              resolveConsumerMultiple(param),
            );
          } else {
            delete processedParams[name];
          }
          break;
        }
        if (defaultValue !== undefined) {
          setShapedParam(
            name,
            type,
            defaultValue,
            resolveConsumerMultiple(param),
          );
        }
    }
  });

  if (organizationNames.length > 1) {
    throw new Error(
      t('dashboard.multipleOrgParams', '同一请求不能声明多个组织控件参数'),
    );
  }
  if (organizationNames.length === 1) {
    processedParams[ORGANIZATION_PARAM_RUNTIME_KEY] = organizationNames[0];
  }

  return Object.fromEntries(
    Object.entries(processedParams).filter(
      ([, value]) =>
        value !== null &&
        value !== undefined &&
        value !== '' &&
        !(Array.isArray(value) && value.length === 0),
    ),
  );
};
