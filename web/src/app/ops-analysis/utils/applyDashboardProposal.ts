import type { InputControlConfig, OptionsQueryParamValue, ParamItem } from '@/app/ops-analysis/types/dataSource';
import { isSceneWidgetType } from '@/app/ops-analysis/types/sceneWidgetCapability';
import { sanitizeComponentSwitchParams, supportsComponentSwitch } from '@/app/ops-analysis/utils/componentParamSwitch';
import { logStringParamMigrationWarnings } from '@/app/ops-analysis/utils/stringParamMultipleMigrate';
import type {
  DashboardLayoutItem,
  DashboardWidgetLayoutItem,
  FilterValue,
  OtherConfig,
  UnifiedFilterDefinition,
  ValueConfig,
} from '@/app/ops-analysis/types/dashBoard';
import { isCanvasRefreshIntervalMs } from '@/app/ops-analysis/utils/canvasRefreshInterval';
import {
  DASHBOARD_GRID_COLS,
  DASHBOARD_PROPOSAL_CELL_WIDTH,
} from '@/app/ops-analysis/utils/dashboardGridColumns';
import { scaleDashboardGridHeight } from '@/app/ops-analysis/utils/dashboardGridRows';
import { isDashboardGroupItem, isDashboardWidgetItem } from '@/app/ops-analysis/utils/dashboardGroups';
import {
  applyChangedDefaultsIfStillOnPrevious,
  syncFilterValuesWithDefinitions,
} from '@/app/ops-analysis/utils/unifiedFilterState';
import {
  scanDataSourceFilterParams,
  type ScannableFilterDataSource,
} from '@/app/ops-analysis/utils/scanUnifiedFilterParams';
import type { ProposalSkip, ProposalSkipReason } from '@/app/ops-analysis/utils/proposalSkipNotice';
import { optionsSourceIdentity } from '@/app/ops-analysis/utils/optionsSourceIdentity';
import { normalizeInputConfigResult } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import { CHART_DISPLAY_KEYS } from '@/app/ops-analysis/utils/chartDisplay';
import { omitForeignChartTypeFields } from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import {
  activeOverlayFields,
  persistLineBarOverlay,
  planOverlayMapping,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import { LINE_BAR_OVERLAY_KEYS } from '@/app/ops-analysis/utils/lineBarOverlay';
import {
  collectOptionsQueryParamIssues,
  dynamicQueryParamsOf,
  readableQueryPath,
  readableQueryToken,
  withoutRejectedQueryParams,
  type OptionsQueryNode,
  type OptionsQueryValidationIssue,
} from '@/app/ops-analysis/utils/optionsQueryParamRefs';

export const DASHBOARD_PROPOSAL_SCHEMA_VERSION = '1.0';

const FORMAT_VALUE_CONFIG_KEYS = [
  'unit',
  'unitId',
  'conversionFactor',
  'decimalPlaces',
  'valueMappings',
  'thresholdColors',
  'gaugeMin',
  'gaugeMax',
  'gaugeShape',
  'compare',
  'compareMode',
  'chartThemeMode',
  'appearance',
  'actions',
] as const;

export interface DashboardProposalWidget {
  i?: string;
  id?: string;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  name?: string;
  description?: string;
  /** 写了才改所属分组。null 表示移出分组，省略则保留。 */
  groupId?: string | null;
  /** 明确删除这张卡。方案没写到的卡留下。 */
  removed?: boolean;
  valueConfig?: ValueConfig;
}

export interface DashboardProposalGroup {
  i?: string;
  id?: string;
  name?: string;
  description?: string;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
  /** 解散这一组。组内的卡留下，并退出该组。 */
  removed?: boolean;
}

export interface DashboardProposalFilter {
  id?: string;
  key?: string;
  name?: string;
  type?: UnifiedFilterDefinition['type'];
  defaultValue?: FilterValue;
  order?: number;
  enabled?: boolean;
  /**
   * 忽略。编辑器筛选弹窗没有逐条删除，写了也不删定义。
   * 停用写 enabled: false。
   */
  removed?: boolean;
  inputMode?: UnifiedFilterDefinition['inputMode'];
  options?: UnifiedFilterDefinition['options'];
  inputConfig?: UnifiedFilterDefinition['inputConfig'];
}

export interface DashboardProposal {
  schemaVersion?: string;
  dashboardId?: string;
  layout?: DashboardProposalWidget[];
  filters?: DashboardProposalFilter[];
  /** 当前选中的筛选值。省略保留。某条 id 写 null、空字符串或空数组表示清空该条当前值。 */
  filterValues?: Record<string, FilterValue>;
  groups?: DashboardProposalGroup[];
  otherConfig?: OtherConfig;
  refreshInterval?: number;
}

export interface ApplyDashboardProposalInput {
  layout: DashboardLayoutItem[];
  filters: UnifiedFilterDefinition[];
  filterValues: Record<string, FilterValue>;
  proposal: DashboardProposal;
  allocateId: (preferred: string | undefined, used: Set<string>) => string;
  dataSources?: readonly ScannableFilterDataSource[];
}

export type ApplyDashboardProposalResult =
  | {
    ok: true;
    layout: DashboardLayoutItem[];
    filters: UnifiedFilterDefinition[];
    filterValues: Record<string, FilterValue>;
    otherConfig?: OtherConfig;
    refreshInterval?: number;
    warnings?: string[];
    skips?: ProposalSkip[];
  }
  | {
    ok: false;
    reason: 'schema' | 'proposal';
  };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value);

const stable = (value: unknown): string => {
  if (Array.isArray(value)) {
    return `[${value.map((item) => stable(item)).join(',')}]`;
  }
  if (isRecord(value)) {
    return `{${Object.keys(value).sort().map((key) => `${key}:${stable(value[key])}`).join(',')}}`;
  }
  return JSON.stringify(value ?? null);
};

const hasOwn = (value: object, key: string) => Object.prototype.hasOwnProperty.call(value, key);

const isSceneLayoutItem = (item: DashboardWidgetLayoutItem) =>
  isSceneWidgetType(item.valueConfig?.sceneWidgetType)
  || isSceneWidgetType(item.valueConfig?.chartType)
  || item.itemType === 'sceneWidget';

const isProposalSceneWidget = (item: DashboardProposalWidget) =>
  isSceneWidgetType(item.valueConfig?.sceneWidgetType)
  || isSceneWidgetType(item.valueConfig?.chartType);

const sorted = (values: string[]) => [...values].sort();

const paramNames = (config: ValueConfig | undefined) =>
  sorted((config?.dataSourceParams || []).map((param) => param.name).filter(Boolean));

const sourceIdentities = (config: ValueConfig | undefined) => (
  Array.isArray(config?.sources) ? config.sources.map((source) => {
    if (!isRecord(source)) return null;
    return {
      chartType: typeof source.chartType === 'string' ? source.chartType : '',
      dataSource: source.dataSource == null ? '' : String(source.dataSource),
      dimensionField: typeof source.dimensionField === 'string' ? source.dimensionField : '',
      valueField: typeof source.valueField === 'string' ? source.valueField : '',
      valueFields: source.valueFields ?? [],
      seriesField: typeof source.seriesField === 'string' ? source.seriesField : '',
    };
  }) : []
);

export const widgetContractDigest = (config: ValueConfig | undefined): string => stable({
  chartType: config?.chartType || '',
  dataSource: config?.dataSource == null ? '' : String(config.dataSource),
  selectedFields: sorted(config?.selectedFields || []),
  descriptionField: config?.descriptionField || '',
  topNLabelField: config?.topNLabelField || '',
  topNValueField: config?.topNValueField || '',
  dimensionField: config?.dimensionField || '',
  valueField: config?.valueField || '',
  valueFields: config?.valueFields || [],
  seriesField: config?.seriesField || '',
  multiValueLabelField: config?.multiValueLabelField || '',
  multiValueValueField: config?.multiValueValueField || '',
  nodeGraphIdentityMode: config?.nodeGraphIdentityMode || '',
  nodeGraphSourceField: config?.nodeGraphSourceField || '',
  nodeGraphTargetField: config?.nodeGraphTargetField || '',
  nodeGraphValueField: config?.nodeGraphValueField || '',
  nodeGraphTargetPortField: config?.nodeGraphTargetPortField || '',
  eventTimelineFields: {
    timeField: config?.eventTimeline?.timeField || '',
    titleField: config?.eventTimeline?.titleField || '',
    descriptionField: config?.eventTimeline?.descriptionField || '',
    categoryField: config?.eventTimeline?.categoryField || '',
    statusField: config?.eventTimeline?.statusField || '',
    linkField: config?.eventTimeline?.linkField || '',
  },
  paramNames: paramNames(config),
  sources: sourceIdentities(config),
});

const controlOf = (filter: { inputConfig?: InputControlConfig; inputMode?: string }) =>
  filter.inputConfig?.control || filter.inputMode || 'input';


export const filterContractDigest = (filter: {
  key?: string;
  name?: string;
  type?: string;
  defaultValue?: FilterValue;
  enabled?: boolean;
  inputMode?: string;
  inputConfig?: InputControlConfig;
}): string => stable({
  key: filter.key || '',
  name: filter.name || '',
  type: filter.type || '',
  defaultValue: filter.defaultValue ?? null,
  enabled: filter.enabled !== false,
  control: controlOf(filter),
  optionsSource: optionsSourceIdentity(filter.inputConfig),
});

/**
 * 选项源对象按键覆盖。没写 queryParams 就留下画布上的上游。
 * 清空上游必须显式写 queryParams: {}。
 */
const mergeOptionsSource = (
  stored: Record<string, unknown> | undefined,
  proposal: Record<string, unknown>,
): Record<string, unknown> => {
  const next = { ...stored, ...proposal };
  if (!hasOwn(proposal, 'queryParams')) {
    if (stored && hasOwn(stored, 'queryParams')) next.queryParams = stored.queryParams;
    else delete next.queryParams;
    return next;
  }
  if (isRecord(proposal.queryParams) && Object.keys(proposal.queryParams).length === 0) {
    delete next.queryParams;
  }
  return next;
};

const overlayInputConfig = (
  stored: ParamItem['inputConfig'],
  proposal: ParamItem['inputConfig'],
): ParamItem['inputConfig'] => {
  if (!proposal) return stored;
  if (!stored || !isRecord(proposal)) return proposal;
  const next = { ...stored, ...proposal } as Record<string, unknown>;
  const proposalRecord = proposal as unknown as Record<string, unknown>;
  if (hasOwn(proposalRecord, 'optionsSource') && isRecord(proposalRecord.optionsSource)) {
    const storedSource = (stored as unknown as { optionsSource?: unknown }).optionsSource;
    next.optionsSource = mergeOptionsSource(isRecord(storedSource) ? storedSource : undefined, proposalRecord.optionsSource);
  }
  const storedRecord = stored as { componentSwitch?: boolean };
  if (!hasOwn(proposal, 'componentSwitch') && hasOwn(storedRecord, 'componentSwitch')) {
    return { ...next, componentSwitch: storedRecord.componentSwitch } as ParamItem['inputConfig'];
  }
  return next as ParamItem['inputConfig'];
};

const overlayParams = (stored: ParamItem[] | undefined, proposal: ParamItem[] | undefined): ParamItem[] => {
  const proposalByName = new Map((proposal || []).map((param) => [param.name, param]));
  return (stored || []).map((param) => {
    const next = proposalByName.get(param.name);
    if (!next) return param;
    const inputConfig = hasOwn(next, 'inputConfig')
      ? overlayInputConfig(param.inputConfig, next.inputConfig)
      : param.inputConfig;
    return { ...param, ...next, name: param.name, inputConfig };
  });
};

const withoutRemovedFlag = <T extends { removed?: boolean }>(column: T): T => {
  if (!hasOwn(column, 'removed')) return column;
  const next = { ...column };
  delete next.removed;
  return next;
};

const overlayColumns = (stored: ValueConfig, proposal: ValueConfig): ValueConfig['tableConfig'] => {
  if (!proposal.tableConfig) return stored.tableConfig;
  const storedColumns = stored.tableConfig?.columns || [];
  const proposalColumns = proposal.tableConfig.columns;
  if (!proposalColumns) {
    return { ...stored.tableConfig, ...proposal.tableConfig, columns: stored.tableConfig?.columns };
  }
  const proposalByKey = new Map(proposalColumns.map((column) => [column.key, column]));
  const storedKeys = new Set(storedColumns.map((column) => column.key));
  const columns = storedColumns.flatMap((column) => {
    const next = proposalByKey.get(column.key);
    if (next?.removed) return [];
    return [withoutRemovedFlag(next ? { ...column, ...next, key: column.key } : column)];
  });
  proposalColumns.forEach((column) => {
    if (!column.key || column.removed || storedKeys.has(column.key)) return;
    columns.push(withoutRemovedFlag(column));
  });
  return {
    ...stored.tableConfig,
    ...proposal.tableConfig,
    columns,
  };
};

const overlaySources = (stored: ValueConfig, proposal: ValueConfig): ValueConfig['sources'] => {
  if (!Array.isArray(proposal.sources)) return stored.sources;
  const previous = Array.isArray(stored.sources) ? stored.sources : [];
  return proposal.sources.map((source, index) => {
    const prior = previous[index];
    if (!isRecord(source) || !isRecord(prior)) return source;
    const merged = { ...prior, ...source };
    if (Array.isArray(source.dataSourceParams)) {
      merged.dataSourceParams = overlayParams(
        Array.isArray(prior.dataSourceParams) ? prior.dataSourceParams : undefined,
        source.dataSourceParams,
      );
    } else if (Array.isArray(prior.dataSourceParams)) {
      merged.dataSourceParams = prior.dataSourceParams;
    }
    return merged;
  });
};

const OVERLAY_WHEN_PRESENT = ['interaction', 'singleStyle', 'scalarCalc', 'filterBindings'] as const;

const BAR_SIDE_ON_LINE = ['displayLimit', 'sortByValue', 'stackBars'] as const;

const overlayKeysTouched = (proposal: ValueConfig) => (
  LINE_BAR_OVERLAY_KEYS.some((key) => hasOwn(proposal, key))
);

/**
 * 叠加键按编辑器的 persistLineBarOverlay 合并。
 * 没写的键留着；写了的键覆盖。overlayFields 明确为空时删掉全部 7 个键。
 * 折线清空叠加后，条数、排序和堆叠不再属于这张图。
 */
const mergedOverlayInput = (stored: ValueConfig, proposal: ValueConfig, next: ValueConfig) => {
  const values: Record<string, unknown> = {
    dimensionField: next.dimensionField,
    valueField: next.valueField,
    valueFields: next.valueFields,
  };
  LINE_BAR_OVERLAY_KEYS.forEach((key) => {
    values[key] = hasOwn(proposal, key) ? proposal[key] : stored[key];
  });
  return values;
};

const writePersistedOverlay = (record: Record<string, unknown>, persisted: Record<string, unknown>) => {
  LINE_BAR_OVERLAY_KEYS.forEach((key) => {
    if (persisted[key] === undefined) delete record[key];
    else record[key] = persisted[key];
  });
};

const dropLineBarSide = (record: Record<string, unknown>) => {
  BAR_SIDE_ON_LINE.forEach((key) => {
    delete record[key];
  });
};

const mergeLineBarOverlay = (
  stored: ValueConfig,
  proposal: ValueConfig,
  next: ValueConfig,
): boolean => {
  const chartType = next.chartType;
  if (chartType !== 'line' && chartType !== 'bar') return false;
  if (!overlayKeysTouched(proposal)) return false;
  const record = next as Record<string, unknown>;
  const clearing = hasOwn(proposal, 'overlayFields') && activeOverlayFields({
    dimensionField: next.dimensionField,
    overlayFields: proposal.overlayFields,
  }).length === 0;
  if (clearing) {
    LINE_BAR_OVERLAY_KEYS.forEach((key) => {
      delete record[key];
    });
    if (chartType === 'line') dropLineBarSide(record);
    return false;
  }
  const values = mergedOverlayInput(stored, proposal, next);
  if (planOverlayMapping(values).kind === 'conflict') return true;
  writePersistedOverlay(record, persistLineBarOverlay(values) as Record<string, unknown>);
  return false;
};

const stripComposedOverlay = (config: ValueConfig): ValueConfig => {
  if (!isComposedValue(config) || !Array.isArray(config.sources)) return config;
  return {
    ...config,
    sources: config.sources.map((source) => {
      if (!isRecord(source)) return source;
      const next = { ...source };
      LINE_BAR_OVERLAY_KEYS.forEach((key) => {
        delete next[key];
      });
      return next;
    }),
  };
};

const NESTED_OVERLAY_KEYS = new Set([
  'dataSourceParams',
  'tableConfig',
  'sources',
  'eventTimeline',
  'radar',
  'cardList',
]);

const sameStoredSource = (stored: ValueConfig | undefined, proposal: ValueConfig) => {
  if (!hasOwn(proposal, 'dataSource')) return true;
  const storedSource = stored?.dataSource == null ? '' : String(stored.dataSource);
  const proposalSource = proposal.dataSource == null ? '' : String(proposal.dataSource);
  return storedSource === proposalSource;
};

const overlayValueConfig = (
  stored: ValueConfig,
  proposal: ValueConfig,
): { config: ValueConfig; overlayConflict: boolean } => {
  const next: ValueConfig = { ...stored };
  Object.keys(proposal).forEach((key) => {
    if (NESTED_OVERLAY_KEYS.has(key) || (LINE_BAR_OVERLAY_KEYS as readonly string[]).includes(key)) return;
    (next as Record<string, unknown>)[key] = (proposal as Record<string, unknown>)[key];
  });
  FORMAT_VALUE_CONFIG_KEYS.forEach((key) => {
    if (hasOwn(proposal, key)) {
      (next as Record<string, unknown>)[key] = proposal[key];
    }
  });
  CHART_DISPLAY_KEYS.forEach((key) => {
    if (hasOwn(proposal, key)) {
      (next as Record<string, unknown>)[key] = proposal[key];
    }
  });
  OVERLAY_WHEN_PRESENT.forEach((key) => {
    if (hasOwn(proposal, key)) {
      (next as Record<string, unknown>)[key] = proposal[key];
    }
  });
  if (proposal.dataSourceParams) {
    next.dataSourceParams = overlayParams(stored.dataSourceParams, proposal.dataSourceParams);
  }
  if (proposal.tableConfig) {
    next.tableConfig = overlayColumns(stored, proposal);
  }
  if (hasOwn(proposal, 'sources')) {
    next.sources = overlaySources(stored, proposal);
  }
  if (proposal.eventTimeline) {
    next.eventTimeline = { ...stored.eventTimeline, ...proposal.eventTimeline };
  }
  if (proposal.radar) {
    const radar = { ...stored.radar, ...proposal.radar };
    if (!hasOwn(proposal.radar, 'indicators')) {
      radar.indicators = stored.radar?.indicators;
    }
    next.radar = radar;
  }
  if (proposal.cardList) {
    const cardList = { ...stored.cardList, ...proposal.cardList };
    if (!hasOwn(proposal.cardList, 'titleField')) {
      cardList.titleField = stored.cardList?.titleField || proposal.cardList.titleField;
    }
    next.cardList = cardList;
  }
  const overlayConflict = mergeLineBarOverlay(stored, proposal, next);
  return { config: stripComposedOverlay(next), overlayConflict };
};

const materializeValueConfig = (config: ValueConfig): ValueConfig => {
  const stripped = stripComposedOverlay(stripRemovedColumns(config));
  if (stripped.chartType !== 'line' && stripped.chartType !== 'bar') return stripped;
  const record = { ...stripped } as Record<string, unknown>;
  writePersistedOverlay(record, persistLineBarOverlay(stripped) as Record<string, unknown>);
  if (stripped.chartType === 'line' && activeOverlayFields(record).length === 0) {
    dropLineBarSide(record);
  }
  return record as ValueConfig;
};

const stripRemovedColumns = (config: ValueConfig): ValueConfig => {
  const columns = config.tableConfig?.columns;
  if (!columns?.some((column) => column.removed)) return config;
  return {
    ...config,
    tableConfig: {
      ...config.tableConfig,
      columns: columns.filter((column) => !column.removed).map((column) => withoutRemovedFlag(column)),
    },
  };
};

const RETIRED_TOPN_KEYS = ['topNScalarFields', 'barMode', 'barMax'] as const;
const DASHBOARD_SCROLL_KEYS = ['autoScroll', 'scrollSeconds'] as const;

const withoutKeys = (config: ValueConfig, keys: readonly string[]): ValueConfig => {
  if (!keys.some((key) => hasOwn(config, key))) return config;
  const next = { ...config } as Record<string, unknown>;
  keys.forEach((key) => {
    delete next[key];
  });
  return next as ValueConfig;
};

/**
 * 编辑器保存 TopN 时丢掉已退役的三项。仪表盘表单不提供自动滚动，
 * 方案写了 autoScroll 或 scrollSeconds 时丢掉这两项并记一条跳过原因。
 */
const finishWrittenConfig = (
  config: ValueConfig,
  proposal: ValueConfig,
  label: { i?: string; name?: string },
  skips: ProposalSkip[],
): ValueConfig => {
  const retired = withoutKeys(config, RETIRED_TOPN_KEYS);
  if (!DASHBOARD_SCROLL_KEYS.some((key) => hasOwn(proposal, key))) return retired;
  skips.push({
    i: label.i,
    name: label.name,
    reason: 'dashboard-no-auto-scroll',
    kept: true,
  });
  return withoutKeys(retired, DASHBOARD_SCROLL_KEYS);
};

const isComposedValue = (config: ValueConfig | undefined) => config?.chartType === 'composedLineBar';

/** 与 buildWidgetSubmitConfig 的雷达、卡片必填相同。空的折线或柱状不在此列。 */
const QUERY_ROLE_KEYS = [
  'dimensionField',
  'valueField',
  'valueFields',
  'selectedFields',
  'scalarCalc',
  'topNLabelField',
  'topNValueField',
  'filterBindings',
] as const;

const hasQueryRole = (config: ValueConfig | undefined, key: typeof QUERY_ROLE_KEYS[number]) => {
  if (!config || !hasOwn(config, key)) return false;
  const value = (config as Record<string, unknown>)[key];
  if (value == null || value === '') return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === 'object') return Object.keys(value as object).length > 0;
  return true;
};

const chartSwitchDropsQueryRoles = (
  stored: ValueConfig | undefined,
  next: ValueConfig,
  proposal: ValueConfig,
) => QUERY_ROLE_KEYS.some((key) => (
  hasQueryRole(stored, key) && !hasQueryRole(next, key) && !hasOwn(proposal, key)
));

const requiredGap = (config: ValueConfig): ProposalSkipReason | null => {
  if (config.chartType === 'radar') {
    const radar = config.radar;
    const indicators = Array.isArray(radar?.indicators)
      ? radar.indicators.filter((item) => isRecord(item) && typeof item.key === 'string' && item.key.trim())
      : [];
    const arrayName = typeof radar?.arrayNameField === 'string' ? radar.arrayNameField.trim() : '';
    const arrayValue = typeof radar?.arrayValueField === 'string' ? radar.arrayValueField.trim() : '';
    return indicators.length === 0 && !(arrayName && arrayValue) ? 'radar-required' : null;
  }
  if (config.chartType === 'cardList') {
    const title = config.cardList?.titleField;
    if (typeof title !== 'string' || !title.trim()) return 'card-title-required';
    const leading = config.cardList?.leading;
    if (leading?.type === 'field' && !(typeof leading.field === 'string' && leading.field.trim())) {
      return 'card-leading-required';
    }
  }
  return null;
};

const readNumber = (value: unknown) => (typeof value === 'number' && Number.isFinite(value) ? value : undefined);

const proposalItemId = (item: { i?: string; id?: string }) => item.i || item.id || '';

/**
 * 分组标题以下的内容区。组件的 y 必须落在这里，画布才会按各自的行距排开。
 * 落在分组上方时，显示时会被收成同一行，横向上叠在一起。
 */
const groupContentTop = (group: { y: number; h: number }) => group.y + group.h;

const placeByRelativeOffsets = (
  widgets: DashboardWidgetLayoutItem[],
  originX: number,
  originY: number,
) => {
  const minX = Math.min(...widgets.map((widget) => widget.x));
  const minY = Math.min(...widgets.map((widget) => widget.y));
  widgets.forEach((widget) => {
    widget.x = originX + (widget.x - minX);
    widget.y = originY + (widget.y - minY);
  });
};

/**
 * 进组的组件保留彼此的行列，并排到分组标题下面。
 * 方案把组件当前坐标原样写回时，纵坐标仍按没指定处理，只保留列。
 * 这样新分组的标题高度会插进布局，后一组不会压进前一组。
 * 新建且没写纵坐标的分组，按方案顺序接在其余内容后面，组与组不重叠。
 * 已有分组改了位置或标题高度时，组内没单独写坐标的组件跟着平移。
 * 删组只去掉分组，组件留在原坐标。
 */
const settleGroupMembership = (
  layout: DashboardLayoutItem[],
  previous: DashboardLayoutItem[],
  proposal: DashboardProposal,
): DashboardLayoutItem[] => {
  const items = layout.map((item) => ({ ...item }));
  const previousById = new Map(previous.map((item) => [item.i, item]));
  const proposalWidgets = new Map<string, DashboardProposalWidget>();
  (proposal.layout || []).forEach((item) => {
    const id = proposalItemId(item);
    if (id) proposalWidgets.set(id, item);
  });
  const proposalGroups = new Map<string, DashboardProposalGroup>();
  (proposal.groups || []).forEach((item) => {
    const id = proposalItemId(item);
    if (id) proposalGroups.set(id, item);
  });
  const wrotePosition = (id: string) => {
    const item = proposalWidgets.get(id);
    return readNumber(item?.x) != null || readNumber(item?.y) != null;
  };
  // 纵坐标与进组前相同，或方案没写纵坐标：模型只是抄了画布，不是新的落点。
  const wroteRow = (id: string) => {
    const stored = previousById.get(id);
    const y = readNumber(proposalWidgets.get(id)?.y);
    if (!stored || !isDashboardWidgetItem(stored)) return y != null;
    return y != null && y !== stored.y;
  };
  const seatJoined = (
    joined: DashboardWidgetLayoutItem[],
    originX: number,
    originY: number,
  ) => {
    const echoed = joined.filter((widget) => wrotePosition(widget.i));
    const fresh = joined.filter((widget) => !wrotePosition(widget.i));
    if (fresh.length) placeByRelativeOffsets(fresh, originX, originY);
    if (!echoed.length) return;
    const minY = Math.min(...echoed.map((widget) => widget.y));
    const shift = originY - minY;
    if (shift !== 0) echoed.forEach((widget) => { widget.y += shift; });
  };
  const groups = items.filter(isDashboardGroupItem);
  const widgetsIn = (groupId: string) => items.filter((item): item is DashboardWidgetLayoutItem => (
    isDashboardWidgetItem(item) && item.groupId === groupId
  ));

  groups.forEach((group) => {
    const old = previousById.get(group.i);
    if (!old || !isDashboardGroupItem(old)) return;
    const written = proposalGroups.get(group.i);
    const geometryWritten = readNumber(written?.x) != null
      || readNumber(written?.y) != null
      || readNumber(written?.h) != null;
    if (!geometryWritten) return;
    const dx = group.x - old.x;
    const dy = groupContentTop(group) - groupContentTop(old);
    if (dx === 0 && dy === 0) return;
    widgetsIn(group.i).forEach((widget) => {
      const stored = previousById.get(widget.i);
      const stayed = stored && isDashboardWidgetItem(stored) && (stored.groupId ?? null) === group.i;
      if (!stayed || wrotePosition(widget.i)) return;
      widget.x += dx;
      widget.y += dy;
    });
  });

  const incoming = new Map<string, DashboardWidgetLayoutItem[]>();
  items.forEach((item) => {
    if (!isDashboardWidgetItem(item) || !item.groupId) return;
    if (!groups.some((group) => group.i === item.groupId)) return;
    const stored = previousById.get(item.i);
    const previousGroupId = stored && isDashboardWidgetItem(stored) ? (stored.groupId ?? null) : null;
    if (previousGroupId === item.groupId || wroteRow(item.i)) return;
    const joined = incoming.get(item.groupId) ?? [];
    joined.push(item);
    incoming.set(item.groupId, joined);
  });

  const autoGroups = groups.filter((group) => {
    const stored = previousById.get(group.i);
    return !stored && readNumber(proposalGroups.get(group.i)?.y) == null;
  });
  const autoIds = new Set(autoGroups.map((group) => group.i));

  groups.forEach((group) => {
    if (autoIds.has(group.i)) return;
    const joined = incoming.get(group.i);
    if (!joined?.length) return;
    const joinedIds = new Set(joined.map((widget) => widget.i));
    const occupied = widgetsIn(group.i)
      .filter((widget) => !joinedIds.has(widget.i))
      .reduce((bottom, widget) => Math.max(bottom, widget.y + widget.h), groupContentTop(group));
    seatJoined(joined, group.x, occupied);
  });

  const autoIncoming = new Set(autoGroups.flatMap((group) => (incoming.get(group.i) ?? []).map((widget) => widget.i)));
  let cursor = 0;
  items.forEach((item) => {
    if (autoIncoming.has(item.i)) return;
    if (isDashboardGroupItem(item) && autoIds.has(item.i)) return;
    cursor = Math.max(cursor, item.y + item.h);
  });

  autoGroups.forEach((group) => {
    group.y = cursor;
    const joined = incoming.get(group.i) ?? [];
    if (joined.length) seatJoined(joined, group.x, groupContentTop(group));
    const memberBottom = joined.reduce(
      (bottom, widget) => Math.max(bottom, widget.y + widget.h),
      groupContentTop(group),
    );
    cursor = Math.max(cursor, memberBottom);
  });

  const assignedGroupIds = new Set<string>();
  proposalWidgets.forEach((item) => {
    if (typeof item.groupId === 'string' && item.groupId) assignedGroupIds.add(item.groupId);
  });
  separateGroupsTouchedByProposal(items, previousById, incoming, assignedGroupIds);
  return items;
};

/** groupId 对不上任何分组时不留下这个值。已有组件回到原来的组，新组件不入组。 */
const releaseUnmatchedGroupIds = (
  items: DashboardLayoutItem[],
  previous: DashboardLayoutItem[],
  skips: ProposalSkip[],
): DashboardLayoutItem[] => {
  const known = new Set(items.flatMap((item) => (
    isDashboardGroupItem(item) ? [item.i] : []
  )));
  return items.map((item) => {
    if (!isDashboardWidgetItem(item) || !item.groupId || known.has(item.groupId)) return item;
    const stored = previous.find((widget) => widget.i === item.i);
    const kept = Boolean(stored && isDashboardWidgetItem(stored));
    const previousGroupId = stored && isDashboardWidgetItem(stored) ? (stored.groupId ?? null) : null;
    skips.push({
      i: item.i,
      name: item.name,
      reason: 'group-unmatched',
      kept,
    });
    const restored = previousGroupId && known.has(previousGroupId) ? previousGroupId : null;
    return { ...item, groupId: restored };
  });
};

/**
 * 新分组或这次写了入组的分组，先把组件放到标题下沿，再按画布实际高度把后面的块往下推。
 * 左右并排、以及这次没改到的分组保持原样。
 */
const separateGroupsTouchedByProposal = (
  items: DashboardLayoutItem[],
  previousById: Map<string, DashboardLayoutItem>,
  incoming: Map<string, DashboardWidgetLayoutItem[]>,
  assignedGroupIds: Set<string>,
) => {
  const groups = items.filter(isDashboardGroupItem);
  const touched = new Set<string>();
  groups.forEach((group) => {
    const old = previousById.get(group.i);
    if (!old || !isDashboardGroupItem(old)) {
      touched.add(group.i);
      return;
    }
    if ((incoming.get(group.i) ?? []).length > 0 || assignedGroupIds.has(group.i)) touched.add(group.i);
    if (group.x !== old.x || group.y !== old.y || group.w !== old.w || group.h !== old.h) {
      touched.add(group.i);
    }
  });
  if (!touched.size) return;

  // 画布会把落在标题行里的组件画到标题下面，分组因此变高。
  // 底边若仍按原来的 y 计算，下一组表头就压进这一组。先把组件放到标题下沿。
  groups.forEach((group) => {
    if (!touched.has(group.i)) return;
    const members = items.filter((item): item is DashboardWidgetLayoutItem => (
      isDashboardWidgetItem(item) && item.groupId === group.i
    ));
    if (!members.length) return;
    const minY = Math.min(...members.map((widget) => widget.y));
    const shift = group.y + group.h - minY;
    if (shift <= 0) return;
    members.forEach((widget) => { widget.y += shift; });
  });

  interface Block {
    id: string;
    x: number;
    y: number;
    originY: number;
    w: number;
    h: number;
    ids: string[];
    shifted: boolean;
  }

  const blocks: Block[] = groups.map((group) => {
    const members = items.filter((item): item is DashboardWidgetLayoutItem => (
      isDashboardWidgetItem(item) && item.groupId === group.i
    ));
    const bottom = members.reduce(
      (maxBottom, widget) => Math.max(maxBottom, widget.y + widget.h),
      group.y + group.h,
    );
    return {
      id: group.i,
      x: group.x,
      y: group.y,
      originY: group.y,
      w: group.w,
      h: Math.max(bottom - group.y, group.h),
      ids: [group.i, ...members.map((widget) => widget.i)],
      shifted: false,
    };
  });
  items.forEach((item) => {
    if (!isDashboardWidgetItem(item) || item.groupId) return;
    blocks.push({
      id: item.i,
      x: item.x,
      y: item.y,
      originY: item.y,
      w: item.w,
      h: item.h,
      ids: [item.i],
      shifted: false,
    });
  });

  const sharesColumns = (left: Block, right: Block) => (
    left.x < right.x + right.w && right.x < left.x + left.w
  );
  const clearance = (block: Block) => block.y + block.h;
  const crowds = (mover: Block, anchor: Block) => (
    sharesColumns(mover, anchor)
    && mover.y < clearance(anchor)
    && anchor.y < mover.y + mover.h
  );
  const isLower = (mover: Block, anchor: Block) => {
    if (mover.y !== anchor.y) return mover.y > anchor.y;
    if (mover.x !== anchor.x) return mover.x > anchor.x;
    return mover.id.localeCompare(anchor.id) > 0;
  };

  let guard = 0;
  let changed = true;
  while (changed && guard < blocks.length * blocks.length + 1) {
    changed = false;
    guard += 1;
    blocks.forEach((mover) => {
      blocks.forEach((anchor) => {
        if (mover === anchor || !crowds(mover, anchor) || !isLower(mover, anchor)) return;
        if (!touched.has(anchor.id) && !touched.has(mover.id) && !anchor.shifted) return;
        const delta = clearance(anchor) - mover.y;
        if (delta <= 0) return;
        mover.y += delta;
        mover.shifted = true;
        changed = true;
      });
    });
  }

  const byId = new Map(items.map((item) => [item.i, item]));
  blocks.forEach((block) => {
    const delta = block.y - block.originY;
    if (delta === 0) return;
    block.ids.forEach((id) => {
      const item = byId.get(id);
      if (item) item.y += delta;
    });
  });
};

const applyPosition = (
  item: DashboardWidgetLayoutItem,
  proposal: DashboardProposalWidget,
): DashboardWidgetLayoutItem => ({
  ...item,
  x: readNumber(proposal.x) ?? item.x,
  y: readNumber(proposal.y) ?? item.y,
  w: readNumber(proposal.w) ?? item.w,
  h: readNumber(proposal.h) ?? item.h,
  name: typeof proposal.name === 'string' ? proposal.name : item.name,
  description: hasOwn(proposal, 'description') ? proposal.description : item.description,
});

const readNormalizedFilterInput = (
  raw: UnifiedFilterDefinition['inputConfig'],
): UnifiedFilterDefinition['inputConfig'] => {
  const normalized = normalizeInputConfigResult({ inputConfig: raw });
  if (normalized.queryParamIssue) return raw;
  return normalized.config ?? raw;
};

const rejectedQueryParamKey = (issue: OptionsQueryValidationIssue): string | undefined => (
  'param' in issue ? issue.param : undefined
);

const restoreRejectedQueryParams = (
  current: Record<string, unknown> | undefined,
  rejected: Set<string>,
  stored: Record<string, unknown> | undefined,
): Record<string, OptionsQueryParamValue> | undefined => {
  const kept = withoutRejectedQueryParams(current, rejected) ?? {};
  rejected.forEach((key) => {
    if (stored && hasOwn(stored, key)) kept[key] = stored[key] as OptionsQueryParamValue;
  });
  return Object.keys(kept).length ? kept : undefined;
};

const applyRemainingQueryParams = (
  inputConfig: UnifiedFilterDefinition['inputConfig'],
  rejected: Set<string>,
  stored: Record<string, unknown> | undefined,
): UnifiedFilterDefinition['inputConfig'] => {
  if (!rejected.size || !inputConfig) return inputConfig;
  if (inputConfig.control === 'conditionFilter') {
    const fields = inputConfig.fields;
    if (fields.kind !== 'dynamic') return inputConfig;
    const queryParams = restoreRejectedQueryParams(fields.queryParams, rejected, stored);
    const nextFields = { ...fields };
    if (queryParams) nextFields.queryParams = queryParams;
    else delete nextFields.queryParams;
    return { ...inputConfig, fields: nextFields };
  }
  if (inputConfig.control !== 'select' && inputConfig.control !== 'radio') return inputConfig;
  if (inputConfig.optionsSource.type !== 'dynamic') return inputConfig;
  const queryParams = restoreRejectedQueryParams(inputConfig.optionsSource.queryParams, rejected, stored);
  const optionsSource = { ...inputConfig.optionsSource };
  if (queryParams) optionsSource.queryParams = queryParams;
  else delete optionsSource.queryParams;
  return { ...inputConfig, optionsSource };
};

const QUERY_SKIP_REASON: Record<string, ProposalSkipReason> = {
  concat: 'query-concat',
  self: 'query-self',
  missing: 'query-missing',
  type: 'query-type',
  ambiguous: 'query-ambiguous',
  cycle: 'query-cycle',
  depth: 'query-depth',
  invalid: 'query-invalid',
};

const queryLabels = (
  filters: readonly UnifiedFilterDefinition[],
  params: readonly ParamItem[] = [],
) => {
  const labels = new Map<string, string>();
  const namesByKey = new Map<string, Set<string>>();
  filters.forEach((filter) => {
    const text = filter.name?.trim();
    if (!text) return;
    labels.set(filter.id, text);
    if (!filter.key) return;
    const names = namesByKey.get(filter.key) ?? new Set<string>();
    names.add(text);
    namesByKey.set(filter.key, names);
  });
  namesByKey.forEach((names, key) => {
    if (names.size === 1) labels.set(key, [...names][0]);
  });
  params.forEach((param) => {
    const text = (param.alias_name || param.name || '').trim();
    if (param.name && text) labels.set(param.name, text);
  });
  return labels;
};

const querySkip = (
  issue: OptionsQueryValidationIssue,
  label: { i?: string; name?: string },
  labels: ReadonlyMap<string, string>,
): ProposalSkip => ({
  i: label.i,
  name: label.name,
  reason: QUERY_SKIP_REASON[issue.code] || 'query-invalid',
  kept: true,
  ref: 'ref' in issue && issue.ref ? readableQueryToken(issue.ref, labels) : undefined,
  path: 'path' in issue ? readableQueryPath(issue.path, labels) : undefined,
});

const enforceOptionsQueryGraph = (
  filters: UnifiedFilterDefinition[],
  storedQueries: ReadonlyMap<string, Record<string, unknown> | undefined>,
  skips: ProposalSkip[],
): UnifiedFilterDefinition[] => {
  const nodes = filters.map((filter) => ({
    name: filter.id,
    aliases: filter.key && filter.key !== filter.id ? [filter.key] : undefined,
    queryParams: dynamicQueryParamsOf(filter.inputConfig),
  }));
  const known = filters.flatMap((filter) => [
    { name: filter.id, type: filter.type },
    ...(filter.key ? [{ name: filter.key, type: filter.type }] : []),
  ]);
  const issues = collectOptionsQueryParamIssues(nodes, known);
  if (!issues.length) return filters;
  const labels = queryLabels(filters);
  issues.forEach((issue) => {
    const owner = filters.find((filter) => filter.id === issue.name);
    skips.push(querySkip(issue, { i: owner?.id || issue.name, name: owner?.name || issue.name }, labels));
  });
  return filters.map((filter) => {
    const rejected = new Set(issues.flatMap((issue) => (
      issue.name === filter.id && rejectedQueryParamKey(issue)
        ? [rejectedQueryParamKey(issue) as string]
        : []
    )));
    if (!rejected.size) return filter;
    return {
      ...filter,
      inputConfig: applyRemainingQueryParams(filter.inputConfig, rejected, storedQueries.get(filter.id)),
    };
  });
};

/** 组件参数和筛定义共用同一套环、级数、类型校验。非法引用从该参数上丢掉。 */
const enforceComponentOptionsQueryGraph = (
  params: ParamItem[],
  filters: UnifiedFilterDefinition[],
  skips: ProposalSkip[],
  owner: { i?: string },
  storedQueries: ReadonlyMap<string, Record<string, unknown> | undefined>,
): ParamItem[] => {
  const paramNodes: OptionsQueryNode[] = params.flatMap((param) => (
    param.name ? [{
      name: param.name,
      queryParams: dynamicQueryParamsOf(param.inputConfig),
    }] : []
  ));
  if (!paramNodes.some((node) => node.queryParams && Object.keys(node.queryParams).length > 0)) {
    return params;
  }
  // 与配置表单一致：本卡组件参名不再挂到全局筛别名上，避免 { ref: param.name } 被看成两条。
  const componentParamNames = new Set(paramNodes.map((node) => node.name));
  const filterNodes: OptionsQueryNode[] = filters.map((filter) => ({
    name: filter.id,
    aliases: filter.key && filter.key !== filter.id && !componentParamNames.has(filter.key)
      ? [filter.key]
      : undefined,
    queryParams: dynamicQueryParamsOf(filter.inputConfig),
  }));
  const issues = collectOptionsQueryParamIssues(
    [...filterNodes, ...paramNodes],
    [
      ...filters.flatMap((filter) => [
        { name: filter.id, type: filter.type },
        ...(filter.key ? [{ name: filter.key, type: filter.type }] : []),
      ]),
      ...params.flatMap((param) => (param.name ? [{ name: param.name, type: param.type }] : [])),
    ],
  );
  const relevant = issues.filter((issue) => issue.name && componentParamNames.has(issue.name));
  if (!relevant.length) return params;
  const labels = queryLabels(filters, params);
  relevant.forEach((issue) => {
    skips.push(querySkip(issue, { i: owner.i, name: issue.name }, labels));
  });
  let changed = false;
  const next = params.map((param) => {
    const rejected = new Set(relevant.flatMap((issue) => {
      if (issue.name !== param.name) return [];
      const key = rejectedQueryParamKey(issue);
      return key ? [key] : [];
    }));
    if (!rejected.size) return param;
    changed = true;
    return {
      ...param,
      inputConfig: applyRemainingQueryParams(param.inputConfig, rejected, storedQueries.get(param.name)),
    };
  });
  return changed ? next : params;
};

const storedQueryMap = (params: readonly ParamItem[] | undefined) => {
  const storedQueries = new Map<string, Record<string, unknown> | undefined>();
  (params || []).forEach((param) => {
    storedQueries.set(param.name, dynamicQueryParamsOf(param.inputConfig));
  });
  return storedQueries;
};

const normalizeParamQueries = (params: ParamItem[]): { params: ParamItem[]; changed: boolean } => {
  let changed = false;
  const next = params.map((param) => {
    const normalized = normalizeInputConfigResult(param);
    if (normalized.queryParamIssue) {
      changed = true;
      return param;
    }
    if (normalized.config && JSON.stringify(normalized.config) !== JSON.stringify(param.inputConfig ?? null)) {
      changed = true;
      return { ...param, inputConfig: normalized.config };
    }
    return param;
  });
  return { params: changed ? next : params, changed };
};

const graphParamQueries = (
  params: ParamItem[],
  filters: UnifiedFilterDefinition[],
  skips: ProposalSkip[],
  storedParams: readonly ParamItem[] | undefined,
  ownerI: string | undefined,
): { params: ParamItem[]; changed: boolean } => {
  const normalized = normalizeParamQueries(params);
  const graphed = enforceComponentOptionsQueryGraph(
    normalized.params,
    filters,
    skips,
    { i: ownerI },
    storedQueryMap(storedParams),
  );
  return { params: graphed, changed: normalized.changed || graphed !== normalized.params };
};

const switchDisplayName = (param: { name?: string; alias_name?: string }) => {
  const alias = param.alias_name?.trim();
  return alias || param.name || '';
};

const withoutComponentSwitch = (param: ParamItem): ParamItem => {
  if (!param.inputConfig || !('componentSwitch' in param.inputConfig)) return param;
  const nextInputConfig = { ...param.inputConfig } as Record<string, unknown>;
  delete nextInputConfig.componentSwitch;
  return { ...param, inputConfig: nextInputConfig as ParamItem['inputConfig'] };
};

const noteComponentSwitch = (
  skips: ProposalSkip[],
  ownerI: string | undefined,
  param: { name?: string; alias_name?: string },
  reason: ProposalSkipReason,
) => {
  skips.push({
    i: ownerI,
    name: switchDisplayName(param),
    reason,
    kept: true,
  });
};

const SWITCH_WARNING_REASON: Record<string, ProposalSkipReason> = {
  component_switch_unsupported_chart: 'component-switch-unsupported',
  component_switch_extra_dropped: 'component-switch-extra',
};

/** 组件内切换不进查询入参警告。不支持的图、筛选参数、非下拉单选和多余的开关都改成跳过提示。 */
const applyComponentSwitches = (
  params: ParamItem[],
  chartType: string | undefined,
  skips: ProposalSkip[],
  ownerI: string | undefined,
  proposed: readonly { name?: string; inputConfig?: unknown }[] | undefined,
): ParamItem[] => {
  const writtenSwitch = new Set((proposed || []).flatMap((param) => {
    const config = param.inputConfig;
    return isRecord(config) && config.componentSwitch === true && param.name ? [param.name] : [];
  }));
  let changed = false;
  const prepared = params.map((param) => {
    const config = param.inputConfig as { componentSwitch?: boolean; control?: string } | undefined;
    if (config?.componentSwitch !== true || !supportsComponentSwitch(chartType) || !writtenSwitch.has(param.name)) {
      return param;
    }
    const filterParam = param.filterType === 'filter' || param.filterType === 'fixed';
    if (filterParam) {
      changed = true;
      noteComponentSwitch(skips, ownerI, param, 'component-switch-unsupported');
      return withoutComponentSwitch(param);
    }
    if (config.control !== 'select' && config.control !== 'radio') {
      changed = true;
      noteComponentSwitch(skips, ownerI, param, 'component-switch-control');
      return withoutComponentSwitch(param);
    }
    return param;
  });
  const sanitized = sanitizeComponentSwitchParams(chartType, changed ? prepared : params);
  if (sanitized.warnings.length) {
    logStringParamMigrationWarnings(sanitized.warnings);
    sanitized.warnings.forEach((warning) => {
      const param = params.find((item) => item.name === warning.key) || { name: warning.key || '' };
      noteComponentSwitch(
        skips,
        ownerI,
        param,
        SWITCH_WARNING_REASON[warning.code] || 'component-switch-unsupported',
      );
    });
  }
  if (!changed && !sanitized.changed) return params;
  return sanitized.params;
};

const isInvalidStaticOptions = (source: unknown): boolean => {
  if (!isRecord(source) || source.type !== 'static') return false;
  const items = source.staticItems;
  if (!Array.isArray(items) || items.length === 0) return true;
  const seen = new Set<string>();
  return items.some((item) => {
    if (!isRecord(item) || typeof item.label !== 'string' || !item.label.trim()) return true;
    const value = item.value;
    const token = typeof value === 'string'
      ? value.trim()
      : (typeof value === 'number' && Number.isFinite(value) ? String(value) : '');
    if (!token || seen.has(token)) return true;
    seen.add(token);
    return false;
  });
};

const repairStaticInput = (
  written: ParamItem['inputConfig'],
  proposed: unknown,
  stored: ParamItem['inputConfig'],
  skips: ProposalSkip[],
  label: { i?: string; name?: string },
  kept: boolean,
): ParamItem['inputConfig'] => {
  const proposedSource = isRecord(proposed) ? proposed.optionsSource : undefined;
  if (!isInvalidStaticOptions(proposedSource)) return written;
  const storedRecord = stored as unknown as { optionsSource?: unknown } | undefined;
  const storedSource = isRecord(storedRecord?.optionsSource) ? storedRecord.optionsSource : undefined;
  const next = { ...(isRecord(written) ? written : {}) } as Record<string, unknown>;
  if (storedSource) next.optionsSource = storedSource;
  else delete next.optionsSource;
  skips.push({
    i: label.i,
    name: label.name,
    reason: 'static-options-invalid',
    kept,
  });
  return next as ParamItem['inputConfig'];
};

const repairParamStaticOptions = (
  params: ParamItem[] | undefined,
  proposed: readonly { name?: string; inputConfig?: unknown }[] | undefined,
  stored: readonly ParamItem[] | undefined,
  skips: ProposalSkip[],
  ownerI: string | undefined,
): ParamItem[] | undefined => {
  if (!params?.length || !proposed?.length) return params;
  let changed = false;
  const next = params.map((param) => {
    const proposal = proposed.find((item) => item.name === param.name);
    if (!proposal) return param;
    const previous = stored?.find((item) => item.name === param.name);
    const inputConfig = repairStaticInput(
      param.inputConfig,
      proposal.inputConfig,
      previous?.inputConfig,
      skips,
      { i: ownerI, name: switchDisplayName(param) },
      Boolean(previous),
    );
    if (inputConfig === param.inputConfig) return param;
    changed = true;
    return { ...param, inputConfig };
  });
  return changed ? next : params;
};

const stripFilterComponentSwitches = (
  filters: UnifiedFilterDefinition[],
  skips: ProposalSkip[],
  proposed: readonly { id?: string; key?: string; inputConfig?: { componentSwitch?: boolean } }[] | undefined,
): UnifiedFilterDefinition[] => filters.map((filter) => {
  const proposal = (proposed || []).find((item) => item.id === filter.id || (item.key && item.key === filter.key));
  if (proposal?.inputConfig?.componentSwitch !== true) return filter;
  const config = filter.inputConfig as { componentSwitch?: boolean } | undefined;
  if (config?.componentSwitch !== true) return filter;
  skips.push({
    i: filter.id,
    name: filter.name,
    reason: 'component-switch-unsupported',
    kept: true,
  });
  return { ...filter, inputConfig: withoutComponentSwitch({ name: filter.name, inputConfig: filter.inputConfig } as ParamItem).inputConfig };
});

const sanitizeLayoutQueryParams = (
  layout: DashboardLayoutItem[],
  filters: UnifiedFilterDefinition[],
  skips: ProposalSkip[],
  storedLayout: readonly DashboardLayoutItem[],
  proposedLayout: readonly { i?: string; id?: string; valueConfig?: ValueConfig }[],
): DashboardLayoutItem[] => layout.map((item) => {
  if (!isDashboardWidgetItem(item) || !item.valueConfig) return item;
  const storedWidget = storedLayout.find((stored) => stored.i === item.i);
  const storedConfig = storedWidget && isDashboardWidgetItem(storedWidget) ? storedWidget.valueConfig : undefined;
  const proposed = proposedLayout.find((widget) => widget.i === item.i || widget.id === item.i);
  const proposedConfig = proposed?.valueConfig;
  let changed = false;
  let dataSourceParams = item.valueConfig.dataSourceParams;
  if (dataSourceParams?.length) {
    const graphed = graphParamQueries(dataSourceParams, filters, skips, storedConfig?.dataSourceParams, item.i);
    const switched = applyComponentSwitches(
      graphed.params,
      item.valueConfig.chartType,
      skips,
      item.i,
      proposedConfig?.dataSourceParams,
    );
    dataSourceParams = switched;
    changed = graphed.changed || switched !== graphed.params;
  }
  let sources = item.valueConfig.sources;
  if (Array.isArray(sources)) {
    const storedSources = Array.isArray(storedConfig?.sources) ? storedConfig.sources : [];
    sources = sources.map((source, index) => {
      if (!isRecord(source) || !Array.isArray(source.dataSourceParams) || !source.dataSourceParams.length) return source;
      const prior = storedSources[index];
      const storedParams = isRecord(prior) && Array.isArray(prior.dataSourceParams)
        ? prior.dataSourceParams as ParamItem[]
        : undefined;
      const graphed = graphParamQueries(source.dataSourceParams as ParamItem[], filters, skips, storedParams, item.i);
      const chartType = typeof source.chartType === 'string' ? source.chartType : item.valueConfig?.chartType;
      const proposalSource = Array.isArray(proposedConfig?.sources) ? proposedConfig.sources[index] : undefined;
      const switched = applyComponentSwitches(
        graphed.params,
        chartType,
        skips,
        item.i,
        isRecord(proposalSource) && Array.isArray(proposalSource.dataSourceParams)
          ? proposalSource.dataSourceParams as ParamItem[]
          : undefined,
      );
      if (!graphed.changed && switched === graphed.params) return source;
      changed = true;
      return { ...source, dataSourceParams: switched };
    });
  }
  if (!changed) return item;
  return { ...item, valueConfig: { ...item.valueConfig, dataSourceParams, sources } };
});

const toFilterDefinition = (
  proposal: DashboardProposalFilter,
  id: string,
  order: number,
): UnifiedFilterDefinition => ({
  id,
  key: proposal.key || '',
  name: proposal.name || proposal.key || '',
  type: proposal.type || 'string',
  defaultValue: proposal.defaultValue,
  order: readNumber(proposal.order) ?? order,
  enabled: proposal.enabled !== false,
  inputMode: proposal.inputMode,
  options: proposal.options,
  inputConfig: readNormalizedFilterInput(proposal.inputConfig),
});

const patchFilterDefinition = (
  filter: UnifiedFilterDefinition,
  proposal: DashboardProposalFilter,
): UnifiedFilterDefinition => ({
  ...filter,
  name: typeof proposal.name === 'string' ? proposal.name : filter.name,
  enabled: typeof proposal.enabled === 'boolean' ? proposal.enabled : filter.enabled,
  order: readNumber(proposal.order) ?? filter.order,
  defaultValue: hasOwn(proposal, 'defaultValue') ? proposal.defaultValue : filter.defaultValue,
  inputMode: hasOwn(proposal, 'inputMode') ? proposal.inputMode : filter.inputMode,
  options: hasOwn(proposal, 'options') ? proposal.options : filter.options,
  inputConfig: hasOwn(proposal, 'inputConfig')
    ? readNormalizedFilterInput(overlayInputConfig(filter.inputConfig, proposal.inputConfig)) ?? filter.inputConfig
    : filter.inputConfig,
});

const mergeFilters = (
  filters: UnifiedFilterDefinition[],
  proposalFilters: DashboardProposalFilter[] | undefined,
  layout: DashboardLayoutItem[],
  dataSources: readonly ScannableFilterDataSource[] | undefined,
  usedIds: Set<string>,
  allocateId: ApplyDashboardProposalInput['allocateId'],
  skips: ProposalSkip[],
) => {
  const incoming = proposalFilters || [];
  if (incoming.length === 0) return filters;
  const scanned = dataSources
    ? scanDataSourceFilterParams(
      layout.flatMap((item) => (
        isDashboardWidgetItem(item) && item.valueConfig ? [{ valueConfig: item.valueConfig }] : []
      )),
      dataSources,
      filters,
    )
    : undefined;
  const incomingById = new Map(incoming.flatMap((item) => (item.id ? [[item.id, item] as const] : [])));
  const kept: UnifiedFilterDefinition[] = [];
  filters.forEach((filter) => {
    const proposal = incomingById.get(filter.id)
      || incoming.find((item) => !item.id && item.key === filter.key && (!item.type || item.type === filter.type));
    if (!proposal) {
      kept.push(filter);
      return;
    }
    if (proposal.removed) {
      skips.push({
        i: filter.id,
        name: filter.name,
        reason: 'filter-remove-ignored',
        kept: true,
      });
      kept.push(filter);
      return;
    }
    kept.push(patchFilterDefinition(filter, proposal));
  });
  const keptIds = new Set(kept.map((filter) => filter.id));
  let nextOrder = kept.reduce((maxOrder, filter) => Math.max(maxOrder, filter.order), -1) + 1;
  incoming.forEach((proposal) => {
    if (proposal.removed) return;
    if (proposal.id && keptIds.has(proposal.id)) return;
    if (!proposal.id && kept.some((filter) => filter.key === proposal.key && (!proposal.type || filter.type === proposal.type))) {
      return;
    }
    const match = scanned?.find((item) => item.key === proposal.key && (!proposal.type || item.type === proposal.type));
    if (scanned && !match) {
      skips.push({
        i: proposal.id || proposal.key,
        name: proposal.name || proposal.key,
        reason: 'filter-unmatched',
      });
      return;
    }
    const id = allocateId(proposal.id || match?.id, usedIds);
    usedIds.add(id);
    kept.push(patchFilterDefinition({
      ...toFilterDefinition(proposal, id, nextOrder),
      ...(match ? { key: match.key, type: match.type } : {}),
    }, proposal));
    keptIds.add(id);
    nextOrder += 1;
  });
  return kept;
};

const isEmptyFilterValue = (value: FilterValue) => (
  value == null || value === '' || (Array.isArray(value) && value.length === 0)
);

const runtimeFilterValues = (
  previousFilters: UnifiedFilterDefinition[],
  nextFilters: UnifiedFilterDefinition[],
  filterValues: Record<string, FilterValue>,
  written: Record<string, FilterValue> | undefined,
) => {
  const adjusted = applyChangedDefaultsIfStillOnPrevious(
    previousFilters,
    nextFilters,
    filterValues,
  ).values;
  const synced = syncFilterValuesWithDefinitions(nextFilters, adjusted);
  if (!written) return synced;
  const next = { ...synced };
  nextFilters.forEach((filter) => {
    if (!hasOwn(written, filter.id)) return;
    next[filter.id] = isEmptyFilterValue(written[filter.id]) ? null : written[filter.id];
  });
  return next;
};

export const preserveClearedFilterValues = (
  synced: Record<string, FilterValue>,
  applied: Record<string, FilterValue>,
) => {
  const next = { ...synced };
  Object.entries(applied).forEach(([id, value]) => {
    if (value === null) next[id] = null;
  });
  return next;
};

const placeUnplacedProposalWidgets = (
  widgets: DashboardProposalWidget[],
  current: DashboardLayoutItem[],
): DashboardProposalWidget[] => {
  const existingIds = new Set(current.map((item) => item.i));
  const columns = DASHBOARD_GRID_COLS;
  const cellW = DASHBOARD_PROPOSAL_CELL_WIDTH;
  let cursorY = current.reduce((maxY, item) => Math.max(maxY, item.y + item.h), 0);
  let x = 0;
  let rowH = 0;
  return widgets.map((item) => {
    const id = item.i || item.id;
    if ((id && existingIds.has(id)) || readNumber(item.x) != null || readNumber(item.y) != null) {
      return item;
    }
    const height = readNumber(item.h) ?? scaleDashboardGridHeight(3);
    const width = readNumber(item.w) ?? cellW;
    if (x + width > columns) {
      x = 0;
      cursorY += rowH;
      rowH = 0;
    }
    const next = { ...item, x, y: cursorY, w: width, h: height };
    x += width;
    rowH = Math.max(rowH, height);
    return next;
  });
};

export const applyDashboardProposal = (
  input: ApplyDashboardProposalInput,
): ApplyDashboardProposalResult => {
  if (!isRecord(input.proposal) || !Array.isArray(input.proposal.layout)) {
    return { ok: false, reason: 'proposal' };
  }
  if (input.proposal.filters != null && !Array.isArray(input.proposal.filters)) {
    return { ok: false, reason: 'proposal' };
  }
  if (input.proposal.schemaVersion !== DASHBOARD_PROPOSAL_SCHEMA_VERSION) {
    return { ok: false, reason: 'schema' };
  }

  const proposalGroups = Array.isArray(input.proposal.groups) ? input.proposal.groups : undefined;
  const removedLayoutIds = new Set(input.proposal.layout.flatMap((item) => {
    const id = item.i || item.id;
    return item.removed && id ? [id] : [];
  }));
  const currentGroupIds = new Set(input.layout.flatMap((item) => (
    isDashboardGroupItem(item) ? [item.i] : []
  )));
  const removedGroupIds = new Set((proposalGroups || []).flatMap((group) => {
    const id = group.i || group.id;
    return group.removed && id ? [id] : [];
  }));
  removedLayoutIds.forEach((id) => {
    if (currentGroupIds.has(id)) removedGroupIds.add(id);
  });
  const proposalWidgets = placeUnplacedProposalWidgets(
    input.proposal.layout
      .filter((item) => !isProposalSceneWidget(item) && item.removed !== true)
      .map((item) => ({ ...item, i: item.i || item.id })),
    input.layout,
  );
  const removedWidgetIds = new Set([...removedLayoutIds].filter((id) => !removedGroupIds.has(id)));
  const proposalById = new Map(proposalWidgets.flatMap((item) => (item.i ? [[item.i, item] as const] : [])));
  const appliedIds = new Set<string>();
  const skips: ProposalSkip[] = [];
  const removedWidgets = input.layout.flatMap((item) => (
    isDashboardWidgetItem(item) && removedWidgetIds.has(item.i)
      ? [{ i: item.i, name: item.name }]
      : []
  ));
  const nextLayout: DashboardLayoutItem[] = [];

  const skipWidget = (
    proposal: DashboardProposalWidget,
    reason: ProposalSkipReason,
    stored?: DashboardWidgetLayoutItem,
  ) => {
    skips.push({
      i: stored?.i || proposal.i,
      name: stored?.name || (typeof proposal.name === 'string' ? proposal.name : undefined),
      reason,
      kept: Boolean(stored),
      removed: stored || removedWidgets.length === 0 ? undefined : removedWidgets,
    });
  };

  const keepStoredWidget = (item: DashboardWidgetLayoutItem) => {
    const groupId = item.groupId && removedGroupIds.has(item.groupId) ? null : item.groupId;
    return groupId === item.groupId ? item : { ...item, groupId };
  };

  const groupIdFor = (
    storedGroupId: string | null | undefined,
    proposal: DashboardProposalWidget,
  ) => {
    const explicit = hasOwn(proposal, 'groupId') ? proposal.groupId ?? null : storedGroupId ?? null;
    if (explicit && removedGroupIds.has(explicit)) return null;
    return explicit;
  };

  input.layout.forEach((item) => {
    if (isDashboardGroupItem(item)) {
      if (removedGroupIds.has(item.i)) return;
      const update = proposalGroups?.find((group) => (group.i || group.id) === item.i && !group.removed);
      if (!update) {
        nextLayout.push(item);
        return;
      }
      const headerRows = scaleDashboardGridHeight(1);
      nextLayout.push({
        ...item,
        name: typeof update.name === 'string' && update.name.trim() ? update.name : item.name,
        description: hasOwn(update, 'description') ? update.description : item.description,
        x: readNumber(update.x) ?? item.x,
        y: readNumber(update.y) ?? item.y,
        w: readNumber(update.w) ?? item.w,
        h: Math.max(readNumber(update.h) ?? item.h, item.h, headerRows),
      });
      return;
    }
    if (isDashboardWidgetItem(item) && isSceneLayoutItem(item)) {
      nextLayout.push(item);
      return;
    }
    if (!isDashboardWidgetItem(item)) return;
    if (removedWidgetIds.has(item.i)) return;
    const proposal = proposalById.get(item.i);
    if (!proposal?.valueConfig) {
      const kept = keepStoredWidget(item);
      if (!proposal) {
        nextLayout.push(kept);
        return;
      }
      nextLayout.push(applyPosition({
        ...kept,
        groupId: groupIdFor(item.groupId, proposal),
      }, proposal));
      return;
    }
    appliedIds.add(item.i);
    if (isComposedValue(proposal.valueConfig) && activeOverlayFields(item.valueConfig).length > 0) {
      nextLayout.push(applyPosition({
        ...item,
        groupId: groupIdFor(item.groupId, proposal),
      }, proposal));
      return;
    }
    const sameSource = sameStoredSource(item.valueConfig, proposal.valueConfig);
    const overlaid = sameSource
      ? overlayValueConfig(item.valueConfig || {}, proposal.valueConfig)
      : { config: materializeValueConfig(proposal.valueConfig), overlayConflict: false };
    const nextChart = overlaid.config.chartType || item.valueConfig?.chartType || '';
    const nextConfig = sameSource
      ? materializeValueConfig(omitForeignChartTypeFields(overlaid.config, String(nextChart)))
      : overlaid.config;
    const storedChart = item.valueConfig?.chartType || '';
    if (
      sameSource
      && storedChart
      && nextChart
      && storedChart !== nextChart
      && chartSwitchDropsQueryRoles(item.valueConfig, nextConfig, proposal.valueConfig)
    ) {
      nextLayout.push(keepStoredWidget(item));
      return;
    }
    const gap = requiredGap(nextConfig);
    if (gap) {
      nextLayout.push(keepStoredWidget(item));
      skipWidget(proposal, gap, item);
      return;
    }
    const writtenName = typeof proposal.name === 'string' ? proposal.name : item.name;
    if (overlaid.overlayConflict) {
      skips.push({
        i: item.i,
        name: writtenName,
        reason: 'overlay-series-conflict',
        kept: true,
      });
    }
    nextLayout.push(applyPosition({
      ...item,
      groupId: groupIdFor(item.groupId, proposal),
      valueConfig: finishWrittenConfig(nextConfig, proposal.valueConfig, { i: item.i, name: writtenName }, skips),
    }, proposal));
  });

  const usedIds = new Set(nextLayout.map((item) => item.i));
  proposalWidgets.forEach((proposal) => {
    if (proposal.i && appliedIds.has(proposal.i)) return;
    if (!proposal.valueConfig?.chartType) return;
    const gap = requiredGap(materializeValueConfig(proposal.valueConfig));
    if (gap) {
      skipWidget(proposal, gap);
      return;
    }
    const id = input.allocateId(proposal.i, usedIds);
    usedIds.add(id);
    const widget: DashboardWidgetLayoutItem = {
      i: id,
      x: readNumber(proposal.x) ?? 0,
      y: readNumber(proposal.y) ?? 0,
      w: readNumber(proposal.w) ?? DASHBOARD_PROPOSAL_CELL_WIDTH,
      h: readNumber(proposal.h) ?? scaleDashboardGridHeight(3),
      groupId: groupIdFor(null, proposal),
      name: proposal.name || proposal.valueConfig.chartType,
      description: proposal.description,
      valueConfig: finishWrittenConfig(
        materializeValueConfig(proposal.valueConfig),
        proposal.valueConfig,
        { i: id, name: proposal.name || proposal.valueConfig.chartType },
        skips,
      ),
    };
    nextLayout.push(widget);
  });

  const knownGroupIds = new Set(nextLayout.flatMap((item) => (
    isDashboardGroupItem(item) ? [item.i] : []
  )));
  let groupAnchor = nextLayout.reduce((maxY, item) => Math.max(maxY, item.y + item.h), 0);
  (proposalGroups || []).forEach((group) => {
    if (group.removed) return;
    const preferred = group.i || group.id;
    if (preferred && knownGroupIds.has(preferred)) return;
    const name = typeof group.name === 'string' ? group.name.trim() : '';
    if (!name) return;
    const id = input.allocateId(preferred, usedIds);
    usedIds.add(id);
    knownGroupIds.add(id);
    const headerRows = scaleDashboardGridHeight(1);
    const height = Math.max(readNumber(group.h) ?? headerRows, headerRows);
    const x = readNumber(group.x) ?? 0;
    const width = readNumber(group.w) ?? DASHBOARD_GRID_COLS;
    const writtenY = readNumber(group.y);
    const overlapsGroup = writtenY != null && nextLayout.some((item) => (
      isDashboardGroupItem(item)
      && writtenY < item.y + item.h
      && item.y < writtenY + height
      && x < item.x + item.w
      && item.x < x + width
    ));
    const y = writtenY == null || overlapsGroup ? groupAnchor : writtenY;
    nextLayout.push({
      i: id,
      itemType: 'group',
      x,
      y,
      w: width,
      h: height,
      name,
      description: group.description,
    });
    groupAnchor = Math.max(groupAnchor, y + height);
  });

  const proposalFilters = input.proposal.filters;
  const filtersSpecified = Array.isArray(proposalFilters) && proposalFilters.length > 0;
  const storedFilterQueries = new Map(input.filters.map((filter) => [
    filter.id,
    dynamicQueryParamsOf(filter.inputConfig),
  ]));
  const mergedFilters = filtersSpecified
    ? enforceOptionsQueryGraph(mergeFilters(
      input.filters,
      proposalFilters,
      nextLayout,
      input.dataSources,
      usedIds,
      input.allocateId,
      skips,
    ), storedFilterQueries, skips)
    : input.filters;
  const filters = stripFilterComponentSwitches(
    mergedFilters,
    skips,
    Array.isArray(input.proposal.filters)
      ? input.proposal.filters as { id?: string; key?: string; inputConfig?: { componentSwitch?: boolean } }[]
      : undefined,
  ).map((filter) => {
    const proposed = (Array.isArray(input.proposal.filters) ? input.proposal.filters : []).find((item) => (
      isRecord(item) && (item.id === filter.id || item.key === filter.key)
    ));
    const stored = input.filters.find((item) => item.id === filter.id);
    const inputConfig = repairStaticInput(
      filter.inputConfig,
      isRecord(proposed) ? proposed.inputConfig : undefined,
      stored?.inputConfig,
      skips,
      { i: filter.id, name: filter.name },
      Boolean(stored),
    );
    return inputConfig === filter.inputConfig ? filter : { ...filter, inputConfig };
  });
  const layoutWithQueryParams = sanitizeLayoutQueryParams(
    nextLayout,
    filters,
    skips,
    input.layout,
    Array.isArray(input.proposal.layout) ? input.proposal.layout as { i?: string; id?: string; valueConfig?: ValueConfig }[] : [],
  ).map((item) => {
    if (!isDashboardWidgetItem(item) || !item.valueConfig) return item;
    const proposed = (Array.isArray(input.proposal.layout) ? input.proposal.layout : []).find((widget) => (
      isRecord(widget) && (widget.i === item.i || widget.id === item.i)
    ));
    if (!isRecord(proposed) || !isRecord(proposed.valueConfig)) return item;
    const stored = input.layout.find((widget) => widget.i === item.i);
    const storedConfig = stored && isDashboardWidgetItem(stored) ? stored.valueConfig : undefined;
    const dataSourceParams = repairParamStaticOptions(
      item.valueConfig.dataSourceParams,
      Array.isArray(proposed.valueConfig.dataSourceParams) ? proposed.valueConfig.dataSourceParams as ParamItem[] : undefined,
      storedConfig?.dataSourceParams,
      skips,
      item.i,
    );
    const proposedSources = Array.isArray(proposed.valueConfig.sources) ? proposed.valueConfig.sources : undefined;
    const sources = Array.isArray(item.valueConfig.sources)
      ? item.valueConfig.sources.map((source, index) => {
        if (!isRecord(source) || !Array.isArray(source.dataSourceParams)) return source;
        const proposalSource = proposedSources?.[index];
        const storedSource = Array.isArray(storedConfig?.sources) ? storedConfig.sources[index] : undefined;
        const repaired = repairParamStaticOptions(
          source.dataSourceParams as ParamItem[],
          isRecord(proposalSource) && Array.isArray(proposalSource.dataSourceParams)
            ? proposalSource.dataSourceParams as ParamItem[]
            : undefined,
          isRecord(storedSource) && Array.isArray(storedSource.dataSourceParams)
            ? storedSource.dataSourceParams as ParamItem[]
            : undefined,
          skips,
          item.i,
        );
        return repaired === source.dataSourceParams ? source : { ...source, dataSourceParams: repaired };
      })
      : item.valueConfig.sources;
    if (dataSourceParams === item.valueConfig.dataSourceParams && sources === item.valueConfig.sources) return item;
    return { ...item, valueConfig: { ...item.valueConfig, dataSourceParams, sources } };
  });
  const otherConfig = isRecord(input.proposal.otherConfig) && Object.keys(input.proposal.otherConfig).length > 0
    ? input.proposal.otherConfig
    : undefined;
  const refreshInterval = isCanvasRefreshIntervalMs(input.proposal.refreshInterval)
    ? input.proposal.refreshInterval
    : undefined;
  const writtenValues = isRecord(input.proposal.filterValues)
    ? input.proposal.filterValues as Record<string, FilterValue>
    : undefined;
  return {
    ok: true,
    layout: settleGroupMembership(
      releaseUnmatchedGroupIds(layoutWithQueryParams, input.layout, skips),
      input.layout,
      input.proposal,
    ),
    filters,
    filterValues: filtersSpecified || writtenValues
      ? runtimeFilterValues(input.filters, filters, input.filterValues, writtenValues)
      : input.filterValues,
    ...(otherConfig ? { otherConfig } : {}),
    ...(refreshInterval != null ? { refreshInterval } : {}),
    ...(skips.length ? { skips } : {}),
  };
};

export const proposalTargetsDashboard = (dashboardId: unknown, currentId: string | number | undefined) => {
  if (dashboardId === 'current') return true;
  if (currentId == null || dashboardId == null) return false;
  const current = String(currentId);
  const target = String(dashboardId);
  if (target === current) return true;
  const treeNodeId = target.match(/^dashboard_(\d+)$/);
  return treeNodeId?.[1] === current;
};
