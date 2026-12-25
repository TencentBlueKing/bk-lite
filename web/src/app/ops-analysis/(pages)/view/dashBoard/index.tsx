import {
  useState,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  forwardRef,
  useImperativeHandle,
  useCallback,
} from 'react';
import { v4 as uuidv4 } from 'uuid';
import ViewSelector from '@/app/ops-analysis/components/widgetSelector';
import ViewConfig from '@/app/ops-analysis/components/widgetConfig';
import DataVariableModal from '@/app/ops-analysis/components/dataVariableModal';
import { DataVariableRuntimeProvider, withDatasourceNamespace } from '@/app/ops-analysis/context/dataVariableRuntime';
import { buildDataVariableRequestParams } from '@/app/ops-analysis/utils/widgetDataTransform';
import { readDataVariables, type DataVariable } from '@/app/ops-analysis/utils/dataVariable';
import {
  buildAddedDashboardWidgetValueConfig,
  dashboardWidgetValueConfigPatch,
  mergeSanitizedWidgetValueConfig,
} from '@/app/ops-analysis/components/widgetConfig/utils/submitConfig';
import {
  COMPOSED_LINE_BAR_CHART_TYPE,
  toComposedValueConfig,
} from '@/app/ops-analysis/composedLineBar';
import {
  assessMerge,
  commitRecordedMerge,
  listComposedProposalRefusals,
  listMergeCandidates,
  splitRecordedChart,
  withoutRefusedComposedWidgets,
  type MergeRefuseReason,
} from '@/app/ops-analysis/composedLineBar/merge';
import MergeChartPicker, {
  type MergePickerAssessment,
} from './components/mergeChartPicker';
import { fetchCompareData } from '@/app/ops-analysis/utils/compareQuery';
import { useDataSourceApi } from '@/app/ops-analysis/api/dataSource';
import DashboardCanvas from './components/dashboardCanvas';
import ModuleLicenseCanvasEmpty from './components/moduleLicenseCanvasEmpty';
import DashboardToolbar from './components/dashboardToolbar';
import DashboardSubscriptionModal from '@/app/ops-analysis/components/dashboardSubscriptionModal';
import ViewWorkspace from '../components/viewWorkspace';
import { Modal, message, Select } from 'antd';
import { FilterTokenInput } from '@/app/ops-analysis/components/filterTokenInput';
import { FilterTemplateProvider, FilterTemplateTitleGate } from '@/app/ops-analysis/context/filterTemplate';
import { InteractionSurfaceProvider } from '@/app/ops-analysis/context/interactionSurface';
import { WidgetCsvExportRegistryProvider } from '@/app/ops-analysis/context/widgetCsvExportRegistry';
import { filterTemplateAsyncDependencies } from '@/app/ops-analysis/utils/filterTemplate';
import { useTranslation } from '@/utils/i18n';
import { useOpsAnalysis } from '@/app/ops-analysis/context/common';
import {
  useDashboardModuleAccess,
  useDashboardSelectedGroup,
} from '@/app/ops-analysis/hooks/useDashboardModuleAccess';
import { DashboardViewAuthProvider } from '@/app/ops-analysis/context/dashboardViewAuth';
import { useDashboardViewAuthSnapshot } from '@/app/ops-analysis/hooks/useDashboardViewAuthSnapshot';
import { useCanvasResources } from '@/app/ops-analysis/hooks/useCanvasResources';
import { useCanvasShareAction } from '@/app/ops-analysis/hooks/useCanvasShareAction';
import {
  DashboardLayoutItem,
  DashboardWidgetLayoutItem,
  OtherConfig,
  LayoutItem,
  WidgetConfig,
  UnifiedFilterDefinition,
  FilterValue,
  ComponentSelectorConfigItem,
} from '@/app/ops-analysis/types/dashBoard';
import { DirItem } from '@/app/ops-analysis/types';
import { useDataSourceManager } from '@/app/ops-analysis/hooks/useDataSource';
import { useUnifiedFilter } from '@/app/ops-analysis/hooks/useUnifiedFilter';
import { useDashBoardApi } from '@/app/ops-analysis/api/dashBoard';
import {
  readPlaybackInitialDetail,
  usePlaybackInitialDetail,
} from '@/app/ops-analysis/context/playbackInitialDetail';
import {
  prepareDashboardPlaybackDocument,
  type DashboardPlaybackDetail,
  type DashboardPlaybackDocument,
} from './playbackDocument';
import { useDirectoryApi } from '@/app/ops-analysis/api';
import useBtnPermissions from '@/hooks/usePermissions';
import { useCanvasPeriodicRefresh } from '@/app/ops-analysis/hooks/useCanvasPeriodicRefresh';
import { canvasPeriodicRefreshEnabled } from '@/app/ops-analysis/utils/canvasPlaybackRefresh';
import { relabelApplicationTopologyFilters } from '@/app/ops-analysis/utils/applicationTopologyCanvasFilter';
import { canPersistCanvasRefreshInterval } from '@/app/ops-analysis/utils/canvasRefreshInterval';
import type { CanvasRuntimeRefreshCause } from '@/app/ops-analysis/utils/canvasRefreshTimer';
import {
  UnifiedFilterBar,
  UnifiedFilterConfigModal,
} from '@/app/ops-analysis/components/unifiedFilter';
import { collectNamespaceOptions } from '@/app/ops-analysis/utils/namespaceFilter';
import {
  collectDashboardDataSourceIds,
  collectDashboardNamespaceIds,
} from '@/app/ops-analysis/utils/canvasResources';
import {
  getOpsChartTheme,
  resolveOpsChartThemeName,
} from '@/app/ops-analysis/utils/chartTheme';
import { resolveDashboardChrome } from '@/app/ops-analysis/utils/homepageDashboardSurface';
import { usePdfExport } from '@/app/ops-analysis/hooks/usePdfExport';
import {
  AppViewFullscreenExit,
  useAppViewFullscreen,
} from '@/app/ops-analysis/components/appFullscreen';
import 'react-resizable/css/styles.css';
import { useSession } from 'next-auth/react';
import { useDashboardLayoutSync } from './hooks/useDashboardLayoutSync';
import {
  DASHBOARD_GRID_COLS,
  scaleDashboardGridSpan,
} from '@/app/ops-analysis/utils/dashboardGridColumns';
import {
  migrateDashboardGridLayout,
  scaleDashboardGridHeight,
  withCurrentDashboardGrid,
} from '@/app/ops-analysis/utils/dashboardGridRows';
import {
  deserializeDashboardGridStackLayout,
  serializeDashboardGridStackLayout,
} from '@/app/ops-analysis/utils/dashboardGridStack';
import {
  buildDashboardGroupStorageKey,
  bumpDashboardGroupWidgetReloadVersions,
  getDashboardGroupWidgetIds,
  insertDashboardWidgetIntoGroup,
  isDashboardGroupItem,
  isDashboardWidgetItem,
  removeDashboardGroupHeader,
  sanitizeCollapsedGroups,
} from '@/app/ops-analysis/utils/dashboardGroups';
import {
  isModuleLicenseCanvasEmpty,
  selectDashboardViewRenderWidgetIds,
  shouldHoldDashboardRenderSignal,
} from '@/app/ops-analysis/utils/dashboardGroupViewVisibility';
import { isCanvasDataSourceLookupDecided } from '@/app/ops-analysis/utils/widgetRequestVersion';
import {
  buildDashboardRenderSignal,
  emitDashboardRenderSignal,
  type DashboardWidgetRenderResult,
  type DashboardRenderSignal,
} from '@/app/ops-analysis/renderContract';
import { prepareDashboardPrintLayout } from '@/app/ops-analysis/utils/prepareDashboardPrintLayout';
import { useCanvasDraft } from '@/app/ops-analysis/hooks/useCanvasDraft';
import {
  restoreDraftRefreshInterval,
  toCanvasDraftResourceId,
  type CanvasDraftPayload,
} from '@/app/ops-analysis/api/canvasDraft';
import { bindCanvasDraftControls } from '@/app/ops-analysis/components/canvasDraftControls';
import { useAiPageContext } from '@/components/ai-page-context';
import { registerToolResultHandler } from '@/components/ai-tool-results/registry';
import {
  applyDashboardProposal,
  preserveClearedFilterValues,
  proposalTargetsDashboard,
} from '@/app/ops-analysis/utils/applyDashboardProposal';
import {
  explainProposalSkips,
  optionsSourceSkipKept,
  proposalSkipMessageParts,
  type ProposalSkip,
} from '@/app/ops-analysis/utils/proposalSkipNotice';
import {
  buildDashboardCanvasTargetsSection,
  buildDashboardEditStateSection,
} from '@/app/ops-analysis/utils/dashboardEditContext';
import {
  claimToolCall,
  DASHBOARD_APPLY_TOOL,
  readDashboardApplyAction,
} from '@/app/ops-analysis/utils/dashboardToolResult';
import { createCanvasWrites, presentAnalysisTurn } from '@/app/ops-analysis/utils/analysisTurnNotice';
import { createCanvasIdentity } from '@/app/ops-analysis/utils/analysisWriteIdentity';
import { changedAppliedIds, diffCanvasWrite } from '@/app/ops-analysis/utils/canvasWriteDiff';
import { restoreCanvasByGrant } from '@/app/ops-analysis/utils/canvasWriteGrant';
import { untouchedNodesChanged } from '@/app/ops-analysis/utils/untouchedCanvasWrite';
import {
  cloneDashboardUndoEntry,
  recordDashboardEdit,
  redoDashboardEdit,
  undoDashboardEdit,
  type DashboardUndoEntry,
} from '@/app/ops-analysis/utils/dashboardAiUndo';
import {
  applyChangedDefaultsIfStillOnPrevious,
  applySelectedOrganizationToFilterValues,
  fillMissingOrganizationFilterValues,
  isOrganizationFilterDefinition,
  buildFilterConfigConfirmSnapshot,
  recomputeTimeRangeValuesFromDefaults,
  resolveCanvasOrganizationId,
} from '@/app/ops-analysis/utils/unifiedFilterState';
import { useShareOrganization } from '@/app/ops-analysis/context/shareOrganization';
import { copyDashboardWidget } from '@/app/ops-analysis/utils/widgetCopy';

interface DashboardProps {
  selectedDashboard?: DirItem | null;
  shareMode?: boolean;
  shareSessionId?: string;
  getDashboardDetailOverride?: (id: string | number, signal?: AbortSignal) => Promise<any>;
  renderMode?: boolean;
  /** 订阅渲染身份的授权 App 名。renderMode 下替代 get_client。 */
  renderAuthorizedAppNames?: readonly string[] | null;
  /** 分享链接配置身份的授权 App 名。shareMode 下替代打开者的 get_client。 */
  shareAuthorizedAppNames?: readonly string[] | null;
  renderFilterValues?: Record<string, FilterValue>;
  renderDataSourceIds?: number[];
  /** 登录首页：只读已保存内容，隐藏筛选条和编辑工具。 */
  homepageMode?: boolean;
  /** 轮播播放：只读展示，隐藏工具栏、筛选条和编辑入口，数据仍走登录态接口。 */
  playbackMode?: boolean;
}

export interface DashboardRef {
  hasUnsavedChanges: () => boolean;
}

const Dashboard = forwardRef<DashboardRef, DashboardProps>(
  ({
    selectedDashboard,
    shareMode = false,
    shareSessionId,
    getDashboardDetailOverride,
    renderMode = false,
    renderAuthorizedAppNames = null,
    shareAuthorizedAppNames = null,
    renderFilterValues,
    renderDataSourceIds,
    homepageMode = false,
    playbackMode = false,
  }, ref) => {
    const { t } = useTranslation();
    const labelStoredFilters = useCallback(
      (filters: UnifiedFilterDefinition[]) =>
        relabelApplicationTopologyFilters({ filters }, {
          system: t('dashboard.applicationTopologyFilterName'),
          depth: t('dashboard.applicationTopologyDepth'),
        }).filters ?? filters,
      [t],
    );
    const { data: session } = useSession();
    const selectedGroup = useDashboardSelectedGroup(renderMode);
    const { authorizedAppNames, appAccessReady } = useDashboardModuleAccess(
      renderMode || shareMode,
      shareMode ? shareAuthorizedAppNames : renderAuthorizedAppNames,
    );
    const shareOrganization = useShareOrganization();
    const selectedOrganizationId = resolveCanvasOrganizationId({
      shareMode,
      renderMode,
      shareSpaceId: shareOrganization?.spaceId,
      selectedGroupId: selectedGroup?.id,
    });
    const selectedOrganizationIdRef = useRef(selectedOrganizationId);
    selectedOrganizationIdRef.current = selectedOrganizationId;
    const previousOrganizationIdRef = useRef(selectedOrganizationId);
    const themeName = renderMode ? 'light' : resolveOpsChartThemeName();
    const chartTheme = useMemo(() => getOpsChartTheme(themeName), [themeName]);
    const isDarkTheme = themeName === 'dark';
    const { getDashboardDetail, saveDashboard } = useDashBoardApi();
    const { updateItem } = useDirectoryApi();
    const { hasPermission } = useBtnPermissions();
    const dataSourceManager = useDataSourceManager();
    const findDataSourceRef = useRef(dataSourceManager.findDataSource);
    findDataSourceRef.current = dataSourceManager.findDataSource;
    const dataSourcesRef = useRef(dataSourceManager.dataSources);
    dataSourcesRef.current = dataSourceManager.dataSources;
    const dataSourceResolver = useCallback(
      (dataSource?: string | number) => findDataSourceRef.current(dataSource),
      [dataSourceManager.dataSources],
    );
    const {
      namespaceList,
      loadCanvasNamespaces,
      canvasDataSourceLookupStatus,
      resetCanvasDataSourceLookup,
    } = useOpsAnalysis();
    const { syncCanvasResources } = useCanvasResources();
    const [isEditMode, setIsEditMode] = useState(false);
    const [addModalVisible, setAddModalVisible] = useState(false);
    const [layout, setLayout] = useState<DashboardLayoutItem[]>([]);
    const [originalLayout, setOriginalLayout] = useState<DashboardLayoutItem[]>(
      [],
    );
    const [collapsedGroups, setCollapsedGroups] = useState<
      Record<string, true>
    >({});
    const viewAuthSnapshot = useDashboardViewAuthSnapshot({
      layout,
      dataSources: dataSourceManager.dataSources,
      dataSourcesReady: isCanvasDataSourceLookupDecided(canvasDataSourceLookupStatus),
      isEditMode,
      canvasDataId: selectedDashboard?.data_id,
      shareSessionId,
      authorizedAppNames,
      appAccessReady,
      enabled: true,
    });
    const [groupNameModalVisible, setGroupNameModalVisible] = useState(false);
    const [groupNameDraft, setGroupNameDraft] = useState('');
    const [editingGroupId, setEditingGroupId] = useState<string | null>(null);
    const [isCreatingGroupName, setIsCreatingGroupName] = useState(false);
    const [pendingNewWidgetGroupId, setPendingNewWidgetGroupId] = useState<
      string | null
    >(null);
    const [configDrawerVisible, setConfigDrawerVisible] = useState(false);
    const dataSourceApi = useDataSourceApi();
    const sourceDataByApiIdRef = useRef(dataSourceApi.getSourceDataByApiId);
    sourceDataByApiIdRef.current = dataSourceApi.getSourceDataByApiId;
    const [currentConfigItem, setCurrentConfigItem] = useState<LayoutItem>();
    const [isNewComponentConfig, setIsNewComponentConfig] = useState(false);
    const [dashboardReloadVersion, setDashboardReloadVersion] = useState(0);
    const [refreshCause, setRefreshCause] =
      useState<CanvasRuntimeRefreshCause>('initial');
    const [savedRefreshInterval, setSavedRefreshInterval] = useState(0);
    const [widgetReloadVersions, setWidgetReloadVersions] = useState<
      Record<string, number>
    >({});
    const [saving, setSaving] = useState(false);
    const [loading, setLoading] = useState(false);
    const [otherConfig, setOtherConfig] = useState<OtherConfig>({});
    const [originalOtherConfig, setOriginalOtherConfig] = useState<OtherConfig>(
      {},
    );
    const [dataVariableOpen, setDataVariableOpen] = useState(false);
    const [dataVariableDraft, setDataVariableDraft] = useState<DataVariable | null>(null);
    const [filterConfigModalVisible, setFilterConfigModalVisible] =
      useState(false);
    const [subscriptionModalVisible, setSubscriptionModalVisible] =
      useState(false);
    const [namespaceDraftId, setNamespaceDraftId] = useState<
      number | undefined
    >(undefined);
    const [appliedFilterDefinitions, setAppliedFilterDefinitions] = useState<
      UnifiedFilterDefinition[]
    >([]);
    const [appliedFilterValues, setAppliedFilterValues] = useState<
      Record<string, FilterValue>
    >({});
    const [appliedNamespaceId, setAppliedNamespaceId] = useState<
      number | undefined
    >(undefined);
    const [undoStack, setUndoStack] = useState<DashboardUndoEntry[]>([]);
    const [redoStack, setRedoStack] = useState<DashboardUndoEntry[]>([]);
    const [filterSearchVersion, setFilterSearchVersion] = useState(0);
    const [namespaceSearchVersion, setNamespaceSearchVersion] = useState(0);
    const exportRef = useRef<HTMLDivElement>(null);
    const canvasScrollRef = useRef<HTMLDivElement>(null);
    const getDashboardDetailRef = useRef(getDashboardDetailOverride ?? getDashboardDetail);
    const collapsedGroupsHydratedKeyRef = useRef<string | null>(null);
    const skipCollapsedGroupsPersistRef = useRef(false);
    const [collapsedGroupsLayoutReadyId, setCollapsedGroupsLayoutReadyId] =
      useState<number | string | null>(null);
    const { shareLoading, openShare } = useCanvasShareAction('dashboard');
    const renderResultsRef = useRef(
      new Map<string, DashboardWidgetRenderResult>(),
    );
    const emittedRenderSignalRef = useRef(false);
    const resumeEditModeAfterFullscreenRef = useRef(false);
    const { isFullscreen, enterFullscreen, exitFullscreen } =
      useAppViewFullscreen();

    useEffect(() => {
      getDashboardDetailRef.current = getDashboardDetailOverride ?? getDashboardDetail;
    }, [getDashboardDetail, getDashboardDetailOverride]);

    const {
      definitions,
      filterValues,
      setFilterValues,
      updateDefinitions,
      setDefinitions,
    } = useUnifiedFilter();
    const [originalDefinitions, setOriginalDefinitions] = useState<
      UnifiedFilterDefinition[]
    >([]);

    const applyQueryState = useCallback(
      (
        nextDefinitions: UnifiedFilterDefinition[],
        nextValues: Record<string, FilterValue>,
        nextNamespaceId: number | undefined,
      ) => {
        setAppliedFilterDefinitions(nextDefinitions);
        setAppliedFilterValues(nextValues);
        setAppliedNamespaceId(nextNamespaceId);
      },
      [],
    );

    const syncDashboardCanvasResources = useCallback(
      async (nextLayout: DashboardLayoutItem[]) => {
        const nextWidgetLayout = nextLayout.filter(isDashboardWidgetItem);

        return syncCanvasResources({
          source: nextWidgetLayout,
          getDataSourceIds: (layout) => Array.from(new Set([
            ...collectDashboardDataSourceIds(layout),
            ...readDataVariables(otherConfig.dataVariables).map((variable) => variable.dataSourceId).filter((id) => id > 0),
            ...(renderDataSourceIds || []),
          ])),
          getNamespaceIds: (layout, sources) => {
            const ids = collectDashboardNamespaceIds(layout, sources);
            readDataVariables(otherConfig.dataVariables).forEach((variable) => {
              sources.find((source) => source.id === variable.dataSourceId)
                ?.namespaces
                ?.forEach((id) => ids.add(id));
            });
            return ids;
          },
        });
      },
      [otherConfig.dataVariables, renderDataSourceIds, syncCanvasResources],
    );

    const dataVariables = useMemo(
      () => readDataVariables(otherConfig.dataVariables),
      [otherConfig.dataVariables],
    );
    const handleCreateDataVariable = useCallback((variable: DataVariable) => {
      setDataVariableDraft(variable);
      setDataVariableOpen(true);
    }, []);

    const {
      buildFiltersFromLayout,
      resolveLayoutNamespaceId,
      syncFilterStateAfterLayoutChange,
      syncFilterValuesWithDefinitions,
      syncLayoutFilterBindings,
    } = useDashboardLayoutSync({
      dataSources: dataSourceManager.dataSources,
      namespaceDraftId,
      appliedNamespaceId,
      applyQueryState,
      setDefinitions,
      setFilterValues,
      dataVariables,
    });

    const dashboardDraftResourceId = toCanvasDraftResourceId(
      selectedDashboard?.data_id,
    );
    const getDashboardDraftPayload = useCallback(
      (): CanvasDraftPayload => ({
        name: selectedDashboard?.name,
        desc: selectedDashboard?.desc || '',
        view_sets: serializeDashboardGridStackLayout(layout),
        filters: definitions,
        other: withCurrentDashboardGrid(otherConfig),
        refresh_interval: savedRefreshInterval,
      }),
      [
        definitions,
        layout,
        otherConfig,
        savedRefreshInterval,
        selectedDashboard?.desc,
        selectedDashboard?.name,
      ],
    );
    const applyDashboardDraftPayload = useCallback(
      (payload: CanvasDraftPayload) => {
        const migratedDraft = migrateDashboardGridLayout(
          deserializeDashboardGridStackLayout(payload.view_sets),
          (payload.other as OtherConfig) || {},
        );
        const nextLayout = migratedDraft.layout;
        const loadedDefinitions = labelStoredFilters(Array.isArray(
          payload.filters,
        )
          ? payload.filters
          : []);
        const nextValues = fillMissingOrganizationFilterValues(
          loadedDefinitions,
          syncFilterValuesWithDefinitions(loadedDefinitions, {}),
          selectedOrganizationId,
        );

        restoreDraftRefreshInterval(payload, setSavedRefreshInterval);
        setLayout(nextLayout);
        setOtherConfig(migratedDraft.other);
        setDefinitions(loadedDefinitions);
        setFilterValues(nextValues);
        applyQueryState(loadedDefinitions, nextValues, appliedNamespaceId);
        void syncDashboardCanvasResources(nextLayout);
      },
      [
        appliedNamespaceId,
        applyQueryState,
        labelStoredFilters,
        setDefinitions,
        setFilterValues,
        setSavedRefreshInterval,
        syncDashboardCanvasResources,
        syncFilterValuesWithDefinitions,
        selectedOrganizationId,
      ],
    );
    const dashboardDraft = useCanvasDraft({
      resourceType: 'dashboard',
      resourceId: dashboardDraftResourceId,
      enabled: Boolean(
        isEditMode &&
          !shareMode &&
          !renderMode &&
          !homepageMode &&
          dashboardDraftResourceId &&
          !selectedDashboard?.is_build_in,
      ),
      getPayload: getDashboardDraftPayload,
      applyPayload: applyDashboardDraftPayload,
    });

    const widgetLayoutItems = useMemo(
      () => layout.filter(isDashboardWidgetItem),
      [layout],
    );

    const emitPreparedRenderSignal = useCallback(
      async (signal: DashboardRenderSignal) => {
        if (emittedRenderSignalRef.current) return;
        emittedRenderSignalRef.current = true;
        if (signal.type === 'report-ready') {
          try {
            await prepareDashboardPrintLayout();
          } catch (error) {
            emitDashboardRenderSignal({
              type: 'report-failed',
              dashboardId: signal.dashboardId,
              widgets: signal.widgets,
              error:
                error instanceof Error
                  ? error.message
                  : 'Dashboard print preparation failed',
            });
            return;
          }
        }
        emitDashboardRenderSignal(signal);
      },
      [],
    );

    const titleTemplateTexts = useMemo(
      () => layout.flatMap((item) => [item.name, item.description ?? '']),
      [layout],
    );
    const titleLabelDependencies = useMemo(
      () => filterTemplateAsyncDependencies(titleTemplateTexts, appliedFilterDefinitions),
      [appliedFilterDefinitions, titleTemplateTexts],
    );
    const titleLabelsPending = Boolean(
      renderMode && (
        titleLabelDependencies.dynamicFilterIds.length > 0
        || titleLabelDependencies.needsOrganization
      ),
    );
    const titleLabelsSettledRef = useRef(!titleLabelsPending);
    const titleLabelsKeyRef = useRef('');
    const titleLabelsKey = `${selectedDashboard?.data_id ?? ''}\0${titleTemplateTexts.join('\0')}`;
    if (titleLabelsKeyRef.current !== titleLabelsKey) {
      titleLabelsKeyRef.current = titleLabelsKey;
      titleLabelsSettledRef.current = !titleLabelsPending;
    }

    const renderSignalWidgetIds = useMemo(() => {
      if (!renderMode) {
        return widgetLayoutItems.map((item) => item.i);
      }
      return selectDashboardViewRenderWidgetIds({
        items: layout,
        mode: isEditMode ? 'edit' : 'view',
        resourcesReady: viewAuthSnapshot.resourcesReady,
        frozen: viewAuthSnapshot.frozen,
        dataSourceLookupStatus: canvasDataSourceLookupStatus,
        isWidgetUnauthorized: viewAuthSnapshot.isWidgetUnauthorized,
      });
    }, [
      canvasDataSourceLookupStatus,
      isEditMode,
      layout,
      renderMode,
      viewAuthSnapshot.frozen,
      viewAuthSnapshot.isWidgetUnauthorized,
      viewAuthSnapshot.resourcesReady,
      widgetLayoutItems,
    ]);

    const flushRenderSignal = useCallback(() => {
      if (!renderMode || emittedRenderSignalRef.current) return;
      if (!viewAuthSnapshot.resourcesReady || !viewAuthSnapshot.frozen) return;
      if (shouldHoldDashboardRenderSignal({
        loading,
        layoutReadyDashboardId: collapsedGroupsLayoutReadyId,
        dashboardId: selectedDashboard?.data_id,
      })) {
        return;
      }
      const dashboardId = selectedDashboard?.data_id || 'unknown';
      if (renderSignalWidgetIds.length === 0) {
        void emitPreparedRenderSignal({
          type: 'report-ready',
          dashboardId: String(dashboardId),
          widgets: [],
        });
        return;
      }
      const signal = buildDashboardRenderSignal(
        dashboardId,
        renderSignalWidgetIds,
        renderResultsRef.current,
      );
      if (!signal) return;
      if (signal.type === 'report-ready' && titleLabelsPending && !titleLabelsSettledRef.current) {
        return;
      }
      void emitPreparedRenderSignal(signal);
    }, [
      collapsedGroupsLayoutReadyId,
      emitPreparedRenderSignal,
      loading,
      renderMode,
      renderSignalWidgetIds,
      selectedDashboard?.data_id,
      titleLabelsPending,
      viewAuthSnapshot.frozen,
      viewAuthSnapshot.resourcesReady,
    ]);

    useEffect(() => {
      flushRenderSignal();
    }, [flushRenderSignal]);

    const exportWidgetIds = useMemo(() => {
      const storedWidgetIds = selectDashboardViewRenderWidgetIds({
        items: layout,
        mode: isEditMode ? 'edit' : 'view',
        resourcesReady: viewAuthSnapshot.resourcesReady,
        frozen: viewAuthSnapshot.frozen,
        dataSourceLookupStatus: canvasDataSourceLookupStatus,
        isWidgetUnauthorized: viewAuthSnapshot.isWidgetUnauthorized,
      });
      const widgetGroupById = new Map(
        layout
          .filter(isDashboardWidgetItem)
          .map((item) => [item.i, item.groupId]),
      );
      return storedWidgetIds.filter((widgetId) => {
        const groupId = widgetGroupById.get(widgetId);
        return !groupId || !collapsedGroups[groupId];
      });
    }, [
      canvasDataSourceLookupStatus,
      collapsedGroups,
      isEditMode,
      layout,
      viewAuthSnapshot.frozen,
      viewAuthSnapshot.isWidgetUnauthorized,
      viewAuthSnapshot.resourcesReady,
    ]);
    const exportDisabled = loading || !viewAuthSnapshot.resourcesReady || !viewAuthSnapshot.frozen;
    const {
      exporting, exportReadinessProbe, handleExportPdf, recordExportStatus, invalidateExport,
    } = usePdfExport({
      rootRef: exportRef,
      canvasId: selectedDashboard?.data_id,
      filename: selectedDashboard?.name || 'dashboard',
      widgetIds: exportWidgetIds,
      disabled: exportDisabled,
    });
    useLayoutEffect(invalidateExport, [
      invalidateExport,
      dashboardReloadVersion,
      filterSearchVersion,
      namespaceDraftId,
      appliedNamespaceId,
      appliedFilterValues,
      collapsedGroups,
      layout,
      widgetReloadVersions,
      isEditMode,
      isFullscreen,
    ]);

    const handleWidgetRenderStatus = useCallback(
      (result: DashboardWidgetRenderResult) => {
        recordExportStatus(result);
        if (!renderMode || emittedRenderSignalRef.current) return;
        renderResultsRef.current.set(result.widgetId, result);
        flushRenderSignal();
      },
      [flushRenderSignal, recordExportStatus, renderMode],
    );

    const handleTitleLabelsSettled = useCallback(() => {
      titleLabelsSettledRef.current = true;
      flushRenderSignal();
    }, [flushRenderSignal]);

    const groupIds = useMemo(
      () => new Set(layout.filter(isDashboardGroupItem).map((item) => item.i)),
      [layout],
    );

    const collapsedGroupStorageKey = useMemo(() => {
      const username = (session?.user as { username?: string } | undefined)
        ?.username;
      if (!username || !selectedDashboard?.data_id) {
        return null;
      }

      return buildDashboardGroupStorageKey(username, selectedDashboard.data_id);
    }, [selectedDashboard?.data_id, session?.user]);

    const namespaceOptions = useMemo(() => {
      const options = collectNamespaceOptions(
        widgetLayoutItems,
        dataSourceManager.dataSources,
        namespaceList,
      );
      const seen = new Set(options.map((item) => item.value));
      readDataVariables(otherConfig.dataVariables).forEach((variable) => {
        dataSourceManager.dataSources.find((source) => source.id === variable.dataSourceId)
          ?.namespaces
          ?.forEach((id) => {
            if (seen.has(id)) return;
            const namespace = namespaceList.find((item) => item.id === id);
            if (!namespace) return;
            seen.add(id);
            options.push({ label: namespace.name || String(id), value: id });
          });
      });
      return options;
    }, [widgetLayoutItems, dataSourceManager.dataSources, namespaceList, otherConfig.dataVariables]);

    useEffect(() => {
      if (namespaceOptions.length > 0) {
        const fallbackNamespaceId = namespaceOptions[0].value;
        const draftValid =
          namespaceDraftId !== undefined &&
          namespaceOptions.some((o) => o.value === namespaceDraftId);
        const appliedValid =
          appliedNamespaceId !== undefined &&
          namespaceOptions.some((o) => o.value === appliedNamespaceId);

        if (!draftValid) {
          setNamespaceDraftId(fallbackNamespaceId);
        }
        if (!appliedValid) {
          setAppliedNamespaceId(fallbackNamespaceId);
        }
      } else {
        setNamespaceDraftId(undefined);
        setAppliedNamespaceId(undefined);
      }
    }, [namespaceOptions, namespaceDraftId, appliedNamespaceId]);

    const namespaceSelectorElement = useMemo(() => {
      if (namespaceOptions.length <= 1) return undefined;
      return (
        <div className="flex items-center gap-2">
          <span className="text-sm text-(--color-text-2) whitespace-nowrap">
            {t('namespace.title')}:
          </span>
          <Select
            value={namespaceDraftId}
            onChange={(val: number) => {
              setNamespaceDraftId(val);
            }}
            options={namespaceOptions}
            style={{ minWidth: 160 }}
          />
        </div>
      );
    }, [namespaceOptions, namespaceDraftId, t]);

    const playbackDetail = usePlaybackInitialDetail();
    const playbackDetailRef = useRef(playbackDetail);
    playbackDetailRef.current = playbackDetail;
    const dashboardLoadSeqRef = useRef(0);
    const loadCanvasNamespacesRef = useRef(loadCanvasNamespaces);
    const syncDashboardCanvasResourcesRef = useRef(syncDashboardCanvasResources);
    const selectedDashboardRef = useRef(selectedDashboard);
    loadCanvasNamespacesRef.current = loadCanvasNamespaces;
    syncDashboardCanvasResourcesRef.current = syncDashboardCanvasResources;
    selectedDashboardRef.current = selectedDashboard;
    const dashboardId = selectedDashboard?.data_id;
    // 订阅页每次 lookup 状态更新都会给出新的 filter_values 引用；按内容签名依赖，
    // 避免 lookup 失败后反复 loading→error，把已决画布又打回整页 Spin。
    const renderFilterValuesSignature = JSON.stringify(renderFilterValues ?? null);
    const renderFilterValuesRef = useRef(renderFilterValues);
    renderFilterValuesRef.current = renderFilterValues;

    // 换盘先丢掉上一张的数据源代数和筛选，再让本次加载占用新代数。
    // 若复位落在播放种子的同步 lookup 之后，完成态会被打回 loading，加载门不再打开。
    useEffect(() => {
      resetCanvasDataSourceLookup();
      collapsedGroupsHydratedKeyRef.current = null;
      skipCollapsedGroupsPersistRef.current = false;
      setCollapsedGroupsLayoutReadyId(null);
      setIsEditMode(false);
      setAddModalVisible(false);
      setConfigDrawerVisible(false);
      setCurrentConfigItem(undefined);
      setIsNewComponentConfig(false);
      setGroupNameModalVisible(false);
      setGroupNameDraft('');
      setEditingGroupId(null);
      setIsCreatingGroupName(false);
      setSaving(false);
      setDashboardReloadVersion(0);
      setRefreshCause('initial');
      setSavedRefreshInterval(0);
      setFilterSearchVersion(0);
      setNamespaceSearchVersion(0);
      setWidgetReloadVersions({});
      setAppliedFilterDefinitions([]);
      setAppliedFilterValues({});
      setNamespaceDraftId(undefined);
      setAppliedNamespaceId(undefined);
      setUndoStack([]);
      setRedoStack([]);
      setPendingNewWidgetGroupId(null);
    }, [resetCanvasDataSourceLookup, selectedDashboard?.data_id]);

    const commitDashboardPlaybackDocument = useCallback((
      playbackDocument: DashboardPlaybackDocument,
      canvasId: string | number,
    ) => {
      if (playbackDocument.layout.length) {
        setLayout(playbackDocument.layout);
        setOriginalLayout([...playbackDocument.layout]);
      } else {
        setLayout([]);
        setOriginalLayout([]);
        void loadCanvasNamespacesRef.current([]);
      }
      setCollapsedGroupsLayoutReadyId(canvasId);
      setOtherConfig(playbackDocument.other);
      setOriginalOtherConfig({ ...playbackDocument.other });
      setSavedRefreshInterval(playbackDocument.refreshInterval);
      setDefinitions(playbackDocument.definitions);
      setFilterValues(playbackDocument.values);
      setAppliedFilterDefinitions(playbackDocument.definitions);
      setAppliedFilterValues(playbackDocument.values);
      setOriginalDefinitions([...playbackDocument.definitions]);
      setLoading(false);
    }, []);

    useLayoutEffect(() => {
      if (!playbackMode || dashboardId == null) {
        return;
      }
      const detail = readPlaybackInitialDetail<DashboardPlaybackDetail>(
        playbackDetail,
        'dashboard',
        dashboardId,
      );
      if (!detail) {
        return;
      }
      commitDashboardPlaybackDocument(prepareDashboardPlaybackDocument(detail, {
        canvasId: dashboardId,
        labelFilters: labelStoredFilters,
        syncValues: syncFilterValuesWithDefinitions,
        organizationId: selectedOrganizationIdRef.current,
        homepageMode,
        renderMode,
        renderFilterValues: renderFilterValuesRef.current,
      }), dashboardId);
    }, [
      commitDashboardPlaybackDocument,
      dashboardId,
      homepageMode,
      labelStoredFilters,
      playbackDetail,
      playbackMode,
      renderFilterValuesSignature,
      renderMode,
      syncFilterValuesWithDefinitions,
    ]);

    useEffect(() => {
      const requestId = dashboardLoadSeqRef.current + 1;
      dashboardLoadSeqRef.current = requestId;
      const detailController = new AbortController();
      const isCurrentLoad = () => dashboardLoadSeqRef.current === requestId;

      const loadDashboardData = async () => {
        if (!isCurrentLoad()) {
          return;
        }
        const dashboard = selectedDashboardRef.current;
        if (!dashboard || dashboard.data_id !== dashboardId) {
          setLoading(false);
          setCollapsedGroupsLayoutReadyId(null);
          setLayout([]);
          setOriginalLayout([]);
          setOtherConfig({});
          setOriginalOtherConfig({});
          setDefinitions([]);
          setFilterValues({});
          setAppliedFilterDefinitions([]);
          setAppliedFilterValues({});
          setOriginalDefinitions([]);
          return;
        }
        try {
          if (playbackMode) {
            const seeded = readPlaybackInitialDetail<DashboardPlaybackDetail>(
              playbackDetailRef.current,
              'dashboard',
              dashboard.data_id,
            );
            if (!seeded) {
              setLoading(true);
            }
            const dashboardData = seeded ?? await getDashboardDetailRef.current(
              dashboard.data_id,
              detailController.signal,
            );
            if (!isCurrentLoad()) {
              return;
            }
            const playbackDocument = prepareDashboardPlaybackDocument(dashboardData, {
              canvasId: dashboard.data_id,
              labelFilters: labelStoredFilters,
              syncValues: syncFilterValuesWithDefinitions,
              organizationId: selectedOrganizationIdRef.current,
              homepageMode,
              renderMode,
              renderFilterValues: renderFilterValuesRef.current,
            });
            if (!isCurrentLoad()) {
              return;
            }
            commitDashboardPlaybackDocument(playbackDocument, dashboard.data_id);
            void syncDashboardCanvasResourcesRef.current(playbackDocument.layout);
            return;
          }
          setLoading(true);
          const dashboardData = await getDashboardDetailRef.current(
            dashboard.data_id,
            detailController.signal,
          );
          if (!isCurrentLoad()) {
            return;
          }
          const playbackDocument = prepareDashboardPlaybackDocument(dashboardData, {
            canvasId: dashboard.data_id,
            labelFilters: labelStoredFilters,
            syncValues: syncFilterValuesWithDefinitions,
            organizationId: selectedOrganizationIdRef.current,
            homepageMode,
            renderMode,
            renderFilterValues,
          });
          await syncDashboardCanvasResourcesRef.current(playbackDocument.layout);
          if (!isCurrentLoad()) {
            return;
          }
          commitDashboardPlaybackDocument(playbackDocument, dashboard.data_id);
        } catch (error) {
          if (!isCurrentLoad()) {
            return;
          }
          console.error('加载仪表盘数据失败:', error);
          setCollapsedGroupsLayoutReadyId(dashboard.data_id);
          setLayout([]);
          setOriginalLayout([]);
          setOtherConfig({});
          setOriginalOtherConfig({});
          setDefinitions([]);
          setFilterValues({});
          setAppliedFilterDefinitions([]);
          setAppliedFilterValues({});
          setOriginalDefinitions([]);
          if (renderMode && !emittedRenderSignalRef.current) {
            emittedRenderSignalRef.current = true;
            emitDashboardRenderSignal({
              type: 'report-failed',
              dashboardId: String(dashboard.data_id),
              widgets: [],
              error:
                error instanceof Error
                  ? error.message
                  : 'Dashboard layout load failed',
            });
          }
        } finally {
          if (isCurrentLoad()) {
            setLoading(false);
          }
        }
      };
      void loadDashboardData();
      return () => {
        if (dashboardLoadSeqRef.current === requestId) {
          dashboardLoadSeqRef.current += 1;
        }
        detailController.abort();
      };
    }, [
      commitDashboardPlaybackDocument,
      dashboardId,
      homepageMode,
      labelStoredFilters,
      playbackMode,
      renderMode,
      renderFilterValuesSignature,
      syncFilterValuesWithDefinitions,
    ]);

    useEffect(() => {
      const previousOrganizationId = previousOrganizationIdRef.current;
      previousOrganizationIdRef.current = selectedOrganizationId;
      if (selectedOrganizationId === undefined || !definitions.length) {
        return;
      }
      if (previousOrganizationId === selectedOrganizationId) {
        return;
      }
      const nextFilterValues = applySelectedOrganizationToFilterValues(
        definitions,
        filterValues,
        selectedOrganizationId,
      );
      const appliedDefs = appliedFilterDefinitions.length
        ? appliedFilterDefinitions
        : definitions;
      const nextAppliedValues = applySelectedOrganizationToFilterValues(
        appliedDefs,
        appliedFilterValues,
        selectedOrganizationId,
      );
      const organizationFilterIds = definitions
        .filter((definition) => definition.enabled && isOrganizationFilterDefinition(definition))
        .map((definition) => definition.id);
      const unchanged = organizationFilterIds.every(
        (filterId) => nextFilterValues[filterId] === filterValues[filterId]
          && nextAppliedValues[filterId] === appliedFilterValues[filterId],
      );
      if (unchanged) {
        return;
      }
      setFilterValues(nextFilterValues);
      applyQueryState(appliedDefs, nextAppliedValues, appliedNamespaceId);
      setFilterSearchVersion((prev) => prev + 1);
    }, [
      appliedFilterDefinitions,
      appliedFilterValues,
      appliedNamespaceId,
      applyQueryState,
      definitions,
      filterValues,
      selectedOrganizationId,
    ]);

    useEffect(() => {
      const selectedDashboardId = selectedDashboard?.data_id;

      if (!collapsedGroupStorageKey) {
        collapsedGroupsHydratedKeyRef.current = null;
        setCollapsedGroups({});
        return;
      }

      if (
        loading ||
        collapsedGroupsLayoutReadyId !== selectedDashboardId ||
        collapsedGroupsHydratedKeyRef.current === collapsedGroupStorageKey
      ) {
        return;
      }

      let parsedValue: unknown = {};

      try {
        const rawValue = window.localStorage.getItem(collapsedGroupStorageKey);
        parsedValue = rawValue ? JSON.parse(rawValue) : {};
      } catch {
        parsedValue = {};
      }

      collapsedGroupsHydratedKeyRef.current = collapsedGroupStorageKey;
      skipCollapsedGroupsPersistRef.current = true;
      setCollapsedGroups(sanitizeCollapsedGroups(parsedValue, groupIds));
    }, [
      collapsedGroupStorageKey,
      collapsedGroupsLayoutReadyId,
      groupIds,
      loading,
      selectedDashboard?.data_id,
    ]);

    useEffect(() => {
      const selectedDashboardId = selectedDashboard?.data_id;

      if (
        !collapsedGroupStorageKey ||
        loading ||
        collapsedGroupsLayoutReadyId !== selectedDashboardId ||
        collapsedGroupsHydratedKeyRef.current !== collapsedGroupStorageKey
      ) {
        return;
      }

      if (skipCollapsedGroupsPersistRef.current) {
        skipCollapsedGroupsPersistRef.current = false;
        return;
      }

      const sanitized = sanitizeCollapsedGroups(collapsedGroups, groupIds);

      if (Object.keys(sanitized).length === 0) {
        window.localStorage.removeItem(collapsedGroupStorageKey);
        return;
      }

      window.localStorage.setItem(
        collapsedGroupStorageKey,
        JSON.stringify(sanitized),
      );
    }, [
      collapsedGroupStorageKey,
      collapsedGroups,
      collapsedGroupsLayoutReadyId,
      groupIds,
      loading,
      selectedDashboard?.data_id,
    ]);

    const toggleCollapsedGroup = useCallback((groupId: string) => {
      const isExpanding = Boolean(collapsedGroups[groupId]);

      setCollapsedGroups((previous) => {
        if (previous[groupId]) {
          const next = { ...previous };
          delete next[groupId];
          return next;
        }

        return { ...previous, [groupId]: true };
      });

      if (isExpanding) {
        setWidgetReloadVersions((versions) =>
          bumpDashboardGroupWidgetReloadVersions(layout, groupId, versions),
        );
      }
    }, [collapsedGroups, layout]);

    const canvasActionStateRef = useRef({
      layout,
      isEditMode,
      shareMode,
      definitions,
      filterValues,
      appliedFilterValues,
      editingGroupId,
      t,
      buildFiltersFromLayout,
      syncLayoutFilterBindings,
      syncFilterValuesWithDefinitions,
      syncDashboardCanvasResources,
      syncFilterStateAfterLayoutChange,
    });
    canvasActionStateRef.current = {
      layout,
      isEditMode,
      shareMode,
      definitions,
      filterValues,
      appliedFilterValues,
      editingGroupId,
      t,
      buildFiltersFromLayout,
      syncLayoutFilterBindings,
      syncFilterValuesWithDefinitions,
      syncDashboardCanvasResources,
      syncFilterStateAfterLayoutChange,
    };

    const undoEntryRef = useRef<DashboardUndoEntry>({
      layout,
      definitions,
      filterValues,
      appliedDefinitions: appliedFilterDefinitions,
      appliedFilterValues,
      namespaceDraftId,
      appliedNamespaceId,
    });
    undoEntryRef.current = {
      layout,
      definitions,
      filterValues,
      appliedDefinitions: appliedFilterDefinitions,
      appliedFilterValues,
      namespaceDraftId,
      appliedNamespaceId,
    };
    const applyingHistoryRef = useRef(false);
    const recordUndoRef = useRef<() => void>(() => undefined);
    recordUndoRef.current = () => {
      if (applyingHistoryRef.current) return;
      const snapshot = cloneDashboardUndoEntry(undoEntryRef.current);
      setUndoStack((stack) => recordDashboardEdit(stack, snapshot).undo);
      setRedoStack([]);
    };

    const applyProposalRef = useRef({
      isEditMode,
      locked: Boolean(homepageMode || playbackMode || renderMode || shareMode),
      ready: !loading && collapsedGroupsLayoutReadyId === dashboardId,
      layout,
      definitions,
      filterValues,
      otherConfig,
      savedRefreshInterval,
      selectedDashboardId: selectedDashboard?.data_id,
      selectedOrganizationId,
      appliedNamespaceId,
      appliedFilterDefinitions,
      appliedFilterValues,
      namespaceDraftId,
    });
    applyProposalRef.current = {
      isEditMode,
      locked: Boolean(homepageMode || playbackMode || renderMode || shareMode),
      ready: !loading && collapsedGroupsLayoutReadyId === dashboardId,
      layout,
      definitions,
      filterValues,
      otherConfig,
      savedRefreshInterval,
      selectedDashboardId: selectedDashboard?.data_id,
      selectedOrganizationId,
      appliedNamespaceId,
      appliedFilterDefinitions,
      appliedFilterValues,
      namespaceDraftId,
    };
    const appliedToolCallsRef = useRef(new Set<string>());
    const [canvasWrites] = useState(createCanvasWrites);
    const [canvasIdentity] = useState(createCanvasIdentity);
    const canvasIdentityRef = useRef(canvasIdentity);
    canvasIdentityRef.current = canvasIdentity;
    useLayoutEffect(() => {
      canvasWrites.clear();
      canvasIdentity.remount();
    }, [canvasWrites, canvasIdentity, dashboardId, selectedOrganizationId]);
    useLayoutEffect(() => {
      canvasIdentity.bumpRevision();
    }, [canvasIdentity, layout, definitions, filterValues, otherConfig, savedRefreshInterval]);

    useEffect(() => {
      return registerToolResultHandler(DASHBOARD_APPLY_TOOL, (result) => {
        if (!claimToolCall(appliedToolCallsRef.current, result.toolCallId)) return;
        const current = applyProposalRef.current;
        const presentation = presentAnalysisTurn(result.content, { locked: current.locked, surface: 'dashboard' });
        const action = readDashboardApplyAction(result.content);
        const id = current.selectedDashboardId;
        if (action && (id == null || !proposalTargetsDashboard(action.dashboardId, id)
          || (presentation.proposalId && action.dashboardId === 'current'))) {
          return;
        }
        if (!action) return;
        const identity = canvasIdentityRef.current.readIdentity(action as unknown as Record<string, unknown>);
        if (!canvasIdentityRef.current.accept(identity)) {
          return;
        }
        const write = canvasWrites.begin(id, presentation.proposalId);
        if (!presentation.write || !current.ready) {
          write.finish('refused');
          return;
        }
        void (async () => {
          const refusals = await listComposedProposalRefusals(action.proposal.layout || [], async (source) => {
            const rawId = source.dataSource;
            const dataSourceId = typeof rawId === 'string' ? parseInt(rawId, 10) : rawId;
            if (typeof dataSourceId !== 'number' || !Number.isFinite(dataSourceId)) {
              return { failed: true };
            }
            try {
              const loaded = await fetchCompareData({
                dataSourceId,
                getSourceDataByApiId: sourceDataByApiIdRef.current,
                config: source,
                dataSource: dataSourcesRef.current.find((item) => item.id === dataSourceId),
                unifiedFilterValues: current.appliedFilterValues,
                filterBindings: source.filterBindings,
                filterDefinitions: current.appliedFilterDefinitions,
                chartType: source.chartType,
              });
              if (loaded.currentData == null) return { failed: true };
              return { rows: loaded.currentData };
            } catch {
              return { failed: true };
            }
          });
          if (!write.isCurrent()) return;
          const latest = applyProposalRef.current;
          if (!latest.ready || latest.locked || latest.selectedDashboardId !== id
            || latest.layout !== current.layout || latest.definitions !== current.definitions
            || latest.filterValues !== current.filterValues || latest.isEditMode !== current.isEditMode
            || latest.otherConfig !== current.otherConfig || latest.savedRefreshInterval !== current.savedRefreshInterval
            || !canvasIdentityRef.current.accept(identity)) {
            write.finish('refused');
            return;
          }
          const proposal = withoutRefusedComposedWidgets(action.proposal, refusals);
          const composedSkips: ProposalSkip[] = refusals.map((item) => ({
            i: item.i,
            name: item.name,
            reason: item.reason,
            kept: Boolean(item.i && current.layout.some((widget) => widget.i === item.i)),
          }));
          const applied = applyDashboardProposal({
            layout: current.layout,
            filters: current.definitions,
            filterValues: current.filterValues,
            proposal,
            dataSources: dataSourcesRef.current,
            allocateId: (preferred, used) => (preferred && !used.has(preferred) ? preferred : uuidv4()),
          });
          if (!applied.ok) {
            write.finish('refused');
            return;
          }
          const knownFilters = new Set(current.definitions.map((filter) => filter.id));
          const incomingSkips = [...(action.skips || []), ...composedSkips, ...(applied.skips || [])]
            .filter((skip) => skip.reason !== 'filter-remove-ignored' || (skip.i != null && knownFilters.has(skip.i)))
            .map((skip) => (
              (skip.reason === 'options-source-invalid' || skip.reason === 'static-options-invalid')
                && skip.kept === undefined
                ? { ...skip, kept: optionsSourceSkipKept(skip, current.definitions, current.layout) }
                : skip
            ));
          const skips = explainProposalSkips(
            incomingSkips,
            current.layout,
            action.proposal,
          ).filter((skip) => proposalSkipMessageParts(skip).length > 0);
          const mergedFilters = buildFiltersFromLayout(applied.layout, applied.filters);
          const nextValues = preserveClearedFilterValues(
            fillMissingOrganizationFilterValues(
              mergedFilters,
              preserveClearedFilterValues(
                syncFilterValuesWithDefinitions(mergedFilters, applied.filterValues),
                applied.filterValues,
              ),
              current.selectedOrganizationId,
            ),
            applied.filterValues,
          );
          const syncedLayout = syncLayoutFilterBindings(applied.layout, mergedFilters);
          if (!action.grant) {
            write.finish('refused');
            return;
          }
          const proposedOther = applied.otherConfig
            ? withCurrentDashboardGrid({ ...current.otherConfig, ...applied.otherConfig })
            : current.otherConfig;
          const proposedInterval = applied.refreshInterval ?? current.savedRefreshInterval;
          const mentioned = new Set(
            [...(action.proposal.layout || []), ...(action.proposal.groups || [])]
              .map((item) => item.i || item.id)
              .filter((id): id is string => typeof id === 'string' && id.length > 0),
          );
          const removedGroups = new Set(
            (action.proposal.groups || []).flatMap((group) => (
              group.removed && (group.i || group.id) ? [group.i || group.id] : []
            )),
          );
          if (untouchedNodesChanged(current.layout, syncedLayout, mentioned, removedGroups)) {
            write.finish('refused');
            return;
          }
          const diffs = diffCanvasWrite({
            beforeNodes: current.layout,
            afterNodes: syncedLayout,
            beforeFilters: current.definitions,
            afterFilters: mergedFilters,
            beforeFilterValues: current.filterValues,
            afterFilterValues: nextValues,
            beforeOtherConfig: current.otherConfig,
            afterOtherConfig: proposedOther,
            beforeRefreshInterval: current.savedRefreshInterval,
            afterRefreshInterval: proposedInterval,
            proposal: action.proposal,
          });
          const restored = restoreCanvasByGrant({
            beforeNodes: current.layout,
            afterNodes: syncedLayout,
            diffs,
            grant: action.grant,
          });
          if (!restored.ok) {
            write.finish('refused');
            return;
          }
          const grantedLayout = restored.nodes as typeof syncedLayout;
          const nextOther = restored.top.otherConfig !== undefined
            ? restored.top.otherConfig as typeof current.otherConfig
            : proposedOther;
          const nextInterval = restored.top.refreshInterval !== undefined
            ? restored.top.refreshInterval as typeof current.savedRefreshInterval
            : proposedInterval;
          const grantedFilters = restored.restored.length ? buildFiltersFromLayout(grantedLayout, applied.filters) : mergedFilters;
          const grantedValues = restored.restored.length
            ? preserveClearedFilterValues(
              fillMissingOrganizationFilterValues(
                grantedFilters,
                preserveClearedFilterValues(
                  syncFilterValuesWithDefinitions(grantedFilters, applied.filterValues),
                  applied.filterValues,
                ),
                current.selectedOrganizationId,
              ),
              applied.filterValues,
            )
            : nextValues;
          const grantedSynced = restored.restored.length ? syncLayoutFilterBindings(grantedLayout, grantedFilters) : grantedLayout;
          if (nextInterval === current.savedRefreshInterval
            && JSON.stringify(nextOther) === JSON.stringify(current.otherConfig)
            && JSON.stringify(grantedSynced) === JSON.stringify(current.layout)
            && JSON.stringify(grantedFilters) === JSON.stringify(current.definitions)
            && JSON.stringify(grantedValues) === JSON.stringify(current.filterValues)) {
            canvasIdentityRef.current.markApplied(identity);
            write.finish('noop');
            message.info(t('dashboard.aiTurnNoChange'));
            return;
          }
          if (!current.isEditMode) setIsEditMode(true);
          recordUndoRef.current();
          setLayout(grantedSynced);
          syncFilterStateAfterLayoutChange(grantedFilters, grantedValues, grantedValues);
          if (JSON.stringify(nextOther) !== JSON.stringify(current.otherConfig)) setOtherConfig(nextOther);
          if (nextInterval !== current.savedRefreshInterval) setSavedRefreshInterval(nextInterval);
          canvasIdentityRef.current.markApplied(identity);
          const partial = skips.length > 0 || Boolean(applied.warnings?.length) || diffs.some((item) => item.kind === 'spill');
          write.finish(
            partial ? 'partial' : 'applied',
            undefined,
            changedAppliedIds(current.layout, grantedSynced),
          );
          if (!partial) message.success(t('dashboard.aiApplySuccess'));
          void syncDashboardCanvasResources(grantedSynced).then((canvasDataSources) => {
            if (canvasDataSources == null) return;
            const latest = applyProposalRef.current;
            if (!write.isCurrent() || latest.selectedDashboardId !== id || latest.layout !== grantedSynced
              || !latest.isEditMode || latest.locked || latest.appliedNamespaceId !== undefined) return;
            const nextNamespaceId = resolveLayoutNamespaceId(grantedSynced, canvasDataSources);
            if (nextNamespaceId === undefined) return;
            setNamespaceDraftId(nextNamespaceId);
            applyQueryState(grantedFilters, grantedValues, nextNamespaceId);
            setNamespaceSearchVersion((version) => version + 1);
          }).catch(() => undefined);
        })().catch(() => {
          if (!write.isCurrent()) return;
          write.finish('refused');
        });
      });
    }, [
      canvasWrites,
      applyQueryState,
      buildFiltersFromLayout,
      resolveLayoutNamespaceId,
      syncDashboardCanvasResources,
      syncFilterStateAfterLayoutChange,
      syncFilterValuesWithDefinitions,
      syncLayoutFilterBindings,
      t,
    ]);

    useAiPageContext(() => {
      const mode = shareMode
        ? 'share'
        : homepageMode
          ? 'homepage'
          : playbackMode
            ? 'playback'
            : renderMode
              ? 'render'
              : isEditMode
                ? 'edit'
                : 'view';
      return {
        app: 'ops-analysis',
        sections: [
          buildDashboardCanvasTargetsSection(layout, mode, dashboardId, canvasWrites.read(dashboardId), canvasIdentity.snapshot()),
          buildDashboardEditStateSection({
            dashboardId: selectedDashboard?.data_id,
            name: selectedDashboard?.name,
            layout,
            filters: definitions,
            filterValues,
            otherConfig,
            refreshInterval: savedRefreshInterval,
            mode,
          }),
        ],
      };
    }, [
      isEditMode,
      shareMode,
      homepageMode,
      playbackMode,
      renderMode,
      layout,
      definitions,
      filterValues,
      otherConfig,
      savedRefreshInterval,
      selectedDashboard?.data_id,
      selectedDashboard?.name,
      canvasIdentity,
    ]);

    const openAddModal = useCallback((groupId?: string) => {
      if (homepageMode) {
        return;
      }
      setIsEditMode(true);
      setPendingNewWidgetGroupId(groupId ?? null);
      setAddModalVisible(true);
    }, [homepageMode]);

    const closeAddModal = () => {
      setAddModalVisible(false);
      setPendingNewWidgetGroupId(null);
    };

    const closeGroupNameModal = useCallback(() => {
      setGroupNameModalVisible(false);
      setGroupNameDraft('');
      setEditingGroupId(null);
      setIsCreatingGroupName(false);
    }, []);

    // 检查是否有未保存的更改
    const hasUnsavedChanges = () => {
      if (
        originalLayout.length === 0 &&
        layout.length === 0 &&
        Object.keys(originalOtherConfig).length === 0 &&
        Object.keys(otherConfig).length === 0 &&
        originalDefinitions.length === 0 &&
        definitions.length === 0
      ) {
        return false;
      }
      try {
        const layoutChanged =
          JSON.stringify(layout) !== JSON.stringify(originalLayout);
        const otherConfigChanged =
          JSON.stringify(otherConfig) !== JSON.stringify(originalOtherConfig);
        const filtersChanged =
          JSON.stringify(definitions) !== JSON.stringify(originalDefinitions);
        return layoutChanged || otherConfigChanged || filtersChanged;
      } catch (error) {
        console.error('检查未保存更改时出错:', error);
        return false;
      }
    };

    // 暴露方法给父组件
    useImperativeHandle(ref, () => ({
      hasUnsavedChanges,
    }));

    const handleRefresh = () => {
      applyQueryState(definitions, filterValues, namespaceDraftId);
      setRefreshCause('manual');
      setDashboardReloadVersion((prev) => prev + 1);
    };

    const handlePeriodicRefresh = useCallback(
      (cause: CanvasRuntimeRefreshCause = 'periodic') => {
        setRefreshCause(cause);
        setDashboardReloadVersion((prev) => prev + 1);
      },
      [],
    );

    const canPersistRefreshInterval = canPersistCanvasRefreshInterval({
      shareMode,
      isBuiltIn: Boolean(selectedDashboard?.is_build_in),
      hasEditPermission: hasPermission(['EditChart']),
    });

    const { effectiveRefreshInterval, handleFrequencyChange } =
      useCanvasPeriodicRefresh({
        canvasId: selectedDashboard?.data_id,
        savedInterval: savedRefreshInterval,
        canPersist: canPersistRefreshInterval,
        enabled: canvasPeriodicRefreshEnabled(!renderMode && !isEditMode && !exporting, playbackMode),
        patchRefreshInterval: async (interval) => {
          if (!selectedDashboard?.data_id) {
            return;
          }
          await updateItem('dashboard', selectedDashboard.data_id, {
            refresh_interval: interval,
          });
        },
        onPeriodicRefresh: handlePeriodicRefresh,
        onSavedIntervalChange: setSavedRefreshInterval,
      });

    const handleLayoutCommit = useCallback(
      (newLayout: DashboardLayoutItem[]) => {
        if (!isEditMode) {
          return;
        }
        if (JSON.stringify(undoEntryRef.current.layout) === JSON.stringify(newLayout)) {
          return;
        }
        recordUndoRef.current();
        setLayout(newLayout);
      },
      [isEditMode],
    );

    const handleTopologyLayoutChange = useCallback(
      (
        widgetId: string,
        nextTopology: NonNullable<
          NonNullable<DashboardWidgetLayoutItem['valueConfig']>['networkStatusTopology']
        >,
      ) => {
        if (!isEditMode || shareMode) return;
        recordUndoRef.current();
        setLayout((prevLayout) =>
          prevLayout.map((item) => {
            if (item.i !== widgetId || !isDashboardWidgetItem(item)) {
              return item;
            }
            return {
              ...item,
              valueConfig: {
                ...item.valueConfig,
                networkStatusTopology: nextTopology,
              },
            };
          }),
        );
      },
      [isEditMode, shareMode],
    );

    const handleAddComponent = (config: WidgetConfig, draftItem: LayoutItem) => {
      const nextUngroupedY = layout.reduce(
        (maxY, item) => Math.max(maxY, item.y + item.h),
        0,
      );

      const newWidget: DashboardWidgetLayoutItem = {
        i: uuidv4(),
        x: 0,
        y: nextUngroupedY,
        w: draftItem.w,
        h: draftItem.h,
        groupId: null,
        name: config.name,
        description: config.description,
        valueConfig: buildAddedDashboardWidgetValueConfig(config),
      };
      const nextLayout = pendingNewWidgetGroupId
        ? insertDashboardWidgetIntoGroup(
          layout,
          newWidget,
          pendingNewWidgetGroupId,
        )
        : [...layout, newWidget];
      const nextDefinitions = buildFiltersFromLayout(nextLayout, definitions, newWidget.i);
      const syncedLayout = syncLayoutFilterBindings(
        nextLayout,
        nextDefinitions,
      );
      const nextFilterValues = syncFilterValuesWithDefinitions(
        nextDefinitions,
        filterValues,
      );
      const nextAppliedValues = syncFilterValuesWithDefinitions(
        nextDefinitions,
        appliedFilterValues,
      );

      recordUndoRef.current();
      setLayout(syncedLayout);
      void syncDashboardCanvasResources(syncedLayout).then(
        (canvasDataSources) => {
          if (canvasDataSources == null) return;
          const nextNamespaceId = resolveLayoutNamespaceId(
            syncedLayout,
            canvasDataSources,
          );
          const shouldApplyNamespace =
            nextNamespaceId !== undefined || appliedNamespaceId === undefined;

          setDefinitions(nextDefinitions);
          setFilterValues(nextFilterValues);
          applyQueryState(
            nextDefinitions,
            nextAppliedValues,
            shouldApplyNamespace ? nextNamespaceId : appliedNamespaceId,
          );

          if (shouldApplyNamespace) {
            setNamespaceDraftId(nextNamespaceId);
          }
          if (
            (shouldApplyNamespace ? nextNamespaceId : appliedNamespaceId) !==
            appliedNamespaceId
          ) {
            setNamespaceSearchVersion((prev) => prev + 1);
          }
          closeAddModal();
        },
      );
    };

    const handleSave = async () => {
      if (!selectedDashboard) {
        message.warning(t('dashboard.selectDashboardFirst'));
        return;
      }

      try {
        setSaving(true);
        const saveData = {
          name: selectedDashboard.name,
          desc: selectedDashboard.desc || '',
          filters: definitions,
          other: withCurrentDashboardGrid(otherConfig),
          view_sets: serializeDashboardGridStackLayout(layout),
        };
        await saveDashboard(selectedDashboard.data_id, saveData);
        const previousDefinitions = originalDefinitions;
        const nextDraft = applyChangedDefaultsIfStillOnPrevious(
          previousDefinitions,
          definitions,
          filterValues,
        );
        const nextApplied = applyChangedDefaultsIfStillOnPrevious(
          previousDefinitions,
          definitions,
          appliedFilterValues,
        );
        if (nextDraft.updatedIds.length > 0) {
          setFilterValues(nextDraft.values);
        }
        if (nextApplied.updatedIds.length > 0) {
          applyQueryState(definitions, nextApplied.values, appliedNamespaceId);
          setFilterSearchVersion((prev) => prev + 1);
        }
        const savedOtherConfig = saveData.other;
        setOtherConfig(savedOtherConfig);
        setOriginalLayout([...layout]);
        setOriginalOtherConfig({ ...savedOtherConfig });
        setOriginalDefinitions([...definitions]);
        setIsEditMode(false);
        setUndoStack([]);
        setRedoStack([]);
        message.success(t('common.saveSuccess'));
      } catch (error) {
        console.error('保存仪表盘失败:', error);
      } finally {
        setSaving(false);
      }
    };

    const handleConfirmDataVariables = (next: DataVariable[]) => {
      setOtherConfig((current) => ({ ...current, dataVariables: next }));
      message.success(t('common.saveSuccess'));
      setDataVariableDraft(null);
    };

    const toggleEditMode = () => {
      if (homepageMode) {
        return;
      }
      setIsEditMode(!isEditMode);
    };

    useEffect(() => {
      if (homepageMode || isFullscreen || !resumeEditModeAfterFullscreenRef.current) {
        return;
      }

      resumeEditModeAfterFullscreenRef.current = false;
      setIsEditMode(true);
    }, [homepageMode, isFullscreen]);

    // 全屏切换只改 chrome 可见性，不 remount canvas；通知 GridStack/图表按新容器尺寸重算
    useEffect(() => {
      if (renderMode) return;
      const frameId = window.requestAnimationFrame(() => {
        window.dispatchEvent(new Event('resize'));
      });
      return () => window.cancelAnimationFrame(frameId);
    }, [isFullscreen, renderMode]);

    const handleFullscreenToggle = useCallback(() => {
      if (isFullscreen) {
        exitFullscreen();
        return;
      }

      resumeEditModeAfterFullscreenRef.current = isEditMode;
      if (isEditMode) {
        setIsEditMode(false);
      }
      enterFullscreen();
    }, [enterFullscreen, exitFullscreen, isEditMode, isFullscreen]);

    const handleCancelEdit = () => {
      const revertedFilterValues = recomputeTimeRangeValuesFromDefaults(
        originalDefinitions,
        syncFilterValuesWithDefinitions(
          originalDefinitions,
          appliedFilterValues,
        ),
      );

      setLayout([...originalLayout]);
      setOtherConfig({ ...originalOtherConfig });
      setDefinitions([...originalDefinitions]);
      setFilterValues(revertedFilterValues);
      applyQueryState(
        [...originalDefinitions],
        revertedFilterValues,
        appliedNamespaceId,
      );
      setIsEditMode(false);
      setUndoStack([]);
      setRedoStack([]);
      closeGroupNameModal();
    };

    const canUndo = undoStack.length > 0;
    const canRedo = redoStack.length > 0;

    const restoreHistoryEntry = useCallback((entry: DashboardUndoEntry) => {
      applyingHistoryRef.current = true;
      setLayout(entry.layout);
      setDefinitions(entry.definitions);
      setFilterValues(entry.filterValues);
      setAppliedFilterDefinitions(entry.appliedDefinitions);
      setAppliedFilterValues(entry.appliedFilterValues);
      setNamespaceDraftId(entry.namespaceDraftId);
      applyQueryState(
        entry.appliedDefinitions,
        entry.appliedFilterValues,
        entry.appliedNamespaceId,
      );
      setFilterSearchVersion((version) => version + 1);
      setNamespaceSearchVersion((version) => version + 1);
      void syncDashboardCanvasResources(entry.layout).catch(() => undefined);
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(() => {
          applyingHistoryRef.current = false;
        });
      });
    }, [applyQueryState, setDefinitions, setFilterValues, syncDashboardCanvasResources]);

    const handleUndo = useCallback(() => {
      const moved = undoDashboardEdit(undoStack, redoStack, cloneDashboardUndoEntry(undoEntryRef.current));
      if (!moved.entry) return;
      setUndoStack(moved.undo);
      setRedoStack(moved.redo);
      restoreHistoryEntry(moved.entry);
      message.success(t('dashboard.undoAiApplySuccess'));
    }, [undoStack, redoStack, restoreHistoryEntry, t]);

    const handleRedo = useCallback(() => {
      const moved = redoDashboardEdit(undoStack, redoStack, cloneDashboardUndoEntry(undoEntryRef.current));
      if (!moved.entry) return;
      setUndoStack(moved.undo);
      setRedoStack(moved.redo);
      restoreHistoryEntry(moved.entry);
      message.success(t('dashboard.redoSuccess'));
    }, [undoStack, redoStack, restoreHistoryEntry, t]);

    useEffect(() => {
      if (!isEditMode || shareMode) return undefined;
      const handleKeyDown = (event: KeyboardEvent) => {
        const target = event.target;
        if (target instanceof HTMLElement) {
          const tag = target.tagName;
          if (tag === 'INPUT' || tag === 'TEXTAREA' || target.isContentEditable) return;
        }
        if (!(event.ctrlKey || event.metaKey)) return;
        if (event.key === 'z' && !event.shiftKey) {
          event.preventDefault();
          handleUndo();
          return;
        }
        if (event.key === 'y' || (event.key === 'z' && event.shiftKey)) {
          event.preventDefault();
          handleRedo();
        }
      };
      document.addEventListener('keydown', handleKeyDown);
      return () => document.removeEventListener('keydown', handleKeyDown);
    }, [handleRedo, handleUndo, isEditMode, shareMode]);

    const removeLayoutItems = useCallback((idsToRemove: Set<string>) => {
      const {
        layout: currentLayout,
        definitions: currentDefinitions,
        filterValues: currentFilterValues,
        appliedFilterValues: currentAppliedFilterValues,
        buildFiltersFromLayout: buildFilters,
        syncLayoutFilterBindings: syncBindings,
        syncFilterValuesWithDefinitions: syncValues,
        syncDashboardCanvasResources: syncResources,
        syncFilterStateAfterLayoutChange: syncFilterState,
      } = canvasActionStateRef.current;
      const nextLayout = currentLayout.filter((item) => !idsToRemove.has(item.i));
      if (nextLayout.length === currentLayout.length) return;
      const nextDefinitions = buildFilters(nextLayout, currentDefinitions);
      const syncedLayout = syncBindings(
        nextLayout,
        nextDefinitions,
      );
      const nextFilterValues = syncValues(
        nextDefinitions,
        currentFilterValues,
      );
      const nextAppliedValues = syncValues(
        nextDefinitions,
        currentAppliedFilterValues,
      );

      recordUndoRef.current();
      setLayout(syncedLayout);
      void syncResources(syncedLayout).then(() => {
        syncFilterState(
          nextDefinitions,
          nextFilterValues,
          nextAppliedValues,
        );
      });
    }, []);

    const removeWidget = useCallback((id: string) => {
      removeLayoutItems(new Set([id]));
    }, [removeLayoutItems]);

    const handleAddGroup = () => {
      setIsCreatingGroupName(true);
      setEditingGroupId(null);
      setGroupNameDraft('');
      setGroupNameModalVisible(true);
    };

    const handleRenameGroup = useCallback((groupId: string) => {
      const groupItem = canvasActionStateRef.current.layout.find((item) => item.i === groupId);

      if (!groupItem || !isDashboardGroupItem(groupItem)) {
        return;
      }

      setEditingGroupId(groupItem.i);
      setIsCreatingGroupName(false);
      setGroupNameDraft(groupItem.name);
      setGroupNameModalVisible(true);
    }, []);

    const handleGroupNameConfirm = () => {
      const nextName = groupNameDraft.trim();

      if (!nextName) {
        return;
      }

      if (isCreatingGroupName) {
        const nextY = layout.reduce(
          (maxY, item) => Math.max(maxY, item.y + item.h),
          0,
        );
        const newGroup: DashboardLayoutItem = {
          i: `group-${uuidv4()}`,
          itemType: 'group',
          x: 0,
          y: nextY,
          w: DASHBOARD_GRID_COLS,
          h: scaleDashboardGridHeight(1),
          name: nextName,
        };

        recordUndoRef.current();
        setLayout((prevLayout) => [...prevLayout, newGroup]);
        closeGroupNameModal();
        return;
      }

      if (!editingGroupId) {
        return;
      }

      recordUndoRef.current();
      setLayout((prevLayout) =>
        prevLayout.map((item) =>
          item.i === editingGroupId && isDashboardGroupItem(item)
            ? { ...item, name: nextName }
            : item,
        ),
      );
      closeGroupNameModal();
    };

    const handleRemoveGroup = useCallback((groupId: string) => {
      const { t: translate } = canvasActionStateRef.current;
      Modal.confirm({
        title: translate('dashboard.unGroup'),
        content: translate('dashboard.unGroupConfirm'),
        okText: translate('common.confirm'),
        cancelText: translate('common.cancel'),
        centered: true,
        onOk: async () => {
          const {
            layout: currentLayout,
            definitions: currentDefinitions,
            filterValues: currentFilterValues,
            appliedFilterValues: currentAppliedFilterValues,
            editingGroupId: currentEditingGroupId,
            buildFiltersFromLayout: buildFilters,
            syncLayoutFilterBindings: syncBindings,
            syncFilterValuesWithDefinitions: syncValues,
            syncDashboardCanvasResources: syncResources,
            syncFilterStateAfterLayoutChange: syncFilterState,
          } = canvasActionStateRef.current;
          recordUndoRef.current();
          const nextLayout = removeDashboardGroupHeader(currentLayout, groupId);
          const nextDefinitions = buildFilters(
            nextLayout,
            currentDefinitions,
          );
          const syncedLayout = syncBindings(
            nextLayout,
            nextDefinitions,
          );
          const nextFilterValues = syncValues(
            nextDefinitions,
            currentFilterValues,
          );
          const nextAppliedValues = syncValues(
            nextDefinitions,
            currentAppliedFilterValues,
          );

          setLayout(syncedLayout);
          void syncResources(syncedLayout).then(() => {
            syncFilterState(
              nextDefinitions,
              nextFilterValues,
              nextAppliedValues,
            );
          });

          setCollapsedGroups((previous) => {
            if (!previous[groupId]) {
              return previous;
            }

            const next = { ...previous };
            delete next[groupId];
            return next;
          });

          if (currentEditingGroupId === groupId) {
            closeGroupNameModal();
          }
        },
      });
    }, [closeGroupNameModal]);

    const handleDeleteEntireGroup = useCallback((groupId: string) => {
      const { t: translate } = canvasActionStateRef.current;
      Modal.confirm({
        title: translate('dashboard.deleteEntireGroup'),
        content: translate('dashboard.deleteEntireGroupConfirm'),
        okText: translate('common.confirm'),
        cancelText: translate('common.cancel'),
        centered: true,
        onOk: async () => {
          const {
            layout: currentLayout,
            editingGroupId: currentEditingGroupId,
          } = canvasActionStateRef.current;
          removeLayoutItems(
            new Set([groupId, ...getDashboardGroupWidgetIds(currentLayout, groupId)]),
          );
          setCollapsedGroups((previous) => {
            if (!previous[groupId]) {
              return previous;
            }

            const next = { ...previous };
            delete next[groupId];
            return next;
          });

          if (currentEditingGroupId === groupId) {
            closeGroupNameModal();
          }
        },
      });
    }, [closeGroupNameModal, removeLayoutItems]);

    const handleEdit = useCallback((id: string) => {
      const item = canvasActionStateRef.current.layout.find((i) => i.i === id);
      if (!item || !isDashboardWidgetItem(item)) {
        return;
      }

      setCurrentConfigItem(item);
      setIsNewComponentConfig(false);
      setConfigDrawerVisible(true);
    }, []);

    const handleOpenConfig = (item: ComponentSelectorConfigItem) => {
      setAddModalVisible(false);

      const configItem = {
        i: '',
        x: 0,
        y: 0,
        w: scaleDashboardGridSpan(item.defaultWidth),
        h: scaleDashboardGridHeight(item.defaultHeight),
        name: item.name,
        description: item.desc,
        valueConfig: {
          dataSource: item.dataSource,
          chartType: item.chartType,
          sceneWidgetType: item.sceneWidgetType,
          dataSourceParams: [],
        },
      };
      setCurrentConfigItem(configItem);
      setIsNewComponentConfig(true);
      setConfigDrawerVisible(true);
    };

    const handleConfigConfirm = (values: WidgetConfig): void | false => {
      if (isNewComponentConfig && currentConfigItem) {
        handleAddComponent(values, currentConfigItem);
      } else {
        const editedWidgetId = currentConfigItem?.i;
        const editedItem = layout.find((item) => item.i === editedWidgetId && isDashboardWidgetItem(item));
        const nextChartType = values.chartType
          || (editedItem && isDashboardWidgetItem(editedItem) ? editedItem.valueConfig?.chartType : '')
          || '';
        const composedSaved = nextChartType === COMPOSED_LINE_BAR_CHART_TYPE
          ? toComposedValueConfig(values)
          : null;
        if (composedSaved && !composedSaved.ok) {
          message.error(t('dashboard.composedConfigInvalid'));
          return false;
        }
        const nextLayout = layout.map((item) => {
          if (item.i === editedWidgetId && isDashboardWidgetItem(item)) {
            return {
              ...item,
              name: values.name,
              description: values.description,
              valueConfig: composedSaved?.ok
                ? composedSaved.valueConfig
                : mergeSanitizedWidgetValueConfig(
                  item.valueConfig,
                  dashboardWidgetValueConfigPatch(values),
                  nextChartType,
                ),
            };
          }
          return item;
        });

        const nextDefinitions = buildFiltersFromLayout(nextLayout, definitions, editedWidgetId);
        const syncedLayout = syncLayoutFilterBindings(
          nextLayout,
          nextDefinitions,
        );
        const nextFilterValues = syncFilterValuesWithDefinitions(
          nextDefinitions,
          filterValues,
        );
        const nextAppliedValues = syncFilterValuesWithDefinitions(
          nextDefinitions,
          appliedFilterValues,
        );

        recordUndoRef.current();
        setLayout(syncedLayout);
        void syncDashboardCanvasResources(syncedLayout).then((canvasDataSources) => {
          if (canvasDataSources == null) return;
          syncFilterStateAfterLayoutChange(
            nextDefinitions,
            nextFilterValues,
            nextAppliedValues,
          );
        });

        // Only refresh the edited widget, not all widgets
        if (editedWidgetId) {
          setWidgetReloadVersions((prev) => ({
            ...prev,
            [editedWidgetId]: (prev[editedWidgetId] || 0) + 1,
          }));
        }
      }
      setConfigDrawerVisible(false);
      setCurrentConfigItem(undefined);
      setIsNewComponentConfig(false);
    };

    const handleConfigClose = () => {
      setConfigDrawerVisible(false);
      setCurrentConfigItem(undefined);
      setIsNewComponentConfig(false);
      setPendingNewWidgetGroupId(null);
    };

    const handleFilterSearch = (values: Record<string, FilterValue>) => {
      const namespaceChanged = namespaceDraftId !== appliedNamespaceId;
      const nextValues = fillMissingOrganizationFilterValues(
        definitions,
        values,
        selectedOrganizationId,
      );

      setFilterValues(nextValues);
      applyQueryState(definitions, nextValues, namespaceDraftId);

      setFilterSearchVersion((prev) => prev + 1);
      if (namespaceChanged) {
        setNamespaceSearchVersion((prev) => prev + 1);
      }
    };

    const handleFilterReset = (values: Record<string, FilterValue>) => {
      handleFilterSearch(values);
    };

    const handleFilterConfigConfirm = (
      newDefinitions: UnifiedFilterDefinition[],
    ) => {
      recordUndoRef.current();
      const snapshot = buildFilterConfigConfirmSnapshot(
        newDefinitions,
        filterValues,
        appliedFilterValues,
        definitions,
      );
      updateDefinitions(snapshot.definitions);
      setAppliedFilterDefinitions(snapshot.definitions);
      setFilterValues(snapshot.filterValues);
      setAppliedFilterValues(snapshot.appliedFilterValues);
    };

    const handleCopy = useCallback((id: string) => {
      const {
        layout: currentLayout,
        isEditMode: currentIsEditMode,
        shareMode: currentShareMode,
        definitions: currentDefinitions,
        filterValues: currentFilterValues,
        appliedFilterValues: currentAppliedFilterValues,
        buildFiltersFromLayout: buildFilters,
        syncLayoutFilterBindings: syncBindings,
        syncFilterValuesWithDefinitions: syncValues,
        syncDashboardCanvasResources: syncResources,
        syncFilterStateAfterLayoutChange: syncFilterState,
      } = canvasActionStateRef.current;
      if (!currentIsEditMode || currentShareMode) return;
      const nextLayout = copyDashboardWidget(currentLayout, id, {
        t: canvasActionStateRef.current.t,
      });
      if (nextLayout === currentLayout) return;
      recordUndoRef.current();

      const nextDefinitions = buildFilters(nextLayout, currentDefinitions);
      const syncedLayout = syncBindings(
        nextLayout,
        nextDefinitions,
      );
      const nextFilterValues = syncValues(
        nextDefinitions,
        currentFilterValues,
      );
      const nextAppliedValues = syncValues(
        nextDefinitions,
        currentAppliedFilterValues,
      );

      setLayout(syncedLayout);
      void syncResources(syncedLayout).then(() => {
        syncFilterState(
          nextDefinitions,
          nextFilterValues,
          nextAppliedValues,
        );
      });
    }, []);

    const handleDelete = useCallback((id: string) => {
      const { t: translate } = canvasActionStateRef.current;
      Modal.confirm({
        title: translate('common.delConfirm'),
        content: translate('common.delConfirmCxt'),
        okText: translate('common.confirm'),
        cancelText: translate('common.cancel'),
        okButtonProps: { danger: true },
        centered: true,
        onOk: async () => {
          try {
            removeWidget(id);
          } catch {
            console.error(translate('common.operateFailed'));
          }
        },
      });
    }, [removeWidget]);

    const handleSplitWidget = useCallback((id: string) => {
      setLayout((current) => splitRecordedChart(current, id, () => recordUndoRef.current(), uuidv4));
    }, []);

    const [mergePickerId, setMergePickerId] = useState<string | null>(null);
    const [mergeHighlightId, setMergeHighlightId] = useState<string | null>(null);
    useEffect(() => {
      if (isEditMode && !shareMode) return;
      setMergePickerId(null);
      setMergeHighlightId(null);
    }, [isEditMode, shareMode]);
    const closeMergePicker = useCallback(() => {
      setMergePickerId(null);
      setMergeHighlightId(null);
    }, []);
    const mergePickerCandidates = useMemo(
      () => (mergePickerId ? listMergeCandidates(layout, mergePickerId) : []),
      [layout, mergePickerId],
    );
    const mergeInitiatorTitle = useMemo(() => {
      const initiator = layout.find((item) => item.i === mergePickerId);
      if (!initiator || !('name' in initiator)) return '';
      return initiator.name?.trim() || initiator.i;
    }, [layout, mergePickerId]);

    const assessMergeTarget = useCallback(async (partnerId: string): Promise<MergePickerAssessment> => {
      const initiatorId = mergePickerId;
      const refuse = (reason: MergeRefuseReason): MergePickerAssessment => ({
        kind: 'refuse',
        message: t(reason === 'no-overlap'
          ? 'dashboard.mergeNoOverlap'
          : reason === 'query-failed'
            ? 'dashboard.mergeQueryFailed'
            : reason === 'already-composed'
              ? 'dashboard.mergeAlreadyComposed'
              : 'dashboard.mergeNotConfigured'),
      });
      if (!initiatorId || partnerId === initiatorId) return refuse('missing');
      const initiator = layout.find((item) => item.i === initiatorId && item.itemType !== 'group');
      const partner = layout.find((item) => item.i === partnerId && item.itemType !== 'group');
      if (!initiator || !partner || !('valueConfig' in initiator) || !('valueConfig' in partner)) {
        return refuse('not-configured');
      }
      const loadRows = async (widget: typeof initiator) => {
        const rawId = widget.valueConfig?.dataSource;
        const dataSourceId = typeof rawId === 'string' ? parseInt(rawId, 10) : rawId;
        if (typeof dataSourceId !== 'number' || !Number.isFinite(dataSourceId)) {
          return { failed: true as const };
        }
        try {
          const result = await fetchCompareData({
            dataSourceId,
            getSourceDataByApiId: dataSourceApi.getSourceDataByApiId,
            config: widget.valueConfig,
            dataSource: dataSourceManager.dataSources.find((source) => source.id === dataSourceId),
            unifiedFilterValues: appliedFilterValues,
            filterBindings: widget.valueConfig?.filterBindings,
            filterDefinitions: appliedFilterDefinitions,
            chartType: widget.valueConfig?.chartType,
          });
          return { rows: result.currentData };
        } catch {
          return { failed: true as const };
        }
      };
      const assessment = assessMerge({
        layout,
        initiatorId,
        partnerId,
        payloads: {
          initiator: await loadRows(initiator),
          partner: await loadRows(partner),
        },
      });
      if (assessment.kind === 'refuse') return refuse(assessment.reason);
      if (assessment.kind === 'confirm') {
        return {
          kind: 'confirm',
          messages: assessment.reasons.map((reason) => t(
            reason === 'partial-overlap'
              ? 'dashboard.mergePartialOverlap'
              : 'dashboard.mergeDifferentUnits',
          )),
          committed: assessment.committed,
        };
      }
      return { kind: 'ready', committed: assessment.committed };
    }, [
      appliedFilterDefinitions,
      appliedFilterValues,
      dataSourceApi.getSourceDataByApiId,
      dataSourceManager.dataSources,
      layout,
      mergePickerId,
      t,
    ]);

    const commitMergeTarget = useCallback((committed: Parameters<typeof commitRecordedMerge>[1]) => {
      setLayout((current) => commitRecordedMerge(
        current,
        committed,
        () => recordUndoRef.current(),
      ));
      setMergePickerId(null);
      setMergeHighlightId(null);
    }, []);

    const handleShare = () => {
      void openShare(selectedDashboard?.data_id);
    };

    const dashboardToolbar = renderMode || homepageMode || playbackMode ? null : (
      <DashboardToolbar
        selectedDashboard={selectedDashboard}
        chartTheme={chartTheme}
        exporting={exporting}
        exportDisabled={exportDisabled}
        isFullscreen={isFullscreen}
        isEditMode={isEditMode}
        saving={saving}
        onRefresh={handleRefresh}
        frequenceValue={effectiveRefreshInterval}
        onFrequencyChange={handleFrequencyChange}
        onToggleFullscreen={handleFullscreenToggle}
        onExportPdf={handleExportPdf}
        onOpenFilterConfig={() => setFilterConfigModalVisible(true)}
        onOpenDataVariables={() => {
          setDataVariableDraft(null);
          setDataVariableOpen(true);
        }}
        onOpenAddView={() => openAddModal()}
        onOpenAddGroup={handleAddGroup}
        onToggleEditMode={toggleEditMode}
        onCancelEdit={handleCancelEdit}
        onSave={handleSave}
        canUndo={canUndo}
        onUndo={handleUndo}
        canRedo={canRedo}
        onRedo={handleRedo}
        editExtra={bindCanvasDraftControls(dashboardDraft)}
        shareMode={shareMode}
        shareLoading={shareLoading}
        onOpenShare={!shareMode && selectedDashboard?.data_id ? handleShare : undefined}
        onOpenSubscriptions={
          !shareMode && selectedDashboard?.data_id
            ? () => setSubscriptionModalVisible(true)
            : undefined
        }
      />
    );

    const moduleLicenseCanvasEmpty = isModuleLicenseCanvasEmpty({
      mode: isEditMode ? 'edit' : 'view',
      resourcesReady: viewAuthSnapshot.resourcesReady,
      frozen: viewAuthSnapshot.frozen,
      dataSourceLookupStatus: canvasDataSourceLookupStatus,
      items: layout,
      isWidgetUnauthorized: viewAuthSnapshot.isWidgetUnauthorized,
    });

    const dashboardFilterBar = !moduleLicenseCanvasEmpty && !homepageMode && (definitions.length > 0 ||
      namespaceSelectorElement) && (
      <UnifiedFilterBar
        definitions={definitions}
        values={filterValues}
        onSearch={handleFilterSearch}
        onReset={handleFilterReset}
        onApplyInitial={setAppliedFilterValues}
        prefixContent={namespaceSelectorElement}
        popupZIndex={isFullscreen ? 1200 : undefined}
        canEditCanvas={hasPermission(['EditChart'])}
      />
    );

    const dashboardCanvas = (
      <DataVariableRuntimeProvider
        variables={dataVariables}
        referencedValues={widgetLayoutItems}
        filterValues={appliedFilterValues}
        reloadKey={dashboardReloadVersion}
        scopeKey={appliedNamespaceId}
        prepareParams={(variable, params) => {
          const source = dataSourceManager.dataSources.find((item) => item.id === variable.dataSourceId);
          const shaped = buildDataVariableRequestParams({
            variable,
            resolvedParams: params,
            dataSource: source,
            filterValues: appliedFilterValues,
            filterDefinitions: definitions,
          });
          return withDatasourceNamespace(shaped, source?.namespaces, appliedNamespaceId);
        }}
      >
      <div
        ref={canvasScrollRef}
        className={
          renderMode ? 'w-full overflow-visible' : 'h-full overflow-auto'
        }
        data-export-expand="true"
      >
        {moduleLicenseCanvasEmpty ? (
          <ModuleLicenseCanvasEmpty />
        ) : (
        <DashboardViewAuthProvider
          value={{
            frozen: viewAuthSnapshot.frozen,
            scenePermissions: viewAuthSnapshot.scenePermissions,
            isWidgetUnauthorized: viewAuthSnapshot.isWidgetUnauthorized,
            isScenePermissionDenied: viewAuthSnapshot.isScenePermissionDenied,
          }}
        >
        <DashboardCanvas
          dashboardId={selectedDashboard?.data_id}
          // 冻结前不挂载画布，避免模块许可结论出来之前先打出取数 403。
          loading={
            loading
            || (!isEditMode && (!viewAuthSnapshot.resourcesReady || !viewAuthSnapshot.frozen))
          }
          isEditMode={isEditMode}
          isDarkTheme={isDarkTheme}
          key={selectedDashboard?.data_id ?? 'dashboard'}
          layout={layout}
          collapsedGroups={collapsedGroups}
          chartTheme={chartTheme}
          filterSearchVersion={filterSearchVersion}
          namespaceSearchVersion={namespaceSearchVersion}
          dashboardReloadVersion={dashboardReloadVersion}
          refreshCause={refreshCause}
          widgetReloadVersions={widgetReloadVersions}
          dataSourceResolver={dataSourceResolver}
          appliedFilterValues={appliedFilterValues}
          appliedFilterDefinitions={appliedFilterDefinitions}
          appliedNamespaceId={appliedNamespaceId}
          selectedDashboardLocked={selectedDashboard?.is_build_in}
          csvExportHidden={homepageMode || playbackMode}
          homepageSurface={homepageMode && !isDarkTheme}
          playbackMode={playbackMode}
          shareMode={shareMode}
          isFullscreen={isFullscreen}
          onOpenAddModal={openAddModal}
          onLayoutChange={handleLayoutCommit}
          onToggleCollapsedGroup={toggleCollapsedGroup}
          onRenameGroup={handleRenameGroup}
          onRemoveGroup={handleRemoveGroup}
          onDeleteEntireGroup={handleDeleteEntireGroup}
          onEditWidget={handleEdit}
          onCopyWidget={handleCopy}
          onDeleteWidget={handleDelete}
          onOpenMerge={isEditMode && !shareMode ? setMergePickerId : undefined}
          mergeHighlightId={mergeHighlightId}
          onSplitWidget={isEditMode && !shareMode ? handleSplitWidget : undefined}
          onTopologyLayoutChange={
            isEditMode && !shareMode ? handleTopologyLayoutChange : undefined
          }
          renderMode={renderMode}
          pdfExportPreparing={exporting}
          exportReadinessProbe={exportReadinessProbe}
          scrollRootRef={canvasScrollRef}
          onWidgetRenderStatus={handleWidgetRenderStatus}
        />
        {isEditMode && !shareMode && (
          <MergeChartPicker
            key={mergePickerId ?? 'closed'}
            open={mergePickerId != null}
            initiatorTitle={mergeInitiatorTitle}
            candidates={mergePickerCandidates}
            onAssess={assessMergeTarget}
            onCommit={commitMergeTarget}
            onLocate={setMergeHighlightId}
            onClose={closeMergePicker}
          />
        )}
        </DashboardViewAuthProvider>
        )}
      </div>
      </DataVariableRuntimeProvider>
    );

    return (
      <WidgetCsvExportRegistryProvider>
      <FilterTemplateProvider
        definitions={definitions}
        resolveDefinitions={appliedFilterDefinitions}
        appliedValues={appliedFilterValues}
        resolveEnabled={!isEditMode || isFullscreen || exporting || renderMode}
        canvasId={selectedDashboard?.data_id}
      >
      <InteractionSurfaceProvider editing={isEditMode && !shareMode}>
      <FilterTemplateTitleGate
        texts={titleTemplateTexts}
        active={Boolean(renderMode)}
        onSettled={handleTitleLabelsSettled}
      />
      <div
        className={`flex flex-col ${
          isFullscreen
            ? 'fixed inset-0 h-screen w-screen overflow-hidden'
            : renderMode
              ? 'w-full min-h-screen overflow-visible'
              : 'h-full flex-1 overflow-auto'
        }`}
        data-dashboard-edit-mode={isEditMode && !shareMode ? 'true' : 'false'}
        style={{
          backgroundColor: resolveDashboardChrome(homepageMode && !isDarkTheme, isDarkTheme).canvasBackground,
          zIndex: isFullscreen ? 1100 : undefined,
        }}
      >
        <AppViewFullscreenExit visible={isFullscreen} onExit={exitFullscreen} />
        {renderMode ? (
          <div
            className="z-[9999] w-full min-h-screen overflow-visible bg-[#f7f8fa] p-4"
            data-dashboard-render-root="true"
          >
            {dashboardCanvas}
          </div>
        ) : (
          <ViewWorkspace
            selectedItem={selectedDashboard}
            loading={loading}
            titleFallback={t('dashboard.canvasTitle')}
            emptyDescription={t('dashboard.selectDashboardFirst')}
            headerVisible={!isFullscreen && !playbackMode}
            filterBarVisible={!playbackMode}
            compactHeader={homepageMode}
            shellClassName={homepageMode && !isDarkTheme ? 'bg-transparent' : undefined}
            toolbar={dashboardToolbar}
            filterBar={dashboardFilterBar}
            filterBarExportBlock
            contentRef={exportRef}
            contentClassName={
              homepageMode && !isDarkTheme
                ? 'bg-transparent'
                : isDarkTheme
                  ? 'bg-[var(--color-bg-2)]'
                  : 'bg-[#f7f8fa]'
            }
          >
            {dashboardCanvas}
          </ViewWorkspace>
        )}

        <ViewSelector
          visible={addModalVisible}
          onCancel={closeAddModal}
          onOpenConfig={handleOpenConfig}
        />
        <ViewConfig
          open={configDrawerVisible}
          item={currentConfigItem}
          onConfirm={handleConfigConfirm}
          onClose={handleConfigClose}
          builtinNamespaceId={namespaceDraftId}
          dataSourceManager={dataSourceManager}
          filterDefinitions={definitions}
          unifiedFilterValues={appliedFilterValues}
          canRepairOptionSource={hasPermission(['EditChart'])}
          dataVariables={dataVariables}
          onCreateDataVariable={handleCreateDataVariable}
        />
        <UnifiedFilterConfigModal
          open={filterConfigModalVisible}
          onCancel={() => setFilterConfigModalVisible(false)}
          onConfirm={handleFilterConfigConfirm}
          definitions={definitions}
          layoutItems={widgetLayoutItems}
          dataSources={dataSourceManager.dataSources}
          canRepairOptionSource={hasPermission(['EditChart'])}
        />
        <DataVariableModal
          open={dataVariableOpen}
          variables={dataVariableDraft ? [...dataVariables, dataVariableDraft] : dataVariables}
          focusId={dataVariableDraft?.id}
          dataSources={dataSourceManager.dataSources}
          filters={definitions}
          filterValues={filterValues}
          namespaceId={namespaceDraftId}
          widgetConfigs={widgetLayoutItems}
          onCancel={() => {
            setDataVariableOpen(false);
            setDataVariableDraft(null);
          }}
          onConfirm={handleConfirmDataVariables}
        />
        {selectedDashboard?.data_id && (
          <DashboardSubscriptionModal
            open={subscriptionModalVisible}
            dashboardId={Number(selectedDashboard.data_id)}
            appliedFilterValues={appliedFilterValues}
            onClose={() => setSubscriptionModalVisible(false)}
          />
        )}
        <Modal
          title={
            isCreatingGroupName
              ? t('dashboard.addGroup')
              : t('dashboard.editGroup')
          }
          open={groupNameModalVisible}
          onOk={handleGroupNameConfirm}
          onCancel={closeGroupNameModal}
          okText={t('common.confirm')}
          cancelText={t('common.cancel')}
          okButtonProps={{ disabled: !groupNameDraft.trim() }}
          centered
        >
          <FilterTokenInput
            t={t}
            value={groupNameDraft}
            onChange={setGroupNameDraft}
            placeholder={t('dashboard.groupNamePlaceholder')}
            maxLength={50}
          />
        </Modal>
      </div>
      </InteractionSurfaceProvider>
      </FilterTemplateProvider>
      </WidgetCsvExportRegistryProvider>
    );
  },
);

Dashboard.displayName = 'Dashboard';

export default Dashboard;
