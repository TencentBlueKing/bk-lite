import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import type { RefObject } from 'react';
import { createPortal } from 'react-dom';
import { Button, Empty, Spin } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import type {
  GridItemHTMLElement,
  GridStack as GridStackInstance,
  GridStackNode,
  GridStackWidget,
} from 'gridstack';

import { useFilterTemplateText } from '@/app/ops-analysis/context/filterTemplate';
import InteractionTitleIcon from '@/app/ops-analysis/components/interactionTitleIcon';
import {
  COMPOSED_LINE_BAR_CHART_TYPE,
  readComposedTitleLinks,
} from '@/app/ops-analysis/composedLineBar/config';
import { useTranslation } from '@/utils/i18n';
import type {
  DashboardLayoutItem,
  DashboardWidgetLayoutItem,
  FilterValue,
  UnifiedFilterDefinition,
} from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import PermissionWrapper from '@/components/permission';
import MoreActionsDropdown from '@/components/more-actions-dropdown';
import { resolveDashboardChrome } from '@/app/ops-analysis/utils/homepageDashboardSurface';
import { DASHBOARD_GRID_COLS } from '@/app/ops-analysis/utils/dashboardGridColumns';
import { DASHBOARD_GRID_ROW_HEIGHT } from '@/app/ops-analysis/utils/dashboardGridRows';
import { restoreGridStackMeasurableMinHeight } from '@/app/ops-analysis/utils/prepareDashboardPrintLayout';
import {
  buildDashboardGridStackLayout,
  buildDashboardGridStackStructureKey,
  deserializeDashboardGridStackLayout,
  flattenDashboardGridStackLayout,
  type DashboardGridStackStoredWidget,
} from '@/app/ops-analysis/utils/dashboardGridStack';
import {
  createDashboardWidgetHostRegistry,
  getOrCreateDashboardWidgetHost,
  prepareDashboardWidgetHosts,
} from '@/app/ops-analysis/utils/dashboardWidgetHosts';
import {
  isDashboardWidgetItem,
  sortDashboardLayoutItems,
} from '@/app/ops-analysis/utils/dashboardGroups';
import { deriveDashboardGridDisplayLayout } from '@/app/ops-analysis/utils/dashboardGroupViewVisibility';
import { useDashboardViewAuth } from '@/app/ops-analysis/context/dashboardViewAuth';
import {
  activateAllRuntimeWidgets,
  mergeRuntimeActivationStates,
  resolveRuntimeActivation,
  type RuntimeActivationState,
} from '@/app/ops-analysis/utils/dashboardRuntimeActivation';

import GroupHeader from './groupHeader';
import type { CanvasRuntimeRefreshCause } from '@/app/ops-analysis/utils/canvasRefreshTimer';
import { WidgetHeaderRuntimeSlotProvider } from '@/app/ops-analysis/components/widgetHeaderRuntimeSlot';
import WidgetWrapper from '@/app/ops-analysis/components/widgetDataRenderer';
import WidgetCsvHoverButton from '@/app/ops-analysis/components/widgetCsvHoverButton';
import { notifyWidgetCsvExportNotStarted, useWidgetCsvExportRegistry, useWidgetCsvExportRegistryState, WidgetCsvExportRegistryProvider } from '@/app/ops-analysis/context/widgetCsvExportRegistry';
import { scrollDashboardWidgetIntoView } from './mergeChartPicker';
import { buildAnalysisWidgetMenuItems, buildDashboardWidgetMenuKeys, resolveWidgetCsvExportEntry } from '@/app/ops-analysis/utils/widgetCsvMenu';
import { DashboardRuntimeSchedulerProvider, useDashboardRuntimeScheduler } from '@/app/ops-analysis/context/dashboardRuntimeScheduler';
import type { DashboardRuntimeScheduler, RuntimeRequestPriority } from '@/app/ops-analysis/utils/dashboardRuntimeScheduler';

import 'gridstack/dist/gridstack.min.css';
import type { DashboardWidgetRenderResult } from '@/app/ops-analysis/renderContract';
import {
  DASHBOARD_HIDE_EW_EDGE_CLASS,
  DASHBOARD_HIDE_NS_EDGE_CLASS,
  syncDashboardEdgeHandleVisibility,
} from './dashboardEdgeHandles';

const DASHBOARD_GRID_MARGIN: [number, number] = [4, 4];
const DASHBOARD_GRID_CONTAINER_PADDING: [number, number] = [6, 2];
// 首页去掉外层灰边后，画布左右留白对齐顶栏的 16px 内缩。
const HOMEPAGE_GRID_CONTAINER_PADDING: [number, number] = [16, 2];
const DASHBOARD_WIDGET_RESIZE_HANDLES = 'se,sw,ne,nw,n,e,s,w';
const DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE = 14;
// 角点 SVG 是 6px 的 L，臂宽 6-4.2。边中点改成与边平行的短线，长度略长于这条臂。
const DASHBOARD_EDGE_HANDLE_LINE_LENGTH = 14;
const DASHBOARD_EDGE_HANDLE_LINE_THICKNESS = 1.8;
const DASHBOARD_EDGE_HANDLE_LINE_INSET = 1;

const acceptOnlyWidgetNodes = (element: Element) =>
  element instanceof HTMLElement && element.dataset.nodeKind === 'widget';

const getDashboardGridInteractionOptions = (editable: boolean) => ({
  acceptWidgets: editable ? acceptOnlyWidgetNodes : false,
  disableDrag: !editable,
  disableResize: !editable,
  draggable: {
    cancel: '.no-drag, .widget-body',
  },
  resizable: {
    handles: DASHBOARD_WIDGET_RESIZE_HANDLES,
  },
});

const SchedulerRefBinder = ({
  schedulerRef,
}: {
  schedulerRef: React.MutableRefObject<DashboardRuntimeScheduler | null>;
}) => {
  schedulerRef.current = useDashboardRuntimeScheduler();
  return null;
};

interface DashboardWidgetCardProps {
  item: DashboardWidgetLayoutItem;
  runtimeActive: boolean;
  runtimePriority?: RuntimeRequestPriority;
  isEditMode: boolean;
  dashboardId?: number | string;
  chartTheme: {
    panelBg: string;
    panelBorderColor: string;
  };
  filterSearchVersion: number;
  namespaceSearchVersion: number;
  dashboardReloadVersion: number;
  refreshCause: CanvasRuntimeRefreshCause;
  widgetReloadVersion: number;
  dataSourceResolver: DashboardCanvasProps['dataSourceResolver'];
  appliedFilterValues: Record<string, FilterValue>;
  appliedFilterDefinitions: UnifiedFilterDefinition[];
  appliedNamespaceId: number | undefined;
  selectedDashboardLocked?: boolean;
  shareMode: boolean;
  isFullscreen?: boolean;
  onEditWidget: (id: string) => void;
  onCopyWidget?: (id: string) => void;
  onDeleteWidget: (id: string) => void;
  onOpenMerge?: (initiatorId: string) => void;
  mergeHighlightId?: string | null;
  onSplitWidget?: (id: string) => void;
  onTopologyLayoutChange?: DashboardCanvasProps['onTopologyLayoutChange'];
  onWidgetRenderStatus?: DashboardCanvasProps['onWidgetRenderStatus'];
  renderMode?: boolean;
  pdfExportPreparing?: boolean;
  exportReadinessProbe?: number;
  csvExportHidden?: boolean;
}

const DashboardWidgetCard = React.memo(function DashboardWidgetCard({
  item,
  runtimeActive,
  runtimePriority,
  isEditMode,
  dashboardId,
  chartTheme,
  filterSearchVersion,
  namespaceSearchVersion,
  dashboardReloadVersion,
  refreshCause,
  widgetReloadVersion,
  dataSourceResolver,
  appliedFilterValues,
  appliedFilterDefinitions,
  appliedNamespaceId,
  selectedDashboardLocked,
  shareMode,
  isFullscreen = false,
  onEditWidget,
  onCopyWidget,
  onDeleteWidget,
  onOpenMerge,
  mergeHighlightId,
  onSplitWidget,
  onTopologyLayoutChange,
  onWidgetRenderStatus,
  renderMode = false,
  pdfExportPreparing = false,
  exportReadinessProbe = 0,
  csvExportHidden = false,
}: DashboardWidgetCardProps) {
  const { t } = useTranslation();
  const title = useFilterTemplateText(item.name);
  const description = useFilterTemplateText(item.description);
  const csvExportRegistry = useWidgetCsvExportRegistry();
  const [exportRawData, setExportRawData] = useState<unknown>(undefined);
  const chartType = item.valueConfig?.chartType;
  const csvRenderMode = renderMode || pdfExportPreparing;
  const menuKeys = buildDashboardWidgetMenuKeys({
    surface: 'dashboard',
    isEditMode,
    shareMode,
    isBuiltIn: selectedDashboardLocked,
    renderMode: csvRenderMode,
    fullscreen: isFullscreen,
    chartType,
    sceneWidgetType: item.valueConfig?.sceneWidgetType,
    rawData: exportRawData,
    valueConfig: item.valueConfig,
  });
  const showHoverExport = !csvExportHidden && resolveWidgetCsvExportEntry({
    surface: 'dashboard',
    chartType,
    editMode: isEditMode,
    shareMode,
    fullscreen: isFullscreen,
    renderMode: csvRenderMode,
    rawData: exportRawData,
  }) === 'hover';
  const exportCsv = () => {
    void csvExportRegistry?.run(item.i, { title: title || '' }).then((started) => {
      notifyWidgetCsvExportNotStarted(started, t);
    });
  };
  const menuItems = buildAnalysisWidgetMenuItems({
    keys: menuKeys,
    t,
    onEdit: () => onEditWidget(item.i),
    onCopy: () => onCopyWidget?.(item.i),
    onDelete: () => onDeleteWidget(item.i),
    onExportCsv: exportCsv,
    onMerge: () => onOpenMerge?.(item.i),
    onSplit: () => onSplitWidget?.(item.i),
  });
  const highlighted = mergeHighlightId === item.i;
  const cardRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!highlighted) return;
    scrollDashboardWidgetIntoView(cardRef.current);
  }, [highlighted]);

  return (
    <WidgetHeaderRuntimeSlotProvider>
      {(runtimeSlotRef) => (
        <div
          ref={cardRef}
          data-merge-highlight={highlighted ? 'true' : 'false'}
          className="widget group relative rounded-lg overflow-hidden p-3 flex h-full flex-col"
          style={{
            backgroundColor: chartTheme.panelBg,
            border: `1px solid ${highlighted ? 'var(--color-primary)' : chartTheme.panelBorderColor}`,
            boxShadow: highlighted ? 'inset 0 0 0 3px var(--color-primary)' : undefined,
          }}
        >
          <div className="widget-header flex min-w-0 items-start gap-2">
            <div className="min-w-0 flex-1 overflow-hidden">
              <div className="flex min-w-0 items-center gap-2">
                <h4 className="min-w-0 shrink truncate text-[14px] font-medium leading-5 text-(--color-text-2)">
                  {title}
                </h4>
                <div
                  ref={runtimeSlotRef}
                  className="no-drag min-w-0 flex-1 overflow-x-auto overflow-y-hidden py-px"
                />
              </div>
              {item.description?.trim() && (
                <p className="mt-0.5 text-[11px] leading-4 text-(--color-text-3) wrap-break-word whitespace-normal">
                  {description}
                </p>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {showHoverExport && (
                <WidgetCsvHoverButton
                  label={t('dashboard.exportCsv')}
                  onClick={exportCsv}
                />
              )}
              {chartType === COMPOSED_LINE_BAR_CHART_TYPE
                ? readComposedTitleLinks(item.valueConfig).map((link, index) => (
                  <InteractionTitleIcon
                    key={`${link.url}:${link.openMode}:${index}`}
                    config={{ interaction: link }}
                  />
                ))
                : <InteractionTitleIcon config={item.valueConfig} />}
              {menuItems.length > 0 && (
                <div data-export-hidden="true" className="no-drag shrink-0">
                  <MoreActionsDropdown
                    items={menuItems}
                    trigger={['hover']}
                    labelAlign="start"
                    buttonClassName="no-drag cursor-pointer text-(--color-text-2) transition-colors hover:!bg-transparent hover:text-(--color-text-1)"
                    iconStyle={{ fontSize: '18px' }}
                  />
                </div>
              )}
            </div>
          </div>
          <div
            className="widget-body flex-1 h-full min-h-0"
            style={{
              overflow: 'hidden',
            }}
          >
            <WidgetWrapper
              dashboardId={dashboardId}
              widgetId={item.i}
              surface="dashboard"
              key={`${dashboardId ?? 'dashboard'}:${item.i}`}
              chartType={item.valueConfig?.chartType}
              config={item.valueConfig}
              filterSearchVersion={filterSearchVersion}
              namespaceSearchVersion={namespaceSearchVersion}
              reloadVersion={`${dashboardReloadVersion}:${widgetReloadVersion || 0}`}
              refreshCause={refreshCause}
              dataSource={dataSourceResolver(item.valueConfig?.dataSource)}
              unifiedFilterValues={appliedFilterValues}
              filterDefinitions={appliedFilterDefinitions}
              builtinNamespaceId={appliedNamespaceId}
              onRenderStatus={onWidgetRenderStatus}
              readinessProbeVersion={exportReadinessProbe}
              onRawData={setExportRawData}
              runtimeActive={runtimeActive}
              runtimePriority={runtimePriority}
              layoutEditable={isEditMode}
              onTopologyLayoutChange={
                isEditMode && onTopologyLayoutChange
                  ? (next) => onTopologyLayoutChange(item.i, next)
                  : undefined
              }
            />
          </div>
        </div>
      )}
    </WidgetHeaderRuntimeSlotProvider>
  );
});

interface DashboardCanvasProps {
  loading: boolean;
  isEditMode: boolean;
  isDarkTheme: boolean;
  dashboardId?: number | string;
  layout: DashboardLayoutItem[];
  collapsedGroups: Record<string, true>;
  chartTheme: {
    panelBg: string;
    panelBorderColor: string;
  };
  filterSearchVersion: number;
  namespaceSearchVersion: number;
  dashboardReloadVersion: number;
  refreshCause?: CanvasRuntimeRefreshCause;
  widgetReloadVersions: Record<string, number>;
  dataSourceResolver: (
    dataSource?: string | number,
  ) => DatasourceItem | undefined;
  appliedFilterValues: Record<string, FilterValue>;
  appliedFilterDefinitions: UnifiedFilterDefinition[];
  appliedNamespaceId: number | undefined;
  selectedDashboardLocked?: boolean;
  shareMode?: boolean;
  isFullscreen?: boolean;
  onLayoutChange: (newLayout: DashboardLayoutItem[]) => void;
  onOpenAddModal: (groupId?: string) => void;
  onToggleCollapsedGroup: (groupId: string) => void;
  onRenameGroup: (groupId: string) => void;
  onRemoveGroup: (groupId: string) => void;
  onDeleteEntireGroup: (groupId: string) => void;
  onEditWidget: (id: string) => void;
  onCopyWidget?: (id: string) => void;
  onDeleteWidget: (id: string) => void;
  onOpenMerge?: (initiatorId: string) => void;
  mergeHighlightId?: string | null;
  onSplitWidget?: (id: string) => void;
  onTopologyLayoutChange?: (
    widgetId: string,
    next: NonNullable<
      NonNullable<DashboardWidgetLayoutItem['valueConfig']>['networkStatusTopology']
    >,
  ) => void;
  renderMode?: boolean;
  pdfExportPreparing?: boolean;
  exportReadinessProbe?: number;
  csvExportHidden?: boolean;
  playbackMode?: boolean;
  /** 浅色首页透出系统背景。运营分析模块不走这套。 */
  homepageSurface?: boolean;
  scrollRootRef: RefObject<HTMLDivElement | null>;
  onWidgetRenderStatus?: (result: DashboardWidgetRenderResult) => void;
}

const DashboardCanvas: React.FC<DashboardCanvasProps> = ({
  loading,
  isEditMode,
  isDarkTheme,
  dashboardId,
  layout,
  collapsedGroups,
  chartTheme,
  filterSearchVersion,
  namespaceSearchVersion,
  dashboardReloadVersion,
  refreshCause = 'manual',
  widgetReloadVersions,
  dataSourceResolver,
  appliedFilterValues,
  appliedFilterDefinitions,
  appliedNamespaceId,
  selectedDashboardLocked,
  shareMode = false,
  isFullscreen = false,
  onOpenAddModal,
  onLayoutChange,
  onToggleCollapsedGroup,
  onRenameGroup,
  onRemoveGroup,
  onDeleteEntireGroup,
  onEditWidget,
  onCopyWidget,
  onDeleteWidget,
  onOpenMerge,
  mergeHighlightId,
  onSplitWidget,
  onTopologyLayoutChange,
  renderMode = false,
  pdfExportPreparing = false,
  exportReadinessProbe = 0,
  csvExportHidden = false,
  playbackMode = false,
  homepageSurface = false,
  scrollRootRef,
  onWidgetRenderStatus,
}) => {
  const { t } = useTranslation();
  const parentCsvRegistry = useWidgetCsvExportRegistry();
  const ownedCsvRegistry = useWidgetCsvExportRegistryState();
  const csvRegistry = parentCsvRegistry ?? ownedCsvRegistry;
  const gridRootRef = useRef<HTMLDivElement>(null);
  const rootGridRef = useRef<GridStackInstance | null>(null);
  const subGridRefs = useRef<Map<string, GridStackInstance>>(new Map());
  const rootItemElementsRef = useRef<Map<string, HTMLDivElement>>(new Map());
  const subGridRootElementsRef = useRef<Map<string, HTMLDivElement>>(new Map());
  const widgetHostRegistryRef = useRef(
    createDashboardWidgetHostRegistry<HTMLDivElement>(),
  );
  const groupHeaderHostsRef = useRef<Map<string, HTMLDivElement>>(new Map());
  const groupBodyElementsRef = useRef<Map<string, HTMLDivElement>>(new Map());
  const commitFrameRef = useRef<number | null>(null);
  const syncingRef = useRef(false);
  const preservedScrollTopRef = useRef(0);
  const preservedScrollDashboardRef = useRef<string | number | undefined>(
    dashboardId,
  );

  const viewAuth = useDashboardViewAuth();
  const displayLayout = useMemo(() => {
    if (isEditMode || !viewAuth) {
      return layout;
    }
    return deriveDashboardGridDisplayLayout({
      items: layout,
      mode: 'view',
      isWidgetUnauthorized: viewAuth.isWidgetUnauthorized,
    });
  }, [isEditMode, layout, viewAuth]);

  const gridStackLayout = useMemo(
    () => buildDashboardGridStackLayout(displayLayout),
    [displayLayout],
  );
  const gridStructureKey = useMemo(
    () => buildDashboardGridStackStructureKey(displayLayout),
    [displayLayout],
  );
  const dashboardInstanceKey = useMemo(
    () => `${dashboardId ?? 'dashboard'}:${gridStructureKey}`,
    [dashboardId, gridStructureKey],
  );
  const dashboardScopeKey = String(dashboardId ?? 'dashboard');
  const layoutRef = useRef(layout);
  const collapsedGroupsRef = useRef(collapsedGroups);
  const isEditModeRef = useRef(isEditMode);
  const gridStackLayoutRef = useRef(gridStackLayout);
  const emitLayoutChangeRef = useRef<() => void>(() => undefined);
  const handleWidgetMutationStopRef = useRef<
    (element: HTMLElement | null) => void
      >(() => undefined);
  const [portalVersion, setPortalVersion] = useState(0);
  const [runtimeStates, setRuntimeStates] = useState<Record<string, RuntimeActivationState>>({});
  const runtimeSchedulerRef = useRef<DashboardRuntimeScheduler | null>(null);

  useEffect(() => {
    if (renderMode || pdfExportPreparing) {
      const widgetIds = gridStackLayout.topLevelNodes
        .filter((node) => node.kind === 'widget')
        .map((node) => node.id)
        .concat(gridStackLayout.groupNodes.flatMap((node) => node.children.map((child) => child.id)));
      setRuntimeStates((previous) => {
        const previousKey = Object.keys(previous).sort().join('|');
        const nextKey = [...widgetIds].sort().join('|');
        if (previousKey === nextKey && widgetIds.every((widgetId) => previous[widgetId]?.active)) {
          return previous;
        }
        return activateAllRuntimeWidgets(widgetIds);
      });
      return undefined;
    }

    const root = scrollRootRef.current;
    if (!root) return undefined;
    let frame: number | null = null;
    const update = () => {
      frame = null;
      const rootRect = root.getBoundingClientRect();
      const margin = root.clientHeight;
      const widgetOrder = new Map(
        sortDashboardLayoutItems(flattenDashboardGridStackLayout(gridStackLayout))
          .filter(isDashboardWidgetItem)
          .map((item, index) => [item.i, index]),
      );
      const next: Record<string, RuntimeActivationState> = {};
      const scheduler = runtimeSchedulerRef.current;
      widgetHostRegistryRef.current.hosts.forEach((host, id) => {
        const shell = host.closest<HTMLElement>('[data-node-kind="widget"]');
        if (!shell) return;
        const rect = shell.getBoundingClientRect();
        next[id] = resolveRuntimeActivation({
          root: rootRect,
          widget: rect,
          activationMargin: margin,
          order: widgetOrder.get(id) ?? Number.MAX_SAFE_INTEGER,
        });
        scheduler?.updateOwnerPriority(id, next[id].priority);
      });
      setRuntimeStates((previous) => mergeRuntimeActivationStates(previous, next));
    };
    const scheduleUpdate = () => {
      if (frame !== null) return;
      frame = window.requestAnimationFrame(update);
    };
    scheduleUpdate();
    root.addEventListener('scroll', scheduleUpdate, { passive: true });
    const resizeObserver = new ResizeObserver(scheduleUpdate);
    resizeObserver.observe(root);
    if (gridRootRef.current) resizeObserver.observe(gridRootRef.current);
    return () => {
      root.removeEventListener('scroll', scheduleUpdate);
      resizeObserver.disconnect();
      if (frame !== null) window.cancelAnimationFrame(frame);
    };
  }, [layout, portalVersion, renderMode, pdfExportPreparing, scrollRootRef, gridStackLayout]);

  useEffect(() => {
    layoutRef.current = layout;
    collapsedGroupsRef.current = collapsedGroups;
    isEditModeRef.current = isEditMode;
    gridStackLayoutRef.current = gridStackLayout;
  }, [layout, collapsedGroups, gridStackLayout, isEditMode]);

  useEffect(() => {
    const root = scrollRootRef.current;
    if (!root) {
      return undefined;
    }

    const syncScrollPosition = () => {
      if (syncingRef.current && root.scrollTop === 0) {
        return;
      }
      preservedScrollTopRef.current = root.scrollTop;
      preservedScrollDashboardRef.current = dashboardId;
    };

    syncScrollPosition();
    root.addEventListener('scroll', syncScrollPosition, { passive: true });
    return () => root.removeEventListener('scroll', syncScrollPosition);
  }, [dashboardId, scrollRootRef]);

  const restoreScrollPosition = useCallback(() => {
    const root = scrollRootRef.current;
    if (
      !root ||
      preservedScrollDashboardRef.current !== dashboardId ||
      preservedScrollTopRef.current <= 0
    ) {
      return false;
    }

    const targetScrollTop = preservedScrollTopRef.current;
    const maxScrollTop = Math.max(0, root.scrollHeight - root.clientHeight);
    if (maxScrollTop < targetScrollTop) {
      return false;
    }

    root.scrollTop = targetScrollTop;
    return true;
  }, [dashboardId, scrollRootRef]);

  const scheduleScrollRestore = useCallback((isCancelled: () => boolean) => {
    let attempts = 0;
    const tryRestore = () => {
      if (isCancelled()) {
        return;
      }
      if (attempts >= 12) {
        syncingRef.current = false;
        return;
      }
      attempts += 1;
      if (restoreScrollPosition()) {
        syncingRef.current = false;
        return;
      }
      requestAnimationFrame(tryRestore);
    };

    requestAnimationFrame(tryRestore);
  }, [restoreScrollPosition]);

  const clearElementMaps = useCallback(() => {
    rootItemElementsRef.current.clear();
    subGridRootElementsRef.current.clear();
    groupHeaderHostsRef.current.clear();
    groupBodyElementsRef.current.clear();
  }, []);

  const createWidgetShell = useCallback((itemId: string) => {
    const itemElement = document.createElement('div');
    itemElement.className = 'grid-stack-item';
    itemElement.dataset.nodeId = itemId;
    itemElement.dataset.nodeKind = 'widget';
    itemElement.setAttribute('gs-id', itemId);

    const contentElement = document.createElement('div');
    contentElement.className =
      'grid-stack-item-content overflow-visible! bg-transparent! shadow-none!';

    const hostElement = getOrCreateDashboardWidgetHost(
      widgetHostRegistryRef.current,
      itemId,
      () => document.createElement('div'),
    );
    hostElement.className = 'h-full';
    hostElement.dataset.widgetHost = itemId;

    contentElement.appendChild(hostElement);
    itemElement.appendChild(contentElement);
    return itemElement;
  }, []);

  const createGroupShell = useCallback(
    (
      node: Extract<
        (typeof gridStackLayout.topLevelNodes)[number],
        { kind: 'group' }
      >,
    ) => {
      const itemElement = document.createElement('div');
      itemElement.className = 'grid-stack-item';
      itemElement.dataset.nodeId = node.id;
      itemElement.dataset.nodeKind = 'group';
      itemElement.setAttribute('gs-id', node.id);

      const contentElement = document.createElement('div');
      contentElement.className =
        'grid-stack-item-content overflow-visible! bg-transparent! shadow-none!';

      const cardElement = document.createElement('div');
      cardElement.className =
        'flex min-h-0 flex-col overflow-hidden rounded-lg border';
      const groupSurface = resolveDashboardChrome(homepageSurface, isDarkTheme);
      cardElement.style.backgroundColor = groupSurface.groupBackground;
      cardElement.style.borderColor = groupSurface.groupBorderColor;
      cardElement.style.backdropFilter = groupSurface.groupBackdrop;

      const headerElement = document.createElement('div');
      headerElement.className = 'shrink-0 overflow-hidden rounded-t-lg';
      headerElement.style.backgroundColor = groupSurface.groupHeaderBackground;
      headerElement.style.borderBottom = groupSurface.groupHeaderBorder;

      const headerHost = document.createElement('div');
      headerHost.dataset.groupHeaderHost = node.id;
      headerElement.appendChild(headerHost);

      const bodyElement = document.createElement('div');
      bodyElement.className = 'px-1.5 pb-1.5 pt-1';
      bodyElement.dataset.groupBody = node.id;

      const subGridRoot = document.createElement('div');
      subGridRoot.className = 'grid-stack min-h-0';
      subGridRoot.dataset.subgridRoot = node.id;
      bodyElement.appendChild(subGridRoot);

      cardElement.append(headerElement, bodyElement);
      contentElement.appendChild(cardElement);
      itemElement.appendChild(contentElement);

      groupHeaderHostsRef.current.set(node.id, headerHost);
      groupBodyElementsRef.current.set(node.id, bodyElement);
      subGridRootElementsRef.current.set(node.id, subGridRoot);

      return itemElement;
    },
    [homepageSurface, isDarkTheme],
  );

  const buildCurrentLayout = useCallback((): DashboardLayoutItem[] => {
    const rootGrid = rootGridRef.current;
    const currentLayout = layoutRef.current;
    const currentCollapsedGroups = collapsedGroupsRef.current;

    if (!rootGrid) {
      return currentLayout;
    }

    const itemById = new Map(currentLayout.map((item) => [item.i, item]));
    const topLevelWidgets = (rootGrid.save(false, false) ||
      []) as GridStackWidget[];
    const storedWidgets: DashboardGridStackStoredWidget[] = [];

    topLevelWidgets.forEach((widget) => {
      const itemId = String(widget.id ?? '');
      const item = itemById.get(itemId);

      if (!item) {
        return;
      }

      const nextX = widget.x ?? item.x;
      const nextY = Math.max(widget.y ?? item.y, 0);
      const nextW = widget.w ?? item.w;

      if (item.itemType === 'group') {
        const subGrid = subGridRefs.current.get(item.i);
        const subGridRoot = subGridRootElementsRef.current.get(item.i);
        const savedChildren = (subGrid?.save(false, false) ||
          []) as GridStackWidget[];
        const childById = new Map<string, GridStackWidget>();

        savedChildren.forEach((child) => {
          const childId = String(child.id ?? '');
          if (childId) {
            childById.set(childId, child);
          }
        });

        // Fall back to DOM when acceptWidgets has moved a node but save() is
        // briefly incomplete during cross-grid drop.
        subGridRoot
          ?.querySelectorAll<HTMLElement>(':scope > .grid-stack-item[data-node-kind="widget"]')
          .forEach((element) => {
            const childId = element.dataset.nodeId ?? element.getAttribute('gs-id');
            if (!childId || childById.has(childId)) {
              return;
            }
            const node = (element as GridItemHTMLElement).gridstackNode;
            childById.set(childId, {
              id: childId,
              x: node?.x,
              y: node?.y,
              w: node?.w,
              h: node?.h,
            });
          });

        const children = [...childById.values()].flatMap((child) => {
          const childId = String(child.id ?? '');
          const childItem = itemById.get(childId);

          if (!childItem || childItem.itemType === 'group') {
            return [];
          }

          return [
            {
              id: childItem.i,
              x: child.x ?? childItem.x,
              y: Math.max(child.y ?? 0, 0),
              w: child.w ?? childItem.w,
              h: child.h ?? childItem.h,
              itemType: 'widget' as const,
              name: childItem.name,
              description: childItem.description,
              valueConfig: childItem.valueConfig,
            } satisfies DashboardGridStackStoredWidget,
          ];
        });

        storedWidgets.push({
          id: item.i,
          x: nextX,
          y: nextY,
          w: nextW,
          h: widget.h ?? item.h,
          itemType: 'group',
          name: item.name,
          description: item.description,
          headerH: item.h,
          sizeToContent: !currentCollapsedGroups[item.i],
          subGridOpts: {
            children,
          },
        });
        return;
      }

      storedWidgets.push({
        id: item.i,
        x: nextX,
        y: nextY,
        w: nextW,
        h: widget.h ?? item.h,
        itemType: 'widget',
        name: item.name,
        description: item.description,
        valueConfig: item.valueConfig,
      });
    });

    return deserializeDashboardGridStackLayout(storedWidgets);
  }, []);

  const scheduleGridCommit = useCallback((callback: () => void) => {
    if (typeof window === 'undefined') {
      callback();
      return;
    }

    if (commitFrameRef.current !== null) {
      window.cancelAnimationFrame(commitFrameRef.current);
    }

    commitFrameRef.current = window.requestAnimationFrame(() => {
      commitFrameRef.current = null;
      callback();
    });
  }, []);

  const resizeParentGroupToContent = useCallback(
    (element: HTMLElement | null) => {
      const rootGrid = rootGridRef.current;

      if (!rootGrid || !element) {
        return;
      }

      const groupElement =
        element.dataset.nodeKind === 'group'
          ? element
          : element.closest('[data-node-kind="group"]');

      if (!(groupElement instanceof HTMLElement)) {
        return;
      }

      rootGrid.resizeToContent(groupElement as GridItemHTMLElement);
    },
    [],
  );

  const syncGroupPresentation = useCallback(
    (
      node: Extract<
        (typeof gridStackLayout.topLevelNodes)[number],
        { kind: 'group' }
      >,
      options?: { preservePosition?: boolean },
    ) => {
      const rootGrid = rootGridRef.current;
      const bodyElement = groupBodyElementsRef.current.get(node.id);
      const groupElement = rootItemElementsRef.current.get(node.id);
      const isCollapsed = Boolean(collapsedGroupsRef.current[node.id]);

      if (bodyElement) {
        bodyElement.style.display = isCollapsed ? 'none' : '';
        // bodyElement.style.minHeight =
        //   visibleChildRows > 0
        //     ? `${visibleChildRows * DASHBOARD_GRID_ROW_HEIGHT + Math.max(visibleChildRows - 1, 0) * DASHBOARD_GRID_MARGIN[1] + 8}px`
        //     : '0';
      }

      if (!rootGrid || !groupElement) {
        return;
      }

      const subGrid = subGridRefs.current.get(node.id);
      const subGridRoot = subGridRootElementsRef.current.get(node.id);
      if (subGrid && subGridRoot) {
        node.children.forEach((child) => {
          const element = subGridRoot.querySelector<HTMLElement>(
            `:scope > .grid-stack-item[data-node-id="${CSS.escape(child.id)}"]`,
          );
          if (!(element instanceof HTMLElement)) {
            return;
          }
          subGrid.update(element as GridItemHTMLElement, {
            x: child.x,
            y: child.y,
            w: child.w,
            h: child.h,
          });
        });
      }

      const fitToContent = isEditModeRef.current && !isCollapsed;
      // 标题是稍后挂进去的。按内容缩高度时标题高度还是 0，格子会被缩到只剩组件，下一组被顶上来。
      // 下限用已经算好的整组高度，内容更高时仍可以长高。
      const slotHeight = isCollapsed ? node.item.h : node.h;
      const nextOptions = options?.preservePosition
        ? {
          id: node.id,
          h: slotHeight,
          minH: slotHeight,
          sizeToContent: fitToContent,
        }
        : {
          id: node.id,
          x: node.x,
          y: node.y,
          w: node.w,
          h: slotHeight,
          minH: slotHeight,
          sizeToContent: fitToContent,
        };

      rootGrid.update(groupElement, nextOptions);

      if (fitToContent) {
        rootGrid.resizeToContent(groupElement as GridItemHTMLElement);
      }
    },
    [],
  );

  const syncRootGridNode = useCallback(
    (node: (typeof gridStackLayout.topLevelNodes)[number]) => {
      const rootGrid = rootGridRef.current;
      const element = rootItemElementsRef.current.get(node.id);

      if (!rootGrid || !element) {
        return;
      }

      const isCollapsedGroup =
        node.kind === 'group' && Boolean(collapsedGroupsRef.current[node.id]);
      const slotHeight = node.kind === 'group' && isCollapsedGroup ? node.item.h : node.h;

      rootGrid.update(element, {
        id: node.id,
        x: node.x,
        y: node.y,
        w: node.w,
        h: slotHeight,
        ...(node.kind === 'group' ? { minH: slotHeight } : {}),
        sizeToContent:
          isEditModeRef.current &&
          node.kind === 'group' &&
          !isCollapsedGroup,
      });
    },
    [],
  );

  const emitLayoutChange = useCallback(() => {
    if (!isEditMode || syncingRef.current) {
      return;
    }

    scheduleGridCommit(() => {
      if (!isEditMode || syncingRef.current) {
        return;
      }

      onLayoutChange(buildCurrentLayout());
    });
  }, [buildCurrentLayout, isEditMode, onLayoutChange, scheduleGridCommit]);

  const handleWidgetMutationStop = useCallback(
    (element: HTMLElement | null) => {
      if (!isEditMode || syncingRef.current || !element) {
        return;
      }

      scheduleGridCommit(() => {
        resizeParentGroupToContent(element);
        if (!isEditMode || syncingRef.current) {
          return;
        }

        onLayoutChange(buildCurrentLayout());
      });
    },
    [
      buildCurrentLayout,
      isEditMode,
      onLayoutChange,
      resizeParentGroupToContent,
      scheduleGridCommit,
    ],
  );

  useEffect(() => {
    emitLayoutChangeRef.current = emitLayoutChange;
    handleWidgetMutationStopRef.current = handleWidgetMutationStop;
  }, [emitLayoutChange, handleWidgetMutationStop]);

  useEffect(() => {
    // 加载态不挂载 grid 根节点。若这次 effect 在 loading 时直接返回，
    // 布局 key 不变时 loading 结束不会再进这里，查看态会一直空白。
    if (loading || !gridRootRef.current) {
      return;
    }

    let cancelled = false;
    let edgeResizeObserver: ResizeObserver | null = null;
    let edgeGridObserver: MutationObserver | null = null;

    const syncEdgeHandles = () => {
      const root = gridRootRef.current;
      if (!root) return;
      syncDashboardEdgeHandleVisibility(root);
    };

    const observeEdgeHandleItems = () => {
      const root = gridRootRef.current;
      if (!root || !edgeResizeObserver) return;
      root.querySelectorAll<HTMLElement>('.grid-stack').forEach((grid) => {
        grid
          .querySelectorAll<HTMLElement>(':scope > .grid-stack-item')
          .forEach((item) => {
            edgeResizeObserver?.observe(item);
          });
      });
      syncEdgeHandles();
    };

    const destroyGrids = () => {
      subGridRefs.current.forEach((grid) => grid.destroy(false));
      subGridRefs.current.clear();
      rootGridRef.current?.destroy(false);
      rootGridRef.current = null;

      if (gridRootRef.current) {
        gridRootRef.current.replaceChildren();
      }

      clearElementMaps();
      setPortalVersion((previous) => previous + 1);
    };

    const initGrid = async () => {
      syncingRef.current = true;
      destroyGrids();

      const { GridStack } = await import('gridstack');

      if (cancelled || !gridRootRef.current) {
        return;
      }

      const nextGridStackLayout = gridStackLayoutRef.current;
      prepareDashboardWidgetHosts(
        widgetHostRegistryRef.current,
        dashboardScopeKey,
        [
          ...nextGridStackLayout.ungroupedNodes.map((node) => node.id),
          ...nextGridStackLayout.groupNodes.flatMap((node) =>
            node.children.map((child) => child.id),
          ),
        ],
      );

      nextGridStackLayout.topLevelNodes.forEach((node) => {
        if (node.kind === 'group') {
          const itemElement = createGroupShell(node);
          itemElement.dataset.pdfExportBlock = 'true';
          rootItemElementsRef.current.set(node.id, itemElement);
          gridRootRef.current?.appendChild(itemElement);
          return;
        }

        const itemElement = createWidgetShell(node.id);
        itemElement.dataset.pdfExportBlock = 'true';
        rootItemElementsRef.current.set(node.id, itemElement);
        gridRootRef.current?.appendChild(itemElement);
      });

      restoreGridStackMeasurableMinHeight(gridRootRef.current);
      const rootGrid = GridStack.init(
        {
          column: DASHBOARD_GRID_COLS,
          cellHeight: DASHBOARD_GRID_ROW_HEIGHT,
          margin: DASHBOARD_GRID_MARGIN[0],
          float: false,
          animate: false,
          ...getDashboardGridInteractionOptions(isEditMode),
        },
        gridRootRef.current,
      );

      rootGridRef.current = rootGrid;

      nextGridStackLayout.topLevelNodes.forEach((node) => {
        const element = rootItemElementsRef.current.get(node.id);
        const isCollapsedGroup =
          node.kind === 'group' && Boolean(collapsedGroupsRef.current[node.id]);
        const slotHeight = node.kind === 'group' && isCollapsedGroup ? node.item.h : node.h;
        const groupFloor = node.kind === 'group' ? { minH: slotHeight } : {};

        if (!element) {
          return;
        }

        rootGrid.makeWidget(element, {
          id: node.id,
          x: node.x,
          y: node.y,
          w: node.w,
          h: slotHeight,
          ...groupFloor,
          sizeToContent: isEditModeRef.current && node.kind === 'group' && !isCollapsedGroup,
          noMove: false,
          noResize: node.kind === 'group',
        });

        rootGrid.update(element, {
          id: node.id,
          x: node.x,
          y: node.y,
          w: node.w,
          h: slotHeight,
          ...groupFloor,
          sizeToContent: isEditModeRef.current && node.kind === 'group' && !isCollapsedGroup,
        });
      });
      const bindGridMutationEvents = (
        grid: GridStackInstance,
        options?: { rootGrid?: boolean },
      ) => {
        grid.on('dragstop', (_event: Event, element: GridItemHTMLElement) => {
          if ((element as HTMLElement).dataset.nodeKind === 'widget') {
            handleWidgetMutationStopRef.current(element as HTMLElement);
            return;
          }

          if (options?.rootGrid) {
            emitLayoutChangeRef.current();
          }
        });
        grid.on('resize', () => {
          syncEdgeHandles();
        });
        grid.on(
          'resizestop',
          (_event: Event, element: GridItemHTMLElement) => {
            if ((element as HTMLElement).dataset.nodeKind === 'widget') {
              handleWidgetMutationStopRef.current(element as HTMLElement);
              return;
            }

            if (options?.rootGrid) {
              emitLayoutChangeRef.current();
            }
          },
        );
        // Cross-grid acceptWidgets may fire added/removed without a reliable
        // dragstop on the destination; commit so React layout.groupId catches up.
        grid.on('added', (_event: Event, items: GridStackNode[]) => {
          if (syncingRef.current) {
            return;
          }
          const nodes = Array.isArray(items) ? items : [items];
          const widgetElement = nodes
            .map((node) => node?.el)
            .find(
              (element): element is GridItemHTMLElement =>
                element instanceof HTMLElement &&
                element.dataset.nodeKind === 'widget',
            );
          if (widgetElement) {
            handleWidgetMutationStopRef.current(widgetElement);
            return;
          }
          emitLayoutChangeRef.current();
        });
        grid.on('removed', () => {
          if (syncingRef.current) {
            return;
          }
          emitLayoutChangeRef.current();
        });
      };

      bindGridMutationEvents(rootGrid, { rootGrid: true });

      nextGridStackLayout.groupNodes.forEach((node) => {
        const subGridRoot = subGridRootElementsRef.current.get(node.id);

        if (!subGridRoot) {
          return;
        }

        restoreGridStackMeasurableMinHeight(subGridRoot);
        const subGrid = GridStack.init(
          {
            // 手动 init 时若写 auto，GridStack 会删掉该选项并回落默认 12；
            // 子项 x/w 已按 DASHBOARD_GRID_COLS 存，必须显式对齐，否则分组内错乱。
            column: DASHBOARD_GRID_COLS,
            cellHeight: DASHBOARD_GRID_ROW_HEIGHT,
            margin: DASHBOARD_GRID_MARGIN[0],
            float: false,
            animate: false,
            ...getDashboardGridInteractionOptions(isEditMode),
          },
          subGridRoot,
        );

        subGridRefs.current.set(node.id, subGrid);

        node.children.forEach((child) => {
          const element = createWidgetShell(child.id);
          subGridRoot.appendChild(element);

          subGrid.makeWidget(element, {
            id: child.id,
            x: child.x,
            y: child.y,
            w: child.w,
            h: child.h,
            noMove: false,
            noResize: false,
          });
        });

        const groupElement = rootItemElementsRef.current.get(node.id) ?? null;
        if (groupElement) {
          requestAnimationFrame(() => {
            if (!cancelled) {
              syncGroupPresentation(node);
            }
          });
        }
        bindGridMutationEvents(subGrid);
      });

      setPortalVersion((previous) => previous + 1);

      if (typeof ResizeObserver !== 'undefined' && gridRootRef.current) {
        edgeResizeObserver = new ResizeObserver(() => {
          syncEdgeHandles();
        });
        edgeGridObserver = new MutationObserver(() => {
          observeEdgeHandleItems();
        });
        gridRootRef.current
          .querySelectorAll<HTMLElement>('.grid-stack')
          .forEach((grid) => {
            edgeGridObserver?.observe(grid, { childList: true });
          });
        observeEdgeHandleItems();
      }

      scheduleScrollRestore(() => cancelled);
    };

    void initGrid();

    return () => {
      cancelled = true;
      syncingRef.current = true;
      edgeResizeObserver?.disconnect();
      edgeGridObserver?.disconnect();
      if (commitFrameRef.current !== null) {
        window.cancelAnimationFrame(commitFrameRef.current);
        commitFrameRef.current = null;
      }
      destroyGrids();
    };
  }, [
    clearElementMaps,
    createGroupShell,
    createWidgetShell,
    dashboardInstanceKey,
    dashboardScopeKey,
    loading,
    scheduleScrollRestore,
    syncGroupPresentation,
  ]);

  useEffect(() => {
    const rootGrid = rootGridRef.current;

    if (!rootGrid) {
      return;
    }

    rootGrid.updateOptions(getDashboardGridInteractionOptions(isEditMode));
    rootGrid.enableMove(isEditMode);
    rootGrid.enableResize(isEditMode);

    subGridRefs.current.forEach((subGrid) => {
      subGrid.updateOptions(getDashboardGridInteractionOptions(isEditMode));
      subGrid.enableMove(isEditMode);
      subGrid.enableResize(isEditMode);
    });

    gridStackLayout.groupNodes.forEach((node) => {
      syncGroupPresentation(node, { preservePosition: true });
    });
  }, [isEditMode, gridStackLayout.groupNodes, syncGroupPresentation]);

  useEffect(() => {
    if (!rootGridRef.current) {
      return;
    }

    let cancelled = false;

    const frameId = window.requestAnimationFrame(() => {
      if (cancelled || !rootGridRef.current) {
        return;
      }

      gridStackLayout.topLevelNodes.forEach((node) => {
        if (node.kind === 'group') {
          syncGroupPresentation(node);
          return;
        }

        syncRootGridNode(node);
      });
    });

    return () => {
      cancelled = true;
      window.cancelAnimationFrame(frameId);
    };
  }, [gridStackLayout.topLevelNodes, syncGroupPresentation, syncRootGridNode]);

  useEffect(() => {
    if (!rootGridRef.current) {
      return;
    }

    let cancelled = false;

    const frameId = window.requestAnimationFrame(() => {
      if (cancelled) {
        return;
      }

      gridStackLayout.groupNodes.forEach((node) => {
        syncGroupPresentation(node, { preservePosition: true });
      });
    });

    return () => {
      cancelled = true;
      window.cancelAnimationFrame(frameId);
    };
  }, [collapsedGroups, gridStackLayout.groupNodes, syncGroupPresentation]);

  if (loading) {
    return (
      <div className="h-full flex items-center justify-center">
        <Spin size="large" />
      </div>
    );
  }

  if (!layout.length) {
    return (
      <div
        className="h-full flex flex-col items-center justify-center"
        data-pdf-export-block="true"
      >
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={
            <span className="text-(--color-text-2)">
              {t('dashboard.addView')}
            </span>
          }
        >
          {!playbackMode && (
            <PermissionWrapper requiredPermissions={['EditChart']}>
              <Button
                type="primary"
                icon={<PlusOutlined aria-hidden="true" />}
                onClick={() => onOpenAddModal()}
                disabled={selectedDashboardLocked}
              >
                {t('dashboard.addView')}
              </Button>
            </PermissionWrapper>
          )}
        </Empty>
      </div>
    );
  }

  const groupHeaderPortals = gridStackLayout.groupNodes.map((node) => {
    const host = groupHeaderHostsRef.current.get(node.id);

    if (!host) {
      return null;
    }

    return createPortal(
      <GroupHeader
        item={node.item}
        collapsed={!!collapsedGroups[node.id]}
        isEditMode={isEditMode}
        onAddView={() => onOpenAddModal(node.id)}
        onToggle={() => onToggleCollapsedGroup(node.id)}
        onRename={() => onRenameGroup(node.id)}
        onRemoveGroup={() => onRemoveGroup(node.id)}
        onDeleteGroup={() => onDeleteEntireGroup(node.id)}
      />,
      host,
      `group-header:${dashboardId ?? 'dashboard'}:${node.id}`,
    );
  });

  const widgetPortals = [
    ...gridStackLayout.topLevelNodes
      .filter(
        (
          node,
        ): node is Extract<
          (typeof gridStackLayout.topLevelNodes)[number],
          { kind: 'widget' }
        > => node.kind === 'widget',
      )
      .map((node) => ({ id: node.id, item: node.item })),
    ...gridStackLayout.groupNodes.flatMap((node) =>
      !renderMode && collapsedGroups[node.id]
        ? []
        : node.children.map((child) => ({ id: child.id, item: child.item })),
    ),
  ].map(({ id, item }) => {
    const host =
      widgetHostRegistryRef.current.dashboardScopeKey === dashboardScopeKey
        ? widgetHostRegistryRef.current.hosts.get(id)
        : undefined;

    if (!host) {
      return null;
    }

    return createPortal(
      <DashboardWidgetCard
        item={item}
        runtimeActive={runtimeStates[item.i]?.active ?? Boolean(renderMode)}
        runtimePriority={runtimeStates[item.i]?.priority}
        isEditMode={isEditMode}
        dashboardId={dashboardId}
        chartTheme={chartTheme}
        filterSearchVersion={filterSearchVersion}
        namespaceSearchVersion={namespaceSearchVersion}
        dashboardReloadVersion={dashboardReloadVersion}
        refreshCause={refreshCause}
        widgetReloadVersion={widgetReloadVersions[item.i] || 0}
        dataSourceResolver={dataSourceResolver}
        appliedFilterValues={appliedFilterValues}
        appliedFilterDefinitions={appliedFilterDefinitions}
        appliedNamespaceId={appliedNamespaceId}
        selectedDashboardLocked={selectedDashboardLocked}
        shareMode={shareMode}
        isFullscreen={isFullscreen}
        onEditWidget={onEditWidget}
        onCopyWidget={onCopyWidget}
        onDeleteWidget={onDeleteWidget}
        onOpenMerge={onOpenMerge}
        mergeHighlightId={mergeHighlightId}
        onSplitWidget={onSplitWidget}
        onTopologyLayoutChange={onTopologyLayoutChange}
        onWidgetRenderStatus={onWidgetRenderStatus}
        renderMode={renderMode}
        pdfExportPreparing={pdfExportPreparing}
        exportReadinessProbe={exportReadinessProbe}
        csvExportHidden={csvExportHidden}
      />,
      host,
      `widget:${id}`,
    );
  });

  const gridContainerPadding = homepageSurface
    ? HOMEPAGE_GRID_CONTAINER_PADDING
    : DASHBOARD_GRID_CONTAINER_PADDING;

  return (
    <WidgetCsvExportRegistryProvider registry={csvRegistry}>
    <DashboardRuntimeSchedulerProvider>
      <SchedulerRefBinder schedulerRef={runtimeSchedulerRef} />
      <div
        className="relative w-full"
        style={{
          padding: `${gridContainerPadding[1]}px ${gridContainerPadding[0]}px`,
        }}
      >
      <style jsx global>{`
        .grid-stack > .grid-stack-item > .grid-stack-item-content,
        .grid-stack > .grid-stack-placeholder > .placeholder-content {
          overflow: visible;
        }

        .grid-stack-item > .ui-resizable-handle {
          width: ${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px;
          height: ${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px;
          z-index: 1;
          background-repeat: no-repeat;
          background-origin: content-box;
          box-sizing: border-box;
          background-image: url('data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA2IDYiIHN0eWxlPSJiYWNrZ3JvdW5kLWNvbG9yOiNmZmZmZmYwMCIgeD0iMHB4IiB5PSIwcHgiIHdpZHRoPSI2cHgiIGhlaWdodD0iNnB4Ij48ZyBvcGFjaXR5PSIwLjMwMiI+PHBhdGggZD0iTSA2IDYgTCAwIDYgTCAwIDQuMiBMIDQgNC4yIEwgNC4yIDQuMiBMIDQuMiAwIEwgNiAwIEwgNiA2IEwgNiA2IFoiIGZpbGw9IiMwMDAwMDAiLz48L2c+PC9zdmc+');
          background-position: bottom right;
          padding: 1px;
        }

        .grid-stack-item .widget-header .no-drag {
          position: relative;
          z-index: 2;
        }

        .grid-stack-item > .ui-resizable-se {
          right: calc(var(--gs-item-margin-right) + 2px);
          bottom: calc(var(--gs-item-margin-bottom));
          transform: rotate(0deg);
        }

        .grid-stack-item > .ui-resizable-sw {
          left: calc(var(--gs-item-margin-left) + 2px);
          bottom: calc(var(--gs-item-margin-bottom));
          transform: rotate(90deg);
        }

        .grid-stack-item > .ui-resizable-nw {
          left: calc(var(--gs-item-margin-left) + 2px);
          top: calc(var(--gs-item-margin-top));
          transform: rotate(180deg);
        }

        .grid-stack-item > .ui-resizable-ne {
          right: calc(var(--gs-item-margin-right) + 2px);
          top: calc(var(--gs-item-margin-top));
          transform: rotate(270deg);
        }

        .grid-stack-item > .ui-resizable-n,
        .grid-stack-item > .ui-resizable-e,
        .grid-stack-item > .ui-resizable-s,
        .grid-stack-item > .ui-resizable-w {
          background-image: none !important;
          transform: none !important;
        }

        .grid-stack-item > .ui-resizable-n,
        .grid-stack-item > .ui-resizable-s {
          width: ${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px !important;
          height: ${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px !important;
          left: 50% !important;
          right: auto !important;
          margin-top: 0 !important;
          margin-right: 0 !important;
          margin-bottom: 0 !important;
          margin-left: calc(${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px / -2) !important;
          cursor: ns-resize !important;
        }

        .grid-stack-item > .ui-resizable-n {
          top: var(--gs-item-margin-top) !important;
          bottom: auto !important;
        }

        .grid-stack-item > .ui-resizable-s {
          top: auto !important;
          bottom: var(--gs-item-margin-bottom) !important;
        }

        .grid-stack-item > .ui-resizable-e,
        .grid-stack-item > .ui-resizable-w {
          width: ${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px !important;
          height: ${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px !important;
          top: 50% !important;
          bottom: auto !important;
          margin-left: 0 !important;
          margin-right: 0 !important;
          margin-bottom: 0 !important;
          margin-top: calc(${DASHBOARD_WIDGET_RESIZE_HANDLE_SIZE}px / -2) !important;
          cursor: ew-resize !important;
        }

        .grid-stack-item > .ui-resizable-e {
          right: calc(var(--gs-item-margin-right) + 2px) !important;
          left: auto !important;
        }

        .grid-stack-item > .ui-resizable-w {
          left: calc(var(--gs-item-margin-left) + 2px) !important;
          right: auto !important;
        }

        .grid-stack-item > .ui-resizable-n::after,
        .grid-stack-item > .ui-resizable-s::after,
        .grid-stack-item > .ui-resizable-e::after,
        .grid-stack-item > .ui-resizable-w::after {
          content: '';
          position: absolute;
          background: rgba(0, 0, 0, 0.302);
          pointer-events: none;
        }

        .grid-stack-item > .ui-resizable-n::after,
        .grid-stack-item > .ui-resizable-s::after {
          left: 50%;
          width: ${DASHBOARD_EDGE_HANDLE_LINE_LENGTH}px;
          height: ${DASHBOARD_EDGE_HANDLE_LINE_THICKNESS}px;
          margin-left: calc(${DASHBOARD_EDGE_HANDLE_LINE_LENGTH}px / -2);
        }

        .grid-stack-item > .ui-resizable-n::after {
          top: ${DASHBOARD_EDGE_HANDLE_LINE_INSET}px;
        }

        .grid-stack-item > .ui-resizable-s::after {
          bottom: ${DASHBOARD_EDGE_HANDLE_LINE_INSET}px;
        }

        .grid-stack-item > .ui-resizable-e::after,
        .grid-stack-item > .ui-resizable-w::after {
          top: 50%;
          width: ${DASHBOARD_EDGE_HANDLE_LINE_THICKNESS}px;
          height: ${DASHBOARD_EDGE_HANDLE_LINE_LENGTH}px;
          margin-top: calc(${DASHBOARD_EDGE_HANDLE_LINE_LENGTH}px / -2);
        }

        .grid-stack-item > .ui-resizable-e::after {
          right: ${DASHBOARD_EDGE_HANDLE_LINE_INSET}px;
        }

        .grid-stack-item > .ui-resizable-w::after {
          left: ${DASHBOARD_EDGE_HANDLE_LINE_INSET}px;
        }

        .grid-stack-item.${DASHBOARD_HIDE_NS_EDGE_CLASS} > .ui-resizable-n,
        .grid-stack-item.${DASHBOARD_HIDE_NS_EDGE_CLASS} > .ui-resizable-s,
        .grid-stack-item.${DASHBOARD_HIDE_EW_EDGE_CLASS} > .ui-resizable-e,
        .grid-stack-item.${DASHBOARD_HIDE_EW_EDGE_CLASS} > .ui-resizable-w {
          display: none !important;
        }

        .grid-stack-item[data-node-kind='group'] > .ui-resizable-handle {
          display: none !important;
        }

        .dark .grid-stack-item > .ui-resizable-handle,
        [data-theme='dark'] .grid-stack-item > .ui-resizable-handle {
          filter: invert(1) opacity(0.65);
        }
      `}</style>
      <div ref={gridRootRef} inert={pdfExportPreparing || undefined} className="grid-stack relative z-10 w-full" />
      {groupHeaderPortals as unknown as React.ReactNode}
      {widgetPortals as unknown as React.ReactNode}
      </div>
    </DashboardRuntimeSchedulerProvider>
    </WidgetCsvExportRegistryProvider>
  );
};

export default React.memo(DashboardCanvas);
