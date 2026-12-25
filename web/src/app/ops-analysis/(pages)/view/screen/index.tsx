"use client";

import {
  forwardRef,
  memo,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type SetStateAction,
} from "react";
import { Badge, message, Modal, Select, Tabs } from "antd";
import { v4 as uuidv4 } from "uuid";
import { WidgetCsvExportRegistryProvider, notifyWidgetCsvExportNotStarted, useWidgetCsvExportRegistryState } from "@/app/ops-analysis/context/widgetCsvExportRegistry";
import { FilterTemplateProvider } from "@/app/ops-analysis/context/filterTemplate";
import { InteractionSurfaceProvider } from "@/app/ops-analysis/context/interactionSurface";
import { useTranslation } from "@/utils/i18n";
import { useAiPageContext } from "@/components/ai-page-context";
import { registerToolResultHandler } from "@/components/ai-tool-results/registry";
import { claimToolCall } from "@/app/ops-analysis/utils/dashboardToolResult";
import { screenContextSections } from "@/app/ops-analysis/utils/screenEditContext";
import { proposalTargetsScreen } from "@/app/ops-analysis/utils/applyScreenProposal";
import { acceptScreenAiWrite } from "@/app/ops-analysis/utils/screenAiWrite";
import { diffScreenWrite } from "@/app/ops-analysis/utils/screenWriteDiff";
import { SCREEN_APPLY_TOOL, readScreenApplyAction } from "@/app/ops-analysis/utils/screenToolResult";
import { proposalSkipMessageParts } from "@/app/ops-analysis/utils/proposalSkipNotice";
import { createCanvasWrites, presentAnalysisTurn } from "@/app/ops-analysis/utils/analysisTurnNotice";
import { createCanvasIdentity } from "@/app/ops-analysis/utils/analysisWriteIdentity";
import { changedAppliedIds, diffCanvasWrite } from "@/app/ops-analysis/utils/canvasWriteDiff";
import { grantAllowsCanvasField, restoreCanvasByGrant } from "@/app/ops-analysis/utils/canvasWriteGrant";
import { useScreenApi } from "@/app/ops-analysis/api/screen";
import { readPlaybackInitialDetail, usePlaybackInitialDetail } from "@/app/ops-analysis/context/playbackInitialDetail";
import { useDirectoryApi } from "@/app/ops-analysis/api";
import useBtnPermissions from "@/hooks/usePermissions";
import { useCanvasPeriodicRefresh } from "@/app/ops-analysis/hooks/useCanvasPeriodicRefresh";
import { canvasPeriodicRefreshEnabled } from "@/app/ops-analysis/utils/canvasPlaybackRefresh";
import { canPersistCanvasRefreshInterval, normalizeCanvasRefreshInterval } from "@/app/ops-analysis/utils/canvasRefreshInterval";
import type { CanvasRuntimeRefreshCause } from "@/app/ops-analysis/utils/canvasRefreshTimer";
import { useCanvasShareAction } from "@/app/ops-analysis/hooks/useCanvasShareAction";
import {
  UnifiedFilterBar,
  UnifiedFilterConfigModal,
} from "@/app/ops-analysis/components/unifiedFilter";
import { useOpsAnalysis } from "@/app/ops-analysis/context/common";
import { useShareOrganization } from "@/app/ops-analysis/context/shareOrganization";
import { useDashboardSelectedGroup } from "@/app/ops-analysis/hooks/useDashboardModuleAccess";
import {
  applySelectedOrganizationToFilterValues,
  isOrganizationFilterDefinition,
  resolveCanvasOrganizationId,
} from "@/app/ops-analysis/utils/unifiedFilterState";
import { useCanvasResources } from "@/app/ops-analysis/hooks/useCanvasResources";
import { useDataSourceManager } from "@/app/ops-analysis/hooks/useDataSource";
import {
  areScreenDataConfigPropsEqual,
  isScreenPreviewHostVisible,
  screenPreviewHostClassName,
} from "./utils/screenDataConfigProps";
import { useOpsAnalysisQueryState } from "@/app/ops-analysis/hooks/useOpsAnalysisQueryState";
import {
  collectScreenDataSourceIds,
  collectScreenNamespaceIds,
} from "@/app/ops-analysis/utils/canvasResources";
import type {
  ComponentSelectorConfigItem,
  FilterValue,
  LayoutItem,
  UnifiedFilterDefinition,
  WidgetConfig,
} from "@/app/ops-analysis/types/dashBoard";
import type { SingleValueStyleConfig } from "@/app/ops-analysis/utils/singleValueStyle";
import type {
  ScreenDecorationPresetId,
  ScreenDecorationType,
  ScreenItem,
  ScreenProps,
  ScreenShapeKind,
  ScreenTitleFramePresetId,
  ScreenViewSets,
  ScreenViewportConfig,
  ScreenWidgetItem,
} from "@/app/ops-analysis/types/screen";
import {
  AppViewFullscreenExit,
  useAppViewFullscreen,
} from "@/app/ops-analysis/components/appFullscreen";
import ViewWorkspace from "../components/viewWorkspace";
import ScreenCanvas from "./components/screenCanvas";
import {
  ScreenItemContextMenu,
  buildScreenItemMenu,
  type ScreenItemMenuKey,
} from "./components/screenItemMenu";
import { resolveScreenItemMenuMode } from "@/app/ops-analysis/utils/widgetCsvMenu";
import ScreenToolbar from "./components/screenToolbar";
import ScreenDisplayGrantModal from "./components/screenDisplayGrantModal";
import { ScreenInspectorPane } from "./components/screenInspectorPane";
import {
  ScreenCanvasSettings,
  ScreenElementPalette,
  ScreenStyleInspector,
} from "./components/screenEditorPanels";
import DashboardSubscriptionModal from "@/app/ops-analysis/components/dashboardSubscriptionModal";
import { getScreenTheme } from "./utils/screenTheme";
import {
  addConfiguredScreenWidget,
  buildFiltersFromScreenItems,
  deleteScreenItem,
  getDefaultScreenWidgetAppearance,
  isScreenWidgetChartType,
  moveScreenItem,
  normalizeScreenWidgetAppearance,
  resolveScreenWidgetAppearance,
  resizeScreenItem,
  syncScreenFilterBindings,
  updateScreenItemConfig,
} from "./utils/layoutUtils";
import {
  createScreenChromeFromDrag,
  createScreenClockItem,
  createScreenDecorationItem,
  createScreenShapeItem,
  createScreenTextItem,
  createScreenTitleFrameItem,
  isScreenTitleFrameItem,
  isScreenWidgetItem,
  placeScreenItemAtPoint,
  type ScreenChromeDragPayload,
} from "./utils/screenItems";
import { copyScreenChromeItem } from "./utils/copyScreenItem";
import { copyScreenWidget } from "@/app/ops-analysis/utils/widgetCopy";
import { relabelBuiltinRoom3DFilter } from "@/app/ops-analysis/utils/room3DScreenFilter";
import { relabelApplicationTopologyFilters } from "@/app/ops-analysis/utils/applicationTopologyCanvasFilter";
import {
  closeScreenFieldEdit,
  commitScreenEdit,
  confirmScreenHistory,
  createScreenEditSession,
  requestScreenHistory,
  screenHistoryShortcut,
  screenInspectorAfterReplace,
  screenItemFieldKey,
  type ScreenGeometryField,
  screenViewportFieldKey,
  screenViewSetsAfterResizeStop,
  syncScreenEditInspector,
  type ScreenEditDocument,
  type ScreenEditInspector,
  type ScreenEditSession,
  type ScreenHistoryAction,
} from "./utils/screenEditHistory";
import {
  moveScreenItemLayer,
  moveScreenItemToIndex,
  type ScreenLayerAction,
} from "./utils/screenLayer";
import {
  buildDefaultScreenViewSets,
  normalizeScreenViewSets,
  updateScreenViewport,
} from "./utils/viewport";
import ViewConfig from "@/app/ops-analysis/components/widgetConfig";
import DataVariableModal from "@/app/ops-analysis/components/dataVariableModal";
import { DataVariableRuntimeProvider, withDatasourceNamespace } from "@/app/ops-analysis/context/dataVariableRuntime";
import { buildDataVariableRequestParams } from "@/app/ops-analysis/utils/widgetDataTransform";
import { readDataVariables, type DataVariable } from "@/app/ops-analysis/utils/dataVariable";
import ViewSelector from "@/app/ops-analysis/components/widgetSelector";
import { mergeScreenWidgetValueConfig } from "@/app/ops-analysis/components/widgetConfig/utils/submitConfig";
import { useCanvasDraft } from "@/app/ops-analysis/hooks/useCanvasDraft";
import {
  restoreDraftRefreshInterval,
  toCanvasDraftResourceId,
  type CanvasDraftPayload,
} from "@/app/ops-analysis/api/canvasDraft";
import { bindCanvasDraftControls } from "@/app/ops-analysis/components/canvasDraftControls";
import { screenWidgetDataKey } from "./utils/screenWidgetDataKey";
import { isSameScreenDataTarget } from "./utils/screenSelection";
import { isSceneWidgetType } from "@/app/ops-analysis/types/sceneWidgetCapability";

export interface ScreenRef {
  hasUnsavedChanges: () => boolean;
}

interface ScreenQuerySnapshot {
  definitions: UnifiedFilterDefinition[];
  filterValues: Record<string, FilterValue>;
  appliedFilterValues: Record<string, FilterValue>;
  namespaceDraftId?: number;
  appliedNamespaceId?: number;
  organizationId?: string | number | null;
}

const ScreenDataConfig = memo(
  function ScreenDataConfig({
    item,
    dataSourceManager,
    builtinNamespaceId,
    filterDefinitions,
    unifiedFilterValues,
    configSection,
    onConfigSectionChange,
    onSectionErrorsChange,
    screenFrame,
    previewSingleStyle,
    previewHost,
    dataVariables,
    onCreateDataVariable,
    onDirtyChange,
    onConfirm,
    onClose,
    canRepairOptionSource,
  }: {
    item: LayoutItem;
    dataSourceManager: ReturnType<typeof useDataSourceManager>;
    builtinNamespaceId?: number;
    filterDefinitions?: UnifiedFilterDefinition[];
    unifiedFilterValues?: Record<string, FilterValue>;
    configSection?: "data" | "interaction";
    onConfigSectionChange?: (section: "data" | "interaction") => void;
    onSectionErrorsChange?: (errors: {
      data: boolean;
      singleStyle: boolean;
      interaction: boolean;
    }) => void;
    screenFrame?: "panel" | "bare";
    previewSingleStyle?: SingleValueStyleConfig;
    previewHost?: HTMLElement | null;
    dataVariables?: DataVariable[];
    onCreateDataVariable?: (variable: DataVariable) => void;
    onDirtyChange?: (dirty: boolean) => void;
    onConfirm?: (values: WidgetConfig) => void | false;
    onClose?: () => void;
    canRepairOptionSource?: boolean;
  }) {
    return (
      <ViewConfig
        open
        variant="panel"
        configSection={configSection}
        onConfigSectionChange={onConfigSectionChange}
        onSectionErrorsChange={onSectionErrorsChange}
        screenFrame={screenFrame}
        previewSingleStyle={previewSingleStyle}
        previewHost={previewHost}
        item={item}
        dataSourceManager={dataSourceManager}
        showChartThemeMode={false}
        surface="screen"
        showSingleValueStyle={false}
        builtinNamespaceId={builtinNamespaceId}
        filterDefinitions={filterDefinitions}
        unifiedFilterValues={unifiedFilterValues}
        dataVariables={dataVariables}
        onCreateDataVariable={onCreateDataVariable}
        onDirtyChange={onDirtyChange}
        onConfirm={onConfirm}
        onClose={onClose}
        canRepairOptionSource={canRepairOptionSource}
      />
    );
  },
  areScreenDataConfigPropsEqual,
);

const Screen = forwardRef<ScreenRef, ScreenProps>(({
  selectedScreen,
  shareMode = false,
  playbackMode = false,
  playbackFullscreen = false,
  onEditingChange,
}, ref) => {
  const onEditingChangeRef = useRef(onEditingChange);
  onEditingChangeRef.current = onEditingChange;
  useEffect(() => {
    return () => {
      onEditingChangeRef.current?.(false);
    };
  }, []);
  const { t } = useTranslation();
  const labelSceneFilters = useCallback(
    <T extends { filters?: UnifiedFilterDefinition[] }>(viewSets: T) =>
      relabelApplicationTopologyFilters(
        relabelBuiltinRoom3DFilter(viewSets, t("dashboard.room3DFilterName")),
        {
          system: t("dashboard.applicationTopologyFilterName"),
          depth: t("dashboard.applicationTopologyDepth"),
        },
      ),
    [t],
  );
  const csvExportRegistry = useWidgetCsvExportRegistryState();
  const resolveFilterTextRef = useRef<(text?: string | null) => string>((text) => text ?? '');
  const { getScreenDetail, saveScreen } = useScreenApi();
  const { updateItem } = useDirectoryApi();
  const { hasPermission } = useBtnPermissions();
  const { shareLoading, openShare } = useCanvasShareAction('screen');
  const { namespaceList } = useOpsAnalysis();
  const selectedGroup = useDashboardSelectedGroup(shareMode);
  const shareOrganization = useShareOrganization();
  const selectedOrganizationId = resolveCanvasOrganizationId({
    shareMode,
    shareSpaceId: shareOrganization?.spaceId,
    selectedGroupId: selectedGroup?.id,
  });
  const selectedOrganizationIdRef = useRef(selectedOrganizationId);
  selectedOrganizationIdRef.current = selectedOrganizationId;
  const previousOrganizationIdRef = useRef(selectedOrganizationId);
  const dataSourceManager = useDataSourceManager();
  const { dataSources } = dataSourceManager;
  const { syncCanvasResources } = useCanvasResources();
  const queryState = useOpsAnalysisQueryState();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const [canUndo, setCanUndo] = useState(false);
  const [canRedo, setCanRedo] = useState(false);
  const [historyNavEpoch, setHistoryNavEpoch] = useState(0);
  const [subscriptionModalVisible, setSubscriptionModalVisible] =
    useState(false);
  const [displayModalVisible, setDisplayModalVisible] = useState(false);
  const [filterConfigOpen, setFilterConfigOpen] = useState(false);
  const [dataVariableOpen, setDataVariableOpen] = useState(false);
  const [dataVariableDraft, setDataVariableDraft] = useState<DataVariable | null>(null);
  const [widgetSelectorOpen, setWidgetSelectorOpen] = useState(false);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [inspectorCollapsed, setInspectorCollapsed] = useState(false);
  const [widgetPreviewHost, setWidgetPreviewHost] = useState<HTMLDivElement | null>(null);
  const bindWidgetPreviewHost = useCallback((node: HTMLDivElement | null) => {
    setWidgetPreviewHost(node);
  }, []);
  const [itemMenu, setItemMenu] = useState<{
    itemId: string;
    x: number;
    y: number;
  } | null>(null);
  const [inspectorTab, setInspectorTab] = useState<"style" | "data" | "interaction">("style");
  const [configSectionErrors, setConfigSectionErrors] = useState({
    data: false,
    interaction: false,
  });
  const handleSectionErrorsChange = useCallback((
    errors: { data: boolean; interaction: boolean },
  ) => {
    setConfigSectionErrors((current) => (
      current.data === errors.data && current.interaction === errors.interaction
        ? current
        : { data: errors.data, interaction: errors.interaction }
    ));
  }, []);
  useEffect(() => {
    setConfigSectionErrors((current) => (
      current.data || current.interaction
        ? { data: false, interaction: false }
        : current
    ));
  }, [selectedItemId]);
  const [dataFormDirty, setDataFormDirty] = useState(false);
  const [pendingConfigItem, setPendingConfigItem] =
    useState<ComponentSelectorConfigItem | null>(null);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [refreshCause, setRefreshCause] =
    useState<CanvasRuntimeRefreshCause>("initial");
  const [savedRefreshInterval, setSavedRefreshInterval] = useState(0);
  const [viewSets, setViewSets] = useState<ScreenViewSets>(
    buildDefaultScreenViewSets,
  );
  const [savedViewSets, setSavedViewSets] = useState<ScreenViewSets>(
    buildDefaultScreenViewSets,
  );
  const [draftViewSets, setDraftViewSetsState] = useState<ScreenViewSets>(
    buildDefaultScreenViewSets,
  );
  const draftViewSetsRef = useRef(draftViewSets);
  draftViewSetsRef.current = draftViewSets;
  const filtersRef = useRef(queryState.definitions);
  filtersRef.current = queryState.definitions;
  const sessionRef = useRef<ScreenEditSession | null>(null);
  const inspectorRef = useRef<ScreenEditInspector>({
    selectedItemId: null,
    inspectorTab: "style",
    dataConfigOpen: false,
  });
  const pendingResizeRef = useRef<{
    itemId: string;
    before: ScreenViewSets;
    size: { w: number; h: number };
  } | null>(null);
  const historyCommitRef = useRef<(document: ScreenEditDocument) => void>(() => {});
  inspectorRef.current = {
    selectedItemId,
    inspectorTab,
    dataConfigOpen: inspectorTab !== "style" || pendingConfigItem != null,
  };
  const setDraftViewSets = useCallback((updater: SetStateAction<ScreenViewSets>) => {
    const next =
      typeof updater === "function"
        ? updater(draftViewSetsRef.current)
        : updater;
    draftViewSetsRef.current = next;
    setDraftViewSetsState(next);
  }, []);
  const [editQuerySnapshot, setEditQuerySnapshot] =
    useState<ScreenQuerySnapshot | null>(null);
  const { isFullscreen, enterFullscreen, exitFullscreen } =
    useAppViewFullscreen();

  const activeViewSets = editMode ? draftViewSets : viewSets;
  const selectedItem = useMemo(
    () => activeViewSets.items.find((item) => item.id === selectedItemId) ?? null,
    [activeViewSets.items, selectedItemId],
  );
  const currentConfigItem = useMemo(
    () =>
      selectedItem && isScreenWidgetItem(selectedItem) ? selectedItem : null,
    [selectedItem],
  );
  const currentConfigItemRef = useRef(currentConfigItem);
  currentConfigItemRef.current = currentConfigItem;
  const currentWidgetDataKey = currentConfigItem
    ? screenWidgetDataKey(currentConfigItem)
    : "";
  const currentViewConfigItem = useMemo<LayoutItem | null>(() => {
    const source = currentConfigItemRef.current;
    if (!source) return null;
    return {
      i: source.id,
      x: 0,
      y: 0,
      w: 1,
      h: 1,
      name: source.title || source.chartType,
      valueConfig: {
        ...source.valueConfig,
        chartType: source.chartType,
        appearance: normalizeScreenWidgetAppearance(
          source.valueConfig?.appearance,
        ),
      },
    };
  }, [currentWidgetDataKey]);
  const pendingViewConfigItem = useMemo(
    () =>
      pendingConfigItem
        ? {
          // 还没落到画布上，没有稳定 id。临时 i 跟着所选图表变，预览才会在切换类型时收起。
          // 确定保存只提交表单 WidgetConfig；新组件 id 由 addConfiguredScreenWidget 里的 uuid 生成。
          i: `pending:${pendingConfigItem.chartType}:${pendingConfigItem.sceneWidgetType ?? ""}`,
          x: 0,
          y: 0,
          w: pendingConfigItem.defaultWidth,
          h: pendingConfigItem.defaultHeight,
          name: pendingConfigItem.name,
          description: pendingConfigItem.desc,
          valueConfig: {
            dataSource: pendingConfigItem.dataSource,
            chartType: pendingConfigItem.chartType,
            sceneWidgetType: pendingConfigItem.sceneWidgetType,
            appearance: getDefaultScreenWidgetAppearance(
              pendingConfigItem.chartType,
            ),
            dataSourceParams: [],
          },
        }
        : null,
    [pendingConfigItem],
  );
  const namespaceOptions = useMemo(() => {
    const namespaceIds = collectScreenNamespaceIds(activeViewSets, dataSources);
    if (namespaceIds.size === 0) return [];
    return namespaceList
      .filter((namespace) => namespaceIds.has(namespace.id))
      .map((namespace) => ({
        label: namespace.name || String(namespace.id),
        value: namespace.id,
      }));
  }, [activeViewSets, dataSources, namespaceList]);
  const namespaceSelectorElement = useMemo(() => {
    if (namespaceOptions.length <= 1) return undefined;
    return (
      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-(--color-text-2) whitespace-nowrap">
          {t("namespace.title")}:
        </span>
        <Select
          value={queryState.namespaceDraftId}
          onChange={queryState.setNamespaceDraftId}
          options={namespaceOptions}
          style={{ minWidth: 160 }}
        />
      </div>
    );
  }, [
    namespaceOptions,
    queryState.namespaceDraftId,
    queryState.setNamespaceDraftId,
    t,
  ]);

  const hasUnsavedChanges = useCallback(
    () =>
      editMode &&
      JSON.stringify(draftViewSets) !== JSON.stringify(savedViewSets),
    [draftViewSets, editMode, savedViewSets],
  );

  const syncScreenCanvasResources = useCallback(
    (nextViewSets: ScreenViewSets) =>
      syncCanvasResources({
        source: nextViewSets,
        getDataSourceIds: collectScreenDataSourceIds,
        getNamespaceIds: collectScreenNamespaceIds,
      }),
    [syncCanvasResources],
  );

  const screenDraftResourceId = toCanvasDraftResourceId(selectedScreen?.data_id);
  const getScreenDraftPayload = useCallback(
    (): CanvasDraftPayload => ({
      name: selectedScreen?.name,
      desc: selectedScreen?.desc,
      view_sets: {
        ...draftViewSets,
        filters: queryState.definitions,
      },
      refresh_interval: savedRefreshInterval,
    }),
    [
      draftViewSets,
      queryState.definitions,
      savedRefreshInterval,
      selectedScreen?.desc,
      selectedScreen?.name,
    ],
  );
  const applyScreenDraftPayload = useCallback(
    (payload: CanvasDraftPayload) => {
      restoreDraftRefreshInterval(payload, setSavedRefreshInterval);
      const normalized = labelSceneFilters(
        normalizeScreenViewSets(payload.view_sets),
      );
      const loadedDefinitions = normalized.filters ?? [];
      historyCommitRef.current({
        viewSets: { ...normalized, filters: loadedDefinitions },
        filters: loadedDefinitions,
      });
      filtersRef.current = loadedDefinitions;
      queryState.resetQueryState({
        definitions: loadedDefinitions,
        organizationId: selectedOrganizationIdRef.current,
      });
      setRefreshVersion((current) => current + 1);
      setRefreshCause("manual");
      void syncScreenCanvasResources(normalized);
    },
    [labelSceneFilters, queryState, setSavedRefreshInterval, syncScreenCanvasResources],
  );
  const screenDraft = useCanvasDraft({
    resourceType: "screen",
    resourceId: screenDraftResourceId,
    enabled: Boolean(
      editMode &&
        !shareMode &&
        screenDraftResourceId &&
        !selectedScreen?.is_build_in,
    ),
    getPayload: getScreenDraftPayload,
    applyPayload: applyScreenDraftPayload,
  });

  useImperativeHandle(ref, () => ({
    hasUnsavedChanges,
  }));

  const playbackDetail = usePlaybackInitialDetail();
  const playbackDetailRef = useRef(playbackDetail);
  playbackDetailRef.current = playbackDetail;
  const playbackScreenViewRef = useRef<ReturnType<typeof normalizeScreenViewSets> | null>(null);
  useLayoutEffect(() => {
    if (!playbackMode || !selectedScreen?.data_id) {
      return;
    }
    const detail = readPlaybackInitialDetail<{
      view_sets?: unknown;
      refresh_interval?: unknown;
    }>(playbackDetail, "screen", selectedScreen.data_id);
    if (!detail) {
      playbackScreenViewRef.current = null;
      return;
    }
    const normalized = labelSceneFilters(normalizeScreenViewSets(detail.view_sets));
    playbackScreenViewRef.current = normalized;
    setViewSets(normalized);
    setSavedViewSets(normalized);
    setDraftViewSets(normalized);
    setSavedRefreshInterval(normalizeCanvasRefreshInterval(detail.refresh_interval));
    setLoading(false);
    queryState.resetQueryState({
      definitions: normalized.filters ?? [],
      organizationId: selectedOrganizationIdRef.current,
    });
  }, [
    labelSceneFilters,
    playbackDetail,
    playbackMode,
    queryState.resetQueryState,
    selectedScreen?.data_id,
  ]);

  useEffect(() => {
    sessionRef.current = null;
    pendingResizeRef.current = null;
    setCanUndo(false);
    setCanRedo(false);
    const screenId = selectedScreen?.data_id;
    if (!screenId) {
      const emptyViewSets = buildDefaultScreenViewSets();
      setViewSets(emptyViewSets);
      setSavedViewSets(emptyViewSets);
      setDraftViewSets(emptyViewSets);
      setEditMode(false);
      setSelectedItemId(null);
      setPendingConfigItem(null);
      setEditQuerySnapshot(null);
      setRefreshVersion(0);
      setRefreshCause("initial");
      setSavedRefreshInterval(0);
      queryState.resetQueryState({
        definitions: emptyViewSets.filters ?? [],
        organizationId: selectedOrganizationIdRef.current,
      });
      return;
    }

    if (playbackMode && playbackScreenViewRef.current) {
      void syncScreenCanvasResources(playbackScreenViewRef.current);
      return;
    }

    let cancelled = false;
    const detailController = new AbortController();
    setLoading(true);
    void (async () => {
      try {
        const data = await getScreenDetail(screenId, detailController.signal);
        if (cancelled) return;

        const normalized = labelSceneFilters(
          normalizeScreenViewSets(data?.view_sets),
        );
        await syncScreenCanvasResources(normalized);
        if (cancelled) return;

        setSavedRefreshInterval(
          normalizeCanvasRefreshInterval(data?.refresh_interval),
        );

        setViewSets(normalized);
        setSavedViewSets(normalized);
        setDraftViewSets(normalized);
        setEditMode(false);
        setSelectedItemId(null);
        setPendingConfigItem(null);
        setEditQuerySnapshot(null);
        queryState.resetQueryState({
          definitions: normalized.filters ?? [],
          organizationId: selectedOrganizationIdRef.current,
        });
      } catch (error) {
        if (cancelled || detailController.signal.aborted) return;
        console.error("Failed to load screen:", error);
        if (!cancelled) {
          const fallback = buildDefaultScreenViewSets();
          setViewSets(fallback);
          setSavedViewSets(fallback);
          setDraftViewSets(fallback);
          setEditMode(false);
          setSelectedItemId(null);
          setPendingConfigItem(null);
          setEditQuerySnapshot(null);
          queryState.resetQueryState({
            definitions: fallback.filters ?? [],
            organizationId: selectedOrganizationIdRef.current,
          });
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
      detailController.abort();
    };
  }, [
    getScreenDetail,
    labelSceneFilters,
    playbackMode,
    queryState.resetQueryState,
    selectedScreen?.data_id,
    syncScreenCanvasResources,
  ]);

  useEffect(() => {
    const previousOrganizationId = previousOrganizationIdRef.current;
    previousOrganizationIdRef.current = selectedOrganizationId;
    if (selectedOrganizationId === undefined || queryState.definitions.length === 0) {
      return;
    }
    if (previousOrganizationId === selectedOrganizationId) {
      return;
    }
    const nextFilterValues = applySelectedOrganizationToFilterValues(
      queryState.definitions,
      queryState.filterValues,
      selectedOrganizationId,
    );
    const nextAppliedValues = applySelectedOrganizationToFilterValues(
      queryState.definitions,
      queryState.appliedFilterValues,
      selectedOrganizationId,
    );
    const unchanged = queryState.definitions
      .filter((definition) => definition.enabled && isOrganizationFilterDefinition(definition))
      .every((definition) => (
        nextFilterValues[definition.id] === queryState.filterValues[definition.id]
        && nextAppliedValues[definition.id] === queryState.appliedFilterValues[definition.id]
      ));
    queryState.applyOrganizationChange(
      selectedOrganizationId,
      unchanged ? queryState.filterValues : nextFilterValues,
      unchanged ? queryState.appliedFilterValues : nextAppliedValues,
      !unchanged,
    );
  }, [
    queryState.appliedFilterValues,
    queryState.applyOrganizationChange,
    queryState.definitions,
    queryState.filterValues,
    selectedOrganizationId,
  ]);

  useEffect(() => {
    if (!selectedScreen?.data_id || !editMode) return;
    void syncScreenCanvasResources(activeViewSets);
  }, [activeViewSets, editMode, selectedScreen?.data_id, syncScreenCanvasResources]);

  useEffect(() => {
    if (namespaceOptions.length === 0) {
      queryState.setNamespaceDraftId(undefined);
      queryState.setAppliedNamespaceId(undefined);
      return;
    }

    const fallback = namespaceOptions[0]?.value;
    const hasDraft = namespaceOptions.some(
      (option) => option.value === queryState.namespaceDraftId,
    );
    const hasApplied = namespaceOptions.some(
      (option) => option.value === queryState.appliedNamespaceId,
    );

    if (!hasDraft) {
      queryState.setNamespaceDraftId(fallback);
    }
    if (!hasApplied) {
      queryState.setAppliedNamespaceId(fallback);
    }
  }, [
    namespaceOptions,
    queryState.appliedNamespaceId,
    queryState.namespaceDraftId,
    queryState.setAppliedNamespaceId,
    queryState.setNamespaceDraftId,
  ]);

  const projectDocument = useCallback((viewSets: ScreenViewSets, confirmedWidgetId?: string): ScreenEditDocument => {
    const filters = labelSceneFilters({
      filters: buildFiltersFromScreenItems({
        viewSets,
        confirmedWidgetId,
        previousDefinitions: filtersRef.current,
        dataSources,
      }),
    }).filters ?? [];
    return {
      filters,
      viewSets: syncScreenFilterBindings(viewSets, filters, dataSources),
    };
  }, [dataSources, labelSceneFilters]);

  const rememberSession = useCallback((next: ScreenEditSession) => {
    sessionRef.current = next;
    setDraftViewSets(next.document.viewSets);
    if (JSON.stringify(next.document.filters) !== JSON.stringify(filtersRef.current)) {
      filtersRef.current = next.document.filters;
      queryState.setDefinitions(next.document.filters);
    }
    setCanUndo(next.canUndo);
    setCanRedo(next.canRedo);
  }, [queryState.setDefinitions, setDraftViewSets]);

  const publishNavigation = useCallback((next: ScreenEditSession) => {
    rememberSession(next);
    setSelectedItemId(next.inspector.selectedItemId);
    setInspectorTab(next.inspector.inspectorTab);
    if (!next.inspector.dataConfigOpen) {
      setPendingConfigItem(null);
    }
    setHistoryNavEpoch((epoch) => epoch + 1);
  }, [rememberSession]);

  const syncedSession = useCallback(() => syncScreenEditInspector(
    sessionRef.current ?? createScreenEditSession(
      {
        viewSets: draftViewSetsRef.current,
        filters: filtersRef.current,
      },
      inspectorRef.current,
    ),
    inspectorRef.current,
  ), []);

  const endFieldEdit = useCallback(() => {
    if (!sessionRef.current) return;
    sessionRef.current = closeScreenFieldEdit(sessionRef.current);
  }, []);

  const commitDocument = useCallback((
    document: ScreenEditDocument,
    meta: { itemId?: string; fieldKey?: string | null } = {},
  ) => {
    pendingResizeRef.current = null;
    rememberSession(commitScreenEdit(syncedSession(), {
      document,
      itemId: meta.itemId,
      fieldKey: meta.fieldKey ?? undefined,
    }));
  }, [rememberSession, syncedSession]);

  historyCommitRef.current = (document) => {
    pendingResizeRef.current = null;
    const committed = commitScreenEdit(syncedSession(), { document });
    publishNavigation(syncScreenEditInspector(
      committed,
      screenInspectorAfterReplace(committed.inspector, committed.document),
    ));
  };

  const resetScreenHistory = useCallback((document?: ScreenEditDocument) => {
    pendingResizeRef.current = null;
    sessionRef.current = document
      ? createScreenEditSession(document, {
        selectedItemId: null,
        inspectorTab: "style",
        dataConfigOpen: false,
      })
      : null;
    setCanUndo(false);
    setCanRedo(false);
  }, []);

  const runAfterDataGuard = useCallback((
    next: () => void,
    onCancel?: () => void,
  ) => {
    if (!dataFormDirty) {
      next();
      return;
    }
    Modal.confirm({
      title: t("opsAnalysis.screen.unsavedDataTitle"),
      content: t("opsAnalysis.screen.unsavedDataContent"),
      centered: true,
      okText: t("common.confirm"),
      cancelText: t("common.cancel"),
      onOk: () => {
        setDataFormDirty(false);
        setPendingConfigItem(null);
        next();
      },
      onCancel,
    });
  }, [dataFormDirty, t]);

  const runScreenHistory = useCallback((action: ScreenHistoryAction) => {
    const current = sessionRef.current;
    if (!current) return;
    const synced = syncScreenEditInspector(current, inspectorRef.current);
    const request = requestScreenHistory(synced, action, dataFormDirty);
    if ('applied' in request) {
      if (request.applied) publishNavigation(request.session);
      return;
    }
    runAfterDataGuard(() => {
      const latest = sessionRef.current;
      if (!latest) return;
      publishNavigation(confirmScreenHistory(
        syncScreenEditInspector(latest, {
          ...inspectorRef.current,
          dataConfigOpen: false,
        }),
        action,
      ));
    });
  }, [dataFormDirty, publishNavigation, runAfterDataGuard]);

  const dataSourceResolver = useCallback(
    (dataSource?: string | number) =>
      dataSources.find((item) => String(item.id) === String(dataSource)),
    [dataSources],
  );

  const handleRefresh = useCallback(() => {
    setRefreshCause("manual");
    setRefreshVersion((current) => current + 1);
  }, []);

  const handlePeriodicRefresh = useCallback(
    (cause: CanvasRuntimeRefreshCause = "periodic") => {
      setRefreshCause(cause);
      setRefreshVersion((current) => current + 1);
    },
    [],
  );

  const canPersistRefreshInterval = canPersistCanvasRefreshInterval({
    shareMode,
    isBuiltIn: Boolean(selectedScreen?.is_build_in),
    hasEditPermission: hasPermission(["EditChart"]),
  });

  const { effectiveRefreshInterval, handleFrequencyChange } =
    useCanvasPeriodicRefresh({
      canvasId: selectedScreen?.data_id,
      savedInterval: savedRefreshInterval,
      canPersist: canPersistRefreshInterval,
      enabled: canvasPeriodicRefreshEnabled(!editMode, playbackMode),
      patchRefreshInterval: async (interval) => {
        if (!selectedScreen?.data_id) {
          return;
        }
        await updateItem("screen", selectedScreen.data_id, {
          refresh_interval: interval,
        });
      },
      onPeriodicRefresh: handlePeriodicRefresh,
      onSavedIntervalChange: setSavedRefreshInterval,
    });

  const handleOpenNewWidgetConfig = useCallback(
    (item: ComponentSelectorConfigItem) => {
      setPendingConfigItem(item);
      setWidgetSelectorOpen(false);
      setSelectedItemId(null);
      setInspectorTab("data");
    },
    [],
  );

  const handleConfirmNewWidgetConfig = useCallback(
    (values: WidgetConfig) => {
      try {
        const nextViewSets = addConfiguredScreenWidget(draftViewSetsRef.current, values);
        const created = nextViewSets.items[nextViewSets.items.length - 1];
        commitDocument(projectDocument(nextViewSets, created?.id), { itemId: created?.id });
        setPendingConfigItem(null);
        setDataFormDirty(false);
        setSelectedItemId(created?.id ?? null);
        setInspectorTab("style");
        return;
      } catch (error) {
        console.error("Failed to add screen widget:", error);
        message.error(t("opsAnalysis.screen.unsupportedWidgetType"));
        return false;
      }
    },
    [commitDocument, projectDocument, t],
  );

  const handleMoveItem = useCallback(
    (itemId: string, position: { x: number; y: number }) => {
      const armed = pendingResizeRef.current;
      if (armed?.itemId === itemId) {
        pendingResizeRef.current = null;
        commitDocument({
          viewSets: screenViewSetsAfterResizeStop(
            armed.before,
            itemId,
            armed.size,
            position,
          ),
          filters: filtersRef.current,
        }, { itemId });
        return;
      }
      if (armed) {
        pendingResizeRef.current = null;
        commitDocument({
          viewSets: resizeScreenItem(armed.before, armed.itemId, armed.size),
          filters: filtersRef.current,
        }, { itemId: armed.itemId });
      }
      commitDocument({
        viewSets: moveScreenItem(draftViewSetsRef.current, itemId, position),
        filters: filtersRef.current,
      }, { itemId });
    },
    [commitDocument],
  );

  const handleResizeItem = useCallback(
    (itemId: string, size: { w: number; h: number }) => {
      const before = draftViewSetsRef.current;
      pendingResizeRef.current = { itemId, before, size };
      queueMicrotask(() => {
        const armed = pendingResizeRef.current;
        if (!armed || armed.itemId !== itemId || armed.before !== before) return;
        pendingResizeRef.current = null;
        commitDocument({
          viewSets: resizeScreenItem(before, itemId, size),
          filters: filtersRef.current,
        }, { itemId });
      });
    },
    [commitDocument],
  );

  const handleDeleteItem = useCallback(
    (itemId: string) => {
      commitDocument(
        projectDocument(deleteScreenItem(draftViewSetsRef.current, itemId)),
        { itemId },
      );
      setSelectedItemId((current) => (current === itemId ? null : current));
      setItemMenu(null);
    },
    [commitDocument, projectDocument],
  );

  const handleReorderItem = useCallback((itemId: string, toIndex: number) => {
    const current = draftViewSetsRef.current;
    commitDocument({
      viewSets: {
        ...current,
        items: moveScreenItemToIndex(current.items, itemId, toIndex),
      },
      filters: filtersRef.current,
    }, { itemId });
  }, [commitDocument]);

  const handleLayerAction = useCallback(
    (itemId: string, action: ScreenLayerAction) => {
      const current = draftViewSetsRef.current;
      commitDocument({
        viewSets: {
          ...current,
          items: moveScreenItemLayer(current.items, itemId, action),
        },
        filters: filtersRef.current,
      }, { itemId });
    },
    [commitDocument],
  );

  useEffect(() => {
    if (!editMode || shareMode) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Delete' && event.key !== 'Backspace') return;
      const target = event.target;
      if (target instanceof HTMLElement) {
        const tag = target.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || target.isContentEditable) {
          return;
        }
        if (
          target.closest(
            '.ant-select, .ant-input, .ant-input-number, [contenteditable="true"]',
          )
        ) {
          return;
        }
      }
      if (!selectedItemId) return;
      event.preventDefault();
      handleDeleteItem(selectedItemId);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [editMode, handleDeleteItem, selectedItemId, shareMode]);

  useEffect(() => {
    if (!editMode || shareMode) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const action = screenHistoryShortcut(event, true);
      if (!action) return;
      event.preventDefault();
      runScreenHistory(action);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [editMode, runScreenHistory, shareMode]);

  const handleCopyItem = useCallback((itemId: string) => {
    const current = draftViewSetsRef.current;
    const copied = copyScreenWidget(current, itemId, { t })
      ?? copyScreenChromeItem(current, itemId);
    if (!copied) return;
    commitDocument(projectDocument(copied.viewSets), {
      itemId: copied.selectedItemId,
    });
    setSelectedItemId(copied.selectedItemId);
    setPendingConfigItem(null);
    setInspectorTab("style");
  }, [commitDocument, projectDocument, t]);

  const handleOpenItemConfig = useCallback((itemId: string) => {
    setSelectedItemId(itemId);
    setPendingConfigItem(null);
    setInspectorTab("data");
  }, []);

  const handleStartEdit = useCallback(() => {
    setDraftViewSets(viewSets);
    resetScreenHistory({
      viewSets: { ...viewSets, filters: queryState.definitions },
      filters: queryState.definitions,
    });
    setEditQuerySnapshot({
      definitions: queryState.definitions,
      filterValues: queryState.filterValues,
      appliedFilterValues: queryState.appliedFilterValues,
      namespaceDraftId: queryState.namespaceDraftId,
      appliedNamespaceId: queryState.appliedNamespaceId,
      organizationId: selectedOrganizationIdRef.current,
    });
    setEditMode(true);
    setSelectedItemId(null);
    setInspectorCollapsed(false);
    onEditingChangeRef.current?.(true);
  }, [
    queryState.appliedFilterValues,
    queryState.appliedNamespaceId,
    queryState.definitions,
    queryState.filterValues,
    queryState.namespaceDraftId,
    viewSets,
    resetScreenHistory,
  ]);

  const screenAiRef = useRef({
    shareMode,
    playbackMode,
    editMode,
    screenId: selectedScreen?.data_id as string | number | undefined,
    viewSets,
    draftViewSets,
    filters: queryState.definitions,
    filterValues: queryState.filterValues,
    appliedFilterValues: queryState.appliedFilterValues,
    namespaceDraftId: queryState.namespaceDraftId,
    appliedNamespaceId: queryState.appliedNamespaceId,
    dataSources,
  });
  screenAiRef.current = {
    shareMode,
    playbackMode,
    editMode,
    screenId: selectedScreen?.data_id,
    viewSets,
    draftViewSets,
    filters: queryState.definitions,
    filterValues: queryState.filterValues,
    appliedFilterValues: queryState.appliedFilterValues,
    namespaceDraftId: queryState.namespaceDraftId,
    appliedNamespaceId: queryState.appliedNamespaceId,
    dataSources,
  };
  const appliedScreenToolCallsRef = useRef(new Set<string>());
  const [canvasWrites] = useState(createCanvasWrites);
  const [canvasIdentity] = useState(createCanvasIdentity);
  const canvasIdentityRef = useRef(canvasIdentity);
  canvasIdentityRef.current = canvasIdentity;
  useLayoutEffect(() => {
    canvasWrites.clear();
    canvasIdentity.remount();
  }, [canvasWrites, canvasIdentity, selectedScreen?.data_id, selectedOrganizationId]);
  useLayoutEffect(() => {
    canvasIdentity.bumpRevision();
  }, [canvasIdentity, draftViewSets, queryState.definitions, queryState.filterValues]);

  useEffect(() => {
    return registerToolResultHandler(SCREEN_APPLY_TOOL, (result) => {
      if (!claimToolCall(appliedScreenToolCallsRef.current, result.toolCallId)) return;
      const current = screenAiRef.current;
      const locked = Boolean(current.shareMode || current.playbackMode);
      const presentation = presentAnalysisTurn(result.content, { locked, surface: "screen" });
      const action = readScreenApplyAction(result.content);
      const stamped = action?.screenId ?? action?.proposal.screenId ?? "current";
      if (action && (!proposalTargetsScreen(stamped, current.screenId)
        || (presentation.proposalId && stamped === "current")
        || (action.proposal.screenId != null && !proposalTargetsScreen(action.proposal.screenId, current.screenId)))) {
        return;
      }
      if (!action) return;
      const identity = canvasIdentityRef.current.readIdentity(action as unknown as Record<string, unknown>);
      if (!canvasIdentityRef.current.accept(identity)) {
        return;
      }
      const write = canvasWrites.begin(current.screenId, presentation.proposalId);
      if (!presentation.write || loading) {
        write.finish("refused");
        return;
      }
      const accepted = acceptScreenAiWrite({
        shareMode: current.shareMode,
        playbackMode: current.playbackMode,
        screenId: current.screenId,
        editing: current.editMode,
        session: sessionRef.current,
        document: {
          viewSets: current.editMode ? current.draftViewSets : current.viewSets,
          filters: current.filters,
        },
        filterValues: current.filterValues,
        proposal: { ...action.proposal, screenId: stamped },
        allocateId: (preferred, used) => (preferred && !used.has(preferred) ? preferred : uuidv4()),
        dataSources: current.dataSources,
      });
      const skips = [...(action.skips || []), ...(accepted.ok ? accepted.skips : [])]
        .filter((skip) => proposalSkipMessageParts(skip).length > 0);
      if (accepted.ok === false) {
        write.finish("refused");
        return;
      }
      const beforeItems = (current.editMode ? current.draftViewSets : current.viewSets).items;
      const afterItems = accepted.changed ? accepted.session.document.viewSets.items : beforeItems;
      const corrections = diffScreenWrite(action.proposal, beforeItems, afterItems);
      const diffs = diffCanvasWrite({
        beforeNodes: beforeItems,
        afterNodes: afterItems,
        beforeFilters: current.filters,
        afterFilters: accepted.changed ? accepted.session.document.filters : current.filters,
        beforeFilterValues: current.filterValues,
        afterFilterValues: accepted.changed ? (accepted.filterValues ?? current.filterValues) : current.filterValues,
        proposal: action.proposal,
        beforeViewport: (current.editMode ? current.draftViewSets : current.viewSets).viewport,
        afterViewport: accepted.changed ? accepted.session.document.viewSets.viewport : (current.editMode ? current.draftViewSets : current.viewSets).viewport,
        beforeDecorations: (current.editMode ? current.draftViewSets : current.viewSets).decorations,
        afterDecorations: accepted.changed ? accepted.session.document.viewSets.decorations : (current.editMode ? current.draftViewSets : current.viewSets).decorations,
      });
      if (!action.grant) {
        write.finish("refused");
        return;
      }
      const restored = restoreCanvasByGrant({
        beforeNodes: beforeItems,
        afterNodes: afterItems,
        diffs,
        grant: action.grant,
      });
      if (!restored.ok) {
        write.finish("refused");
        return;
      }
      if (accepted.changed && restored.restored.length) {
        accepted.session.document.viewSets.items = restored.nodes as typeof afterItems;
      }
      if (accepted.changed && restored.top.viewport !== undefined) {
        accepted.session.document.viewSets.viewport = restored.top.viewport as typeof accepted.session.document.viewSets.viewport;
      } else if (accepted.changed && !grantAllowsCanvasField(action.grant, "viewport")) {
        accepted.session.document.viewSets.viewport = (current.editMode ? current.draftViewSets : current.viewSets).viewport;
      }
      if (accepted.changed && restored.top.decorations !== undefined) {
        accepted.session.document.viewSets.decorations = restored.top.decorations as typeof accepted.session.document.viewSets.decorations;
      } else if (accepted.changed && !grantAllowsCanvasField(action.grant, "decorations")) {
        accepted.session.document.viewSets.decorations = (current.editMode ? current.draftViewSets : current.viewSets).decorations;
      }
      const grantedItems = accepted.changed ? accepted.session.document.viewSets.items : beforeItems;
      const beforeDocument = {
        viewSets: current.editMode ? current.draftViewSets : current.viewSets,
        filters: current.filters,
      };
      const afterDocument = accepted.changed
        ? {
          viewSets: { ...accepted.session.document.viewSets, items: grantedItems },
          filters: accepted.session.document.filters,
        }
        : beforeDocument;
      const afterFilterValues = accepted.changed ? (accepted.filterValues ?? current.filterValues) : current.filterValues;
      if (
        !accepted.changed
        || (
          JSON.stringify(afterDocument) === JSON.stringify(beforeDocument)
          && JSON.stringify(afterFilterValues) === JSON.stringify(current.filterValues)
        )
      ) {
        canvasIdentityRef.current.markApplied(identity);
        write.finish(corrections.length ? "partial" : "noop", corrections);
        message.info(t("dashboard.aiTurnNoChange"));
        return;
      }
      if (accepted.startedEdit) {
        setEditQuerySnapshot({
          definitions: current.filters,
          filterValues: current.filterValues,
          appliedFilterValues: current.appliedFilterValues,
          namespaceDraftId: current.namespaceDraftId,
          appliedNamespaceId: current.appliedNamespaceId,
          organizationId: selectedOrganizationIdRef.current,
        });
        setEditMode(true);
        setSelectedItemId(null);
        onEditingChangeRef.current?.(true);
      }
      rememberSession(accepted.session);
      if (accepted.filterValues) {
        queryState.setFilterValues(accepted.filterValues);
        queryState.setAppliedFilterValues(accepted.filterValues);
      }
      screenAiRef.current = {
        ...current,
        editMode: true,
        draftViewSets: accepted.session.document.viewSets,
        filters: accepted.session.document.filters,
        filterValues: accepted.filterValues ?? current.filterValues,
      };
      canvasIdentityRef.current.markApplied(identity);
      write.finish(
        skips.length || corrections.length ? "partial" : "applied",
        corrections,
        changedAppliedIds(beforeItems, grantedItems),
      );
      if (!skips.length) message.success(t("opsAnalysis.screen.aiApplySuccess"));
    });
  }, [
    canvasWrites,
    loading,
    playbackMode,
    queryState.setAppliedFilterValues,
    queryState.setFilterValues,
    rememberSession,
    shareMode,
    t,
  ]);

  useAiPageContext(() => {
    if (selectedScreen?.data_id == null) {
      return { sections: [] };
    }
    const mode = shareMode ? "share" : playbackMode ? "playback" : editMode ? "edit" : "view";
    return {
      app: "ops-analysis",
      sections: screenContextSections({
        screenId: selectedScreen.data_id,
        lastWrite: canvasWrites.read(selectedScreen.data_id),
        canvasRevision: canvasIdentity.snapshot().canvasRevision,
        sessionEpoch: canvasIdentity.snapshot().sessionEpoch,
        requestTurn: canvasIdentity.snapshot().requestTurn,
        name: selectedScreen.name,
        mode,
        viewSets: activeViewSets,
        filterValues: queryState.filterValues,
        selectedItemId,
      }),
    };
  }, [
    activeViewSets,
    editMode,
    playbackMode,
    queryState.filterValues,
    selectedItemId,
    selectedScreen?.data_id,
    selectedScreen?.name,
    shareMode,
    canvasIdentity,
    draftViewSets,
    queryState.definitions,
  ]);

  const handleCancelEdit = useCallback(() => {
    setDraftViewSets(savedViewSets);
    resetScreenHistory();
    queryState.resetQueryState(
      editQuerySnapshot ?? {
        definitions: savedViewSets.filters ?? [],
        filterValues: queryState.appliedFilterValues,
        appliedFilterValues: queryState.appliedFilterValues,
        namespaceDraftId: queryState.appliedNamespaceId,
        appliedNamespaceId: queryState.appliedNamespaceId,
        organizationId: selectedOrganizationIdRef.current,
      },
    );
    setEditQuerySnapshot(null);
    setEditMode(false);
    setSelectedItemId(null);
    setPendingConfigItem(null);
    setFilterConfigOpen(false);
    onEditingChangeRef.current?.(false);
  }, [
    editQuerySnapshot,
    queryState.appliedFilterValues,
    queryState.appliedNamespaceId,
    queryState.resetQueryState,
    savedViewSets,
    resetScreenHistory,
  ]);

  const handleSave = async () => {
    if (!selectedScreen?.data_id) return;

    const nextDraftViewSets = {
      ...draftViewSetsRef.current,
      filters: queryState.definitions,
    };
    setSaving(true);
    try {
      await saveScreen(selectedScreen.data_id, {
        name: selectedScreen.name,
        desc: selectedScreen.desc,
        groups: selectedScreen.groups,
        view_sets: nextDraftViewSets,
      });
      setViewSets(nextDraftViewSets);
      setSavedViewSets(nextDraftViewSets);
      setDraftViewSets(nextDraftViewSets);
      queryState.setDefinitions(nextDraftViewSets.filters ?? []);
      setEditMode(false);
      setSelectedItemId(null);
      setPendingConfigItem(null);
      setEditQuerySnapshot(null);
      setFilterConfigOpen(false);
      resetScreenHistory();
      onEditingChangeRef.current?.(false);
      message.success(t("opsAnalysis.screen.saveSuccess"));
    } catch (error) {
      console.error("Failed to save screen:", error);
      message.error(t("opsAnalysis.screen.saveFailed"));
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDataVariables = (next: DataVariable[]) => {
    commitDocument({
      viewSets: {
        ...draftViewSetsRef.current,
        dataVariables: next,
      },
      filters: filtersRef.current,
    });
    message.success(t("common.saveSuccess"));
    setDataVariableDraft(null);
  };

  const handleSaveSettings = ({
    viewport,
  }: {
    viewport: ScreenViewportConfig;
  }) => {
    const current = draftViewSetsRef.current;
    commitDocument({
      viewSets: updateScreenViewport(current, viewport),
      filters: filtersRef.current,
    }, {
      fieldKey: screenViewportFieldKey(current.viewport, viewport),
    });
  };

  const handleSelectCanvasItem = useCallback(
    (itemId: string | null) => {
      // 拖动、缩放或再次点中当前组件都会重发选中。这不是切换数据配置。
      if (isSameScreenDataTarget(inspectorRef.current.selectedItemId, itemId)) {
        setInspectorCollapsed(false);
        return;
      }
      runAfterDataGuard(() => {
        setInspectorCollapsed(false);
        setSelectedItemId(itemId);
        setPendingConfigItem(null);
        setInspectorTab("style");
        if (!itemId || typeof document === "undefined") return;
        window.requestAnimationFrame(() => {
          document
            .querySelector(`[data-screen-item-id="${CSS.escape(itemId)}"]`)
            ?.scrollIntoView({ block: "nearest", inline: "nearest" });
        });
      });
    },
    [runAfterDataGuard],
  );

  const handleDismissInspector = useCallback(() => {
    runAfterDataGuard(() => {
      setSelectedItemId(null);
      setPendingConfigItem(null);
      setInspectorCollapsed(true);
    });
  }, [runAfterDataGuard]);

  useEffect(() => {
    if (selectedItemId != null || pendingConfigItem != null) {
      setInspectorCollapsed(false);
    }
  }, [pendingConfigItem, selectedItemId]);

  const openItemMenu = useCallback(
    (itemId: string, point: { x: number; y: number }) => {
      handleSelectCanvasItem(itemId);
      setItemMenu({ itemId, x: point.x, y: point.y });
    },
    [handleSelectCanvasItem],
  );

  const handleItemMenuAction = useCallback(
    (key: ScreenItemMenuKey) => {
      const itemId = itemMenu?.itemId;
      setItemMenu(null);
      if (!itemId) return;
      if (key === "edit") {
        handleOpenItemConfig(itemId);
        return;
      }
      if (key === "copy") {
        handleCopyItem(itemId);
        return;
      }
      if (key === "delete") {
        handleDeleteItem(itemId);
        return;
      }
      if (key === "exportCsv") {
        const target = draftViewSetsRef.current.items.find((item) => item.id === itemId);
        const rawTitle = target && isScreenWidgetItem(target) ? target.title || "" : "";
        const title = resolveFilterTextRef.current(rawTitle);
        void csvExportRegistry.run(itemId, { title }).then((started) => {
          notifyWidgetCsvExportNotStarted(started, t);
        });
        return;
      }
      handleLayerAction(itemId, key);
    },
    [
      csvExportRegistry,
      handleCopyItem,
      handleDeleteItem,
      handleLayerAction,
      handleOpenItemConfig,
      itemMenu?.itemId,
      t,
    ],
  );

  const itemMenuEntries = useMemo(() => {
    if (!itemMenu) return [];
    const target = draftViewSets.items.find((item) => item.id === itemMenu.itemId);
    if (!target) return [];
    return buildScreenItemMenu(target, draftViewSets.items, {
      shareMode,
      isBuiltIn: Boolean(selectedScreen?.is_build_in),
      mode: resolveScreenItemMenuMode({
        editMode,
        shareMode,
        fullscreen: isFullscreen,
      }),
      rawData: isScreenWidgetItem(target) ? csvExportRegistry.readWidgetRawData(target.id) : undefined,
    });
  }, [
    csvExportRegistry,
    draftViewSets.items,
    editMode,
    isFullscreen,
    itemMenu,
    selectedScreen?.is_build_in,
    shareMode,
  ]);

  const handlePatchItem = useCallback((
    nextItem: ScreenItem,
    editedKey?: ScreenGeometryField,
  ) => {
    const current = draftViewSetsRef.current;
    const previous = current.items.find((item) => item.id === nextItem.id);
    commitDocument({
      viewSets: updateScreenItemConfig(current, nextItem.id, nextItem),
      filters: filtersRef.current,
    }, {
      itemId: nextItem.id,
      fieldKey: previous ? screenItemFieldKey(previous, nextItem, editedKey) : null,
    });
  }, [commitDocument]);

  const handleAddChromeItem = useCallback(
    (factory: (items: ScreenItem[]) => ScreenItem) => {
      runAfterDataGuard(() => {
        const current = draftViewSetsRef.current;
        const created = factory(current.items);
        commitDocument({
          viewSets: { ...current, items: [...current.items, created] },
          filters: filtersRef.current,
        }, { itemId: created.id });
        setPendingConfigItem(null);
        setSelectedItemId(created.id);
        setInspectorTab("style");
      });
    },
    [commitDocument, runAfterDataGuard],
  );

  const handleDropChrome = useCallback(
    (payload: ScreenChromeDragPayload, point: { x: number; y: number }) => {
      runAfterDataGuard(() => {
        const current = draftViewSetsRef.current;
        const created = placeScreenItemAtPoint(
          createScreenChromeFromDrag(current.items, payload),
          point,
          current.viewport,
        );
        if (isScreenTitleFrameItem(created)) {
          created.content = t(
            created.preset.startsWith("section")
              ? "opsAnalysis.screen.defaultSectionTitle"
              : "opsAnalysis.screen.defaultHeroTitle",
          );
        }
        commitDocument({
          viewSets: { ...current, items: [...current.items, created] },
          filters: filtersRef.current,
        }, { itemId: created.id });
        setPendingConfigItem(null);
        setSelectedItemId(created.id);
        setInspectorTab("style");
      });
    },
    [commitDocument, runAfterDataGuard, t],
  );

  const handleConfirmWidgetConfig = useCallback(
    (values: WidgetConfig) => {
      const currentConfigItem = currentConfigItemRef.current;
      if (!currentConfigItem) return;
      const nextChartType = isSceneWidgetType(values.sceneWidgetType)
        ? values.sceneWidgetType
        : values.chartType || currentConfigItem.chartType;

      if (!isScreenWidgetChartType(nextChartType)) {
        message.error(t("opsAnalysis.screen.unsupportedWidgetType"));
        return false;
      }

      const nextItem = {
        ...currentConfigItem,
        chartType: nextChartType,
        title: values.name || currentConfigItem.title,
        valueConfig: mergeScreenWidgetValueConfig(
          currentConfigItem.valueConfig,
          {
            ...values,
            interaction: values.interaction,
            actions: values.actions,
            chartType: nextChartType,
            appearance: resolveScreenWidgetAppearance(
              nextChartType,
              currentConfigItem.valueConfig?.appearance ?? values.appearance,
            ),
          },
          nextChartType,
        ),
      };
      commitDocument(
        projectDocument(updateScreenItemConfig(draftViewSetsRef.current, currentConfigItem.id, nextItem), currentConfigItem.id),
        { itemId: currentConfigItem.id },
      );
      setDataFormDirty(false);
      message.success(t("opsAnalysis.screen.dataApplied"));
      return;
    },
    [commitDocument, projectDocument, t],
  );

  const handleDataConfigClose = useCallback(() => {
    // 选中还在时，右侧栏会立刻再打开，未应用表单也还挂着。退出配置必须同时取消选中。
    setDataFormDirty(false);
    setPendingConfigItem(null);
    setSelectedItemId(null);
    setInspectorCollapsed(true);
  }, []);

  const handleTopologyLayoutChange = useCallback(
    (
      itemId: string,
      nextTopology: NonNullable<
        NonNullable<ScreenWidgetItem["valueConfig"]>["networkStatusTopology"]
      >,
    ) => {
      if (!editMode || shareMode) return;
      const current = draftViewSetsRef.current;
      commitDocument({
        viewSets: {
          ...current,
          items: current.items.map((item) =>
            item.id === itemId && isScreenWidgetItem(item)
              ? {
                ...item,
                valueConfig: {
                  ...item.valueConfig,
                  networkStatusTopology: nextTopology,
                },
              }
              : item,
          ),
        },
        filters: filtersRef.current,
      }, { itemId });
    },
    [commitDocument, editMode, shareMode],
  );

  const dataVariables = useMemo(
    () => readDataVariables(activeViewSets.dataVariables),
    [activeViewSets],
  );

  const handleCreateDataVariable = useCallback((variable: DataVariable) => {
    setDataVariableDraft(variable);
    setDataVariableOpen(true);
  }, []);

  const screenCanvas = useMemo(
    () => (
      <DataVariableRuntimeProvider
        variables={dataVariables}
        referencedValues={activeViewSets.items}
        filterValues={queryState.appliedFilterValues}
        reloadKey={refreshVersion}
        scopeKey={queryState.appliedNamespaceId}
        prepareParams={(variable, params) => {
          const source = dataSources.find((item) => item.id === variable.dataSourceId);
          const shaped = buildDataVariableRequestParams({
            variable,
            resolvedParams: params,
            dataSource: source,
            filterValues: queryState.appliedFilterValues,
            filterDefinitions: queryState.definitions,
          });
          return withDatasourceNamespace(shaped, source?.namespaces, queryState.appliedNamespaceId);
        }}
      >
      <ScreenCanvas
        viewSets={activeViewSets}
        fullscreen={isFullscreen || playbackFullscreen}
        editMode={editMode}
        shareMode={shareMode}
        selectedItemId={selectedItemId}
        refreshVersion={refreshVersion}
        refreshCause={refreshCause}
        screenId={selectedScreen?.data_id}
        dataSourceResolver={dataSourceResolver}
        filterDefinitions={queryState.definitions}
        unifiedFilterValues={queryState.appliedFilterValues}
        filterSearchVersion={queryState.filterSearchVersion}
        namespaceSearchVersion={queryState.namespaceSearchVersion}
        builtinNamespaceId={queryState.appliedNamespaceId}
        onSelectItem={handleSelectCanvasItem}
        onMoveItem={handleMoveItem}
        onResizeItem={handleResizeItem}
        onEditItem={handleOpenItemConfig}
        onOpenItemMenu={openItemMenu}
        onDropChrome={editMode && !shareMode ? handleDropChrome : undefined}
        onTopologyLayoutChange={
          editMode && !shareMode ? handleTopologyLayoutChange : undefined
        }
        onDismissInspector={
          editMode && !shareMode ? handleDismissInspector : undefined
        }
        resolveFilterTextRef={resolveFilterTextRef}
      />
      </DataVariableRuntimeProvider>
    ),
    [
      activeViewSets,
      dataVariables,
      dataSources,
      dataSourceResolver,
      editMode,
      handleDropChrome,
      openItemMenu,
      handleOpenItemConfig,
      handleMoveItem,
      handleResizeItem,
      handleTopologyLayoutChange,
      handleDismissInspector,
      queryState.appliedFilterValues,
      queryState.appliedNamespaceId,
      queryState.definitions,
      queryState.filterSearchVersion,
      queryState.namespaceSearchVersion,
      refreshVersion,
      refreshCause,
      handleSelectCanvasItem,
      isFullscreen,
      playbackFullscreen,
      selectedItemId,
      resolveFilterTextRef,
      selectedScreen?.data_id,
      shareMode,
    ],
  );

  const showFilterBar = queryState.definitions.length > 0;
  const editorOpen = editMode && !isFullscreen && !shareMode;
  const screenToolbar = playbackMode ? null : (
    <ScreenToolbar
      selectedScreen={selectedScreen}
      editMode={editMode}
      shareMode={shareMode}
      shareLoading={shareLoading}
      onOpenShare={
        !shareMode && selectedScreen?.data_id
          ? () => {
            void openShare(selectedScreen.data_id);
          }
          : undefined
      }
      onOpenSubscription={
        !shareMode && selectedScreen?.data_id
          ? () => setSubscriptionModalVisible(true)
          : undefined
      }
      onOpenDisplay={
        !shareMode && selectedScreen?.data_id
          ? () => setDisplayModalVisible(true)
          : undefined
      }
      saving={saving}
      onRefresh={handleRefresh}
      frequenceValue={effectiveRefreshInterval}
      onFrequencyChange={handleFrequencyChange}
      onOpenSettings={() =>
        handleSelectCanvasItem(null)
      }
      onOpenFilterConfig={() => setFilterConfigOpen(true)}
      onOpenDataVariables={() => {
        setDataVariableDraft(null);
        setDataVariableOpen(true);
      }}
      onPreview={enterFullscreen}
      onEdit={handleStartEdit}
      onCancel={() => runAfterDataGuard(handleCancelEdit)}
      onSave={() => runAfterDataGuard(() => { void handleSave(); })}
      canUndo={canUndo}
      canRedo={canRedo}
      onUndo={() => runScreenHistory("undo")}
      onRedo={() => runScreenHistory("redo")}
      editExtra={bindCanvasDraftControls({
        ...screenDraft,
        restoreFrame: (checkpointId) => new Promise<void>((resolve, reject) => {
          runAfterDataGuard(
            () => {
              void screenDraft.restoreFrame(checkpointId).then(resolve, reject);
            },
            () => reject(new Error("screen-history-confirm-cancelled")),
          );
        }),
      })}
    />
  );
  const unifiedFilterBar = showFilterBar ? (
    <UnifiedFilterBar
      definitions={queryState.definitions}
      values={queryState.filterValues}
      onChange={queryState.setFilterValues}
      onSearch={(values) => {
        queryState.applyQuery(values, queryState.namespaceDraftId);
      }}
      onReset={(values) => {
        queryState.applyQuery(values, queryState.namespaceDraftId);
      }}
      onApplyInitial={queryState.setAppliedFilterValues}
      prefixContent={namespaceSelectorElement}
      canEditCanvas={hasPermission(["EditChart"])}
    />
  ) : null;
  const dataConfigItem = pendingViewConfigItem || currentViewConfigItem;
  const inspectorTabKeys: Array<"style" | "data" | "interaction"> = pendingConfigItem
    ? ["data", "interaction"]
    : ["style", "data", "interaction"];
  const inspectorTabItems = inspectorTabKeys.map((key) => {
    const sectionErrored = key === "data"
      ? configSectionErrors.data
      : key === "interaction"
        ? configSectionErrors.interaction
        : false;
    return {
      key,
      label: (
        <Badge
          dot={sectionErrored}
          color="var(--color-fail)"
          offset={[4, 0]}
          className={sectionErrored ? "config-section-error-dot" : undefined}
        >
          {t(
            key === "style"
              ? "opsAnalysis.screen.styleTab"
              : key === "data"
                ? "opsAnalysis.screen.dataTab"
                : "opsAnalysis.screen.interactionTab",
          )}
        </Badge>
      ),
    };
  });
  const activeInspectorTab = inspectorTabKeys.includes(inspectorTab)
    ? inspectorTab
    : (inspectorTabKeys[0] ?? "data");
  const interactionScreenFrame = pendingConfigItem
    ? getDefaultScreenWidgetAppearance(pendingConfigItem.chartType).frame
    : currentConfigItem
      ? resolveScreenWidgetAppearance(
        currentConfigItem.chartType,
        currentConfigItem.valueConfig?.appearance,
      ).frame
      : undefined;
  const dataConfigPanel = dataConfigItem ? (
    <ScreenDataConfig
      key={historyNavEpoch}
      item={dataConfigItem}
      dataSourceManager={dataSourceManager}
      builtinNamespaceId={queryState.namespaceDraftId}
      filterDefinitions={queryState.definitions}
      unifiedFilterValues={queryState.appliedFilterValues}
      dataVariables={dataVariables}
      onCreateDataVariable={handleCreateDataVariable}
      configSection={activeInspectorTab === "interaction" ? "interaction" : "data"}
      onConfigSectionChange={setInspectorTab}
      onSectionErrorsChange={handleSectionErrorsChange}
      screenFrame={interactionScreenFrame}
      previewSingleStyle={
        pendingConfigItem
          ? undefined
          : currentConfigItem?.valueConfig?.singleStyle
      }
      previewHost={widgetPreviewHost}
      onDirtyChange={setDataFormDirty}
      canRepairOptionSource={hasPermission(["EditChart"])}
      onConfirm={
        pendingViewConfigItem
          ? handleConfirmNewWidgetConfig
          : handleConfirmWidgetConfig
      }
      onClose={handleDataConfigClose}
    />
  ) : null;

  return (
    <WidgetCsvExportRegistryProvider registry={csvExportRegistry}>
    <FilterTemplateProvider
      definitions={queryState.definitions}
      appliedValues={queryState.appliedFilterValues}
      resolveEnabled={false}
      canvasId={selectedScreen?.data_id}
    >
    <InteractionSurfaceProvider editing={editMode && !shareMode}>
    <>
      <div
        className={
          isFullscreen
            ? "fixed inset-0 z-[1000] bg-slate-950"
            : "h-full min-h-0 w-full"
        }
      >
        <AppViewFullscreenExit visible={isFullscreen} onExit={exitFullscreen} />
        <ViewWorkspace
          selectedItem={selectedScreen}
          loading={loading}
          titleFallback={t("opsAnalysis.screen.title")}
          emptyDescription={t("opsAnalysis.screen.selectFirst")}
          headerVisible={!isFullscreen && !playbackMode}
          filterBarVisible={!isFullscreen && !playbackMode}
          flushContent
          contentClassName={isFullscreen || playbackFullscreen ? "bg-slate-950" : undefined}
          toolbar={screenToolbar ?? undefined}
          filterBar={unifiedFilterBar}
        >
          {/* 画布必须留在同一个父节点。取消/保存关掉编辑栏时如果把画布换到另一支树，React 会整棵卸载再挂上，所有组件重新取数。 */}
          <div
            className="relative flex h-full min-h-0 overflow-hidden"
            {...(editorOpen ? { "data-screen-editor": true } : {})}
          >
            {editorOpen ? (
              <ScreenElementPalette
                stagePreviewBackground={String(
                  getScreenTheme(draftViewSets.viewport.theme).variables["--screen-stage-bg"],
                )}
                selectedItemId={selectedItemId}
                items={draftViewSets.items}
                onSelectItem={handleSelectCanvasItem}
                onAddText={() =>
                  handleAddChromeItem((items) => createScreenTextItem(items))
                }
                onAddClock={() =>
                  handleAddChromeItem((items) => createScreenClockItem(items))
                }
                onAddTitleFrame={(preset: ScreenTitleFramePresetId) =>
                  handleAddChromeItem((items) =>
                    createScreenTitleFrameItem(items, {
                      preset,
                      content: t(
                        preset.startsWith("section")
                          ? "opsAnalysis.screen.defaultSectionTitle"
                          : "opsAnalysis.screen.defaultHeroTitle",
                      ),
                    }),
                  )
                }
                onAddDecoration={(
                  decorationType: ScreenDecorationType,
                  preset: ScreenDecorationPresetId,
                ) =>
                  handleAddChromeItem((items) =>
                    createScreenDecorationItem(items, decorationType, preset),
                  )
                }
                onAddShape={(shape: ScreenShapeKind) =>
                  handleAddChromeItem((items) => createScreenShapeItem(items, shape))
                }
                onOpenChartSelector={() => setWidgetSelectorOpen(true)}
                onOpenItemMenu={openItemMenu}
                onReorderItem={handleReorderItem}
              />
            ) : null}
            <div className="relative min-h-0 min-w-0 flex-1">
              {screenCanvas}
              {editorOpen ? (
                <div
                  ref={bindWidgetPreviewHost}
                  data-testid="screen-widget-preview-host"
                  className={screenPreviewHostClassName(
                    isScreenPreviewHostVisible(activeInspectorTab),
                  )}
                />
              ) : null}
            </div>
            {editorOpen ? (
              <ScreenInspectorPane
                label={t("opsAnalysis.screen.inspectorResize")}
                collapsed={inspectorCollapsed}
                onBlur={(event) => {
                  const currentTarget = event.target instanceof Element ? event.target : null;
                  const field = currentTarget?.closest("input, textarea");
                  if (!field) return;
                  const nextTarget = event.relatedTarget instanceof Element ? event.relatedTarget : null;
                  if (nextTarget && (nextTarget === field || field.contains(nextTarget))) return;
                  if (sessionRef.current) {
                    sessionRef.current = closeScreenFieldEdit(sessionRef.current);
                  }
                }}
              >
                {pendingConfigItem ? (
                  <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                    <Tabs
                      className="shrink-0 [&_.ant-tabs-content-holder]:hidden [&_.ant-tabs-nav]:mb-0 [&_.ant-tabs-nav-wrap]:px-3"
                      activeKey={activeInspectorTab}
                      onChange={(key) => setInspectorTab(key as "style" | "data" | "interaction")}
                      items={inspectorTabItems}
                    />
                    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                      {dataConfigPanel}
                    </div>
                  </div>
                ) : currentConfigItem ? (
                  <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                    <Tabs
                      className="shrink-0 [&_.ant-tabs-content-holder]:hidden [&_.ant-tabs-nav]:mb-0 [&_.ant-tabs-nav-wrap]:px-3"
                      activeKey={activeInspectorTab}
                      onChange={(key) => setInspectorTab(key as "style" | "data" | "interaction")}
                      items={inspectorTabItems}
                    />
                    <div className={activeInspectorTab === "style" ? "flex min-h-0 flex-1 flex-col overflow-hidden" : "hidden"}>
                      {selectedItem ? (
                        <ScreenStyleInspector
                          item={selectedItem}
                          viewport={draftViewSets.viewport}
                          onChange={handlePatchItem}
                          onFieldEditEnd={endFieldEdit}
                        />
                      ) : null}
                    </div>
                    <div className={activeInspectorTab === "style" ? "hidden" : "flex min-h-0 flex-1 flex-col overflow-hidden"}>
                      {dataConfigPanel}
                    </div>
                  </div>
                ) : selectedItem ? (
                  <ScreenStyleInspector
                    item={selectedItem}
                    viewport={draftViewSets.viewport}
                    onChange={handlePatchItem}
                    onFieldEditEnd={endFieldEdit}
                  />
                ) : (
                  <>
                    <div className="border-b border-(--color-border-1) px-3 py-2 text-sm font-semibold text-(--color-text-1)">
                      {t("opsAnalysis.screen.canvasSettings")}
                    </div>
                    <ScreenCanvasSettings
                      viewport={draftViewSets.viewport}
                      onChange={(viewport) => handleSaveSettings({ viewport })}
                      onFieldEditEnd={endFieldEdit}
                    />
                  </>
                )}
              </ScreenInspectorPane>
            ) : null}
            {editorOpen && itemMenu && itemMenuEntries.length > 0 ? (
              <ScreenItemContextMenu
                open
                x={itemMenu.x}
                y={itemMenu.y}
                entries={itemMenuEntries}
                onAction={handleItemMenuAction}
                onClose={() => setItemMenu(null)}
              />
            ) : null}
          </div>
        </ViewWorkspace>
      </div>
      <ViewSelector
        visible={widgetSelectorOpen}
        onCancel={() => setWidgetSelectorOpen(false)}
        onOpenConfig={handleOpenNewWidgetConfig}
        surface="screen"
      />
      <UnifiedFilterConfigModal
        open={filterConfigOpen}
        onCancel={() => setFilterConfigOpen(false)}
        onConfirm={(definitions) => {
          const nextViewSets = syncScreenFilterBindings(
            {
              ...draftViewSetsRef.current,
              filters: definitions,
            },
            definitions,
            dataSources,
          );
          commitDocument({ viewSets: nextViewSets, filters: definitions });
          setFilterConfigOpen(false);
        }}
        definitions={queryState.definitions}
        layoutItems={draftViewSets.items.filter(isScreenWidgetItem).map((item) => ({
          i: item.id,
          x: item.x,
          y: item.y,
          w: item.w,
          h: item.h,
          name: item.title,
          valueConfig: item.valueConfig,
        }))}
        dataSources={dataSources}
        canRepairOptionSource={hasPermission(["EditChart"])}
      />
      <DataVariableModal
        open={dataVariableOpen}
        variables={dataVariableDraft ? [...dataVariables, dataVariableDraft] : dataVariables}
        focusId={dataVariableDraft?.id}
        dataSources={dataSources}
        filters={queryState.definitions}
        filterValues={queryState.filterValues}
        namespaceId={queryState.namespaceDraftId}
        widgetConfigs={activeViewSets.items}
        onCancel={() => {
          setDataVariableOpen(false);
          setDataVariableDraft(null);
        }}
        onConfirm={handleConfirmDataVariables}
      />
      {selectedScreen?.data_id != null && (
        <DashboardSubscriptionModal
          open={subscriptionModalVisible}
          resourceType="screen"
          resourceId={Number(selectedScreen.data_id)}
          appliedFilterValues={queryState.appliedFilterValues}
          onClose={() => setSubscriptionModalVisible(false)}
        />
      )}
      {selectedScreen?.data_id != null && (
        <ScreenDisplayGrantModal
          open={displayModalVisible}
          screenId={selectedScreen.data_id}
          onClose={() => setDisplayModalVisible(false)}
        />
      )}
    </>
    </InteractionSurfaceProvider>
    </FilterTemplateProvider>
    </WidgetCsvExportRegistryProvider>
  );
});

Screen.displayName = "Screen";

export default Screen;
