/**
 * 组件配置抽屉协调器：只负责打开/关闭、回填、预览、保存。
 * 图表类型表单在 widgetConfig/sections；回填/重置/预览签名在 widgetConfigFormState。
 */
import React, { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from '@/utils/i18n';
import useUnsavedConfirm from '@/hooks/useUnsavedConfirm';
import { markFormPristine } from '@/utils/formPristine';
import {
  ViewConfigProps,
  ViewConfigItem,
  UnifiedFilterDefinition,
  FilterBindings,
  FilterValue,
  ValueConfig,
  WidgetConfig,
} from '@/app/ops-analysis/types/dashBoard';
import {
  Drawer,
  Button,
  Form,
  Input,
  Select,
  Tabs,
  message,
} from 'antd';
import InteractionLinkSection from '@/app/ops-analysis/components/widgetConfig/sections/interactionLinkSection';
import { EyeOutlined } from '@ant-design/icons';
import { useDataSourceManager } from '@/app/ops-analysis/hooks/useDataSource';
import { useSingleValueConfig } from '@/app/ops-analysis/hooks/useSingleValueConfig';
import {
  getChartTypeList,
  ChartTypeItem,
} from '@/app/ops-analysis/constants/common';
import { SingleValueSettingsSection } from '@/app/ops-analysis/components/singleValueSettingsSection';
import { ParamInputConfigEditor } from '@/app/ops-analysis/components/paramInputConfigEditor';
import { useDataSourceApi } from '@/app/ops-analysis/api/dataSource';
import { buildLineBarValueFieldOptions, defaultDisplayFields, normalizeLineBarFieldList } from '@/app/ops-analysis/utils/lineBarFieldMapping';
import {
  getBindableFilterParams,
  buildDefaultFilterBindings,
  buildDataVariableRequestParams,
  processDataSourceParams,
} from '@/app/ops-analysis/utils/widgetDataTransform';
import { datasourceSourceHandle } from '@/app/ops-analysis/utils/filterSourceIdentity';
import { getDateRangeTimezone } from '@/app/ops-analysis/utils/dateRange';
import { DataVariableRuntimeProvider, withDatasourceNamespace } from '@/app/ops-analysis/context/dataVariableRuntime';
import {
  collectVariableIds,
  isDataVariableRef,
  resolveParamRecord,
  runDataVariables,
  widgetQueryToDataVariable,
  type DataVariable,
} from '@/app/ops-analysis/utils/dataVariable';
import { dynamicQueryParamsOf } from '@/app/ops-analysis/utils/optionsQueryParamRefs';
import type { OptionsQueryEditorContext } from '@/app/ops-analysis/utils/optionsQueryCandidates';
import { optionsSourceSummary } from '@/app/ops-analysis/utils/optionsSourceIdentity';
import {
  clearComponentParamSwitch,
  findComponentSwitchParams,
  reconcileComponentParamValue,
  sameParamValue,
  supportsComponentSwitch,
} from '@/app/ops-analysis/utils/componentParamSwitch';
import type {
  DatasourceItem,
  InputControlConfig,
  InputOption,
  ParamItem,
  ResponseFieldDefinition,
} from '@/app/ops-analysis/types/dataSource';
import { initThresholdColors } from '@/app/ops-analysis/utils/thresholdUtils';
import { ValueFormatConfigSection } from '@/app/ops-analysis/components/ops-analysis-config-sections';
import { ThresholdColorConfigSection } from '@/app/ops-analysis/components/thresholdColorConfigSection';
import { ValueMappingsConfigSection } from '@/app/ops-analysis/components/valueMappingsConfigSection';
import ComponentSelector from './widgetSelector';
import {
  ConfigSectionTabLabel,
  ConfigSectionTitle,
  DataSectionTabIcon,
  InteractionSectionTabIcon,
  StyleSectionTabIcon,
} from './widgetConfig/configTitles';
import { useTableConfig } from './widgetConfig/hooks/useTableConfig';
import { TableSettingsSection } from './widgetConfig/sections/tableSettingsSection';
import { ChartDisplayFields } from './widgetConfig/sections/chartDisplayFields';
import { TopNSettingsSection } from './widgetConfig/sections/topNSettingsSection';
import { NodeGraphSettingsSection } from './widgetConfig/sections/nodeGraphSettingsSection';
import { GaugeSettingsSection } from './widgetConfig/sections/gaugeSettingsSection';
import { RadarSettingsSection } from './widgetConfig/sections/radarSettingsSection';
import { CardListSettingsSection } from './widgetConfig/sections/cardListSettingsSection';
import { SingleValueStyleSection } from './widgetConfig/sections/singleValueStyleSection';
import { WidgetConfigBasicFields } from './widgetConfig/sections/widgetConfigBasicFields';
import { WidgetDatasourceChartTypeFields, WidgetQueryFields } from './widgetConfig/sections/widgetDatasourceChartTypeFields';
import { NetworkStatusTopologyDataFields } from './widgetConfig/sections/networkStatusTopologyDataFields';
import { resolveCardListSettingsRemountKey } from './widgetConfig/utils/cardListSettingsRemountKey';
import { viewConfigReloadKey } from './widgetConfig/utils/viewConfigReloadKey';
import {
  buildDisplayColumnsFromSchema,
  isDisplayableDefaultField,
} from './widgetConfig/utils/columnProbing';
import { buildRoleFieldOptions } from './widgetConfig/utils/chartFieldOptions';
import { ChartRoleFieldsSection, buildChartRoleFields } from './widgetConfig/sections/chartRoleFieldsSection';
import { LineBarOverlayFields, numericSettingsLabelKey } from './widgetConfig/sections/lineBarOverlayFields';
import { ComposedLineBarFields, ComposedSourceSwitch } from './widgetConfig/sections/composedLineBarFields';
import { composedSlotRows } from '@/app/ops-analysis/composedLineBar/seriesKeys';
import { PieScalarFieldsSection } from './widgetConfig/sections/pieScalarFieldsSection';
import {
  buildDisplayColumnFieldOptions,
  resolveDatasourceChartTypes,
  shouldShowTableFilterFields,
} from './widgetConfig/utils/tableSettingsBehavior';
import {
  buildWidgetDraftConfig,
  buildWidgetSubmitConfig,
  type WidgetConfigFormValues,
} from './widgetConfig/utils/submitConfig';
import {
  availableConfigSections,
  emptySectionErrorFlags,
  hiddenComposedSourceErrorSlot,
  planComposedSourceValidationFailure,
  planValidationFailure,
  sectionErrorFlagsFromNames,
  type ConfigSection,
  type SectionErrorFlags,
} from './widgetConfig/utils/configSectionErrors';
import {
  NETWORK_STATUS_TOPOLOGY,
  applyOpenedValueConfigToFormValues,
  completeComposedDraft,
  rewriteComposedSourceParams,
  buildDataFetchSignature,
  buildDatasourceSwitchResetValues,
  buildOpenedSceneWidgetTopology,
  buildOpenedWidgetFormValues,
  buildSceneWidgetSelectorResetValues,
  computePreviewDefinitions,
  getSceneWidgetSelectionType,
  getWidgetChartTypeFlags,
  isSceneWidgetSelection,
  mergeNetworkStatusTopologyDraft,
  resolveOpenedSceneWidgetType,
} from './widgetConfig/utils/widgetConfigFormState';
import WidgetConfigPreview from './widgetConfig/widgetConfigPreview';
import { useNetworkStatusTopologyConfig } from './widgetConfig/hooks/useNetworkStatusTopologyConfig';
import { RelatedTopologyAssetField } from './widgetConfig/sections/relatedTopologyAssetField';
import { ApplicationTopologyFilterLinkage } from './widgetConfig/sections/applicationTopologyAssetField';
import { Application3DWallFields } from './widgetConfig/sections/application3DWallFields';
import { Room3DRackTopFields } from './widgetConfig/sections/room3DRackTopFields';
import Room3DFilterLinkage from './widgetConfig/sections/room3DFilterLinkage';
import { getDefaultScreenWidgetAppearance } from '@/app/ops-analysis/(pages)/view/screen/utils/layoutUtils';
import { useWidgetCsvExportRegistry } from '@/app/ops-analysis/context/widgetCsvExportRegistry';
import { interactionKindForChartType } from '@/app/ops-analysis/utils/interactionLink';
import {
  acceptPreviewRawWrite,
  clearSampleKeyOnFetchFailure,
  isCurrentInteractionSample,
  nextInteractionSampleTicket,
  planInteractionSample,
  type InteractionSampleTicket,
} from '@/app/ops-analysis/utils/interactionSample';
import { isSceneWidgetType } from '@/app/ops-analysis/types/sceneWidgetCapability';
import { ensurePrometheusQueryRequired } from '@/app/ops-analysis/utils/dataSourceParamContract';
import {
  coerceValueForMultiple,
  isMultipleSelectInputConfig,
  migrateParamItemsFromStringList,
  normalizeDatasourceItemParams,
} from '@/app/ops-analysis/utils/stringParamMultipleMigrate';

interface PendingSectionScroll {
  section: ConfigSection | null;
  namePath: (string | number)[];
}

const readWidgetId = (item: ViewConfigItem | null | undefined) => (
  item && 'i' in item ? String(item.i || '') : ''
);

const optionQueryEditorContext = (
  params: ParamItem[],
  filters: UnifiedFilterDefinition[],
  editingName?: string,
) => {
  const editingParam = params.find((param) => param.name === editingName);
  const context: OptionsQueryEditorContext = {
    scope: 'component',
    self: {
      key: editingName || '',
      label: editingParam?.alias_name?.trim() || undefined,
    },
    componentParams: params.filter((param) => param.name).map((param) => ({
      name: param.name,
      label: param.alias_name || param.name,
      type: param.type,
      filterType: param.filterType,
      value: param.value,
      inputConfig: param.inputConfig,
      inputMode: param.inputMode,
      queryParams: dynamicQueryParamsOf(param.inputConfig),
    })),
    globalFilters: filters.filter((definition) => Boolean(definition.key)).map((definition) => ({
      id: definition.id,
      key: definition.key,
      label: definition.name,
      type: definition.type,
      enabled: definition.enabled,
      sourceHint: optionsSourceSummary(definition.inputConfig),
      queryParams: dynamicQueryParamsOf(definition.inputConfig),
      inputConfig: definition.inputConfig,
    })),
  };
  return { optionsQueryContext: context };
};

interface ViewConfigPropsWithManager extends ViewConfigProps {
  dataSourceManager: ReturnType<typeof useDataSourceManager>;
  filterDefinitions?: UnifiedFilterDefinition[];
  unifiedFilterValues?: Record<string, FilterValue>;
  dataVariables?: DataVariable[];
}

const COMPOSED_INTERACTION_PREFIX: Record<0 | 1, (string | number)[]> = {
  0: ['sources', 0, 'interaction'],
  1: ['sources', 1, 'interaction'],
};

const ViewConfig: React.FC<ViewConfigPropsWithManager> = ({
  open,
  item: widgetItem,
  onConfirm,
  onClose,
  dataSourceManager,
  filterDefinitions = [],
  unifiedFilterValues = {},
  dataVariables,
  builtinNamespaceId,
  showChartThemeMode = false,
  surface = 'dashboard',
  filterTemplateTokens = true,
  showSingleValueStyle = true,
  variant = 'drawer',
  configSection,
  onConfigSectionChange,
  onSectionErrorsChange,
  screenFrame,
  onDirtyChange,
  previewSingleStyle,
  previewHost = null,
  canRepairOptionSource = false,
  onCreateDataVariable,
}) => {
  const { t } = useTranslation();
  const canvasRawDataRegistry = useWidgetCsvExportRegistry();
  const guardClose = useUnsavedConfirm();
  const [form] = Form.useForm();
  const overlayRightAxisOn = Form.useWatch('overlayRightAxis', form) === true;
  // 筛选联动、表格列、参数输入配置等不在 Form 里，isFieldsTouched 看不见。
  const unappliedConfigRef = useRef(false);
  const noteUnappliedConfigChange = useCallback(() => {
    unappliedConfigRef.current = true;
    onDirtyChange?.(true);
  }, [onDirtyChange]);
  const clearUnappliedConfigChange = useCallback(() => {
    unappliedConfigRef.current = false;
    onDirtyChange?.(false);
  }, [onDirtyChange]);
  const configHasUnappliedChanges = () =>
    form.isFieldsTouched() || unappliedConfigRef.current;
  const handleClose = () => {
    const finish = () => onClose?.();
    if (variant === 'panel' && surface === 'screen') {
      guardClose(configHasUnappliedChanges, finish, {
        title: t('common.unsavedTitle'),
        content: t('opsAnalysis.screen.discardConfigContent'),
        okText: t('opsAnalysis.screen.discardAndExit'),
      });
      return;
    }
    guardClose(configHasUnappliedChanges, finish);
  };
  const markConfigEdit = <Args extends unknown[]>(
    handler: (...args: Args) => void,
  ) => {
    return (...args: Args) => {
      noteUnappliedConfigChange();
      handler(...args);
    };
  };
  const [chartType, setChartType] = useState<string>('');
  const [composedSlot, setComposedSlot] = useState<0 | 1>(0);
  const [drawerSection, setDrawerSection] = useState<ConfigSection>('data');
  const activeSection = variant === 'panel' ? (configSection ?? 'data') : drawerSection;
  const [fieldSectionErrors, setFieldSectionErrors] = useState<SectionErrorFlags>(
    emptySectionErrorFlags,
  );
  const [manualDataError, setManualDataError] = useState(false);
  const [pendingScroll, setPendingScroll] = useState<PendingSectionScroll | null>(null);
  const onSectionErrorsChangeRef = useRef(onSectionErrorsChange);
  onSectionErrorsChangeRef.current = onSectionErrorsChange;
  const reportedSectionErrorsRef = useRef<string | null>(null);
  const sectionHasError = useMemo(() => ({
    data: fieldSectionErrors.data || manualDataError,
    singleStyle: fieldSectionErrors.singleStyle,
    interaction: fieldSectionErrors.interaction,
  }), [fieldSectionErrors, manualDataError]);
  const clearRegisteredFieldErrors = useCallback(() => {
    const errored = form.getFieldsError().filter((field) => field.errors.length > 0);
    if (errored.length === 0) return;
    form.setFields(errored.map((field) => ({ name: field.name, errors: [] })));
  }, [form]);
  const publishFieldSectionErrors = useCallback((
    fields: Parameters<typeof sectionErrorFlagsFromNames>[0],
  ) => {
    const next = sectionErrorFlagsFromNames(fields);
    setFieldSectionErrors((current) => (
      current.data === next.data
      && current.singleStyle === next.singleStyle
      && current.interaction === next.interaction
        ? current
        : next
    ));
  }, []);

  useEffect(() => {
    if (!pendingScroll) return;
    if (pendingScroll.section && pendingScroll.section !== activeSection) return;
    const { namePath } = pendingScroll;
    setPendingScroll(null);
    form.scrollToField(namePath, { block: 'center' });
  }, [activeSection, form, pendingScroll]);

  useEffect(() => {
    const key = `${sectionHasError.data}|${sectionHasError.singleStyle}|${sectionHasError.interaction}`;
    if (reportedSectionErrorsRef.current === key) return;
    reportedSectionErrorsRef.current = key;
    onSectionErrorsChangeRef.current?.(sectionHasError);
  }, [sectionHasError]);

  // setFieldValue 不触发 onFieldsChange，条件区块要等这次渲染卸下后才离开 getFieldsError。
  useEffect(() => {
    publishFieldSectionErrors(form.getFieldsError());
    setManualDataError(false);
  }, [chartType, form, publishFieldSectionErrors]);

  const [filterBindings, setFilterBindings] = useState<FilterBindings>({});
  const [dataSourceSelectorVisible, setDataSourceSelectorVisible] = useState(false);
  const [composedPickSlot, setComposedPickSlot] = useState<0 | 1 | null>(null);
  const [editingInputConfigParam, setEditingInputConfigParam] = useState<ParamItem | null>(null);
  const [widgetParamOverrides, setWidgetParamOverrides] = useState<ParamItem[]>([]);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewSnapshotConfig, setPreviewSnapshotConfig] = useState<WidgetConfig | null>(null);
  const [previewSnapshotDataSource, setPreviewSnapshotDataSource] = useState<
    DatasourceItem | undefined
  >(undefined);
  const [previewSnapshotFilterDefinitions, setPreviewSnapshotFilterDefinitions] =
    useState<UnifiedFilterDefinition[]>([]);
  const [previewSnapshotNamespaceId, setPreviewSnapshotNamespaceId] = useState<
    number | undefined
  >(undefined);
  const [previewDataFetchSignature, setPreviewDataFetchSignature] = useState<string | null>(null);
  const [previewReloadVersion, setPreviewReloadVersion] = useState(0);
  const [previewRawData, setPreviewRawData] = useState<unknown>(null);
  const [suppliedPreviewRawData, setSuppliedPreviewRawData] = useState<unknown>(undefined);
  const [suppliedPreviewVersion, setSuppliedPreviewVersion] = useState(0);
  const [previewLoading, setPreviewLoading] = useState(false);
  const clearPreviewState = () => {
    setPreviewOpen(false);
    setPreviewSnapshotConfig(null);
    setPreviewSnapshotDataSource(undefined);
    setPreviewSnapshotFilterDefinitions([]);
    setPreviewSnapshotNamespaceId(undefined);
    setPreviewDataFetchSignature(null);
    setPreviewReloadVersion(0);
    setPreviewRawData(null);
    setSuppliedPreviewRawData(undefined);
    setSuppliedPreviewVersion(0);
    setPreviewLoading(false);
  };
  // 换选组件时收起预览。只看组件 id，同一组件改数据仍保持打开。检查器卸载时面板一并消失。
  const activePreviewWidgetId = readWidgetId(widgetItem);
  const [trackedPreviewWidgetId, setTrackedPreviewWidgetId] = useState(activePreviewWidgetId);
  if (activePreviewWidgetId !== trackedPreviewWidgetId) {
    setTrackedPreviewWidgetId(activePreviewWidgetId);
    clearPreviewState();
  }
  const [loadingRoleFields, setLoadingRoleFields] = useState(false);
  const { getSourceDataByApiId } = useDataSourceApi();
  const configRequestIdRef = useRef(0);
  const resolvedParamOptionsRef = useRef(new Map<string, InputOption[]>());
  const interactionSampleKeyRef = useRef('');
  const sampleReadRef = useRef<InteractionSampleTicket>({ widgetId: '', sequence: 0 });
  const [settledSampleWidgetId, setSettledSampleWidgetId] = useState<string | null>(null);

  const {
    selectedDataSource,
    setSelectedDataSource,
    dataSources,
    findDataSource,
    ensureDataSource,
    setDefaultParamValues,
    restoreUserParamValues,
    processFormParamsForSubmit,
  } = dataSourceManager;

  const availableFields = useMemo(
    (): ResponseFieldDefinition[] => selectedDataSource?.field_schema || [],
    [selectedDataSource],
  );

  const getFilteredChartTypes = (
    dataSource: DatasourceItem | undefined,
  ): ChartTypeItem[] => resolveDatasourceChartTypes({
    chartTypes: dataSource?.chart_type || [],
    chartTypeDefinitions: getChartTypeList(),
    surface,
  });

  const getDataSourceChartTypes = useMemo(() => {
    return getFilteredChartTypes(selectedDataSource);
  }, [selectedDataSource, surface]);

  const canonicalSelectedDataSource = useMemo(
    () => (
      selectedDataSource
        ? normalizeDatasourceItemParams(selectedDataSource)
        : undefined
    ),
    [selectedDataSource],
  );

  const previewFilterDefinitions = useMemo(
    () => computePreviewDefinitions(filterDefinitions, canonicalSelectedDataSource),
    [canonicalSelectedDataSource, filterDefinitions],
  );

  const queryConfigParams = useMemo(
    () =>
      (Array.isArray(canonicalSelectedDataSource?.params)
        ? canonicalSelectedDataSource.params
        : []
      ).filter((param: ParamItem) =>
        ['params', 'fixed'].includes(param.filterType || 'fixed'),
      ),
    [canonicalSelectedDataSource?.params],
  );

  const bindableFilterParams = useMemo(
    () =>
      Array.isArray(canonicalSelectedDataSource?.params)
        ? getBindableFilterParams(canonicalSelectedDataSource.params)
        : [],
    [canonicalSelectedDataSource?.params],
  );

  const hasQueryParams = queryConfigParams.length > 0;
  const shouldShowUnifiedFilterSection =
    previewFilterDefinitions.length > 0 && Boolean(canonicalSelectedDataSource?.params);
  const hasUnifiedFilterBindings = bindableFilterParams.length > 0;
  const effectiveNamespaceId = useMemo(() => {
    if (builtinNamespaceId !== undefined) {
      return builtinNamespaceId;
    }

    return canonicalSelectedDataSource?.namespaces?.[0];
  }, [builtinNamespaceId, canonicalSelectedDataSource?.namespaces]);

  const tableConfig = useTableConfig({
    form,
    chartType,
    selectedDataSource: canonicalSelectedDataSource,
    availableFields,
    getSourceDataByApiId,
    processFormParamsForSubmit,
    unifiedFilterValues,
    filterBindings,
    filterDefinitions: previewFilterDefinitions,
    builtinNamespaceId: effectiveNamespaceId,
    t,
  });
  const {
    isTableLike: isTableLikeChartType,
    isNetworkStatusTopology,
    isRelatedTopology,
    isApplicationTopology,
    isRoom3D,
    isApplication3D,
    isSceneWidget,
    showValueFormat,
  } = getWidgetChartTypeFlags(
    chartType,
    form.getFieldValue('sceneWidgetType'),
  );
  const networkTopologyConfig = useNetworkStatusTopologyConfig({
    open,
    enabled: isNetworkStatusTopology,
    form,
  });
  const networkTopoNodeLimit = Form.useWatch(
    ['networkStatusTopology', 'nodeLimit'],
    form,
  );
  const watchedFormValues = Form.useWatch([], form);

  const singleValueConfig = useSingleValueConfig({
    form,
    selectedDataSource: canonicalSelectedDataSource,
    getSourceDataByApiId,
    builtinNamespaceId: effectiveNamespaceId,
    open,
    previewRawData,
  });

  const nextConfigRequestId = useCallback(() => {
    configRequestIdRef.current += 1;
    return configRequestIdRef.current;
  }, []);

  const isCurrentConfigRequest = useCallback(
    (requestId: number) => requestId === configRequestIdRef.current,
    [],
  );

  const abandonInteractionSample = useCallback((widgetId: string) => {
    sampleReadRef.current = nextInteractionSampleTicket(sampleReadRef.current, widgetId);
    interactionSampleKeyRef.current = '';
    setPreviewRawData(null);
    setLoadingRoleFields(false);
    setSettledSampleWidgetId(null);
  }, []);

  const settleInteractionSample = useCallback((requestId: number, widgetId: string) => {
    if (requestId !== configRequestIdRef.current) return;
    setSettledSampleWidgetId(widgetId);
  }, []);

  /** 用户通过弹窗选择了新的数据源，重置所有依赖配置 */
  const handleDataSourceChangeFromSelector = useCallback(
    async (item: DatasourceItem) => {
      const requestId = nextConfigRequestId();
      if (composedPickSlot !== null && !isSceneWidgetSelection(item)) {
        const slot = composedPickSlot;
        setComposedPickSlot(null);
        setDataSourceSelectorVisible(false);
        const fullItem = normalizeDatasourceItemParams(
          ((await ensureDataSource(item.id)) || item) as DatasourceItem,
        );
        if (!isCurrentConfigRequest(requestId)) return;
        const current = (form.getFieldValue('sources') || []) as Array<Record<string, unknown>>;
        const params: Record<string, unknown> = {};
        setDefaultParamValues(fullItem.params || [], params);
        const next = [...current];
        next[slot] = {
          ...(next[slot] || {}),
          dataSource: fullItem.id,
          params,
          dataSourceParams: fullItem.params || [],
          dimensionField: undefined,
          valueField: undefined,
          valueFields: undefined,
          seriesField: undefined,
        };
        form.setFieldValue('sources', next);
        return;
      }
      resolvedParamOptionsRef.current.clear();
      setDataSourceSelectorVisible(false);
      abandonInteractionSample(readWidgetId(widgetItem));

      if (isSceneWidgetSelection(item)) {
        const sceneWidgetType =
          getSceneWidgetSelectionType(item) || NETWORK_STATUS_TOPOLOGY;
        setChartType(sceneWidgetType);
        setSelectedDataSource(undefined);
        setFilterBindings({});
        setWidgetParamOverrides([]);
        tableConfig.resetTableConfig();
        singleValueConfig.resetSingleValueConfig();

        form.setFieldsValue(
          buildSceneWidgetSelectorResetValues(sceneWidgetType, surface),
        );
        settleInteractionSample(requestId, readWidgetId(widgetItem));
        return;
      }

      // 重置依赖字段
      setChartType('');
      setFilterBindings({});
      setWidgetParamOverrides([]);
      tableConfig.resetTableConfig();
      singleValueConfig.resetSingleValueConfig();

      // 加载完整数据源（brief 模式不含 params）
      const fullItem = normalizeDatasourceItemParams(
        ((await ensureDataSource(item.id)) || item) as DatasourceItem,
      );
      if (!isCurrentConfigRequest(requestId)) {
        return;
      }

      // 设置新数据源
      setSelectedDataSource(fullItem);
      const newChartTypes = getFilteredChartTypes(fullItem);
      const defaultChartType = newChartTypes[0]?.value || '';

      setChartType(defaultChartType);
      if (defaultChartType === 'multiValue') {
        singleValueConfig.setThresholdColors(initThresholdColors([]));
      }

      // 重置 form 中的依赖字段
      const params: Record<string, any> = {};
      if (fullItem.params?.length) {
        setDefaultParamValues(fullItem.params, params);
      }

      const resetValues = buildDatasourceSwitchResetValues({
        dataSourceId: fullItem.id,
        chartType: defaultChartType,
        params,
        surface,
        fieldSchema: fullItem.field_schema,
      });
      form.setFieldsValue(resetValues);
      singleValueConfig.setSelectedFields(resetValues.selectedFields || []);
      settleInteractionSample(requestId, readWidgetId(widgetItem));

      // 重建 filter bindings
      if (fullItem.params?.length) {
        const previewDefs = computePreviewDefinitions(
          filterDefinitions,
          fullItem,
        );
        setFilterBindings(
          buildDefaultFilterBindings(fullItem.params, previewDefs, undefined, datasourceSourceHandle(fullItem)),
        );
      }

      // 如果默认图表类型是 table-like，尝试探测列
      if (defaultChartType === 'table' || defaultChartType === 'eventTable') {
        const schemaFields = fullItem.field_schema;
        if (schemaFields && schemaFields.length > 0) {
          tableConfig.setDetectedDisplayColumns(
            buildDisplayColumnsFromSchema(schemaFields),
          );
        } else {
          const probedColumns = await tableConfig.probeDefaultDisplayColumns(
            fullItem,
            params,
            defaultChartType,
          );
          if (!isCurrentConfigRequest(requestId)) {
            return;
          }
          tableConfig.setDetectedDisplayColumns(probedColumns);
        }
      }
    },
    [
      form,
      composedPickSlot,
      ensureDataSource,
      setSelectedDataSource,
      setDefaultParamValues,
      filterDefinitions,
      tableConfig,
      singleValueConfig,
      nextConfigRequestId,
      isCurrentConfigRequest,
      surface,
      widgetItem,
      abandonInteractionSample,
      settleInteractionSample,
    ],
  );

  const roleFieldOptions = useMemo(
    () => buildRoleFieldOptions(availableFields, previewRawData),
    [availableFields, previewRawData],
  );
  const lineBarValueOptions = useMemo(
    () => buildLineBarValueFieldOptions(availableFields, roleFieldOptions),
    [availableFields, roleFieldOptions],
  );
  const radarIndicators = Form.useWatch(['radar', 'indicators'], form);
  const chartRoleFields = useMemo(
    () => buildChartRoleFields(
      chartType,
      t,
      !(Array.isArray(radarIndicators) ? radarIndicators : []).some(
        (item) => String(item?.key || '').trim(),
      ),
    ),
    [chartType, radarIndicators, t],
  );

  const fetchRoleFields = useCallback(async () => {
    const resolvedId = canonicalSelectedDataSource?.id;
    if (!resolvedId || !canonicalSelectedDataSource) return;

    const ticket = nextInteractionSampleTicket(
      sampleReadRef.current,
      readWidgetId(widgetItem),
    );
    sampleReadRef.current = ticket;
    setLoadingRoleFields(true);
    try {
      const formValues = form.getFieldsValue();
      const userParams = formValues?.params || {};
      let requestUserParams = userParams;
      const preserveArrayNames = new Set<string>();
      if (collectVariableIds(userParams).length > 0) {
        const run = await runDataVariables({
          variables: dataVariables ?? [],
          roots: collectVariableIds(userParams),
          fetchRows: async (variable, params) => {
            const source = dataSourceManager.dataSources.find((item) => item.id === variable.dataSourceId);
            const shaped = buildDataVariableRequestParams({
              variable,
              resolvedParams: params,
              dataSource: source,
              filterValues: unifiedFilterValues,
              filterDefinitions,
            });
            const prepared = withDatasourceNamespace(shaped, source?.namespaces, builtinNamespaceId);
            if (!prepared) throw new Error('data-variable-request-blocked');
            const result = await getSourceDataByApiId(variable.dataSourceId, prepared, {
              suppressErrorNotification: true,
            });
            return result.data;
          },
        });
        const resolved = resolveParamRecord(userParams, run.columns);
        if (resolved.blocked) {
          setPreviewRawData(null);
          setPreviewLoading(false);
          return;
        }
        requestUserParams = (resolved as { blocked: false; params: Record<string, unknown> }).params;
        Object.entries(userParams).forEach(([name, value]) => {
          if (isDataVariableRef(value)) preserveArrayNames.add(name);
        });
      }
      const requestParams = processDataSourceParams({
        sourceParams: canonicalSelectedDataSource.params,
        definitionParams: canonicalSelectedDataSource.params,
        userParams: requestUserParams,
        preserveArrayNames,
        chartType,
        resolutionContext: {
          referenceNow: Date.now(),
          timezone: getDateRangeTimezone(),
        },
        t,
      });

      if (
        effectiveNamespaceId !== undefined &&
        Array.isArray(canonicalSelectedDataSource.namespaces) &&
        canonicalSelectedDataSource.namespaces.length > 0
      ) {
        requestParams.namespace_id = effectiveNamespaceId;
      }

      const loaded = await getSourceDataByApiId(resolvedId, requestParams);
      if (!isCurrentInteractionSample(sampleReadRef.current, ticket)) return;
      if (loaded.warnings?.length) {
        message.warning(loaded.warnings.join('\n'));
      }
      const data = loaded.data;
      setPreviewRawData(data);
      if (previewOpen) {
        setSuppliedPreviewRawData(data);
        setSuppliedPreviewVersion((version) => version + 1);
      }
    } catch (error) {
      interactionSampleKeyRef.current = clearSampleKeyOnFetchFailure(
        sampleReadRef.current,
        ticket,
        interactionSampleKeyRef.current,
      );
      if (!isCurrentInteractionSample(sampleReadRef.current, ticket)) return;
      console.error('Failed to fetch data fields:', error);
      message.error(t('dashboard.fetchDataFieldsFailed'));
    } finally {
      if (isCurrentInteractionSample(sampleReadRef.current, ticket)) {
        setLoadingRoleFields(false);
      }
    }
  }, [
    canonicalSelectedDataSource,
    chartType,
    dataVariables,
    filterDefinitions,
    dataSourceManager,
    builtinNamespaceId,
    unifiedFilterValues,
    effectiveNamespaceId,
    form,
    getSourceDataByApiId,
    previewOpen,
    t,
    widgetItem,
  ]);

  const interactionWidgetId = readWidgetId(widgetItem);
  useEffect(() => {
    const plan = planInteractionSample({
      open,
      interactionVisible: activeSection === 'interaction',
      hasPreview: previewRawData != null,
      widgetId: interactionWidgetId,
      settledWidgetId: settledSampleWidgetId,
      rendered: interactionWidgetId
        ? canvasRawDataRegistry?.readWidgetRawData(interactionWidgetId)
        : undefined,
      sourceId: canonicalSelectedDataSource?.id,
      fetchedKey: interactionSampleKeyRef.current,
    });
    if (plan.type === 'use-rendered') {
      sampleReadRef.current = nextInteractionSampleTicket(
        sampleReadRef.current,
        interactionWidgetId,
      );
      setPreviewRawData(plan.data);
      return;
    }
    if (plan.type !== 'fetch') return;
    interactionSampleKeyRef.current = plan.sampleKey;
    void fetchRoleFields();
  }, [
    activeSection,
    canvasRawDataRegistry,
    canonicalSelectedDataSource?.id,
    fetchRoleFields,
    interactionWidgetId,
    open,
    previewRawData,
    settledSampleWidgetId,
  ]);

  const displayColumnOptions = useMemo(
    () =>
      buildDisplayColumnFieldOptions({
        availableFields,
        displayColumns: tableConfig.displayColumns,
        detectedColumns: tableConfig.detectedDisplayColumns,
      }),
    [
      availableFields,
      tableConfig.displayColumns,
      tableConfig.detectedDisplayColumns,
    ],
  );

  const showTableFilterFields = useMemo(
    () => shouldShowTableFilterFields(chartType),
    [chartType],
  );

  const filterFieldOptions = useMemo(() => {
    if (!showTableFilterFields) {
      return [];
    }

    return displayColumnOptions;
  }, [displayColumnOptions, showTableFilterFields]);

  const invalidConfiguredFieldKeys = useMemo(() => {
    const availableFieldKeySet = new Set([
      ...availableFields.map((field) => field.key),
      ...tableConfig.detectedDisplayColumns
        .map((col) => (col.key || '').trim())
        .filter(Boolean),
    ]);

    if (availableFieldKeySet.size === 0) {
      return [];
    }

    const configuredKeys = [
      ...tableConfig.displayColumns.map((col) => (col.key || '').trim()),
      ...(showTableFilterFields
        ? tableConfig.filterFields.map((field) => (field.key || '').trim())
        : []),
    ]
      .filter(Boolean)
      .filter((key) => {
        const column = tableConfig.displayColumns.find(
          (col) => (col.key || '').trim() === key,
        );
        return column?.columnType !== 'actions';
      });

    return Array.from(
      new Set(configuredKeys.filter((key) => !availableFieldKeySet.has(key))),
    );
  }, [
    availableFields,
    tableConfig.displayColumns,
    tableConfig.filterFields,
    showTableFilterFields,
  ]);

  const handleChartTypeChange = async (e: any) => {
    noteUnappliedConfigChange();
    const newChartType = e.target.value;
    setChartType(newChartType);
    // chartType 已由 Form.Item 在这次 onChange 里写入。此处再 setFieldValue
    // 会让 rc-field-form 对 errors/warnings 共用的 EMPTY_ERRORS 做 isEqual，
    // 开发态弹出 “Warning: There may be circular references”。
    // 其它字段只在值变化时用 setFieldsValue 写，值相同则不再比较 meta。
    const nextFormValues: Record<string, unknown> = {};
    if (newChartType === 'eventTimeline' && !form.getFieldValue('eventTimeline')) {
      nextFormValues.eventTimeline = { sortOrder: 'desc' };
    }
    if (newChartType === 'radar' && !form.getFieldValue('radar')) {
      nextFormValues.radar = { min: 0, max: 100, indicators: [] };
    }
    if (newChartType === 'cardList' && !form.getFieldValue('cardList')) {
      nextFormValues.cardList = {
        leading: { type: 'none' },
        layout: 'list',
      };
    }
    if (newChartType === 'multiValue') {
      singleValueConfig.setThresholdColors(initThresholdColors([]));
    } else if (newChartType === 'single' || newChartType === 'gauge') {
      singleValueConfig.setThresholdColors((prev) =>
        prev.length > 0 ? prev : initThresholdColors(undefined),
      );
      if (normalizeLineBarFieldList(form.getFieldValue('selectedFields')).length === 0) {
        const displayFields = defaultDisplayFields(selectedDataSource?.field_schema);
        if (displayFields.length > 0) {
          nextFormValues.selectedFields = displayFields;
          singleValueConfig.setSelectedFields(displayFields);
        }
      }
    }
    if (newChartType === 'nodeGraph' && !form.getFieldValue('nodeGraphIdentityMode')) {
      nextFormValues.nodeGraphIdentityMode = 'ip';
    }
    if (newChartType !== 'single' && activeSection === 'singleStyle') {
      if (variant === 'panel') {
        onConfigSectionChange?.('data');
      } else {
        setDrawerSection('data');
      }
    }
    if (surface === 'screen') {
      const nextAppearance = getDefaultScreenWidgetAppearance(newChartType);
      if (form.getFieldValue(['appearance', 'frame']) !== nextAppearance.frame) {
        nextFormValues.appearance = nextAppearance;
      }
    }
    const currentInteractionKind = form.getFieldValue(['interaction', 'kind']);
    const nextInteractionKind = interactionKindForChartType(
      newChartType,
      currentInteractionKind,
    );
    if (nextInteractionKind !== currentInteractionKind) {
      nextFormValues.interaction = {
        ...(form.getFieldValue('interaction') || {}),
        kind: nextInteractionKind,
      };
    }
    if (Object.keys(nextFormValues).length > 0) {
      form.setFieldsValue(nextFormValues);
    }
    if (!supportsComponentSwitch(newChartType)) {
      setWidgetParamOverrides((previous) =>
        previous.map(clearComponentParamSwitch),
      );
    }
    await tableConfig.handleChartTypeChange(newChartType);
  };

  const initializeItemForm = async (
    widgetItem: ViewConfigItem,
    requestId: number,
  ): Promise<void> => {
    resolvedParamOptionsRef.current.clear();
    if (!isCurrentConfigRequest(requestId)) {
      return;
    }

    const widgetId = readWidgetId(widgetItem);
    abandonInteractionSample(widgetId);
    const { valueConfig } = widgetItem;
    setDrawerSection('data');
    clearRegisteredFieldErrors();
    setFieldSectionErrors(emptySectionErrorFlags());
    setManualDataError(false);
    const sceneWidgetType = resolveOpenedSceneWidgetType(valueConfig);
    const isOpenedSceneWidget = Boolean(sceneWidgetType);
    const formValues = buildOpenedWidgetFormValues(widgetItem, {
      showChartThemeMode,
      surface,
    });
    setChartType(formValues.chartType);

    if (isOpenedSceneWidget) {
      setSelectedDataSource(undefined);
      setFilterBindings({});
      tableConfig.resetTableConfig();
      singleValueConfig.resetSingleValueConfig();
      form.setFieldsValue({
        ...formValues,
        chartType: sceneWidgetType,
        sceneWidgetType,
        dataSource: undefined,
        networkStatusTopology: buildOpenedSceneWidgetTopology(valueConfig),
      });
      clearRegisteredFieldErrors();
      // setFieldsValue 在 rc-field-form 2.x 会标记 touched，初始化后清掉以免误报未保存
      markFormPristine(form);
      setFieldSectionErrors(emptySectionErrorFlags());
      setManualDataError(false);
      clearUnappliedConfigChange();
      settleInteractionSample(requestId, widgetId);
      return;
    }

    if (valueConfig?.tableConfig?.filterFields) {
      tableConfig.setFilterFields(
        valueConfig.tableConfig.filterFields.map((f, idx) => ({
          ...f,
          id: `filter_${idx}_${Date.now()}`,
        })),
      );
    } else {
      tableConfig.setFilterFields([]);
    }

    const loadedDataSource = await ensureDataSource(formValues.dataSource);
    const targetDataSource = loadedDataSource
      ? normalizeDatasourceItemParams(loadedDataSource)
      : undefined;
    if (!isCurrentConfigRequest(requestId)) {
      return;
    }

    if (targetDataSource) {
      setSelectedDataSource(targetDataSource);
      // 从 widget 已有的 dataSourceParams 恢复组件级 inputConfig 覆盖。
      const widgetOverrides = migrateParamItemsFromStringList(
        valueConfig?.dataSourceParams || [],
      ).params
        .filter((p) => p.inputConfig !== undefined)
        .map((p) => ({ ...p, options: undefined }));
      setWidgetParamOverrides(widgetOverrides);
      formValues.params = formValues.params || {};

      if (!formValues.chartType && targetDataSource.chart_type?.length) {
        const availableChartTypes = getFilteredChartTypes(targetDataSource);
        formValues.chartType = availableChartTypes[0]?.value;
        setChartType(formValues.chartType);
      }

      if (targetDataSource.params?.length) {
        setDefaultParamValues(targetDataSource.params, formValues.params);
        if (formValues.dataSourceParams?.length) {
          restoreUserParamValues(
            formValues.dataSourceParams,
            formValues.params,
          );
        }

        const previewDefs = computePreviewDefinitions(
          filterDefinitions,
          targetDataSource,
        );
        setFilterBindings(
          buildDefaultFilterBindings(
            formValues.dataSourceParams?.length
              ? formValues.dataSourceParams
              : targetDataSource.params,
            previewDefs,
            valueConfig?.filterBindings,
            datasourceSourceHandle(targetDataSource),
          ),
        );
      } else {
        setFilterBindings({});
      }

      const originalColumns = valueConfig?.tableConfig?.columns || [];
      const storedColumns = originalColumns.filter(
        (column) => column.columnType !== 'actions',
      );
      if (storedColumns.length) {
        const schemaDefaultKeys = new Set(
          (targetDataSource?.field_schema || [])
            .map((field) => field.key)
            .filter((key) => isDisplayableDefaultField(key)),
        );

        const probedColumns = await tableConfig.probeDefaultDisplayColumns(
          targetDataSource,
          formValues.params || {},
          formValues.chartType,
        );
        if (!isCurrentConfigRequest(requestId)) {
          return;
        }
        const probeDefaultKeys = new Set(
          (probedColumns || []).map((col) => col.key),
        );

        tableConfig.setDetectedDisplayColumns(
          (targetDataSource?.field_schema || []).length > 0
            ? buildDisplayColumnsFromSchema(targetDataSource?.field_schema || [])
            : probedColumns,
        );

        const fieldTitleMap = new Map<string, string>();
        (targetDataSource?.field_schema || []).forEach((field) => {
          if (field.key) {
            fieldTitleMap.set(field.key, field.title || field.key);
          }
        });
        probedColumns.forEach((column) => {
          if (column.key && !fieldTitleMap.has(column.key)) {
            fieldTitleMap.set(column.key, column.title || column.key);
          }
        });

        tableConfig.setDisplayColumns(
          storedColumns.map((c, idx) => ({
            ...c,
            id: `column_${idx}_${Date.now()}`,
            title:
              !c.title || c.title === c.key
                ? fieldTitleMap.get(c.key) || c.title || c.key
                : c.title,
            isDefault:
              schemaDefaultKeys.has(c.key) || probeDefaultKeys.has(c.key),
          })),
        );
      }

      if (
        !storedColumns.length &&
        (formValues.chartType === 'table' ||
          formValues.chartType === 'eventTable')
      ) {
        const schemaFields = targetDataSource?.field_schema;
        const replaceActionOnlyColumns = originalColumns.length > 0;
        if (schemaFields && schemaFields.length > 0) {
          const defaults = buildDisplayColumnsFromSchema(schemaFields);
          tableConfig.setDetectedDisplayColumns(defaults);
          if (replaceActionOnlyColumns) {
            tableConfig.setDisplayColumns(defaults);
          }
        } else {
          const probedColumns = await tableConfig.probeDefaultDisplayColumns(
            targetDataSource,
            formValues.params || {},
            formValues.chartType,
          );
          if (!isCurrentConfigRequest(requestId)) {
            return;
          }
          tableConfig.setDetectedDisplayColumns(probedColumns);
          if (replaceActionOnlyColumns) {
            tableConfig.setDisplayColumns(probedColumns);
          }
        }
      }
    } else {
      setSelectedDataSource(undefined);
      if (!valueConfig?.tableConfig?.columns?.length) {
        tableConfig.setDisplayColumns([]);
      }
      tableConfig.setDetectedDisplayColumns([]);
    }

    applyOpenedValueConfigToFormValues(formValues, valueConfig, targetDataSource);
    singleValueConfig.setSelectedFields(formValues.selectedFields || []);

    singleValueConfig.setThresholdColors(
      formValues.chartType === 'multiValue'
        ? initThresholdColors(valueConfig?.thresholdColors ?? [])
        : initThresholdColors(valueConfig?.thresholdColors),
    );

    // Nested cardList fields are registered individually; reset first so omitted
    // optional slots from the previous edit target cannot survive setFieldsValue merge.
    form.resetFields([
      'cardList',
      'scalarCalcMethod',
      'scalarCalcTimeField',
      'dimensionField',
      'valueField',
      'valueFields',
      'seriesField',
    ]);
    form.setFieldsValue(formValues);
    clearRegisteredFieldErrors();
    // setFieldsValue 在 rc-field-form 2.x 会标记 touched，初始化后清掉以免误报未保存
    markFormPristine(form);
    setFieldSectionErrors(emptySectionErrorFlags());
    setManualDataError(false);
    clearUnappliedConfigChange();
    settleInteractionSample(requestId, widgetId);
  };

  const resetForm = (): void => {
    form.resetFields();
    setFieldSectionErrors(emptySectionErrorFlags());
    setManualDataError(false);
    setPendingScroll(null);
    setSelectedDataSource(undefined);
    setChartType('');
    setFilterBindings({});
    setDataSourceSelectorVisible(false);
    setEditingInputConfigParam(null);
    setWidgetParamOverrides([]);
    clearPreviewState();
    abandonInteractionSample('');
    networkTopologyConfig.resetInstanceOptions();
    tableConfig.resetTableConfig();
    singleValueConfig.resetSingleValueConfig();
  };

  const handleEditInputConfig = (param: ParamItem) => {
    const override = widgetParamOverrides.find((o) => o.name === param.name);
    const base = override ?? param;
    const current = form.getFieldValue(['params', param.name]);
    if (isDataVariableRef(current)) {
      setEditingInputConfigParam({
        ...base,
        inputConfig: { control: 'dataVariable', dataVariableId: current.dataVariableId },
      });
      return;
    }
    setEditingInputConfigParam(base);
  };

  const reconcileParamWithOptions = useCallback(
    (paramName: string, options: InputOption[]) => {
      resolvedParamOptionsRef.current.set(paramName, options);
      const currentParams = form.getFieldValue('params') || {};
      const nextValue = reconcileComponentParamValue(currentParams[paramName], options);
      if (sameParamValue(nextValue, currentParams[paramName])) return;
      // setFieldValue 会走 rc-field-form 的 isEqual。字段 errors/warnings 初始共用同一个空数组，
      // 选项回填时再写一次就会报 circular references。setFieldsValue 不走这条比较。
      form.setFieldsValue({
        params: {
          ...currentParams,
          [paramName]: nextValue,
        },
      });
    },
    [form],
  );

  const handleInputConfigConfirm = (
    newConfig: InputControlConfig,
    resolvedOptions?: InputOption[],
  ) => {
    if (!editingInputConfigParam) return;
    const editingParamName = editingInputConfigParam.name;
    setWidgetParamOverrides((prev) => {
      const existing = prev.find((o) => o.name === editingInputConfigParam.name);
      const baseParam = {
        ...editingInputConfigParam,
        options: undefined,
      };
      if (existing) {
        return prev.map((o) =>
          o.name === editingInputConfigParam.name
            ? { ...baseParam, inputConfig: newConfig }
            : o,
        );
      }
      return [...prev, { ...baseParam, inputConfig: newConfig }];
    });
    const currentParams = form.getFieldValue('params') || {};
    if (newConfig.control === 'dataVariable') {
      form.setFieldValue(['params', editingParamName], { dataVariableId: newConfig.dataVariableId });
    } else if (isDataVariableRef(currentParams[editingParamName])) {
      form.setFieldValue(['params', editingParamName], undefined);
    } else {
      const coerced = coerceValueForMultiple(
        currentParams[editingParamName],
        isMultipleSelectInputConfig(newConfig),
      );
      if (coerced !== currentParams[editingParamName]) {
        form.setFieldValue(['params', editingParamName], coerced);
      }
    }
    if (resolvedOptions?.length) {
      reconcileParamWithOptions(editingParamName, resolvedOptions);
    } else {
      resolvedParamOptionsRef.current.delete(editingParamName);
    }
    setEditingInputConfigParam(null);
    noteUnappliedConfigChange();
  };

  const handleFilterBindingsChange = (bindings: FilterBindings) => {
    setFilterBindings(bindings);
    noteUnappliedConfigChange();
  };

  // 把组件级 inputConfig 覆盖合并到 selectedDataSource，供参数表渲染。
  const effectiveDataSource = useMemo(() => {
    if (!selectedDataSource) return undefined;
    const sourceParams =
      canonicalSelectedDataSource.source_type === 'prometheus'
        ? ensurePrometheusQueryRequired(canonicalSelectedDataSource.params)
        : canonicalSelectedDataSource.params;

    if (widgetParamOverrides.length === 0) {
      return sourceParams === selectedDataSource.params
        ? canonicalSelectedDataSource
        : { ...canonicalSelectedDataSource, params: sourceParams };
    }
    return {
      ...canonicalSelectedDataSource,
      params: sourceParams.map((p) => {
        const override = widgetParamOverrides.find((o) => o.name === p.name);
        if (override?.inputConfig === undefined) {
          return p;
        }
        return { ...p, inputConfig: override.inputConfig };
      }),
    };
  }, [canonicalSelectedDataSource, widgetParamOverrides]);

  const componentSwitchOwner = useMemo(() => {
    const owner = findComponentSwitchParams(effectiveDataSource?.params)[0];
    return owner
      ? { name: owner.name, label: owner.alias_name || owner.name }
      : undefined;
  }, [effectiveDataSource]);

  const handleFormValuesChange = (changedValues: Record<string, any>) => {
    noteUnappliedConfigChange();
    setManualDataError(false);
    if (!isTableLikeChartType) {
      return;
    }
    if ('params' in changedValues && selectedDataSource) {
      tableConfig.setParamsChangedAfterProbe(true);
    }
  };

  const widgetItemRef = useRef(widgetItem);
  widgetItemRef.current = widgetItem;
  const configReloadKey = viewConfigReloadKey(widgetItem);

  useEffect(() => {
    if (open) {
      setComposedSlot(0);
      const currentItem = widgetItemRef.current;
      if (!currentItem) {
        return;
      }
      const requestId = nextConfigRequestId();
      void initializeItemForm(currentItem, requestId);
    } else if (!open) {
      nextConfigRequestId();
      resetForm();
    }
    // 样式、坐标会换新对象，但不该把数据表单整份重开。只有数据配置变了才重新回填。
  }, [open, configReloadKey, form]);

  useEffect(() => {
    if (!tableConfig.displayColumnsError) {
      return;
    }

    const hasVisibleColumn = tableConfig.displayColumns
      .map((col) => ({
        ...col,
        key: (col.key || '').trim(),
      }))
      .some((col) => col.key && col.visible !== false);

    if (hasVisibleColumn) {
      tableConfig.setDisplayColumnsError('');
      setManualDataError(false);
    }
  }, [tableConfig.displayColumns, tableConfig.displayColumnsError]);

  const hydrateWidgetFormValues = useCallback(
    (
      values: WidgetConfigFormValues,
      options?: { persistReconcile?: boolean },
    ): WidgetConfigFormValues => {
      const persistReconcile = options?.persistReconcile !== false;
      const next: WidgetConfigFormValues = { ...values };

      if (chartType === 'composedLineBar' || next.chartType === 'composedLineBar') {
        const drafted = completeComposedDraft(next, 'composedLineBar', {
          sources: form.getFieldValue('sources'),
        });
        next.chartType = drafted.chartType;
        next.sources = drafted.sources;
        next.sources = (next.sources || []).map((source) => {
          if (!source || typeof source !== 'object') return source;
          return rewriteComposedSourceParams(source as Record<string, unknown>, (dataSource, formParams) => {
            const datasource = findDataSource(dataSource as string | number | undefined);
            return datasource?.params?.length
              ? processFormParamsForSubmit(
                formParams as Parameters<typeof processFormParamsForSubmit>[0],
                datasource.params,
              )
              : undefined;
          });
        });
      }

      if (
        !isSceneWidgetType(next.sceneWidgetType) &&
        effectiveDataSource?.params?.length
      ) {
        const formParams = next.params || form.getFieldValue('params') || {};
        const reconciledFormParams = { ...formParams };
        effectiveDataSource.params.forEach((param) => {
          const optionsForParam = resolvedParamOptionsRef.current.get(param.name);
          if (optionsForParam == null) return;
          reconciledFormParams[param.name] = reconcileComponentParamValue(
            reconciledFormParams[param.name],
            optionsForParam,
          );
        });
        if (
          persistReconcile &&
          Object.keys(reconciledFormParams).some(
            (name) => reconciledFormParams[name] !== formParams[name],
          )
        ) {
          form.setFieldValue('params', reconciledFormParams);
        }
        const processed = processFormParamsForSubmit(
          reconciledFormParams,
          effectiveDataSource.params,
        );
        next.dataSourceParams = processed.map((param) => {
          const override = widgetParamOverrides.find((o) => o.name === param.name);
          return override?.inputConfig !== undefined
            ? { ...param, inputConfig: override.inputConfig }
            : param;
        });
        delete next.params;
      }

      if (
        next.sceneWidgetType === 'networkStatusTopology' ||
        chartType === 'networkStatusTopology'
      ) {
        const existingTopology = widgetItem?.valueConfig?.networkStatusTopology;
        const formTopology = next.networkStatusTopology;
        next.networkStatusTopology = mergeNetworkStatusTopologyDraft(
          formTopology,
          existingTopology,
        );
      }

      return next;
    },
    [
      chartType,
      effectiveDataSource,
      findDataSource,
      form,
      processFormParamsForSubmit,
      widgetItem?.valueConfig?.networkStatusTopology,
      widgetParamOverrides,
    ],
  );

  const buildCurrentDraftConfig = useCallback((persistReconcile = false): WidgetConfig | undefined => {
    const values = hydrateWidgetFormValues(
      form.getFieldsValue(true) as WidgetConfigFormValues,
      { persistReconcile },
    );
    return buildWidgetDraftConfig({
      values,
      chartType,
      showChartThemeMode,
      showTableFilterFields,
      selectedFields: singleValueConfig.selectedFields,
      thresholdColors: singleValueConfig.thresholdColors,
      filterBindings,
      displayColumns: tableConfig.displayColumns,
      filterFields: tableConfig.filterFields,
      includeSingleStyle: showSingleValueStyle,
    });
  }, [
    chartType,
    filterBindings,
    form,
    hydrateWidgetFormValues,
    showChartThemeMode,
    showSingleValueStyle,
    showTableFilterFields,
    singleValueConfig.selectedFields,
    singleValueConfig.thresholdColors,
    tableConfig.displayColumns,
    tableConfig.filterFields,
  ]);

  const liveDraft = useMemo(() => {
    return buildCurrentDraftConfig();
  }, [
    buildCurrentDraftConfig,
    chartType,
    filterBindings,
    selectedDataSource,
    singleValueConfig.selectedFields,
    singleValueConfig.thresholdColors,
    tableConfig.displayColumns,
    tableConfig.filterFields,
    watchedFormValues,
    widgetParamOverrides,
  ]);

  const liveDataFetchSignature = useMemo(() => {
    return buildDataFetchSignature(liveDraft);
  }, [liveDraft]);

  const widgetPreviewId = `config-preview:${
    (widgetItem && 'i' in widgetItem && widgetItem.i) ||
    (widgetItem && 'id' in widgetItem && (widgetItem as { id?: string }).id) ||
    'new'
  }`;

  const hasDataFetchChanged =
    previewDataFetchSignature !== null &&
    liveDataFetchSignature !== previewDataFetchSignature;
  const previewStale = hasDataFetchChanged;
  const effectivePreviewConfig = hasDataFetchChanged
    ? previewSnapshotConfig
    : liveDraft || previewSnapshotConfig;
  // 大屏编辑预览固定走仪表盘默认亮色，不跟 viewport 的 screen-dark / screen-light。
  // 去掉 chartThemeMode 后，图表渲染与仪表盘预览同一条亮色路径，且不会写进保存。
  const displayedPreviewConfig = useMemo(() => {
    if (!effectivePreviewConfig || surface !== 'screen') {
      return effectivePreviewConfig;
    }
    const { chartThemeMode: ignoredScreenTheme, ...previewConfig } = effectivePreviewConfig;
    void ignoredScreenTheme;
    return {
      ...previewConfig,
      ...(previewSingleStyle ? { singleStyle: previewSingleStyle } : {}),
    };
  }, [
    effectivePreviewConfig,
    previewSingleStyle,
    surface,
  ]);
  // 取数签名变了时，配置、数据源、筛选定义必须一起冻住。
  // 只冻 config 会让渲染器用旧参数打新数据源（或反过来），触发「未声明参数」。
  const previewRequestDataSource = hasDataFetchChanged
    ? previewSnapshotDataSource
    : effectiveDataSource;
  const previewRequestFilterDefinitions = hasDataFetchChanged
    ? previewSnapshotFilterDefinitions
    : previewFilterDefinitions;
  const previewRequestNamespaceId = hasDataFetchChanged
    ? previewSnapshotNamespaceId
    : effectiveNamespaceId;

  const formDrawerWidth = isNetworkStatusTopology ? 760 : 680;
  const previewPaneWidth = 480;
  // 预览打开后不超过视口。1160px 在约 900px 可用宽度（侧栏或 DevTools）下会把整页撑出横向滚动。
  const drawerWidth = previewOpen
    ? `min(${formDrawerWidth + previewPaneWidth}px, 100vw)`
    : formDrawerWidth;

  const handlePreview = useCallback(() => {
    const storedSources = form.getFieldValue('sources');
    const composedSourcesReady = chartType === 'composedLineBar'
      && Array.isArray(storedSources)
      && storedSources.length >= 2
      && storedSources.slice(0, 2).every((source) => {
        if (!source || typeof source !== 'object') return false;
        const id = (source as { dataSource?: unknown }).dataSource;
        return id != null && id !== '';
      });
    if (!isSceneWidget && !effectiveDataSource && !composedSourcesReady) {
      message.warning(t('dashboard.configPreviewNeedDataSource'));
      return;
    }
    const draft = buildCurrentDraftConfig(true);
    if (!draft) {
      message.warning(t(
        chartType === 'composedLineBar'
          ? 'dashboard.composedConfigInvalid'
          : 'dashboard.configPreviewNeedDataSource',
      ));
      return;
    }
    setPreviewLoading(true);
    setPreviewSnapshotConfig(draft);
    setPreviewSnapshotDataSource(effectiveDataSource);
    setPreviewSnapshotFilterDefinitions(previewFilterDefinitions);
    setPreviewSnapshotNamespaceId(effectiveNamespaceId);
    setPreviewDataFetchSignature(buildDataFetchSignature(draft));
    setPreviewReloadVersion((version) => version + 1);
    setPreviewOpen(true);
  }, [
    buildCurrentDraftConfig,
    chartType,
    effectiveDataSource,
    effectiveNamespaceId,
    form,
    isSceneWidget,
    previewFilterDefinitions,
    t,
  ]);

  const revealConfigSection = (
    section: ConfigSection | null,
    namePath?: readonly (string | number)[],
  ) => {
    if (section && section !== activeSection) {
      if (variant === 'panel') {
        if (section === 'data' || section === 'interaction') {
          onConfigSectionChange?.(section);
        }
      } else {
        setDrawerSection(section);
      }
    }
    if (namePath?.length) {
      setPendingScroll({ section, namePath: [...namePath] });
    }
  };

  const handleConfirm = async () => {
    const sections = availableConfigSections({
      variant,
      showSingleStyle: chartType === 'single' && showSingleValueStyle,
    });
    try {
      const values: WidgetConfigFormValues = hydrateWidgetFormValues(
        await form.validateFields(),
      );
      setFieldSectionErrors(emptySectionErrorFlags());

      if (isTableLikeChartType) {
        tableConfig.setDisplayColumnsError('');
      }

      const submitResult = buildWidgetSubmitConfig({
        values,
        chartType,
        showChartThemeMode,
        showTableFilterFields,
        selectedFields: singleValueConfig.selectedFields,
        thresholdColors: singleValueConfig.thresholdColors,
        filterBindings,
        displayColumns: tableConfig.displayColumns,
        filterFields: tableConfig.filterFields,
        includeSingleStyle: showSingleValueStyle,
      });

      if (submitResult.error) {
        setManualDataError(true);
        revealConfigSection('data');
        if (submitResult.error === 'duplicateFieldKey') {
          message.error(t('dashboard.duplicateFieldKey'));
          return;
        }
        if (submitResult.error === 'atLeastOneVisibleColumn') {
          const columnMessage = t('dashboard.atLeastOneVisibleColumn');
          tableConfig.setDisplayColumnsError(columnMessage);
          message.error(columnMessage);
          return;
        }
        if (submitResult.error === 'multipleComponentSwitchParams') {
          message.error(t('dashboard.multipleComponentSwitchParams'));
          return;
        }
        if (submitResult.error === 'cardListTitleRequired') {
          message.error(t('dashboard.cardListTitleRequired'));
          return;
        }
        if (submitResult.error === 'cardListLeadingFieldRequired') {
          message.error(t('dashboard.cardListLeadingFieldRequired'));
          return;
        }
        if (submitResult.error === 'chartRoleFieldsRequired') {
          message.error(t('dashboard.chartRoleFieldsRequired'));
          return;
        }
        if (submitResult.error === 'chartRoleFieldPairRequired') {
          message.error(t('dashboard.chartRoleFieldPairRequired'));
          return;
        }
        if (submitResult.error === 'lineBarSeriesFieldConflict') {
          message.error(t('dashboard.lineBarSeriesFieldConflict'));
          return;
        }
        if (submitResult.error === 'composedLineBarInvalid') {
          message.error(t('dashboard.composedConfigInvalid'));
          revealConfigSection('data');
          return;
        }
        if (submitResult.error === 'relatedTopologyModelIdRequired') {
          message.error(t('dashboard.relatedTopologyModelIdRequired'));
          return;
        }
        if (submitResult.error === 'relatedTopologyInstUuidRequired') {
          message.error(t('dashboard.relatedTopologyInstUuidRequired'));
          return;
        }
        if (submitResult.error === 'applicationTopologyModelIdRequired') {
          message.error(t('dashboard.applicationTopologyModelIdRequired'));
          return;
        }
        if (submitResult.error === 'applicationTopologyModelUnsupported') {
          message.error(t('dashboard.applicationTopologyModelUnsupported'));
          return;
        }
        if (submitResult.error === 'applicationTopologyInstUuidRequired') {
          message.error(t('dashboard.applicationTopologyInstUuidRequired'));
          return;
        }
        message.error(t('common.saveFailed'));
        return;
      }

      if (submitResult.config) {
        setManualDataError(false);
        if (onConfirm?.(submitResult.config) === false) return;
        markFormPristine(form);
        clearUnappliedConfigChange();
      }
    } catch (error) {
      const switchedSlot = chartType === 'composedLineBar'
        ? hiddenComposedSourceErrorSlot(error, composedSlot)
        : null;
      if (switchedSlot != null) setComposedSlot(switchedSlot);
      const focusSlot = chartType === 'composedLineBar'
        ? (switchedSlot ?? composedSlot)
        : null;
      const plan = (focusSlot == null
        ? null
        : planComposedSourceValidationFailure({
          error,
          slot: focusSlot,
          current: activeSection,
          available: sections,
        })) ?? planValidationFailure({
        error,
        current: activeSection,
        available: sections,
      });
      if (plan.fallback) {
        console.error('Form validation failed:', error);
        message.error(t('common.saveFailed'));
        return;
      }
      setFieldSectionErrors(plan.errors);
      revealConfigSection(plan.section, plan.namePath);
    }
  };

  const openDataVariableFromQuery = () => {
    if (!selectedDataSource || !onCreateDataVariable) return;
    const values = hydrateWidgetFormValues(
      form.getFieldsValue(true) as WidgetConfigFormValues,
      { persistReconcile: false },
    );
    const params = Object.fromEntries(
      (values.dataSourceParams ?? [])
        .filter((param) => param.name)
        .map((param) => [param.name, param.value]),
    );
    const paramInputs: NonNullable<DataVariable['paramInputs']> = {};
    widgetParamOverrides.forEach((param) => {
      if (param.name && param.inputConfig) paramInputs[param.name] = param.inputConfig;
    });
    onCreateDataVariable(widgetQueryToDataVariable({
      name: String(form.getFieldValue('name') ?? '').trim(),
      valueField: '',
      dataSourceId: selectedDataSource.id,
      params,
      filterBindings,
      paramInputs,
    }));
  };

  const previewToggleButton = (
    <Button
      data-testid="widget-config-preview-button"
      icon={<EyeOutlined />}
      onClick={() => {
        if (previewOpen) {
          setPreviewOpen(false);
        } else {
          handlePreview();
        }
      }}
    >
      {previewOpen
        ? t('dashboard.configPreviewCollapse', '收起预览')
        : t('common.preview', '预览')}
    </Button>
  );

  const previewAside = previewOpen ? (
    <aside
      className={
        variant === 'panel'
          ? 'pointer-events-auto flex h-full min-h-0 w-[480px] max-w-full shrink-0 flex-col overflow-hidden border-l border-(--color-border-1) bg-(--color-bg) p-4'
          : 'pointer-events-auto flex h-full min-h-0 w-[480px] min-w-[280px] max-w-[50%] shrink flex-col overflow-hidden border-r border-(--color-border-1) bg-(--color-fill-1)/20 p-4'
      }
      data-testid="widget-config-preview-aside"
    >
      <WidgetConfigPreview
        widgetId={widgetPreviewId}
        previewed
        stale={previewStale}
        config={displayedPreviewConfig}
        dataSource={previewRequestDataSource}
        unifiedFilterValues={unifiedFilterValues}
        filterDefinitions={previewRequestFilterDefinitions}
        builtinNamespaceId={previewRequestNamespaceId}
        surface={surface}
        reloadVersion={previewReloadVersion}
        rawData={previewRawData}
        suppliedRawData={suppliedPreviewRawData}
        suppliedRawDataVersion={suppliedPreviewVersion}
        loading={previewLoading}
        sampleTicket={sampleReadRef.current}
        onRawData={(data, ticket) => {
          if (!acceptPreviewRawWrite(sampleReadRef.current, ticket)) return;
          setPreviewRawData(data);
          setPreviewLoading(false);
        }}
        onRenderStatus={(result) => {
          if (result.status !== 'loading') {
            setPreviewLoading(false);
          }
        }}
        onRefresh={handlePreview}
        onCreateDataVariable={
          onCreateDataVariable && selectedDataSource ? openDataVariableFromQuery : undefined
        }
      />
    </aside>
  ) : null;

  const configInner = (
    <>
      <div className="flex min-h-0 flex-1">
        {variant === 'panel' ? null : previewAside}
        <div
          className={`h-full min-h-0 min-w-0 flex-1 overflow-y-auto bg-(--color-bg) ${
            variant === 'panel' ? 'px-3 py-3' : 'p-6'
          }`}
        >
      <Form
        form={form}
        layout="vertical"
        initialValues={{ compare: false, compareMode: 'percent' }}
        onValuesChange={handleFormValuesChange}
        onFieldsChange={(_, allFields) => {
          publishFieldSectionErrors(allFields);
        }}
        className="space-y-8"
      >
        <WidgetConfigBasicFields
          t={t}
          chartType={chartType}
          showChartThemeMode={showChartThemeMode}
          isNetworkStatusTopology={isNetworkStatusTopology}
          surface={surface}
          filterTemplateTokens={filterTemplateTokens}
        >
          {!isSceneWidget && chartType !== 'composedLineBar' && (
            <WidgetDatasourceChartTypeFields
              t={t}
              selectedDataSource={selectedDataSource}
              chartType={chartType}
              chartTypes={getDataSourceChartTypes}
              onChartTypeChange={handleChartTypeChange}
              onOpenDataSourceSelector={() => setDataSourceSelectorVisible(true)}
            />
          )}
        </WidgetConfigBasicFields>

        {chartType === 'composedLineBar' ? (
          <ComposedSourceSwitch
            t={t}
            slot={composedSlot}
            onChange={setComposedSlot}
          />
        ) : null}

        {variant === 'drawer' ? (
          <Tabs
            className={`${chartType === 'composedLineBar' ? '' : '-mt-3 '}[&_.ant-tabs-content-holder]:hidden [&_.ant-tabs-nav]:mb-4 [&_.ant-tabs-nav::before]:border-(--color-border-1) [&_.ant-tabs-tab-btn]:text-sm [&_.ant-tabs-tab-active_.ant-tabs-tab-btn]:text-(--color-primary) [&_.ant-tabs-ink-bar]:h-0.5 [&_.ant-tabs-ink-bar]:bg-(--color-primary)`}
            activeKey={activeSection}
            onChange={(key) => setDrawerSection(key as 'data' | 'interaction' | 'singleStyle')}
            items={[
              {
                key: 'data',
                label: (
                  <ConfigSectionTabLabel
                    icon={<DataSectionTabIcon />}
                    errored={sectionHasError.data}
                  >
                    {t('dashboard.interactionDataTab', '数据')}
                  </ConfigSectionTabLabel>
                ),
              },
              ...(chartType === 'single' && showSingleValueStyle
                ? [{
                  key: 'singleStyle',
                  label: (
                    <ConfigSectionTabLabel
                      icon={<StyleSectionTabIcon />}
                      errored={sectionHasError.singleStyle}
                    >
                      {t('dashboard.singleStyleTab', '样式')}
                    </ConfigSectionTabLabel>
                  ),
                }]
                : []),
              {
                key: 'interaction',
                label: (
                  <ConfigSectionTabLabel
                    icon={<InteractionSectionTabIcon />}
                    errored={sectionHasError.interaction}
                  >
                    {t('dashboard.interactionTab', '交互')}
                  </ConfigSectionTabLabel>
                ),
              },
            ]}
          />
        ) : null}

        <Form.Item name="sceneWidgetType" hidden>
          <Input />
        </Form.Item>

        <div className={activeSection === 'data' ? undefined : 'hidden'}>

        {isApplication3D ? <Application3DWallFields /> : null}

        {isNetworkStatusTopology ? (
          <NetworkStatusTopologyDataFields
            t={t}
            nodeLimit={networkTopoNodeLimit}
            listedOptions={networkTopologyConfig.instanceOptions}
            instanceTotal={networkTopologyConfig.instanceTotal}
            instancePage={networkTopologyConfig.instancePage}
            instancePageSize={networkTopologyConfig.instancePageSize}
            instanceKeyword={networkTopologyConfig.instanceKeyword}
            instancesLoading={networkTopologyConfig.instancesLoading}
            modelsLoading={networkTopologyConfig.modelsLoading}
            modelFilter={networkTopologyConfig.modelFilter}
            modelOptions={networkTopologyConfig.modelOptions}
            onModelFilterChange={networkTopologyConfig.handleModelFilterChange}
            onSearch={networkTopologyConfig.handleInstanceSearch}
            onPageChange={networkTopologyConfig.handleInstancePageChange}
          />
        ) : isRelatedTopology ? (
          <section>
            <ConfigSectionTitle>
              {t('dashboard.dataConfigSection', '数据配置')}
            </ConfigSectionTitle>
            <RelatedTopologyAssetField open={open} enabled={isRelatedTopology} />
          </section>
        ) : isApplicationTopology ? (
          <section>
            <ConfigSectionTitle>
              {t('dashboard.dataConfigSection', '数据配置')}
            </ConfigSectionTitle>
            <div className="mb-6">
              <ConfigSectionTitle>
                {t('dashboard.unifiedFilterLinkage')}
              </ConfigSectionTitle>
              <ApplicationTopologyFilterLinkage definitions={previewFilterDefinitions} />
            </div>
          </section>
        ) : isRoom3D ? (
          <section>
            <ConfigSectionTitle>
              {t('dashboard.dataConfigSection', '数据配置')}
            </ConfigSectionTitle>
            <div className="mb-6">
              <ConfigSectionTitle>
                {t('dashboard.unifiedFilterLinkage')}
              </ConfigSectionTitle>
              <Room3DFilterLinkage definitions={previewFilterDefinitions} />
            </div>
            <ConfigSectionTitle>
              {t('dashboard.room3DRackTopSection')}
            </ConfigSectionTitle>
            <Room3DRackTopFields />
          </section>
        ) : isSceneWidget ? null : (
          <WidgetQueryFields
            t={t}
            selectedDataSource={selectedDataSource}
            effectiveDataSource={effectiveDataSource}
            hasQueryParams={hasQueryParams}
            shouldShowUnifiedFilterSection={shouldShowUnifiedFilterSection}
            hasUnifiedFilterBindings={hasUnifiedFilterBindings}
            previewFilterDefinitions={previewFilterDefinitions}
            filterBindings={filterBindings}
            globalFilters={filterDefinitions}
            globalFilterValues={unifiedFilterValues}
            dataVariables={dataVariables}
            onFilterBindingsChange={handleFilterBindingsChange}
            onEditInputConfig={handleEditInputConfig}
            canRepairOptionSource={canRepairOptionSource}
            onParamOptionsResolved={(param, options) =>
              reconcileParamWithOptions(param.name, options)
            }
          >
            {isTableLikeChartType && (
              <TableSettingsSection
                t={t}
                displayColumns={tableConfig.displayColumns}
                displayColumnOptions={displayColumnOptions}
                filterFields={tableConfig.filterFields}
                filterFieldOptions={filterFieldOptions}
                showFilterFields={showTableFilterFields}
                showColumnCellStyle={chartType === 'table'}
                invalidConfiguredFieldKeys={invalidConfiguredFieldKeys}
                isProbingColumns={tableConfig.isProbingColumns}
                paramsChangedAfterProbe={tableConfig.paramsChangedAfterProbe}
                displayColumnsError={tableConfig.displayColumnsError}
                onAddFilterField={markConfigEdit(tableConfig.handleAddFilterField)}
                onDeleteFilterField={markConfigEdit(tableConfig.handleDeleteFilterField)}
                onFilterFieldChange={markConfigEdit(tableConfig.handleFilterFieldChange)}
                onAddDisplayColumn={markConfigEdit(tableConfig.handleAddDisplayColumn)}
                onDeleteDisplayColumn={markConfigEdit(tableConfig.handleDeleteDisplayColumn)}
                onDisplayColumnChange={markConfigEdit(tableConfig.handleDisplayColumnChange)}
                onDisplayColumnStyleChange={markConfigEdit(
                  tableConfig.handleDisplayColumnStyleChange,
                )}
                onDisplayColumnKeyBlur={markConfigEdit(tableConfig.handleDisplayColumnKeyBlur)}
                onDisplayColumnDragEnd={markConfigEdit(tableConfig.handleDisplayColumnDragEnd)}
                onReProbeColumns={markConfigEdit(tableConfig.handleReProbeColumns)}
                onAddNewFilterField={markConfigEdit(() =>
                  tableConfig.setFilterFields([
                    ...tableConfig.filterFields,
                    tableConfig.createDefaultFilterField(),
                  ])
                )}
                onAddNewDisplayColumn={markConfigEdit(() =>
                  tableConfig.setDisplayColumns([
                    ...tableConfig.displayColumns,
                    tableConfig.createDefaultDisplayColumn(),
                  ])
                )}
              />
            )}

            {chartType === 'single' && (
              <SingleValueSettingsSection
                t={t}
                sectionTitle=""
                selectedDataSource={selectedDataSource}
                singleValueTreeData={singleValueConfig.singleValueTreeData}
                selectedFields={singleValueConfig.selectedFields}
                loadingSingleValueData={loadingRoleFields}
                thresholdColors={singleValueConfig.thresholdColors}
                onFetchSingleValueDataFields={fetchRoleFields}
                onSingleValueFieldChange={markConfigEdit(
                  singleValueConfig.handleSingleValueFieldChange,
                )}
                onThresholdChange={markConfigEdit(singleValueConfig.handleThresholdChange)}
                onThresholdBlur={markConfigEdit(singleValueConfig.handleThresholdBlur)}
                onAddThreshold={markConfigEdit(singleValueConfig.addThreshold)}
                onRemoveThreshold={markConfigEdit(singleValueConfig.removeThreshold)}
                compareAvailable={singleValueConfig.compareAvailable}
                showDescriptionField
              />
            )}

            {chartType === 'gauge' && (
              <GaugeSettingsSection
                t={t}
                sectionTitle=""
                selectedDataSource={selectedDataSource}
                singleValueTreeData={singleValueConfig.singleValueTreeData}
                selectedFields={singleValueConfig.selectedFields}
                loadingSingleValueData={loadingRoleFields}
                thresholdColors={singleValueConfig.thresholdColors}
                onFetchSingleValueDataFields={fetchRoleFields}
                onSingleValueFieldChange={markConfigEdit(
                  singleValueConfig.handleSingleValueFieldChange,
                )}
                onThresholdChange={markConfigEdit(singleValueConfig.handleThresholdChange)}
                onThresholdBlur={markConfigEdit(singleValueConfig.handleThresholdBlur)}
                onAddThreshold={markConfigEdit(singleValueConfig.addThreshold)}
                onRemoveThreshold={markConfigEdit(singleValueConfig.removeThreshold)}
                compareAvailable={singleValueConfig.compareAvailable}
              />
            )}

            {chartType === 'nodeGraph' && (
              <NodeGraphSettingsSection
                t={t}
                sectionTitle=""
                selectedDataSource={selectedDataSource}
                fieldOptions={roleFieldOptions}
                valueFieldOptions={roleFieldOptions}
                loadingFields={loadingRoleFields}
                onRefreshFields={fetchRoleFields}
              />
            )}

            {chartType === 'composedLineBar' && ([0, 1] as const).map((slot) => (
              <div key={slot} className={slot === composedSlot ? undefined : 'hidden'}>
                <ComposedLineBarFields
                  t={t}
                  slot={slot}
                  dataSources={dataSources}
                  filterDefinitions={filterDefinitions}
                  globalFilterValues={unifiedFilterValues}
                  ensureDataSource={ensureDataSource}
                  onPickDataSource={(picked) => {
                    setComposedPickSlot(picked);
                    setDataSourceSelectorVisible(true);
                  }}
                />
              </div>
            ))}

            {chartRoleFields.length > 0 && (
              <ChartRoleFieldsSection
                t={t}
                selectedDataSource={selectedDataSource}
                options={roleFieldOptions}
                valueOptions={lineBarValueOptions}
                roles={chartRoleFields}
                loadingFields={loadingRoleFields}
                onRefreshFields={fetchRoleFields}
              />
            )}

            {(chartType === 'line' || chartType === 'bar') && (
              <LineBarOverlayFields
                t={t}
                chartType={chartType}
                selectedDataSource={selectedDataSource}
                options={lineBarValueOptions}
                fieldOptions={roleFieldOptions}
                loadingFields={loadingRoleFields}
                resetToken={open ? configReloadKey : 'closed'}
              />
            )}

            {chartType === 'pie' && (
              <PieScalarFieldsSection
                t={t}
                options={roleFieldOptions}
                disabled={!selectedDataSource || loadingRoleFields}
              />
            )}

            {showValueFormat && (
              <section className="mb-6 space-y-4">
                <ConfigSectionTitle>
                  {t(numericSettingsLabelKey(chartType, overlayRightAxisOn))}
                </ConfigSectionTitle>
                <ValueFormatConfigSection t={t} />
                {chartType === 'multiValue' && (
                  <>
                    <ThresholdColorConfigSection
                      t={t}
                      thresholdColors={singleValueConfig.thresholdColors}
                      onThresholdChange={markConfigEdit(singleValueConfig.handleThresholdChange)}
                      onThresholdBlur={markConfigEdit(singleValueConfig.handleThresholdBlur)}
                      onAddThreshold={markConfigEdit(singleValueConfig.addThreshold)}
                      onRemoveThreshold={markConfigEdit(singleValueConfig.removeThreshold)}
                      allowEmpty
                    />
                    <Form.Item
                      label={t('topology.nodeConfig.valueMappings')}
                      name="valueMappings"
                    >
                      <ValueMappingsConfigSection t={t} />
                    </Form.Item>
                  </>
                )}
              </section>
            )}

            {chartType === 'eventTimeline' && (
              <div className="grid grid-cols-2 gap-x-4">
                <Form.Item
                  className="min-w-0"
                  label={t('dashboard.eventTimelineSortOrder')}
                  name={['eventTimeline', 'sortOrder']}
                  initialValue="desc"
                >
                  <Select
                    className="w-full"
                    options={[
                      { label: t('dashboard.eventTimelineSortDesc'), value: 'desc' },
                      { label: t('dashboard.eventTimelineSortAsc'), value: 'asc' },
                    ]}
                  />
                </Form.Item>
              </div>
            )}

            {chartType === 'radar' && (
              <RadarSettingsSection
                t={t}
                availableFields={availableFields}
              />
            )}

            {chartType === 'topN' && (
              <TopNSettingsSection
                t={t}
                sectionTitle=""
                selectedDataSource={selectedDataSource}
                topNLabelFieldOptions={roleFieldOptions}
                topNValueFieldOptions={roleFieldOptions}
                loadingFields={loadingRoleFields}
                onRefreshFields={fetchRoleFields}
              />
            )}

            {chartType !== 'cardList' ? (
              <ChartDisplayFields t={t} chartType={chartType} surface={surface} />
            ) : null}

            {chartType === 'cardList' && (
              <>
                <CardListSettingsSection
                  key={resolveCardListSettingsRemountKey(widgetItem)}
                  t={t}
                  availableFields={availableFields}
                  previewRawData={previewRawData}
                  loadingFields={loadingRoleFields}
                  onRefreshFields={fetchRoleFields}
                  resetToken={open ? configReloadKey : 'closed'}
                />
                <ChartDisplayFields t={t} chartType={chartType} surface={surface} />
              </>
            )}
          </WidgetQueryFields>
        )}
        </div>

        {chartType === 'single' && showSingleValueStyle ? (
          <div className={activeSection === 'singleStyle' ? undefined : 'hidden'}>
            <SingleValueStyleSection t={t} />
          </div>
        ) : null}

        <div className={activeSection === 'interaction' ? undefined : 'hidden'}>
          {chartType === 'composedLineBar' ? ([0, 1] as const).map((slot) => (
            <div key={slot} className={slot === composedSlot ? undefined : 'hidden'}>
              <InteractionLinkSection
                t={t}
                chartType={(watchedFormValues?.sources?.[slot] as { chartType?: string } | undefined)?.chartType || 'line'}
                definitions={filterDefinitions}
                rawData={composedSlotRows(previewRawData, slot)}
                fieldConfig={watchedFormValues?.sources?.[slot] as ValueConfig | undefined}
                titleLinkUnavailable={surface === 'screen' && screenFrame === 'bare'}
                namePrefix={COMPOSED_INTERACTION_PREFIX[slot]}
              />
            </div>
          )) : (
            <InteractionLinkSection
              t={t}
              chartType={watchedFormValues?.sceneWidgetType || chartType}
              definitions={filterDefinitions}
              rawData={previewRawData}
              fieldConfig={watchedFormValues}
              titleLinkUnavailable={surface === 'screen' && screenFrame === 'bare'}
            />
          )}
        </div>

      </Form>
        </div>
      </div>
      <ComponentSelector
        visible={dataSourceSelectorVisible}
        onCancel={() => setDataSourceSelectorVisible(false)}
        onOpenConfig={handleDataSourceChangeFromSelector}
        surface={surface}
      />
      <ParamInputConfigEditor
        key={editingInputConfigParam?.name ?? 'closed'}
        open={editingInputConfigParam !== null}
        variant={
          editingInputConfigParam?.type === 'conditionFilter'
          || editingInputConfigParam?.inputConfig?.control === 'conditionFilter'
            ? 'conditionFields'
            : 'param'
        }
        value={editingInputConfigParam?.inputConfig}
        dataVariables={dataVariables?.map((item) => ({ id: item.id, name: item.name || item.id }))}
        onCreateDataVariable={onCreateDataVariable}
        onConfirm={handleInputConfigConfirm}
        onCancel={() => setEditingInputConfigParam(null)}
        excludeSourceIds={selectedDataSource ? [selectedDataSource.id] : []}
        componentSwitchEnabled={supportsComponentSwitch(chartType)}
        componentSwitchOwner={componentSwitchOwner}
        editingParamName={editingInputConfigParam?.name}
        {...optionQueryEditorContext(
          effectiveDataSource?.params ?? [],
          filterDefinitions,
          editingInputConfigParam?.name,
        )}
      />
    </>
  );

  const withDataVariables = (node: React.ReactNode) => (
    <DataVariableRuntimeProvider
      variables={dataVariables ?? []}
      referencedValues={watchedFormValues}
      filterValues={unifiedFilterValues}
      scopeKey={builtinNamespaceId}
      prepareParams={(variable, params) => {
        const source = dataSourceManager.dataSources.find((item) => item.id === variable.dataSourceId);
        const shaped = buildDataVariableRequestParams({
          variable,
          resolvedParams: params,
          dataSource: source,
          filterValues: unifiedFilterValues,
          filterDefinitions,
        });
        return withDatasourceNamespace(shaped, source?.namespaces, builtinNamespaceId);
      }}
    >
      {node}
    </DataVariableRuntimeProvider>
  );

  const confirmLabel = variant === 'panel' && surface === 'screen'
    ? t('opsAnalysis.screen.applyConfig')
    : t('common.confirm');

  if (variant === 'panel') {
    return withDataVariables(
      <>
        {previewHost && previewAside
          ? createPortal(previewAside, previewHost)
          : null}
        <div
          className="flex h-full min-h-0 flex-1 flex-col bg-(--color-bg)"
          data-testid="widget-config-panel"
        >
          {configInner}
          <div className="flex shrink-0 items-center justify-between gap-2 border-t border-(--color-border-1) px-4 py-3">
            <div>{previewToggleButton}</div>
            <div className="flex items-center gap-2">
              <Button data-testid="widget-config-cancel" onClick={handleClose}>
                {t('common.cancel')}
              </Button>
              <Button type="primary" data-testid="widget-config-apply" onClick={handleConfirm}>
                {confirmLabel}
              </Button>
            </div>
          </div>
        </div>
      </>
    );
  }

  return withDataVariables(
    <Drawer
      title={t('dashboard.viewConfig')}
      placement="right"
      width={drawerWidth}
      open={open}
      maskClosable={false}
      onClose={handleClose}
      styles={{
        body: {
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          padding: 0,
        },
        footer: {
          padding: '12px 24px',
          borderTop: '1px solid var(--color-border-1)',
        },
      }}
      footer={
        <div className="flex items-center justify-between">
          <div>{previewToggleButton}</div>
          <div className="flex items-center gap-2">
            <Button data-testid="widget-config-cancel" onClick={handleClose}>
              {t('common.cancel')}
            </Button>
            <Button type="primary" data-testid="widget-config-apply" onClick={handleConfirm}>
              {confirmLabel}
            </Button>
          </div>
        </div>
      }
    >
      {configInner}
    </Drawer>
  );
};

export default ViewConfig;
