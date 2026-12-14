import type {
  FilterValue,
  UnifiedFilterDefinition,
  ValueConfig,
  ViewConfigItem,
  WidgetConfig,
} from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import {
  APPLICATION_TOPOLOGY_DEFAULT_DEPTH,
  type NetworkStatusTopologyConfig,
  type SceneWidgetType,
} from '@/app/ops-analysis/types/sceneWidget';
import { isSceneWidgetType } from '@/app/ops-analysis/types/sceneWidgetCapability';
import { resolveApplication3DWallConfig } from '@/app/ops-analysis/utils/application3DWallConfig';
import { hydrateRoom3DConfig } from '@/app/ops-analysis/utils/room3DConfig';
import { parseComposedLineBarConfig } from '@/app/ops-analysis/composedLineBar/config';
import type { OpsAnalysisWidgetSurface } from '@/app/ops-analysis/utils/chartTypeSurface';
import { canEnableCompare } from '@/app/ops-analysis/utils/compareQuery';
import {
  getDefaultScreenWidgetAppearance,
  resolveScreenWidgetAppearance,
} from '@/app/ops-analysis/(pages)/view/screen/utils/layoutUtils';
import { normalizeInputConfig } from '@/app/ops-analysis/utils/paramInputConfigUtils';
import { matchFilterDefinitionForParam } from '@/app/ops-analysis/utils/scanUnifiedFilterParams';
import {
  getBindableFilterParams,
  getFilterDefinitionId,
} from '@/app/ops-analysis/utils/widgetDataTransform';
import { readWidgetInteraction } from '@/app/ops-analysis/utils/interactionLink';
import {
  defaultDisplayFields,
  normalizeLineBarFieldList,
} from '@/app/ops-analysis/utils/lineBarFieldMapping';
import { readSingleValueStyle } from '@/app/ops-analysis/utils/singleValueStyle';
import {
  DEFAULT_SCROLL_SECONDS,
  readChartDisplay,
  referenceLineColor,
} from '@/app/ops-analysis/utils/chartDisplay';
import type { WidgetConfigFormValues } from './submitConfig';

export const NETWORK_STATUS_TOPOLOGY = 'networkStatusTopology';
const EMPTY_INTERACTION = {
  kind: 'none' as const,
  name: '',
  url: '',
  openMode: 'sameTab' as const,
};

export const VALUE_FORMAT_CHART_TYPES = new Set([
  'line',
  'bar',
  'pie',
  'multiValue',
  'nodeGraph',
  'topN',
]);

export interface SelectorLike {
  id?: unknown;
  chartType?: unknown;
  sceneWidgetType?: unknown;
}

export interface WidgetChartTypeFlags {
  isTableLike: boolean;
  isNetworkStatusTopology: boolean;
  isRelatedTopology: boolean;
  isApplicationTopology: boolean;
  isRoom3D: boolean;
  isApplication3D: boolean;
  isSceneWidget: boolean;
  showValueFormat: boolean;
}

export function getSceneWidgetSelectionType(
  item?: SelectorLike | null,
): SceneWidgetType | undefined {
  if (!item) return undefined;
  for (const value of [item.sceneWidgetType, item.chartType]) {
    if (typeof value === 'string' && isSceneWidgetType(value)) return value;
  }
  if (typeof item.id === 'string' && item.id.startsWith('scene:')) {
    const value = item.id.slice('scene:'.length);
    if (isSceneWidgetType(value)) return value;
  }
  return undefined;
}

export const isSceneWidgetSelection = (item?: SelectorLike | null): boolean => {
  return Boolean(getSceneWidgetSelectionType(item));
};

export function getWidgetChartTypeFlags(
  chartType: string,
  sceneWidgetType?: unknown,
): WidgetChartTypeFlags {
  const sceneType =
    typeof sceneWidgetType === 'string' ? sceneWidgetType : undefined;
  return {
    isTableLike: chartType === 'table' || chartType === 'eventTable',
    isNetworkStatusTopology:
      chartType === 'networkStatusTopology' ||
      sceneType === 'networkStatusTopology',
    isRelatedTopology:
      chartType === 'relatedTopology' || sceneType === 'relatedTopology',
    isApplicationTopology:
      chartType === 'applicationTopology' || sceneType === 'applicationTopology',
    isRoom3D: chartType === 'room3D' || sceneType === 'room3D',
    isApplication3D: chartType === 'application3D' || sceneType === 'application3D',
    isSceneWidget:
      isSceneWidgetType(chartType) || isSceneWidgetType(sceneType),
    showValueFormat: VALUE_FORMAT_CHART_TYPES.has(chartType),
  };
}

export const buildDataFetchSignature = (
  config: WidgetConfig | undefined,
): string => {
  if (!config) return '';
  return JSON.stringify({
    dataSource: config.dataSource,
    chartType: config.chartType,
    sources: config.chartType === 'composedLineBar' ? config.sources : undefined,
    sceneWidgetType: config.sceneWidgetType,
    compare: Boolean(config.compare),
    compareMode: config.compareMode,
    filterBindings: config.filterBindings,
    dataSourceParams: Array.isArray(config.dataSourceParams)
      ? config.dataSourceParams.map((p) => ({ name: p.name, value: p.value }))
      : [],
    topNLabelField: config.topNLabelField,
    topNValueField: config.topNValueField,
    cardListTitleField: config.cardList?.titleField,
    networkStatusTopology: config.networkStatusTopology
      ? {
        instUuids: config.networkStatusTopology.instUuids,
        nodeLimit: config.networkStatusTopology.nodeLimit,
        linkTrafficDisplays: config.networkStatusTopology.linkTrafficDisplays,
      }
      : undefined,
  });
};

const isRecord = (value: unknown): value is Record<string, unknown> => (
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)
);

/**
 * validateFields 只交回注册过的表单项。合成图的位置尺寸和 chartType
 * 在表单仓库里，确定和预览都要先并回来再组装。
 */
export function completeComposedDraft(
  values: WidgetConfigFormValues,
  activeChartType: string,
  stored?: {
    sources?: unknown;
  },
): WidgetConfigFormValues {
  if (activeChartType !== 'composedLineBar' && values.chartType !== 'composedLineBar') {
    return values;
  }
  const incoming = Array.isArray(values.sources) ? values.sources : [];
  const storedSources = Array.isArray(stored?.sources) ? stored.sources : [];
  const count = Math.max(incoming.length, storedSources.length, 2);
  const sources = Array.from({ length: count }, (_, index) => ({
    ...(isRecord(storedSources[index]) ? storedSources[index] : {}),
    ...(isRecord(incoming[index]) ? incoming[index] : {}),
  }));
  return {
    ...values,
    chartType: 'composedLineBar',
    sources,
  };
}

/** 表单里的 params 对象写成提交用的 dataSourceParams 数组。 */
export function rewriteComposedSourceParams(
  source: Record<string, unknown>,
  resolveParams: (dataSource: unknown, formParams: Record<string, unknown>) => unknown,
): Record<string, unknown> {
  const formParams = source.params && typeof source.params === 'object' && !Array.isArray(source.params)
    ? source.params as Record<string, unknown>
    : undefined;
  const resolved = formParams ? resolveParams(source.dataSource, formParams) : undefined;
  const processed = formParams
    ? (resolved ?? Object.entries(formParams).map(([name, value]) => ({ name, value })))
    : source.dataSourceParams;
  const rest = { ...source };
  delete rest.params;
  return processed ? { ...rest, dataSourceParams: processed } : rest;
}

export const computePreviewDefinitions = (
  existingDefinitions: UnifiedFilterDefinition[],
  dataSource: DatasourceItem | undefined,
): UnifiedFilterDefinition[] => {
  const existingMap = new Map(
    existingDefinitions.map((def) => [def.id, def]),
  );
  const bindableParams = getBindableFilterParams(dataSource?.params);
  bindableParams.forEach((param, index) => {
    if (matchFilterDefinitionForParam(existingDefinitions, param)) return;
    if (existingDefinitions.some((definition) =>
      definition.key === param.name && definition.type === param.type)) {
      return;
    }
    const id = getFilterDefinitionId(param.name, param.type);
    if (existingMap.has(id)) return;
    const inputConfig = normalizeInputConfig(param);
    existingMap.set(id, {
      id,
      key: param.name,
      name: param.alias_name || param.name,
      type: param.type,
      defaultValue: (param.value as FilterValue) ?? null,
      order: existingDefinitions.length + index,
      enabled: true,
      ...(inputConfig ? { inputConfig } : {}),
    });
  });
  return Array.from(existingMap.values());
};

export function resolveOpenedSceneWidgetType(
  valueConfig?: ValueConfig,
): SceneWidgetType | undefined {
  if (isSceneWidgetType(valueConfig?.sceneWidgetType)) {
    return valueConfig.sceneWidgetType;
  }
  if (isSceneWidgetType(valueConfig?.chartType)) {
    return valueConfig.chartType;
  }
  return undefined;
}

export function buildOpenedSceneWidgetTopology(
  valueConfig?: ValueConfig,
): NetworkStatusTopologyConfig {
  const networkStatusTopology = valueConfig?.networkStatusTopology || {
    instUuids: [],
    nodeLimit: 100,
  };
  return {
    ...networkStatusTopology,
    linkTrafficDisplays: Array.isArray(networkStatusTopology.linkTrafficDisplays)
      ? networkStatusTopology.linkTrafficDisplays
      : ['inbound', 'outbound'],
  };
}

function buildClearedChartDependentFormFields() {
  return {
    selectedFields: [] as string[],
    topNLabelField: undefined,
    topNValueField: undefined,
    dimensionField: undefined,
    valueField: undefined,
    valueFields: [] as string[],
    seriesField: undefined,
    overlayFields: [] as string[],
    overlaySeriesField: undefined,
    overlayRightAxis: false,
    overlayUnit: undefined,
    overlayUnitId: undefined,
    overlayConversionFactor: undefined,
    overlayDecimalPlaces: undefined,
    multiValueLabelField: undefined,
    multiValueValueField: undefined,
    nodeGraphIdentityMode: 'ip' as const,
    nodeGraphSourceField: undefined,
    nodeGraphTargetField: undefined,
    nodeGraphValueField: undefined,
    nodeGraphTargetPortField: undefined,
    unit: undefined,
    unitId: undefined,
    valueMappings: undefined,
    conversionFactor: undefined,
    decimalPlaces: undefined,
    gaugeMin: 0,
    gaugeMax: 100,
    gaugeShape: 'semicircle' as const,
    eventTimeline: {
      sortOrder: 'desc' as const,
    },
    radar: {
      min: 0,
      max: 100,
      indicators: [],
    },
    cardList: {
      leading: { type: 'none' as const },
      layout: 'list' as const,
    },
    compare: false,
    compareMode: 'percent' as const,
    scalarCalcMethod: undefined,
    scalarCalcTimeField: undefined,
    displayLimit: undefined,
    sortByValue: false,
    stackBars: false,
    autoScroll: false,
    scrollSeconds: DEFAULT_SCROLL_SECONDS,
    referenceLines: [] as Array<{ name?: string; value?: number | null; color?: string }>,
  };
}

/** 选择器切到场景组件时写入 Form 的字段。不含 name，避免冲掉已填标题。 */
export function buildSceneWidgetSelectorResetValues(
  sceneWidgetType: string,
  surface?: OpsAnalysisWidgetSurface,
) {
  return {
    ...buildClearedChartDependentFormFields(),
    chartType: sceneWidgetType,
    sceneWidgetType: sceneWidgetType as SceneWidgetType,
    appearance:
      surface === 'screen'
        ? getDefaultScreenWidgetAppearance(sceneWidgetType)
        : undefined,
    dataSource: undefined,
    networkStatusTopology: {
      instUuids: [] as string[],
      nodeLimit: 100,
      linkTrafficDisplays: ['inbound', 'outbound'] as Array<
        'inbound' | 'outbound'
      >,
    },
    relatedTopology: {
      instUuid: undefined,
      modelId: undefined,
    },
    applicationTopology: {
      instUuid: undefined,
      modelId: 'system',
      depth: APPLICATION_TOPOLOGY_DEFAULT_DEPTH,
    },
    room3D: hydrateRoom3DConfig({}),
    application3DWall: resolveApplication3DWallConfig(undefined),
    params: {},
    dataSourceParams: [] as WidgetConfigFormValues['dataSourceParams'],
    tableConfig: undefined,
    actions: [] as WidgetConfigFormValues['actions'],
  };
}

/** 选择器切到普通数据源时写入 Form 的字段。与场景重置分开，不带 tableConfig/actions。 */
export function buildDatasourceSwitchResetValues(options: {
  dataSourceId: string | number;
  chartType: string;
  params: Record<string, any>;
  surface?: OpsAnalysisWidgetSurface;
  fieldSchema?: Array<{ key?: string; value_type?: string }>;
}) {
  const displayFields = options.chartType === 'single' || options.chartType === 'gauge'
    ? defaultDisplayFields(options.fieldSchema)
    : [];
  return {
    ...buildClearedChartDependentFormFields(),
    ...(displayFields.length > 0 ? { selectedFields: displayFields } : {}),
    dataSource: options.dataSourceId,
    chartType: options.chartType,
    appearance:
      options.surface === 'screen'
        ? getDefaultScreenWidgetAppearance(options.chartType)
        : undefined,
    sceneWidgetType: undefined,
    networkStatusTopology: undefined,
    relatedTopology: undefined,
    applicationTopology: undefined,
    room3D: undefined,
    application3DWall: undefined,
    params: options.params,
  };
}

export function buildOpenedWidgetFormValues(
  widgetItem: ViewConfigItem,
  options: {
    showChartThemeMode: boolean;
    surface?: OpsAnalysisWidgetSurface;
  },
): WidgetConfigFormValues {
  const valueConfig = widgetItem.valueConfig;
  return {
    name: widgetItem?.name || '',
    description: widgetItem.description || '',
    chartType: valueConfig?.chartType || '',
    sceneWidgetType: valueConfig?.sceneWidgetType,
    networkStatusTopology: valueConfig?.networkStatusTopology,
    relatedTopology: valueConfig?.relatedTopology,
    applicationTopology: valueConfig?.applicationTopology,
    room3D: hydrateRoom3DConfig(valueConfig?.room3D),
    application3DWall: resolveApplication3DWallConfig(valueConfig?.application3DWall),
    chartThemeMode: options.showChartThemeMode
      ? valueConfig?.chartThemeMode || 'default'
      : undefined,
    appearance:
      options.surface === 'screen'
        ? resolveScreenWidgetAppearance(
          valueConfig?.chartType,
          valueConfig?.appearance,
        )
        : undefined,
    dataSource: valueConfig?.dataSource || '',
    dataSourceParams: valueConfig?.dataSourceParams || [],
    params: {},
    tableConfig: valueConfig?.tableConfig,
    actions: valueConfig?.actions || [],
    interaction: readWidgetInteraction(valueConfig) ?? EMPTY_INTERACTION,
  };
}

export function applyOpenedValueConfigToFormValues(
  formValues: WidgetConfigFormValues,
  valueConfig: ValueConfig | undefined,
  targetDataSource: DatasourceItem | undefined,
): WidgetConfigFormValues {
  const composed = parseComposedLineBarConfig(valueConfig);
  if (composed) {
    formValues.sources = composed.sources.map((source) => {
      const params: Record<string, unknown> = {};
      (source.dataSourceParams || []).forEach((param) => {
        if (param?.name) params[param.name] = param.value;
      });
      return { ...source, params };
    });
  }
  if (valueConfig?.selectedFields) {
    formValues.selectedFields = valueConfig.selectedFields;
  } else {
    formValues.selectedFields = [];
  }

  if (valueConfig?.descriptionField !== undefined) {
    formValues.descriptionField = valueConfig.descriptionField;
  } else {
    formValues.descriptionField = undefined;
  }
  formValues.scalarCalcMethod = valueConfig?.scalarCalc?.method;
  formValues.scalarCalcTimeField = valueConfig?.scalarCalc?.timeField;

  if (valueConfig?.topNLabelField !== undefined) {
    formValues.topNLabelField = valueConfig.topNLabelField;
  }
  if (valueConfig?.topNValueField !== undefined) {
    formValues.topNValueField = valueConfig.topNValueField;
  }
  if (valueConfig?.dimensionField !== undefined) {
    formValues.dimensionField = valueConfig.dimensionField;
  }
  if (valueConfig?.valueField !== undefined) {
    formValues.valueField = valueConfig.valueField;
  }
  const openedValueFields = normalizeLineBarFieldList(valueConfig?.valueFields);
  // 旧配置只有 valueField。不要补成 valueFields，否则再保存会从宽松校验变成严格校验。
  if (openedValueFields.length > 0) {
    formValues.valueFields = openedValueFields;
  } else if (!valueConfig?.valueField?.trim()) {
    formValues.valueFields = [];
  }
  const openedSeries = valueConfig?.seriesField?.trim() || '';
  formValues.seriesField = openedSeries || undefined;
  const dimensionField = valueConfig?.dimensionField?.trim() || '';
  const openedOverlay = normalizeLineBarFieldList(valueConfig?.overlayFields)
    .filter((field) => field !== dimensionField);
  formValues.overlayFields = openedOverlay;
  const openedOverlaySeries = valueConfig?.overlaySeriesField?.trim() || '';
  formValues.overlaySeriesField = openedOverlay.length > 0
    && openedOverlaySeries
    && openedOverlaySeries !== dimensionField
    && !openedOverlay.includes(openedOverlaySeries)
    ? openedOverlaySeries
    : undefined;
  formValues.overlayRightAxis = openedOverlay.length > 0 && valueConfig?.overlayRightAxis === true;
  formValues.overlayUnit = openedOverlay.length > 0 ? valueConfig?.overlayUnit : undefined;
  formValues.overlayUnitId = openedOverlay.length > 0 ? valueConfig?.overlayUnitId : undefined;
  formValues.overlayConversionFactor = openedOverlay.length > 0
    ? valueConfig?.overlayConversionFactor
    : undefined;
  formValues.overlayDecimalPlaces = openedOverlay.length > 0
    ? valueConfig?.overlayDecimalPlaces
    : undefined;
  formValues.pieScalarFields = valueConfig?.pieScalarFields?.length
    ? valueConfig.pieScalarFields
    : [];
  if (valueConfig?.multiValueLabelField !== undefined) {
    formValues.multiValueLabelField = valueConfig.multiValueLabelField;
  }
  if (valueConfig?.multiValueValueField !== undefined) {
    formValues.multiValueValueField = valueConfig.multiValueValueField;
  }
  if (valueConfig?.nodeGraphIdentityMode !== undefined) {
    formValues.nodeGraphIdentityMode = valueConfig.nodeGraphIdentityMode;
  } else if (valueConfig?.chartType === 'nodeGraph') {
    formValues.nodeGraphIdentityMode = 'ip';
  }
  if (valueConfig?.nodeGraphSourceField !== undefined) {
    formValues.nodeGraphSourceField = valueConfig.nodeGraphSourceField;
  }
  if (valueConfig?.nodeGraphTargetField !== undefined) {
    formValues.nodeGraphTargetField = valueConfig.nodeGraphTargetField;
  }
  if (valueConfig?.nodeGraphValueField !== undefined) {
    formValues.nodeGraphValueField = valueConfig.nodeGraphValueField;
  }
  if (valueConfig?.nodeGraphTargetPortField !== undefined) {
    formValues.nodeGraphTargetPortField = valueConfig.nodeGraphTargetPortField;
  }
  if (valueConfig?.unit !== undefined) {
    formValues.unit = valueConfig.unit;
  }
  if (valueConfig?.unitId !== undefined) {
    formValues.unitId = valueConfig.unitId;
  }
  if (valueConfig?.valueMappings !== undefined) {
    formValues.valueMappings = valueConfig.valueMappings;
  }
  if (valueConfig?.conversionFactor !== undefined) {
    formValues.conversionFactor = valueConfig.conversionFactor;
  }
  if (valueConfig?.decimalPlaces !== undefined) {
    formValues.decimalPlaces = valueConfig.decimalPlaces;
  }
  if (valueConfig?.gaugeMin !== undefined) {
    formValues.gaugeMin = valueConfig.gaugeMin;
  }
  if (valueConfig?.gaugeMax !== undefined) {
    formValues.gaugeMax = valueConfig.gaugeMax;
  }
  if (valueConfig?.gaugeShape !== undefined) {
    formValues.gaugeShape = valueConfig.gaugeShape;
  }
  if (valueConfig?.eventTimeline !== undefined) {
    formValues.eventTimeline = valueConfig.eventTimeline;
  }
  if (valueConfig?.radar !== undefined) {
    formValues.radar = valueConfig.radar;
  }
  if (valueConfig?.cardList !== undefined) {
    formValues.cardList = {
      ...valueConfig.cardList,
      leading: valueConfig.cardList.leading || { type: 'none' },
      layout: valueConfig.cardList.layout || 'list',
    };
  } else {
    formValues.cardList = {
      leading: { type: 'none' },
      layout: 'list',
    };
  }
  if (valueConfig?.compare !== undefined) {
    formValues.compare = valueConfig.compare && canEnableCompare({
      config: { chartType: 'single', dataSourceParams: targetDataSource?.params },
      dataSource: targetDataSource,
    });
  }
  formValues.compareMode = valueConfig?.compareMode || 'percent';
  const openedChartDisplay = readChartDisplay(valueConfig);
  formValues.displayLimit = openedChartDisplay.displayLimit;
  formValues.sortByValue = openedChartDisplay.sortByValue === true;
  formValues.stackBars = openedChartDisplay.stackBars === true;
  formValues.autoScroll = openedChartDisplay.autoScroll === true;
  formValues.scrollSeconds = openedChartDisplay.scrollSeconds ?? DEFAULT_SCROLL_SECONDS;
  formValues.referenceLines = openedChartDisplay.referenceLines?.map((line) => ({
    name: line.name,
    value: line.value,
    color: line.color ?? referenceLineColor(),
  })) ?? [];
  if (
    normalizeLineBarFieldList(formValues.selectedFields).length === 0
    && (formValues.chartType === 'single' || formValues.chartType === 'gauge')
  ) {
    const displayFields = defaultDisplayFields(targetDataSource?.field_schema);
    if (displayFields.length > 0) {
      formValues.selectedFields = displayFields;
    }
  }
  const singleStyle = readSingleValueStyle(valueConfig?.singleStyle);
  formValues.singleStyle = {
    showIcon: singleStyle.showIcon,
    iconSource: singleStyle.iconSource,
    iconKey: singleStyle.iconKey || undefined,
    iconImage: singleStyle.iconImage || undefined,
    iconPosition: singleStyle.iconPosition,
    iconSize: singleStyle.iconSize,
    align: singleStyle.align,
  };
  return formValues;
}

export function mergeNetworkStatusTopologyDraft(
  formTopology: NetworkStatusTopologyConfig | undefined,
  existingTopology: NetworkStatusTopologyConfig | undefined,
): NetworkStatusTopologyConfig {
  return {
    instUuids: formTopology?.instUuids || existingTopology?.instUuids || [],
    nodeLimit: formTopology?.nodeLimit ?? existingTopology?.nodeLimit ?? 100,
    linkTrafficDisplays:
      formTopology?.linkTrafficDisplays ?? existingTopology?.linkTrafficDisplays,
    inboundTrafficThresholds:
      formTopology?.inboundTrafficThresholds ??
      existingTopology?.inboundTrafficThresholds,
    outboundTrafficThresholds:
      formTopology?.outboundTrafficThresholds ??
      existingTopology?.outboundTrafficThresholds,
    layoutMode: formTopology?.layoutMode ?? existingTopology?.layoutMode,
    layoutByMode:
      formTopology?.layoutByMode ?? existingTopology?.layoutByMode,
    nodePositions:
      formTopology?.nodePositions ?? existingTopology?.nodePositions,
    linkVertices:
      formTopology?.linkVertices ?? existingTopology?.linkVertices,
  };
}
