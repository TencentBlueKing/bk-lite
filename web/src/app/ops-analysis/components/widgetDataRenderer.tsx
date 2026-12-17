import React, {
  useState,
  useEffect,
  useCallback,
  useMemo,
  useRef,
} from "react";
import { createPortal } from "react-dom";
import { Spin, message } from "antd";
import { useTranslation } from "@/utils/i18n";
import {
  FilterValue,
  ScreenRenderContext,
  UnifiedFilterDefinition,
  ValueConfig,
} from "@/app/ops-analysis/types/dashBoard";
import { DatasourceItem, type ResponseFieldDefinition } from "@/app/ops-analysis/types/dataSource";
import type { InteractionSampleTicket } from "@/app/ops-analysis/utils/interactionSample";
import {
  buildWidgetExtraParams,
  buildWidgetRequestParams,
  buildWidgetRequestSignatureParams,
  widgetDataVariableBlockReason,
  createWidgetRequestHistory,
  decideWidgetRequest,
  hasActiveWidgetRuntimeParams,
  shouldShowInitialWidgetLoading,
} from "@/app/ops-analysis/utils/widgetDataTransform";
import {
  beginOwnerRequest,
  finishOwnerRequest,
  isSilentCanvasRuntimeRefresh,
  isStartedOwnerRequest,
  resolveWidgetFetchCause,
  shouldKeepWidgetRuntimeDataOnError,
  shouldShowWidgetRuntimeLoading,
  type CanvasRuntimeRefreshCause,
} from "@/app/ops-analysis/utils/canvasRefreshTimer";
import {
  findComponentSwitchParams,
  readSourceSwitchParam,
  reconcileComponentSwitchSelection,
  resolveComponentSwitchRequestGate,
  resolveComponentSwitchRuntime,
  sameParamValue,
  supportsComponentSwitch,
} from "@/app/ops-analysis/utils/componentParamSwitch";
import ComposedSlotSwitch, {
  type ComposedSlotSwitchReport,
} from "@/app/ops-analysis/components/composedSlotSwitch";
import { isMultipleSelectInputConfig } from "@/app/ops-analysis/utils/stringParamMultipleMigrate";
import { useParamInputOptions } from "@/app/ops-analysis/hooks/useParamInputOptions";
import { fetchCompareData, validateSingleOrGaugeData } from "@/app/ops-analysis/utils/compareQuery";
import { useDataSourceApi, withRuntimeSourceDataErrorSuppression } from "@/app/ops-analysis/api/dataSource";
import { ChartDataTransformer } from "@/app/ops-analysis/utils/chartDataTransform";
import { toLineBarFieldMapping } from "@/app/ops-analysis/utils/lineBarFieldMapping";
import { COMPOSED_LINE_BAR_CHART_TYPE } from "@/app/ops-analysis/composedLineBar/config";
import {
  composedRenderStatus,
  loadGroupedQuerySources,
  readWidgetQuerySources,
} from "@/app/ops-analysis/composedLineBar/querySources";
import { getRequestErrorMessage, classifyWidgetQueryError } from "@/app/ops-analysis/utils/requestError";
import { isTransportCanceled } from "@/utils/requestCancellation";
import { buildWidgetRequestCacheKey } from "@/app/ops-analysis/utils/widgetRequestCache";
import { useDashboardRuntimeScheduler } from "@/app/ops-analysis/context/dashboardRuntimeScheduler";
import {
  RuntimeRequestCancelledError,
  type RuntimeRequestPriority,
} from "@/app/ops-analysis/utils/dashboardRuntimeScheduler";
import {
  buildWidgetRequestVersionKey,
  isCanvasDataSourceLookupDecided,
  resolveWidgetDataSourceState,
  shouldWaitForInitialWidgetData,
} from "@/app/ops-analysis/utils/widgetRequestVersion";
import WidgetRenderer from "@/app/ops-analysis/components/widgetRenderer";
import WidgetErrorState from "@/app/ops-analysis/components/widgetErrorState";
import WidgetState from "@/app/ops-analysis/components/widget-state";
import { useWidgetHeaderRuntimeSlot } from "@/app/ops-analysis/components/widgetHeaderRuntimeSlot";
import { useRegisterWidgetCsvExport, useWidgetCsvExportRegistry } from "@/app/ops-analysis/context/widgetCsvExportRegistry";
import ComponentParamSwitchControl from "@/app/ops-analysis/components/componentParamSwitchControl";
import { getScreenWidgetScale } from "@/app/ops-analysis/components/widgets/shared/screenMetrics";
import ScreenWidgetThemeProvider from "@/app/ops-analysis/components/screenWidgetThemeProvider";
import { getDateRangeTimezone } from "@/app/ops-analysis/utils/dateRange";
import { useDataVariableRuntime } from "@/app/ops-analysis/context/dataVariableRuntime";
import { collectVariableIds, columnBlockReasonKey, substituteDataVariableUpstream } from "@/app/ops-analysis/utils/dataVariable";
import {
  areTableQueryParamsEquivalent,
  readExplicitPagePair,
  serializeTableQueryKey,
} from "@/app/ops-analysis/utils/tablePagination";
import { validateMultiValueData } from "@/app/ops-analysis/utils/multiValueData";
import { validateTopNPayload } from "@/app/ops-analysis/utils/topNData";
import {
  chartFieldMissingMessage,
  missingConfiguredField,
  readChartFieldMissing,
} from "@/app/ops-analysis/utils/chartFieldContract";
import { validateEventTimelinePayload } from "@/app/ops-analysis/utils/eventTimeline";
import { validateCardListPayload } from "@/app/ops-analysis/utils/cardList";
import { resolveRadarSeriesData } from "@/app/ops-analysis/utils/radarData";
import { useOpsAnalysis } from "@/app/ops-analysis/context/common";
import { useDashboardViewAuth } from "@/app/ops-analysis/context/dashboardViewAuth";
import type { DashboardWidgetRenderResult } from "@/app/ops-analysis/renderContract";
import {
  hasRenderableChartData,
  validateTopologyMapWidgetData,
} from "@/app/ops-analysis/utils/topologyMapWidgetContract";
import { isSelfFetchSceneWidget } from "@/app/ops-analysis/types/sceneWidgetCapability";
import {
  dynamicQueryParamsOf,
  resolveOptionsQueryParams,
} from "@/app/ops-analysis/utils/optionsQueryParamRefs";
import {
  preferComponentSwitchLiveValue,
  readComponentOptionsQueryUpstream,
} from "@/app/ops-analysis/utils/optionsQueryCandidates";
import { datasourceSourceHandle } from "@/app/ops-analysis/utils/filterSourceIdentity";
import { localizeOptionLoadError } from "@/app/ops-analysis/utils/paramInputOptionsLoader";

const validateTopNData = (
  data: unknown,
  config?: ValueConfig,
  errorMessage?: string,
): { isValid: boolean; message?: string } => {
  const missing = missingConfiguredField(data, [
    config?.topNLabelField,
    config?.topNValueField,
  ]);
  if (missing) {
    return { isValid: false, message: chartFieldMissingMessage(missing) };
  }
  const valid = validateTopNPayload(data, {
    labelField: config?.topNLabelField,
    valueField: config?.topNValueField,
    scalarFields: config?.topNScalarFields,
  });
  return valid
    ? { isValid: true }
    : { isValid: false, message: errorMessage || "dashboard.dataFormatMismatch" };
};

const DEFAULT_RUNTIME_PRIORITY: RuntimeRequestPriority = {
  cause: 1,
  visibility: 0,
  distance: 0,
  order: 0,
};

const validateEventTableData = (
  data: unknown,
): { isValid: boolean; message?: string } => {
  if (!data || (Array.isArray(data) && data.length === 0)) {
    return { isValid: true };
  }

  const failMessage = "dashboard.eventTableStructureMismatch";

  const list = Array.isArray(data)
    ? data
    : data &&
        typeof data === "object" &&
        Array.isArray((data as Record<string, unknown>).items)
      ? ((data as Record<string, unknown>).items as unknown[])
      : null;

  if (!list) {
    return { isValid: false, message: failMessage };
  }

  if (list.length === 0) {
    return { isValid: true };
  }

  const hasExpectedRow = list.some((item) => {
    return Boolean(item) && typeof item === "object";
  });

  return hasExpectedRow
    ? { isValid: true }
    : { isValid: false, message: failMessage };
};

const validateEventTimelineData = (
  data: unknown,
  config?: ValueConfig,
): { isValid: boolean; message?: string } =>
  validateEventTimelinePayload(data, config?.eventTimeline);

const validateRadarData = (
  data: unknown,
  config?: ValueConfig,
): { isValid: boolean; message?: string } => {
  if (!data || (Array.isArray(data) && data.length === 0)) {
    return { isValid: true };
  }

  const series = resolveRadarSeriesData(
    data,
    config?.radar,
    config?.selectedFields || [],
  );

  if (series.unsupported === "multi_series") {
    return {
      isValid: false,
      message: "dashboard.radarMultiSeriesUnsupported",
    };
  }

  if (series.indicatorLabels.length === 0) {
    return {
      isValid: false,
      message: "dashboard.radarStructureMismatch",
    };
  }

  return { isValid: true };
};

export interface WidgetWrapperProps {
  dashboardId?: number | string;
  widgetId: string;
  chartType?: string;
  config?: ValueConfig;
  onReady?: (hasData?: boolean) => void;
  dataSource?: DatasourceItem;
  unifiedFilterValues?: Record<string, FilterValue>;
  filterDefinitions?: UnifiedFilterDefinition[];
  filterSearchVersion?: number;
  namespaceSearchVersion?: number;
  reloadVersion?: string;
  refreshCause?: CanvasRuntimeRefreshCause;
  builtinNamespaceId?: number;
  screenRenderContext?: ScreenRenderContext;
  onRenderStatus?: (result: DashboardWidgetRenderResult) => void;
  /** 导出等场景主动探测组件当前渲染状态；改变值时组件会重新上报一次。 */
  readinessProbeVersion?: number;
  layoutEditable?: boolean;
  runtimeActive?: boolean;
  runtimePriority?: RuntimeRequestPriority;
  surface?: import('@/app/ops-analysis/utils/chartTypeSurface').OpsAnalysisWidgetSurface;
  onTopologyLayoutChange?: (
    next: NonNullable<ValueConfig['networkStatusTopology']>,
  ) => void;
  /** 预览等旁路需要同一份取数结果时使用；不影响画布渲染。 */
  onRawData?: (data: unknown, ticket?: InteractionSampleTicket) => void;
  /** 和样本请求同一张票据。预览回写时原样带上，切换组件后旧结果不能再写。 */
  sampleTicket?: InteractionSampleTicket;
  /** 字段刷新已经拿到的样本。版本增加时直接画这批数据，不再请求一次。 */
  suppliedRawData?: unknown;
  suppliedRawDataVersion?: number;
}

function forgetOwnedConsumer(ids: string[], consumerId: string) {
  const index = ids.indexOf(consumerId);
  if (index >= 0) {
    ids.splice(index, 1);
  }
}

const WidgetWrapper: React.FC<WidgetWrapperProps> = ({
  dashboardId,
  chartType,
  config,
  onReady,
  dataSource,
  unifiedFilterValues,
  filterDefinitions,
  filterSearchVersion = 0,
  namespaceSearchVersion = 0,
  reloadVersion = "0:0",
  refreshCause = "manual",
  builtinNamespaceId,
  screenRenderContext,
  widgetId,
  onRenderStatus,
  readinessProbeVersion = 0,
  layoutEditable,
  runtimeActive = true,
  runtimePriority = DEFAULT_RUNTIME_PRIORITY,
  surface = 'dashboard',
  onTopologyLayoutChange,
  onRawData,
  sampleTicket,
  suppliedRawData,
  suppliedRawDataVersion = 0,
}) => {
  const { t } = useTranslation();
  const headerRuntimeSlot = useWidgetHeaderRuntimeSlot();
  const [rawData, setRawData] = useState<any>(null);
  const [baselineData, setBaselineData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [hasSettledRequest, setHasSettledRequest] = useState(false);
  const hasSettledRequestRef = useRef(false);
  const settledRequestKeyRef = useRef<string | null>(null);
  const lastTerminalStatusRef = useRef<DashboardWidgetRenderResult | null>(null);
  const lastTerminalStatusKeyRef = useRef<string | null>(null);
  const previousReadinessProbeRef = useRef(readinessProbeVersion);
  const [tableLoading, setTableLoading] = useState(false);
  const [dataValidation, setDataValidation] = useState<{
    isValid: boolean;
    message?: string;
    errorCode?: string;
  } | null>(null);
  const [tableQueryParams, setTableQueryParams] = useState<Record<string, any>>(
    () => readExplicitPagePair(config?.dataSourceParams),
  );
  const savedPagePair = useMemo(
    () => readExplicitPagePair(config?.dataSourceParams),
    [config?.dataSourceParams],
  );
  const savedPageKey = `${savedPagePair.page ?? ""}:${savedPagePair.page_size ?? ""}`;
  const savedPagePairRef = useRef(savedPagePair);
  savedPagePairRef.current = savedPagePair;
  const sourceParamsRef = useRef(dataSource?.params);
  sourceParamsRef.current = dataSource?.params;
  useEffect(() => {
    const pair = savedPagePairRef.current;
    const sourceParams = sourceParamsRef.current;
    setTableQueryParams((prev) => {
      const next = { ...prev };
      delete next.page;
      delete next.page_size;
      Object.assign(next, pair);
      return areTableQueryParamsEquivalent(prev, next, sourceParams) ? prev : next;
    });
  }, [savedPageKey]);
  const { canvasDataSourceLookupStatus, dataSources } = useOpsAnalysis();
  const dashboardViewAuth = useDashboardViewAuth();
  const scenePermissionDenied = Boolean(
    dashboardViewAuth?.isScenePermissionDenied(widgetId),
  );
  const runtimeScheduler = useDashboardRuntimeScheduler();
  const runtimeSchedulerRef = useRef(runtimeScheduler);
  runtimeSchedulerRef.current = runtimeScheduler;
  const ownedConsumerIdsRef = useRef<string[]>([]);
  const localAbortControllersRef = useRef<Set<AbortController>>(new Set());
  const seenDashboardIdRef = useRef(dashboardId);
  const { getSourceDataByApiId } = useDataSourceApi();
  const optionConsumerSequenceRef = useRef(0);
  const getRuntimeSourceDataByApiId = useMemo(
    () => withRuntimeSourceDataErrorSuppression(getSourceDataByApiId),
    [getSourceDataByApiId],
  );
  const isSceneWidget = isSelfFetchSceneWidget(
    config?.sceneWidgetType || chartType,
  );
  const appliedSupplyVersionRef = useRef(0);
  const sampleTicketRef = useRef(sampleTicket);
  sampleTicketRef.current = sampleTicket;
  const rawDataTicketRef = useRef<InteractionSampleTicket | undefined>(undefined);
  useEffect(() => {
    if (!suppliedRawDataVersion || suppliedRawDataVersion === appliedSupplyVersionRef.current) {
      return;
    }
    appliedSupplyVersionRef.current = suppliedRawDataVersion;
    rawDataTicketRef.current = sampleTicketRef.current;
    setRawData(suppliedRawData);
    setLoading(false);
  }, [suppliedRawData, suppliedRawDataVersion]);
  useEffect(() => {
    if (isSceneWidget) return;
    if (loading || tableLoading) return;
    onRawData?.(rawData, rawDataTicketRef.current);
  }, [isSceneWidget, onRawData, rawData, loading, tableLoading]);
  const effectiveComponentParams = useMemo(() => {
    const overrides = config?.dataSourceParams || [];
    if (!dataSource?.params?.length) return overrides;
    return dataSource.params.map((param) => {
      const override = overrides.find((item) => item.name === param.name);
      if (!override) return param;
      return {
        ...param,
        ...override,
      };
    });
  }, [config?.dataSourceParams, dataSource?.params]);
  const componentSwitchParam = useMemo(
    () => supportsComponentSwitch(chartType) ? findComponentSwitchParams(effectiveComponentParams)[0] : undefined,
    [chartType, effectiveComponentParams],
  );
  const componentSwitchOptionsLoaderOptions = useMemo(
    () => ({
      suppressErrorNotification: true as const,
      fallbackErrorMessage: t("dashboard.dataFetchFailed"),
      knownDataSources: dataSources,
    }),
    [dataSources, t],
  );
  const scheduleOptionsPhysical = useCallback(
    <T,>(physicalKey: string, start: (signal?: AbortSignal) => Promise<T>) => {
      if (!runtimeActiveRef.current) {
        return Promise.reject(new RuntimeRequestCancelledError());
      }
      if (!runtimeScheduler) {
        const controller = new AbortController();
        localAbortControllersRef.current.add(controller);
        return start(controller.signal).finally(() => {
          localAbortControllersRef.current.delete(controller);
        });
      }
      const consumerId = `${widgetId}:options:${++optionConsumerSequenceRef.current}`;
      ownedConsumerIdsRef.current.push(consumerId);
      return runtimeScheduler.schedule({
        consumerId,
        ownerId: widgetId,
        physicalKey,
        priority: { ...runtimePriority, cause: 1 },
        start: (signal) => start(signal),
      }).finally(() => {
        forgetOwnedConsumer(ownedConsumerIdsRef.current, consumerId);
      });
    },
    [runtimePriority, runtimeScheduler, widgetId],
  );
  const scheduledOptionsSourceData = useCallback(
    (id: number, params?: unknown, options?: { suppressErrorNotification?: boolean }) => {
      return scheduleOptionsPhysical(
        `options:source:${JSON.stringify(componentSwitchParam?.inputConfig)}:${id}:${JSON.stringify(params ?? {})}`,
        (signal) => getSourceDataByApiId(id, params, { ...options, signal }),
      );
    },
    [
      componentSwitchParam?.inputConfig,
      getSourceDataByApiId,
      scheduleOptionsPhysical,
    ],
  );
  const variableRuntime = useDataVariableRuntime();
  const switchMultiple = isMultipleSelectInputConfig(componentSwitchParam?.inputConfig);
  const rawSavedComponentSwitchValue = componentSwitchParam
    ? config?.params?.[componentSwitchParam.name] ?? componentSwitchParam.value
    : undefined;
  const savedComponentSwitchValue = useMemo(() => {
    if (!componentSwitchParam) return undefined;
    if (switchMultiple) {
      if (Array.isArray(rawSavedComponentSwitchValue)) {
        const items = rawSavedComponentSwitchValue.filter(
          (item): item is string | number => typeof item === "string" || typeof item === "number",
        );
        return items.length > 0 && items.length === rawSavedComponentSwitchValue.length
          ? items
          : undefined;
      }
      if (
        typeof rawSavedComponentSwitchValue === "string"
        || typeof rawSavedComponentSwitchValue === "number"
      ) {
        return [rawSavedComponentSwitchValue];
      }
      return undefined;
    }
    return typeof rawSavedComponentSwitchValue === "string"
      || typeof rawSavedComponentSwitchValue === "number"
      ? rawSavedComponentSwitchValue
      : undefined;
  }, [componentSwitchParam, rawSavedComponentSwitchValue, switchMultiple]);
  const runtimeParamScopeKey = useMemo(
    () =>
      JSON.stringify({
        chartType,
        dataSource: config?.dataSource,
        param: componentSwitchParam?.name,
        inputConfig: componentSwitchParam?.inputConfig,
        savedValue: savedComponentSwitchValue ?? null,
      }),
    [
      chartType,
      config?.dataSource,
      componentSwitchParam?.inputConfig,
      componentSwitchParam?.name,
      savedComponentSwitchValue,
    ],
  );
  const [runtimeParamState, setRuntimeParamState] = useState<{
    scopeKey: string;
    value?: string | number | Array<string | number>;
  }>(() => ({
    scopeKey: runtimeParamScopeKey,
    value: savedComponentSwitchValue,
  }));
  const runtimeParamValue =
    runtimeParamState.scopeKey === runtimeParamScopeKey
      ? runtimeParamState.value
      : savedComponentSwitchValue;
  const componentSwitchQuery = useMemo(() => {
    return resolveOptionsQueryParams(dynamicQueryParamsOf(componentSwitchParam?.inputConfig), (ref) => (
      preferComponentSwitchLiveValue(
        ref,
        substituteDataVariableUpstream(readComponentOptionsQueryUpstream({
          ref,
          componentParams: effectiveComponentParams,
          definitions: filterDefinitions || [],
          filterBindings: config?.filterBindings,
          sourceHandle: datasourceSourceHandle(dataSource ?? {}),
          readFilterValue: (id) => (
            unifiedFilterValues && Object.prototype.hasOwnProperty.call(unifiedFilterValues, id)
              ? unifiedFilterValues[id]
              : undefined
          ),
        }), variableRuntime?.columns),
        componentSwitchParam
          ? { name: componentSwitchParam.name, value: runtimeParamValue }
          : undefined,
      )
    ));
  }, [
    componentSwitchParam,
    config?.filterBindings,
    dataSource,
    effectiveComponentParams,
    filterDefinitions,
    runtimeParamValue,
    unifiedFilterValues,
    variableRuntime?.columns,
  ]);
  const optionState = useParamInputOptions(
    componentSwitchParam?.inputConfig,
    componentSwitchOptionsLoaderOptions,
    {
      enabled: runtimeActive,
      reloadKey: String(dashboardId ?? ""),
      getSourceDataByApiId: scheduledOptionsSourceData,
      resolvedQueryParams: componentSwitchQuery.params,
      optionsBlocked: componentSwitchQuery.blocked,
      optionsBlockReason: componentSwitchQuery.blockReason,
    },
  );

  useEffect(() => {
    setRuntimeParamState((previous) =>
      previous.scopeKey === runtimeParamScopeKey
        ? previous
        : {
          scopeKey: runtimeParamScopeKey,
          value: savedComponentSwitchValue,
        },
    );
  }, [runtimeParamScopeKey, savedComponentSwitchValue]);

  useEffect(() => {
    if (
      optionState.status !== "success"
      && optionState.status !== "blocked"
      && optionState.status !== "error"
    ) return;
    setRuntimeParamState((previous) => {
      if (previous.scopeKey !== runtimeParamScopeKey) {
        return {
          scopeKey: runtimeParamScopeKey,
          value: savedComponentSwitchValue,
        };
      }
      if (optionState.status === "error") {
        return previous;
      }
      const reconciled = optionState.status === "blocked"
        ? null
        : reconcileComponentSwitchSelection(previous.value, optionState.options, switchMultiple);
      const nextValue = reconciled == null ? undefined : reconciled;
      return sameParamValue(nextValue, previous.value)
        ? previous
        : { ...previous, value: nextValue as typeof previous.value };
    });
  }, [
    optionState.options,
    optionState.status,
    runtimeParamScopeKey,
    savedComponentSwitchValue,
    switchMultiple,
  ]);

  const handleRuntimeParamChange = useCallback(
    (value: string | number | Array<string | number>) => {
      setRuntimeParamState({ scopeKey: runtimeParamScopeKey, value });
    },
    [runtimeParamScopeKey],
  );
  const componentSwitchControl = optionState.status === "success" ? (
    <ComponentParamSwitchControl
      inputConfig={componentSwitchParam?.inputConfig}
      options={optionState.options}
      value={runtimeParamValue}
      onChange={handleRuntimeParamChange}
      block={false}
      chartThemeMode={config?.chartThemeMode}
      scale={getScreenWidgetScale(screenRenderContext)}
      screenDensity={screenRenderContext?.enabled ? screenRenderContext.screenDensity : undefined}
      layoutMode={screenRenderContext?.enabled ? screenRenderContext.layoutMode : undefined}
      fitScale={screenRenderContext?.enabled ? screenRenderContext.fitScale : undefined}
    />
  ) : null;
  const runtimeHeaderControl =
    headerRuntimeSlot && componentSwitchControl
      ? createPortal(
        componentSwitchControl,
        headerRuntimeSlot,
      )
      : null;
  const componentSwitchShell = headerRuntimeSlot
    ? null
    : componentSwitchControl;

  const fetchIdRef = useRef(0);
  const inflightCountRef = useRef(0);
  const mountedRef = useRef(true);
  const lifecycleRef = useRef(0);
  const physicalConsumerSequenceRef = useRef(0);
  const runtimeActiveRef = useRef(runtimeActive);
  runtimeActiveRef.current = runtimeActive;
  const rawDataRef = useRef<unknown>(null);
  rawDataRef.current = rawData;
  const tableQueryKey = useMemo(
    () => serializeTableQueryKey(tableQueryParams, dataSource?.params),
    [dataSource?.params, tableQueryParams],
  );
  const querySources = useMemo(() => readWidgetQuerySources(config), [config]);
  const composedChart = chartType === COMPOSED_LINE_BAR_CHART_TYPE;
  const [slotSwitches, setSlotSwitches] = useState<
    [ComposedSlotSwitchReport, ComposedSlotSwitchReport]
  >([
    { gate: "pending", runtimeParams: {} },
    { gate: "pending", runtimeParams: {} },
  ]);
  const reportComposedSwitch = useCallback((
    slot: 0 | 1,
    report: ComposedSlotSwitchReport,
  ) => {
    setSlotSwitches((current) => {
      const previous = current[slot];
      if (
        previous.gate === report.gate
        && JSON.stringify(previous.runtimeParams) === JSON.stringify(report.runtimeParams)
      ) {
        return current;
      }
      const next: [ComposedSlotSwitchReport, ComposedSlotSwitchReport] = [
        current[0],
        current[1],
      ];
      next[slot] = report;
      return next;
    });
  }, []);
  const normalizedDataSourceId = useMemo(() => {
    if (typeof config?.dataSource === "string") {
      return parseInt(config.dataSource, 10);
    }
    return config?.dataSource;
  }, [config?.dataSource]);
  const composedSourcesReady = composedChart
    && querySources.length === 2
    && querySources.every((source) => {
      const id = typeof source.dataSource === "string"
        ? parseInt(source.dataSource, 10)
        : source.dataSource;
      return typeof id === "number" && Number.isFinite(id);
    });
  const widgetDataSourceState = resolveWidgetDataSourceState({
    hasDataSourceId: Boolean(normalizedDataSourceId),
    hasResolvedDataSource: Boolean(dataSource),
    lookupStatus: canvasDataSourceLookupStatus,
  });
  const isTableLikeChart = chartType === "table" || chartType === "eventTable";
  const composedFetchReady = composedChart && composedSourcesReady;
  const sourceRecord = (source: { dataSource?: string | number }) => {
    const id = typeof source.dataSource === "string"
      ? parseInt(source.dataSource, 10)
      : source.dataSource;
    if (typeof id !== "number" || !Number.isFinite(id)) return undefined;
    return dataSources.find((item) => item.id === id);
  };
  const composedAllDenied = composedChart
    && querySources.length === 2
    && querySources.every((source) => sourceRecord(source)?.hasAuth === false);
  const composedFieldSchemas = useMemo((): [
    ResponseFieldDefinition[] | undefined,
    ResponseFieldDefinition[] | undefined,
  ] | undefined => {
    if (!composedChart || querySources.length !== 2) return undefined;
    return [
      sourceRecord(querySources[0])?.field_schema,
      sourceRecord(querySources[1])?.field_schema,
    ];
  }, [composedChart, dataSources, querySources]);
  const namespaceForSource = (source: { dataSource?: string | number }) => {
    const record = sourceRecord(source);
    const usesNamespace = Array.isArray(record?.namespaces) && record.namespaces.length > 0;
    if (!usesNamespace) return undefined;
    if (builtinNamespaceId !== undefined) return builtinNamespaceId;
    return record?.namespaces?.[0];
  };
  const widgetUsesNamespace = useMemo(
    () => composedChart
      ? querySources.some((source) => namespaceForSource(source) !== undefined)
      : Array.isArray(dataSource?.namespaces) && dataSource.namespaces.length > 0,
    [composedChart, dataSource?.namespaces, querySources, dataSources, builtinNamespaceId],
  );
  const effectiveNamespaceId = useMemo(() => {
    if (builtinNamespaceId !== undefined) {
      return builtinNamespaceId;
    }

    return dataSource?.namespaces?.[0];
  }, [builtinNamespaceId, dataSource?.namespaces]);
  const runtimeParams = useMemo(
    () => optionState.status === "success"
      ? resolveComponentSwitchRuntime(
        chartType,
        componentSwitchParam,
        optionState.options,
        runtimeParamValue,
      ).params
      : {},
    [
      chartType,
      componentSwitchParam,
      optionState.status,
      optionState.options,
      runtimeParamValue,
    ],
  );
  const componentSwitchRequestGate = useMemo(
    () =>
      resolveComponentSwitchRequestGate({
        hasComponentSwitchParam: Boolean(componentSwitchParam),
        optionStatus: optionState.status,
        runtimeParams,
      }),
    [componentSwitchParam, optionState.status, runtimeParams],
  );
  const switchOptionsLoadError =
    optionState.status === "error" ? optionState.errorMessage : undefined;
  const isEmptyComponentSwitch =
    componentSwitchRequestGate === "blocked" && !switchOptionsLoadError;
  const requestEnabled = composedChart
    ? composedSourcesReady && !composedAllDenied
    : (
      Boolean(normalizedDataSourceId) &&
      Boolean(dataSource) &&
      dataSource?.hasAuth !== false &&
      (!widgetUsesNamespace || effectiveNamespaceId !== undefined) &&
      componentSwitchRequestGate === "ready"
    );
  const requestExtraParams = useMemo(
    () =>
      buildWidgetExtraParams({
        namespaceId: widgetUsesNamespace ? effectiveNamespaceId : undefined,
        isTableLikeChart,
        tableQueryParams,
        runtimeParams,
        dataSourceParams: dataSource?.params,
      }),
    [
      effectiveNamespaceId,
      isTableLikeChart,
      runtimeParams,
      tableQueryParams,
      dataSource?.params,
      widgetUsesNamespace,
    ],
  );
  const dateRangeResolutionInputKey = useMemo(
    () => JSON.stringify({
      dataSource: normalizedDataSourceId,
      dataSourceParams: config?.dataSourceParams ?? dataSource?.params,
      requestExtraParams,
      unifiedFilterValues,
      filterBindings: config?.filterBindings,
      filterDefinitions,
      compare: config?.compare,
    }),
    [
      normalizedDataSourceId,
      config?.dataSourceParams,
      dataSource?.params,
      requestExtraParams,
      unifiedFilterValues,
      config?.filterBindings,
      filterDefinitions,
      config?.compare,
    ],
  );
  const dateRangeResolutionContext = useMemo(
    () => ({
      referenceNow: Date.now(),
      timezone: getDateRangeTimezone(),
    }),
    [
      dateRangeResolutionInputKey,
      reloadVersion,
      filterSearchVersion,
      namespaceSearchVersion,
      tableQueryKey,
    ],
  );

  const usesDataVariables = useMemo(() => collectVariableIds(config).length > 0, [config]);
  const variableColumns = usesDataVariables && variableRuntime?.ready
    ? variableRuntime.columns
    : undefined;
  const variableBlockReason = useMemo(
    () => widgetDataVariableBlockReason({
      config,
      dataSource,
      extraParams: requestExtraParams,
      dataVariableColumns: variableColumns,
      unifiedFilterValues,
      filterBindings: config?.filterBindings,
      filterDefinitions,
      resolutionContext: dateRangeResolutionContext,
      chartType,
      t,
    }),
    [
      config,
      dataSource,
      requestExtraParams,
      variableColumns,
      unifiedFilterValues,
      filterDefinitions,
      dateRangeResolutionContext,
      chartType,
      t,
    ],
  );
  const variableBlockMessage = variableBlockReason
    ? t(columnBlockReasonKey(variableBlockReason))
    : t("dashboard.noData");
  const requestParams = useMemo(() => {
    if (!requestEnabled) {
      return null;
    }
    if (usesDataVariables && !variableRuntime?.ready) {
      return null;
    }

    return buildWidgetRequestParams({
      config,
      dataSource,
      extraParams: requestExtraParams,
      unifiedFilterValues,
      filterBindings: config?.filterBindings,
      filterDefinitions,
      resolutionContext: dateRangeResolutionContext,
      chartType,
      dataVariableColumns: usesDataVariables ? variableColumns : undefined,
      t,
    });
  }, [
    requestEnabled,
    config,
    dataSource,
    requestExtraParams,
    unifiedFilterValues,
    filterDefinitions,
    dateRangeResolutionContext,
    chartType,
    t,
    usesDataVariables,
    variableRuntime,
    variableColumns,
  ]);

  const requestSignatureParams = useMemo(() => {
    if (!requestEnabled) {
      return null;
    }

    if (usesDataVariables && !variableRuntime?.ready) {
      return null;
    }

    return buildWidgetRequestSignatureParams({
      config,
      dataSource,
      extraParams: requestExtraParams,
      unifiedFilterValues,
      filterBindings: config?.filterBindings,
      filterDefinitions,
      resolutionContext: dateRangeResolutionContext,
      chartType,
      dataVariableColumns: usesDataVariables ? variableColumns : undefined,
      t,
    });
  }, [
    requestEnabled,
    config,
    dataSource,
    requestExtraParams,
    unifiedFilterValues,
    filterDefinitions,
    dateRangeResolutionContext,
    chartType,
    t,
    usesDataVariables,
    variableRuntime,
    variableColumns,
  ]);

  const singleRequestSignature = useMemo(() => {
    if (isSceneWidget || !normalizedDataSourceId || !requestSignatureParams) {
      return null;
    }

    return JSON.stringify({
      dataSourceId: normalizedDataSourceId,
      compare: Boolean(config?.compare),
      requestParams: requestSignatureParams,
    });
  }, [
    config?.compare,
    isSceneWidget,
    normalizedDataSourceId,
    requestSignatureParams,
  ]);
  const composedSlotPlan = useMemo(() => {
    if (!composedChart || querySources.length !== 2) return null;
    return ([0, 1] as const).map((slot) => {
      const source = querySources[slot];
      const record = sourceRecord(source);
      const expectsSwitch = Boolean(readSourceSwitchParam(
        source.chartType,
        record?.params,
        source.dataSourceParams,
      ));
      const report = slotSwitches[slot];
      const gate = expectsSwitch ? report.gate : "ready" as const;
      return {
        source,
        denied: record?.hasAuth === false,
        gate,
        runtimeParams: expectsSwitch && gate === "ready" ? report.runtimeParams : {},
      };
    });
  }, [composedChart, dataSources, querySources, slotSwitches]);
  const composedRequestSignature = useMemo(() => {
    if (!composedChart || !composedSourcesReady || !composedSlotPlan) return null;
    if (!isCanvasDataSourceLookupDecided(canvasDataSourceLookupStatus)) return null;
    if (composedSlotPlan.every((slot) => slot.denied)) return null;
    if (composedSlotPlan.every((slot) => slot.denied || slot.gate === "pending")) return null;
    const parts = composedSlotPlan.map((slot) => {
      if (slot.denied) return { skip: "denied" as const };
      if (slot.gate !== "ready") return { skip: slot.gate };
      const dataSourceId = typeof slot.source.dataSource === "string"
        ? parseInt(slot.source.dataSource, 10)
        : slot.source.dataSource;
      const requestParams = buildWidgetRequestSignatureParams({
        config: {
          chartType: slot.source.chartType,
          dataSource: slot.source.dataSource,
          dataSourceParams: slot.source.dataSourceParams,
          filterBindings: slot.source.filterBindings,
        },
        extraParams: buildWidgetExtraParams({
          namespaceId: namespaceForSource(slot.source),
          isTableLikeChart: false,
          tableQueryParams: {},
          runtimeParams: slot.runtimeParams,
          dataSourceParams: slot.source.dataSourceParams,
        }),
        unifiedFilterValues,
        filterBindings: slot.source.filterBindings,
        filterDefinitions,
        resolutionContext: dateRangeResolutionContext,
        chartType: slot.source.chartType,
        dataVariableColumns: usesDataVariables ? variableColumns : undefined,
        t,
      });
      if (requestParams == null) return null;
      return { dataSourceId, requestParams };
    });
    if (parts.some((part) => part == null)) return null;
    return JSON.stringify(parts);
  }, [
    canvasDataSourceLookupStatus,
    composedChart,
    composedSlotPlan,
    composedSourcesReady,
    dateRangeResolutionContext,
    filterDefinitions,
    dataSources,
    builtinNamespaceId,
    t,
    unifiedFilterValues,
    usesDataVariables,
    variableColumns,
  ]);
  const requestSignature = composedChart ? composedRequestSignature : singleRequestSignature;

  const hasEnabledFilterBindings = useMemo(() => {
    const groups = composedChart
      ? querySources.map((source) => source.filterBindings)
      : [config?.filterBindings];
    return groups.some((bindings) => (
      Boolean(bindings && Object.values(bindings).some((enabled) => enabled))
    ));
  }, [composedChart, config?.filterBindings, querySources]);

  const requestVersionKey = useMemo(
    () =>
      buildWidgetRequestVersionKey({
        reloadVersion,
        filterSearchVersion,
        namespaceSearchVersion,
        hasEnabledFilterBindings,
        widgetUsesNamespace,
      }),
    [
      filterSearchVersion,
      hasEnabledFilterBindings,
      namespaceSearchVersion,
      reloadVersion,
      widgetUsesNamespace,
    ],
  );

  const requestKey = useMemo(() => {
    if (!requestSignature) {
      return null;
    }

    return buildWidgetRequestCacheKey({
      scopeId: dashboardId,
      requestVersionKey,
      requestSignature,
    });
  }, [dashboardId, requestSignature, requestVersionKey]);

  const emitWidgetRenderStatus = useCallback(
    (next: Omit<DashboardWidgetRenderResult, 'widgetId'>) => {
      // 请求上下文已变化但新请求还没落数时，旧数据不能上报 terminal 状态。
      if (
        next.status !== 'loading'
        && requestKey
        && settledRequestKeyRef.current !== requestKey
      ) {
        onRenderStatus?.({ widgetId, status: 'loading' });
        return;
      }
      const result: DashboardWidgetRenderResult = { widgetId, ...next };
      if (result.status !== 'loading') {
        lastTerminalStatusRef.current = result;
        lastTerminalStatusKeyRef.current = requestKey;
      }
      onRenderStatus?.(result);
    },
    [onRenderStatus, requestKey, widgetId],
  );

  const handleTableQueryChange = useCallback((params: Record<string, any>) => {
    setTableQueryParams((prev) => {
      const next = params || {};
      return areTableQueryParamsEquivalent(prev, next, dataSource?.params)
        ? prev
        : next;
    });
  }, [dataSource?.params]);

  const validateChartData = useCallback(
    (data: unknown, type?: string) => {
      const localizeStructureMessage = (
        result: { isValid: boolean; message?: string },
      ) => {
        const missingField = readChartFieldMissing(result.message);
        if (!result.isValid && missingField) {
          return {
            ...result,
            message: t(
              "dashboard.chartFieldMissing",
              "字段 {field} 不在当前结果中",
              { field: missingField },
            ),
          };
        }
        if (!result.isValid && result.message?.startsWith("dashboard.")) {
          return { ...result, message: t(result.message) };
        }
        return result;
      };
      const errorMessage = t("dashboard.dataFormatMismatch");
      if (type === "topologyMap") {
        return validateTopologyMapWidgetData(data, errorMessage);
      }
      if (type === "cardList") {
        return localizeStructureMessage(validateCardListPayload(data, {
          titleField: config?.cardList?.titleField || "",
        }));
      }

      const isDataEmpty = () =>
        !data || (Array.isArray(data) && data.length === 0);

      if (isDataEmpty()) {
        return { isValid: true };
      }

      switch (type) {
        case "pie":
          return localizeStructureMessage(ChartDataTransformer.validatePieData(data, errorMessage, {
            dimensionField: config?.dimensionField,
            valueField: config?.valueField,
            pieScalarFields: config?.pieScalarFields,
          }));
        case "line":
        case "bar":
          return localizeStructureMessage(
            ChartDataTransformer.validateLineBarData(
              data,
              errorMessage,
              toLineBarFieldMapping(config, dataSource?.field_schema),
            ),
          );
        case "topN":
          return localizeStructureMessage(validateTopNData(data, config, errorMessage));
        case "single":
        case "gauge":
          return localizeStructureMessage(validateSingleOrGaugeData(data, type, config));
        case "eventTable":
          return localizeStructureMessage(validateEventTableData(data));
        case "eventTimeline":
          return localizeStructureMessage(validateEventTimelineData(data, config));
        case "radar":
          return localizeStructureMessage(validateRadarData(data, config));
        case "multiValue":
          const result = validateMultiValueData(data, errorMessage, {
            labelField: config?.multiValueLabelField,
            valueField: config?.multiValueValueField,
          });
          return { isValid: result.isValid, message: result.errorMessage };
        case "table":
          return { isValid: true };
        default:
          return { isValid: true };
      }
    },
    [config, dataSource, t],
  );

  // 字段映射不改变请求。已取到的 rawData 要按当前配置重校验，
  // 否则预览改完分类/数值/系列后会停在上一次的「数据格式不匹配」。
  useEffect(() => {
    if (!requestEnabled || isSceneWidget) {
      return;
    }
    if (rawData === null || rawData === undefined) {
      return;
    }
    const next = validateChartData(rawData, chartType);
    setDataValidation((previous) => {
      if (
        previous
        && previous.isValid === next.isValid
        && previous.message === next.message
        && previous.errorCode === undefined
      ) {
        return previous;
      }
      return next;
    });
  }, [chartType, isSceneWidget, rawData, requestEnabled, validateChartData]);

  const fetchDataRef = useRef<
    (key: string, cause: CanvasRuntimeRefreshCause) => Promise<void>
      >(undefined!);
  fetchDataRef.current = async (requestKey: string, cause: CanvasRuntimeRefreshCause) => {
    if (!normalizedDataSourceId && !composedFetchReady) {
      return;
    }

    const silent = isSilentCanvasRuntimeRefresh(cause);
    const gate = beginOwnerRequest({
      silent,
      latestGeneration: fetchIdRef.current,
      inflightCount: inflightCountRef.current,
    });
    if (!isStartedOwnerRequest(gate)) {
      return;
    }
    const currentFetchId = gate.generation;
    fetchIdRef.current = currentFetchId;
    const fetchTicket = sampleTicketRef.current;
    inflightCountRef.current += 1;
    runtimeScheduler?.cancelQueuedForOwner(widgetId);
    const directController = runtimeScheduler ? null : new AbortController();
    if (directController) {
      localAbortControllersRef.current.add(directController);
    }
    const hasSuccessfulPayload =
      rawDataRef.current !== null && rawDataRef.current !== undefined;
    const causePriority = isSilentCanvasRuntimeRefresh(cause)
      ? 2
      : cause === "initial"
        ? 1
        : 0;
    const scheduledSourceData = (id: number, params?: unknown) => {
      if (
        !mountedRef.current
        || currentFetchId !== fetchIdRef.current
        || !runtimeActiveRef.current
      ) {
        return Promise.reject(new RuntimeRequestCancelledError());
      }
      if (!runtimeScheduler) {
        return getRuntimeSourceDataByApiId(id, params, directController?.signal);
      }
      const consumerId = `${widgetId}:${currentFetchId}:${++physicalConsumerSequenceRef.current}`;
      ownedConsumerIdsRef.current.push(consumerId);
      return runtimeScheduler.schedule({
        consumerId,
        ownerId: widgetId,
        physicalKey: `${requestKey}:source:${id}:${JSON.stringify(params ?? {})}`,
        priority: { ...runtimePriority, cause: causePriority },
        start: (signal) => getRuntimeSourceDataByApiId(id, params, signal),
      }).finally(() => {
        forgetOwnedConsumer(ownedConsumerIdsRef.current, consumerId);
      });
    };

    let cancelled = false;
    try {
      if (shouldShowWidgetRuntimeLoading(cause)) {
        if (isTableLikeChart) {
          setTableLoading(true);
        } else {
          setLoading(true);
        }
        setDataValidation(null);
      }

      if (composedChart && composedSlotPlan) {
        const runnable = composedSlotPlan.filter((slot) => !slot.denied && slot.gate === "ready");
        const signed = runnable.map((slot) => {
          const dataSourceId = typeof slot.source.dataSource === "string"
            ? parseInt(slot.source.dataSource, 10)
            : slot.source.dataSource;
          const requestParams = buildWidgetRequestSignatureParams({
            config: {
              chartType: slot.source.chartType,
              dataSource: slot.source.dataSource,
              dataSourceParams: slot.source.dataSourceParams,
              filterBindings: slot.source.filterBindings,
            },
            extraParams: buildWidgetExtraParams({
              namespaceId: namespaceForSource(slot.source),
              isTableLikeChart: false,
              tableQueryParams: {},
              runtimeParams: slot.runtimeParams,
              dataSourceParams: slot.source.dataSourceParams,
            }),
            unifiedFilterValues,
            filterBindings: slot.source.filterBindings,
            filterDefinitions,
            resolutionContext: dateRangeResolutionContext,
            chartType: slot.source.chartType,
            dataVariableColumns: usesDataVariables ? variableColumns : undefined,
            t,
          });
          return {
            source: slot.source,
            requestSignature: JSON.stringify({ dataSourceId, requestParams }),
          };
        });
        const loaded = await loadGroupedQuerySources(signed, async (source) => {
          const plan = composedSlotPlan.find((slot) => slot.source.slot === source.slot);
          const dataSourceId = typeof source.dataSource === "string"
            ? parseInt(source.dataSource, 10)
            : source.dataSource;
          if (typeof dataSourceId !== "number" || !Number.isFinite(dataSourceId)) {
            throw new Error("missing data source");
          }
          const sourceConfig = {
            chartType: source.chartType,
            dataSource: source.dataSource,
            dataSourceParams: source.dataSourceParams,
            filterBindings: source.filterBindings,
          };
          const result = await fetchCompareData({
            dataSourceId,
            getSourceDataByApiId: scheduledSourceData,
            config: sourceConfig,
            extraParams: buildWidgetExtraParams({
              namespaceId: namespaceForSource(source),
              isTableLikeChart: false,
              tableQueryParams: {},
              runtimeParams: plan?.runtimeParams ?? {},
              dataSourceParams: source.dataSourceParams,
            }),
            unifiedFilterValues,
            filterBindings: source.filterBindings,
            filterDefinitions,
            resolutionContext: dateRangeResolutionContext,
            chartType: source.chartType,
            dataVariableColumns: usesDataVariables ? variableColumns : undefined,
          });
          return result.currentData;
        }, (error) => (
          error instanceof RuntimeRequestCancelledError || isTransportCanceled(error)
        ));
        if (!mountedRef.current || currentFetchId !== fetchIdRef.current) return;
        const payloads = composedSlotPlan.map((slot) => {
          if (slot.denied) return { failed: true as const };
          if (slot.gate !== "ready") return { rows: [], failed: false as const };
          const result = loaded.bySlot.get(slot.source.slot);
          if (!result || result.failed) return { failed: true as const };
          return { rows: result.data, failed: false as const };
        });
        setRawData({ payloads });
        setBaselineData(null);
        const status = composedRenderStatus(widgetId, [
          ...loaded.groups,
          ...composedSlotPlan.filter((slot) => slot.denied).map(() => ({
            settled: true,
            failed: true,
            hasData: false,
          })),
          ...composedSlotPlan.filter((slot) => !slot.denied && slot.gate === "blocked").map(() => ({
            settled: true,
            failed: false,
            hasData: false,
          })),
        ]);
        setDataValidation(status.status === "failed"
          ? { isValid: false, message: t("dashboard.dataFetchFailed") }
          : { isValid: true });
        return;
      }

      const data = await fetchCompareData({
        dataSourceId: normalizedDataSourceId,
        getSourceDataByApiId: scheduledSourceData,
        config,
        dataSource,
        extraParams: requestExtraParams,
        unifiedFilterValues,
        filterBindings: config?.filterBindings,
        filterDefinitions,
        resolutionContext: dateRangeResolutionContext,
        chartType,
        dataVariableColumns: usesDataVariables ? variableColumns : undefined,
      });

      // Discard stale response if a newer fetch has started
      if (!mountedRef.current || currentFetchId !== fetchIdRef.current) return;

      setRawData(data.currentData);
      setBaselineData(data.baselineData);

      if (data.warnings?.length) {
        message.warning(data.warnings.join("\n"));
      }

      const validation = validateChartData(data.currentData, chartType);
      setDataValidation(validation);
    } catch (err) {
      if (err instanceof RuntimeRequestCancelledError || isTransportCanceled(err)) {
        cancelled = true;
        if (currentFetchId === fetchIdRef.current) {
          previousRequestRef.current = {
            ...previousRequestRef.current,
            hasRequested: false,
          };
        }
        return;
      }
      if (!mountedRef.current || currentFetchId !== fetchIdRef.current) return;
      console.error("获取数据失败:", err);
      if (
        !shouldKeepWidgetRuntimeDataOnError({
          cause,
          hasSuccessfulPayload,
        })
      ) {
        setRawData(null);
        setBaselineData(null);
        const errorMessage = getRequestErrorMessage(
          err,
          t("dashboard.dataFetchFailed"),
        );
        const errorCode = classifyWidgetQueryError(err);
        setDataValidation({
          isValid: false,
          message: errorMessage,
          ...(errorCode ? { errorCode } : {}),
        });
      }
    } finally {
      if (directController) {
        localAbortControllersRef.current.delete(directController);
      }
      inflightCountRef.current = finishOwnerRequest({
        inflightCount: inflightCountRef.current,
      }).inflightCount;
      if (!mountedRef.current || currentFetchId !== fetchIdRef.current) return;
      if (!cancelled) {
        rawDataTicketRef.current = fetchTicket;
        hasSettledRequestRef.current = true;
        settledRequestKeyRef.current = requestKey;
        setHasSettledRequest(true);
      }
      if (isTableLikeChart) {
        setTableLoading(false);
        // loading 初始就是 true，表格分支若只清 tableLoading，onRawData 会一直被挡住。
        setLoading(false);
      } else {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    if (runtimeActive) {
      runtimeScheduler?.updateOwnerPriority(widgetId, runtimePriority);
      return;
    }
    runtimeScheduler?.cancelQueuedForOwner(widgetId);
  }, [runtimeActive, runtimePriority, runtimeScheduler, widgetId]);

  useEffect(() => {
    if (seenDashboardIdRef.current === dashboardId) return;
    seenDashboardIdRef.current = dashboardId;
    fetchIdRef.current += 1;
    const consumerIds = ownedConsumerIdsRef.current.splice(0);
    consumerIds.forEach((consumerId) => {
      runtimeSchedulerRef.current?.releaseConsumer(consumerId);
    });
    localAbortControllersRef.current.forEach((controller) => controller.abort());
    localAbortControllersRef.current.clear();
  }, [dashboardId]);

  useEffect(() => {
    const lifecycle = ++lifecycleRef.current;
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      const consumerIds = ownedConsumerIdsRef.current.splice(0);
      const controllers = Array.from(localAbortControllersRef.current);
      localAbortControllersRef.current.clear();
      queueMicrotask(() => {
        // StrictMode 会先卸载再挂上同一实例。这次取数不会重发，controller 必须放回，
        // 真正卸载才能 abort。调度器上的消费者同样放回，重放期间不 release。
        if (lifecycleRef.current !== lifecycle) {
          consumerIds.forEach((consumerId) => {
            if (!ownedConsumerIdsRef.current.includes(consumerId)) {
              ownedConsumerIdsRef.current.push(consumerId);
            }
          });
          controllers.forEach((controller) => {
            if (!controller.signal.aborted) {
              localAbortControllersRef.current.add(controller);
            }
          });
          return;
        }
        const scheduler = runtimeSchedulerRef.current;
        consumerIds.forEach((consumerId) => scheduler?.releaseConsumer(consumerId));
        scheduler?.cancelQueuedForOwner(widgetId);
        controllers.forEach((controller) => controller.abort());
      });
    };
  }, [widgetId]);

  useEffect(() => {
    if (isSceneWidget) {
      setRawData(null);
      setBaselineData(null);
      setLoading(false);
      setTableLoading(false);
      setDataValidation(null);
      return;
    }

    if (composedAllDenied) {
      setRawData(null);
      setBaselineData(null);
      setLoading(false);
      setTableLoading(false);
      setDataValidation((previous) => {
        const next = {
          isValid: false as const,
          message: t("common.noAuth"),
          errorCode: "widget_data_forbidden" as const,
        };
        return previous?.isValid === next.isValid
          && previous.message === next.message
          && previous.errorCode === next.errorCode
          ? previous
          : next;
      });
      return;
    }

    if (!normalizedDataSourceId && !composedFetchReady) {
      setRawData(null);
      setLoading(false);
      setTableLoading(false);
      setDataValidation(null);
      return;
    }

    if (!dataSource && !composedFetchReady) {
      setRawData(null);
      setLoading(widgetDataSourceState === "loading");
      setTableLoading(false);
      if (widgetDataSourceState === "loading") {
        setDataValidation(null);
      } else {
        setDataValidation((previous) => {
          const next = {
            isValid: false as const,
            message: t("dashboard.dataFetchFailed"),
            errorCode: "datasource_missing" as const,
          };
          return previous?.isValid === next.isValid
            && previous.message === next.message
            && previous.errorCode === next.errorCode
            ? previous
            : next;
        });
      }
      return;
    }

    if (dataSource?.hasAuth === false) {
      setRawData(null);
      setLoading(false);
      setTableLoading(false);
      setDataValidation((previous) => {
        const next = {
          isValid: false as const,
          message: t("common.noAuth"),
          errorCode: "widget_data_forbidden" as const,
        };
        return previous?.isValid === next.isValid
          && previous.message === next.message
          && previous.errorCode === next.errorCode
          ? previous
          : next;
      });
      return;
    }

    if (componentSwitchRequestGate === "blocked") {
      setRawData(null);
      setBaselineData(null);
      setLoading(false);
      setTableLoading(false);
      hasSettledRequestRef.current = true;
      setHasSettledRequest(true);
      const optionsLoadErrorMessage = localizeOptionLoadError(
        optionState.status === "error" ? optionState.errorMessage : undefined,
        t,
      );
      if (optionsLoadErrorMessage) {
        setDataValidation((previous) => {
          if (
            previous
            && previous.isValid === false
            && previous.message === optionsLoadErrorMessage
            && previous.errorCode === undefined
          ) {
            return previous;
          }
          return { isValid: false, message: optionsLoadErrorMessage };
        });
        return;
      }
      setDataValidation((previous) => (
        previous?.isValid === true && previous.message === undefined
          ? previous
          : { isValid: true }
      ));
    }
  }, [
    isSceneWidget,
    normalizedDataSourceId,
    composedFetchReady,
    composedAllDenied,
    dataSource,
    dataSource?.hasAuth,
    widgetDataSourceState,
    componentSwitchRequestGate,
    optionState.status,
    optionState.status === "error" ? optionState.errorMessage : undefined,
    t,
  ]);

  const previousRequestRef = useRef(
    createWidgetRequestHistory({
      requestEnabled: false,
      requestSignature: null,
      hasRequestParams: false,
      hasRequestKey: false,
      filterSearchVersion,
      namespaceSearchVersion,
      reloadVersion,
      tableQueryKey,
      hasEnabledFilterBindings: false,
      widgetUsesNamespace: false,
      isTableLikeChart: false,
    }),
  );

  useEffect(() => {
    if (!runtimeActive) {
      return;
    }
    const current = {
      requestEnabled,
      requestSignature,
      hasRequestParams: Boolean(requestParams),
      hasRequestKey: Boolean(requestKey),
      filterSearchVersion,
      namespaceSearchVersion,
      reloadVersion,
      tableQueryKey,
      hasEnabledFilterBindings,
      widgetUsesNamespace,
      isTableLikeChart,
    };
    const history = previousRequestRef.current;
    const decision = decideWidgetRequest({
      history,
      current,
    });
    previousRequestRef.current = decision.nextHistory;

    if (!decision.shouldFetch || !requestKey) {
      return;
    }

    const cause = resolveWidgetFetchCause({
      hasRequested: history.hasRequested,
      filterSearchChanged:
        history.filterSearchVersion !== current.filterSearchVersion &&
        current.hasEnabledFilterBindings,
      namespaceSearchChanged:
        history.namespaceSearchVersion !== current.namespaceSearchVersion &&
        current.widgetUsesNamespace,
      signatureChanged: history.signature !== current.requestSignature,
      reloadVersionChanged: history.reloadVersion !== current.reloadVersion,
      tableQueryChanged: history.tableQueryKey !== current.tableQueryKey,
      reloadCause: refreshCause,
    });
    fetchDataRef.current(requestKey, cause);
  }, [
    requestEnabled,
    requestKey,
    requestSignature,
    requestParams,
    filterSearchVersion,
    namespaceSearchVersion,
    reloadVersion,
    refreshCause,
    tableQueryKey,
    chartType,
    isTableLikeChart,
    hasEnabledFilterBindings,
    widgetUsesNamespace,
    runtimeActive,
  ]);

  const renderError = (message: string) => (
    <WidgetErrorState message={message} />
  );
  const handleRendererReady = useCallback(
    (hasData?: boolean) => {
      onReady?.(hasData);
      if (isTableLikeChart ? tableLoading : loading) {
        emitWidgetRenderStatus({ status: "loading" });
        return;
      }
      if (requestEnabled && !hasSettledRequest) {
        emitWidgetRenderStatus({ status: "loading" });
        return;
      }
      if (!hasData && hasRenderableChartData(chartType, rawData, config)) {
        emitWidgetRenderStatus({ status: "loading" });
        return;
      }
      emitWidgetRenderStatus({
        status: hasData ? "ready" : "empty",
      });
    },
    [
      hasSettledRequest,
      chartType,
      config,
      emitWidgetRenderStatus,
      isTableLikeChart,
      loading,
      onReady,
      rawData,
      requestEnabled,
      tableLoading,
    ],
  );
  const handleRendererError = useCallback(
    (message: string) => {
      emitWidgetRenderStatus({ status: "failed", error: message });
    },
    [emitWidgetRenderStatus],
  );
  const hasRawPayload = rawData !== null && rawData !== undefined;
  const hasActiveRuntimeControl =
    hasActiveWidgetRuntimeParams(chartType, runtimeParams);
  const variablePending = usesDataVariables && Boolean(variableRuntime) && !variableRuntime?.ready;
  const variableBlocked = usesDataVariables && requestEnabled && !variablePending && requestParams === null;
  useEffect(() => {
    if (variablePending || !variableBlocked) return;
    setLoading(false);
    setTableLoading(false);
  }, [variableBlocked, variablePending]);
  const isWaitingForInitialData = variablePending || (!variableBlocked && shouldWaitForInitialWidgetData({
    isSceneWidget,
    isTableLikeChart,
    hasDataSourceId: Boolean(normalizedDataSourceId) || composedFetchReady,
    hasResolvedDataSource: Boolean(dataSource) || composedFetchReady,
    dataSourceLookupLoading: widgetDataSourceState === "loading",
    hasRawPayload,
    hasDataValidation: Boolean(dataValidation),
    requestEnabled,
    hasRequested: previousRequestRef.current.hasRequested,
  }));
  const isWaitingForSwitchOptions = componentSwitchRequestGate === "pending";
  const isInitialNonTableLoading =
    shouldShowInitialWidgetLoading({
      loading,
      isTableLikeChart,
      hasRawPayload,
      hasSettledRequest,
    });

  useEffect(() => {
    if (variableBlocked) {
      emitWidgetRenderStatus(variableBlockReason === "request"
        ? { status: "failed", error: variableBlockMessage }
        : { status: "empty", error: variableBlockMessage });
      return;
    }
    if (
      isInitialNonTableLoading
      || isWaitingForInitialData
      || isWaitingForSwitchOptions
      || (isTableLikeChart && tableLoading)
    ) {
      emitWidgetRenderStatus({ status: "loading" });
      return;
    }

    if (isEmptyComponentSwitch) {
      emitWidgetRenderStatus({ status: "empty" });
      return;
    }

    if (dataValidation && !dataValidation.isValid && !hasActiveRuntimeControl) {
      emitWidgetRenderStatus({
        status: "failed",
        error:
          dataValidation.message || t("dashboard.dataCannotRenderAsChart"),
        ...(dataValidation.errorCode
          ? { errorCode: dataValidation.errorCode }
          : {}),
      });
    }
  }, [
    dataValidation,
    hasActiveRuntimeControl,
    emitWidgetRenderStatus,
    isEmptyComponentSwitch,
    isInitialNonTableLoading,
    isTableLikeChart,
    isWaitingForInitialData,
    isWaitingForSwitchOptions,
    variableBlocked,
    variableBlockMessage,
    variableBlockReason,
    t,
    tableLoading,
  ]);

  useEffect(() => {
    if (previousReadinessProbeRef.current === readinessProbeVersion) {
      return;
    }
    previousReadinessProbeRef.current = readinessProbeVersion;

    const isCurrentlyLoading = isTableLikeChart ? tableLoading : loading;
    const settledForCurrentRequest = !requestKey || settledRequestKeyRef.current === requestKey;
    const lastTerminal = lastTerminalStatusRef.current;
    const lastTerminalMatchesRequest = lastTerminalStatusKeyRef.current === requestKey;
    if (
      settledForCurrentRequest
      && lastTerminal
      && lastTerminalMatchesRequest
      && !isCurrentlyLoading
      && !isInitialNonTableLoading
      && !isWaitingForInitialData
      && !isWaitingForSwitchOptions
    ) {
      emitWidgetRenderStatus({
        status: lastTerminal.status,
        ...(lastTerminal.error ? { error: lastTerminal.error } : {}),
        ...(lastTerminal.errorCode ? { errorCode: lastTerminal.errorCode } : {}),
      });
      return;
    }

    emitWidgetRenderStatus({ status: "loading" });
  }, [
    emitWidgetRenderStatus,
    isInitialNonTableLoading,
    isTableLikeChart,
    isWaitingForInitialData,
    isWaitingForSwitchOptions,
    loading,
    readinessProbeVersion,
    requestKey,
    tableLoading,
  ]);

  const csvExportRegistry = useWidgetCsvExportRegistry();
  useEffect(() => {
    csvExportRegistry?.publishWidgetRawData(widgetId, rawData);
    return () => {
      csvExportRegistry?.publishWidgetRawData(widgetId, undefined);
    };
  }, [csvExportRegistry, rawData, widgetId]);

  useRegisterWidgetCsvExport(widgetId, surface, chartType, () => ({
    chartType,
    rawData,
    config,
    dataSource,
    tableQueryParams,
    requestParams,
    loading: isTableLikeChart ? tableLoading : loading,
    dataSourceId: typeof normalizedDataSourceId === "number" && Number.isFinite(normalizedDataSourceId)
      ? normalizedDataSourceId
      : undefined,
    sourceSchemas: composedFieldSchemas,
    fetchSourceData: async (params) => {
      if (typeof normalizedDataSourceId !== "number" || !Number.isFinite(normalizedDataSourceId)) {
        return null;
      }
      const result = await getRuntimeSourceDataByApiId(normalizedDataSourceId, params);
      return result.data;
    },
  }));

  let body: React.ReactNode;
  if (isSceneWidget) {
    body = (
      <div
        style={{
          position: "relative",
          height: "100%",
        }}
      >
        <WidgetRenderer
          chartType={chartType}
          rawData={null}
          loading={false}
          config={config}
          refreshKey={reloadVersion}
          refreshCause={refreshCause}
          screenRenderContext={screenRenderContext}
          onReady={handleRendererReady}
          onError={handleRendererError}
          layoutEditable={layoutEditable}
          onTopologyLayoutChange={onTopologyLayoutChange}
          runtimeOwnerId={widgetId}
          runtimeActive={runtimeActive}
          runtimePriority={runtimePriority}
          surface={surface}
          scenePermissionDenied={scenePermissionDenied}
          onRawData={(data) => {
            onRawData?.(data, sampleTicketRef.current);
          }}
          unifiedFilterValues={unifiedFilterValues}
          filterDefinitions={filterDefinitions}
          fallback={renderError(
            `${t("dashboard.unknownComponentType")}: ${chartType}`,
          )}
        />
      </div>
    );
  } else if (variableBlocked) {
    body = (
      <WidgetState
        kind={variableBlockReason === "request" ? "error" : "empty"}
        description={variableBlockMessage}
      />
    );
  } else if (isInitialNonTableLoading || isWaitingForInitialData || isWaitingForSwitchOptions) {
    body = (
      <div className="h-full flex items-center justify-center">
        <Spin spinning />
      </div>
    );
  } else if (widgetDataSourceState === "data-source-load-error") {
    body = renderError(t("dashboard.dataSourceLoadFailed"));
  } else if (widgetDataSourceState === "data-source-not-found") {
    body = renderError(t("dashboard.dataSourceNotFound"));
  } else if (isEmptyComponentSwitch) {
    body = <WidgetState kind="empty" description={t("dashboard.noData")} />;
  } else if (
    dataValidation &&
    !dataValidation.isValid &&
    !hasActiveRuntimeControl
  ) {
    body = renderError(
      dataValidation.message || t("dashboard.dataCannotRenderAsChart"),
    );
  } else {
    body = (
      <div
        style={{
          position: "relative",
          height: "100%",
        }}
      >
        <WidgetRenderer
          chartType={chartType}
          rawData={rawData}
          baselineData={baselineData}
          loading={isTableLikeChart ? tableLoading : loading}
          config={config}
          refreshKey={reloadVersion}
          refreshCause={refreshCause}
          dataSource={dataSource}
          sourceSchemas={composedFieldSchemas}
          screenRenderContext={screenRenderContext}
          onReady={handleRendererReady}
          onError={handleRendererError}
          onQueryChange={isTableLikeChart ? handleTableQueryChange : undefined}
          paginationResetKey={chartType === "table" ? JSON.stringify(runtimeParams) : undefined}
          errorMessage={
            hasActiveRuntimeControl && dataValidation && !dataValidation.isValid
              ? dataValidation.message || t("dashboard.dataCannotRenderAsChart")
              : undefined
          }
          runtimeOwnerId={widgetId}
          runtimeActive={runtimeActive}
          runtimePriority={runtimePriority}
          surface={surface}
          fallback={renderError(
            `${t("dashboard.unknownComponentType")}: ${chartType}`,
          )}
        />
      </div>
    );
  }

  const framedBody = componentSwitchShell ? (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 overflow-x-auto overflow-y-hidden px-3 py-px pt-2">
        {componentSwitchShell}
      </div>
      <div className="min-h-0 flex-1">{body}</div>
    </div>
  ) : body;

  return (
    <ScreenWidgetThemeProvider mode={config?.chartThemeMode}>
      {runtimeHeaderControl}
      {composedChart && querySources.length === 2 && ([0, 1] as const).map((slot) => (
        <ComposedSlotSwitch
          key={slot}
          source={querySources[slot]}
          dataSource={sourceRecord(querySources[slot])}
          enabled={runtimeActive}
          reloadKey={String(dashboardId ?? "")}
          filterDefinitions={filterDefinitions}
          unifiedFilterValues={unifiedFilterValues}
          knownDataSources={dataSources}
          portalTarget={headerRuntimeSlot}
          screenRenderContext={screenRenderContext}
          chartThemeMode={config?.chartThemeMode}
          onReport={(report) => reportComposedSwitch(slot, report)}
        />
      ))}
      {framedBody}
    </ScreenWidgetThemeProvider>
  );
};

export default React.memo(WidgetWrapper);
