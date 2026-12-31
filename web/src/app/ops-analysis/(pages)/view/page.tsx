'use client';

import useLatestRef from '@/hooks/useLatestRef';
import { confirmCentered } from '@/utils/confirmCentered';
import './register-dashboard-pilot';
import React, { useCallback, useEffect, useState, useRef } from 'react';
import Sidebar from '../../components/sidebar';
import ViewEmptyState from '../../components/viewEmptyState';
import Dashboard, { DashboardRef } from './dashBoard/index';
import Topology from './topology/index';
import Architecture, { ArchitectureRef } from './architecture/index';
import Screen, { ScreenRef } from './screen/index';
import Report, { ReportRef } from './report/index';
import NetworkTopology, { NetworkTopologyRef } from './networkTopology/index';
import { TopologyRef } from '@/app/ops-analysis/types/topology';
import { useTranslation } from '@/utils/i18n';
import { DirectoryType, SidebarRef } from '@/app/ops-analysis/types';
import {
  CANVAS_TYPES,
  CANVAS_TYPE_REGISTRY,
  CanvasType,
  isCanvasType,
} from '@/app/ops-analysis/constants/canvasTypes';
import {
  LeftOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { Modal, Tooltip } from 'antd';
import { useRouter, useSearchParams } from 'next/navigation';
import { applyDirectoryEditCollapse } from './directoryEditCollapse';
import { DirItem } from '@/app/ops-analysis/types';
import useApiClient from '@/utils/request';
import {
  findCanvasNode,
  resolveRecentCanvasItem,
  syncCanvasSelectionAccess,
} from '@/app/ops-analysis/utils/recentCanvasSelection';
import {
  getDisplayRecentCanvases,
  readRecentCanvases,
  recordRecentCanvas,
  renameRecentCanvas,
  type RecentCanvasRecord,
} from '@/app/ops-analysis/utils/recentCanvasStorage';
import { isScreenModeEnabled } from '@/console-layout';
import { buildOpsAnalysisViewHref } from '@/app/module-link/homepage/viewHref';
import {
  buildOpsCarouselViewHref,
  buildOpsDirectoryPanelHref,
  carouselGuardIsCurrent,
  carouselViewDecision,
  resolveRequestedCarouselView,
} from '@/app/ops-analysis/utils/carouselLinks';
import CarouselEditor, { type CarouselEditorRef } from '../../components/carousel/carouselEditor';

type SelectedCanvasItems = Record<CanvasType, DirItem | null>;

const createEmptySelectedItems = (): SelectedCanvasItems =>
  CANVAS_TYPES.reduce((acc, type) => {
    acc[type] = null;
    return acc;
  }, {} as SelectedCanvasItems);

const ViewPage: React.FC = () => {
  const { t } = useTranslation();
  const { get } = useApiClient();
  const router = useRouter();
  const searchParams = useSearchParams();
  const screenMode = isScreenModeEnabled(searchParams);
  const [collapsed, setCollapsed] = useState(false);
  const collapsedRef = useRef(collapsed);
  const directoryCollapsedBeforeEditRef = useRef<boolean | null>(null);
  collapsedRef.current = collapsed;

  const handleScreenEditingChange = useCallback((editing: boolean) => {
    const next = applyDirectoryEditCollapse(
      {
        collapsed: collapsedRef.current,
        savedCollapsed: directoryCollapsedBeforeEditRef.current,
      },
      editing,
    );
    directoryCollapsedBeforeEditRef.current = next.savedCollapsed;
    collapsedRef.current = next.collapsed;
    setCollapsed(next.collapsed);
  }, []);
  const [selectedType, setSelectedType] = useState<DirectoryType>('directory');
  const [selectedItem, setSelectedItem] = useState<SelectedCanvasItems>(
    createEmptySelectedItems
  );
  const [recentCanvases, setRecentCanvases] = useState<RecentCanvasRecord[]>([]);
  const dashboardRef = useRef<DashboardRef>(null);
  const architectureRef = useRef<ArchitectureRef>(null);
  const topologyRef = useRef<TopologyRef>(null);
  const screenRef = useRef<ScreenRef>(null);
  const reportRef = useRef<ReportRef>(null);
  const networkTopologyRef = useRef<NetworkTopologyRef>(null);
  const sidebarRef = useRef<SidebarRef>(null);
  const directoryTreeRef = useRef<DirItem[]>([]);
  const carouselEditorRef = useRef<CarouselEditorRef>(null);
  const [carouselRefreshKey, setCarouselRefreshKey] = useState(0);
  const [carouselInfoRevision, setCarouselInfoRevision] = useState(0);
  const [editorRequest, setEditorRequest] = useState<{ id: string; nonce: number } | null>(null);
  const requestedView = resolveRequestedCarouselView(searchParams);
  const requestedPanel = requestedView.panel;
  const requestedCarouselId = requestedView.carouselId;
  const [panel, setPanel] = useState(requestedPanel);
  const [carouselId, setCarouselId] = useState<string | null>(requestedCarouselId);
  const viewRef = useLatestRef({ panel, carouselId });
  const searchParamsRef = useLatestRef(searchParams);
  const routerRef = useLatestRef(router);
  const unsavedRef = useRef<() => boolean>(() => false);
  const tRef = useLatestRef(t);
  const guardToken = useRef(0);
  const guardModal = useRef<{ destroy: () => void } | null>(null);
  const pendingViewRef = useLatestRef(requestedView);
  const selectedItemRef = useRef(selectedItem);
  const [canvasReloadToken, setCanvasReloadToken] = useState(0);
  selectedItemRef.current = selectedItem;
  const previousSelectionRef = useRef<{
    type: DirectoryType;
    item: DirItem | null;
  } | null>(null);

  const handleCanvasContentReplaced = (updatedItem: DirItem) => {
    if (!isCanvasType(updatedItem.type)) {
      return;
    }
    if (updatedItem.name) {
      setRecentCanvases(
        renameRecentCanvas(window.localStorage, {
          id: updatedItem.id,
          dataId: updatedItem.data_id,
          type: updatedItem.type,
          name: updatedItem.name,
        }),
      );
    }
    const current = selectedItemRef.current[updatedItem.type];
    if (current?.data_id !== updatedItem.data_id) {
      return;
    }
    setCanvasReloadToken((token) => token + 1);
  };

  const confirmBeforeImportUpdate = (item: DirItem) => {
    if (!isCanvasType(item.type)) {
      return Promise.resolve(true);
    }
    const current = selectedItemRef.current[item.type];
    const isOpenCanvas =
      current?.id === item.id || current?.data_id === item.data_id;
    if (!isOpenCanvas || !checkUnsavedChanges()) {
      return Promise.resolve(true);
    }
    return new Promise<boolean>((resolve) => {
      confirmCentered(t, {
        title: t('opsAnalysisSidebar.importUpdateUnsaved'),
        content: t('opsAnalysisSidebar.importUpdateUnsavedWarning'),
        okButtonProps: { danger: true },
        onOk: () => resolve(true),
        onCancel: () => resolve(false),
      });
    });
  };

  const handleSidebarDataUpdate = (updatedItem: DirItem) => {
    if (!isCanvasType(updatedItem.type)) {
      return;
    }
    setSelectedItem((prev) =>
      prev[updatedItem.type]?.id === updatedItem.id
        ? { ...prev, [updatedItem.type]: updatedItem }
        : prev
    );
  };

  const applyCanvasAccess = (source: DirItem | Record<string, unknown>) => {
    setSelectedItem((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const type of CANVAS_TYPES) {
        const current = prev[type];
        if (!current) continue;
        const synced = syncCanvasSelectionAccess(current, source as DirItem);
        if (synced !== current) {
          next[type] = synced;
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  };

  const handleDirectoryTreeLoaded = (items: DirItem[]) => {
    directoryTreeRef.current = items;
    const currentType = selectedItemRef.current;
    for (const type of CANVAS_TYPES) {
      const current = currentType[type];
      if (!current || current.permissions) continue;
      const matched = findCanvasNode(items, {
        id: current.id,
        dataId: current.data_id,
        type,
      });
      if (matched) {
        applyCanvasAccess(matched);
      }
    }
  };

  useEffect(() => {
    if (!isCanvasType(selectedType)) {
      return;
    }
    const current = selectedItem[selectedType];
    if (!current || current.permissions) {
      return;
    }
    const matched = findCanvasNode(directoryTreeRef.current, {
      id: current.id,
      dataId: current.data_id,
      type: current.type,
    });
    if (matched?.permissions) {
      applyCanvasAccess(matched);
      return;
    }
    let cancelled = false;
    const endpoint = CANVAS_TYPE_REGISTRY[current.type as keyof typeof CANVAS_TYPE_REGISTRY]?.endpoint;
    if (!endpoint) {
      return;
    }
    void get(`${endpoint}${current.data_id}/`)
      .then((detail) => {
        if (!cancelled && detail && typeof detail === 'object') {
          applyCanvasAccess(detail as DirItem);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [get, selectedItem, selectedType]);

  useEffect(() => {
    setRecentCanvases(readRecentCanvases(window.localStorage));
  }, []);

  // 检查是否需要显示未保存更改提示
  const checkUnsavedChanges = () => {
    if (selectedType === 'dashboard' && dashboardRef.current) {
      return dashboardRef.current.hasUnsavedChanges();
    }
    if (selectedType === 'topology' && topologyRef.current) {
      return topologyRef.current.hasUnsavedChanges();
    }
    if (selectedType === 'architecture' && architectureRef.current) {
      return architectureRef.current.hasUnsavedChanges();
    }
    if (selectedType === 'screen' && screenRef.current) {
      return screenRef.current.hasUnsavedChanges();
    }
    if (selectedType === 'report' && reportRef.current) {
      return reportRef.current.hasUnsavedChanges();
    }
    if (selectedType === 'networkTopology' && networkTopologyRef.current) {
      return networkTopologyRef.current.hasUnsavedChanges();
    }
    return false;
  };

  unsavedRef.current = checkUnsavedChanges;

  const confirmDiscard = (onOk: () => void, onCancel?: () => void) => {
    const dirty = checkUnsavedChanges() || Boolean(carouselEditorRef.current?.hasUnsavedChanges());
    if (!dirty) {
      onOk();
      return;
    }
    Modal.confirm({
      title: t('opsAnalysisSidebar.unsavedChanges'),
      content: t('opsAnalysisSidebar.unsavedChangesWarning'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk,
      onCancel,
    });
  };

  const prepareCarouselLeave = () => new Promise<boolean>((resolve) => {
    confirmDiscard(() => resolve(true), () => resolve(false));
  });

  const commitCarouselLeave = () => {
    if (carouselEditorRef.current?.hasUnsavedChanges()) {
      carouselEditorRef.current.discardChanges();
    }
  };

  useEffect(() => () => {
    guardToken.current += 1;
    guardModal.current?.destroy();
    guardModal.current = null;
  }, []);

  useEffect(() => {
    const requested = pendingViewRef.current;
    const dirty = Boolean(carouselEditorRef.current?.hasUnsavedChanges()) || unsavedRef.current();
    const decision = carouselViewDecision(viewRef.current, requested, dirty);
    if (decision !== 'confirm') {
      guardToken.current += 1;
      guardModal.current?.destroy();
      guardModal.current = null;
      if (decision === 'apply') {
        setPanel(requested.panel);
        setCarouselId(requested.carouselId);
      }
      return;
    }
    if (guardModal.current) return;
    const token = guardToken.current + 1;
    guardToken.current = token;
    const translate = tRef.current;
    guardModal.current = confirmCentered(translate, {
      title: translate('opsAnalysisSidebar.unsavedChanges'),
      content: translate('opsAnalysisSidebar.unsavedChangesWarning'),
      okButtonProps: { danger: true },
      onOk: () => {
        if (!carouselGuardIsCurrent(guardToken.current, token)) return;
        guardModal.current = null;
        const target = pendingViewRef.current;
        carouselEditorRef.current?.discardChanges();
        setPanel(target.panel);
        setCarouselId(target.carouselId);
      },
      onCancel: () => {
        if (!carouselGuardIsCurrent(guardToken.current, token)) return;
        guardModal.current = null;
        const current = viewRef.current;
        const search = searchParamsRef.current;
        routerRef.current.replace(current.panel === 'carousel'
          ? buildOpsCarouselViewHref(current.carouselId, search)
          : buildOpsDirectoryPanelHref(search));
      },
    });
  }, [requestedCarouselId, requestedPanel]);

  const hydrateSelection = (type: DirectoryType, itemInfo?: DirItem) => {
    setSelectedType(type);
    setSelectedItem({
      ...createEmptySelectedItems(),
      ...(isCanvasType(type) ? { [type]: itemInfo || null } : {}),
    });
  };

  const changePanel = (next: 'directory' | 'carousel') => {
    if (next === requestedPanel) return;
    router.push(next === 'carousel'
      ? buildOpsCarouselViewHref(viewRef.current.carouselId, searchParams)
      : buildOpsDirectoryPanelHref(searchParams));
  };

  const openCarousel = (id: string) => {
    if (requestedPanel === 'carousel' && id === requestedCarouselId) return;
    router.push(buildOpsCarouselViewHref(id, searchParams));
  };

  // 处理导航
  const handleNavigation = (type: DirectoryType, itemInfo?: DirItem) => {
    const isLeavingContentPage =
      isCanvasType(selectedType) &&
      (type !== selectedType ||
        (type === selectedType &&
          itemInfo?.id !==
            selectedItem[selectedType]?.id));

    if (isLeavingContentPage && checkUnsavedChanges()) {
      // 记录当前选中状态
      previousSelectionRef.current = {
        type: selectedType,
        item: isCanvasType(selectedType) ? selectedItem[selectedType] : null,
      };

      confirmCentered(t, {
        title: t('opsAnalysisSidebar.unsavedChanges'),
        content: t('opsAnalysisSidebar.unsavedChangesWarning'),
        okButtonProps: { danger: true },
        onOk: () => {
          performNavigation(type, itemInfo);
        },
        onCancel: () => {
          if (previousSelectionRef.current && sidebarRef.current) {
            const { item: prevItem } = previousSelectionRef.current;
            if (prevItem) {
              setTimeout(() => {
                sidebarRef.current?.setSelectedKeys([prevItem.id]);
              }, 0);
            }
          }
        },
      });
    } else {
      performNavigation(type, itemInfo);
    }
  };

  // 执行导航
  const performNavigation = (type: DirectoryType, itemInfo?: DirItem) => {
    setSelectedType(type);
    setSelectedItem({
      ...createEmptySelectedItems(),
      ...(isCanvasType(type) ? { [type]: itemInfo || null } : {}),
    });
    if (isCanvasType(type) && itemInfo) {
      setRecentCanvases(
        recordRecentCanvas(window.localStorage, {
          id: itemInfo.id,
          dataId: itemInfo.data_id,
          type,
          name: itemInfo.name,
        }),
      );
    }
    router.push(buildOpsAnalysisViewHref(
      itemInfo?.type || '',
      itemInfo?.id || '',
      searchParams,
    ));
  };

  const directoryToggleLabel = collapsed
    ? t('opsAnalysisSidebar.expandDirectory')
    : t('opsAnalysisSidebar.collapseDirectory');

  const handleOpenRecent = (item: RecentCanvasRecord) => {
    const canvasItem = resolveRecentCanvasItem(item, directoryTreeRef.current);
    sidebarRef.current?.setSelectedKeys([canvasItem.id]);
    handleNavigation(item.type, canvasItem);
  };

  return (
    <div
      className="relative flex h-full min-h-0 w-full overflow-hidden rounded-lg"
      style={{ minWidth: screenMode || collapsed ? 0 : 280 }}
    >
      <div
        hidden={screenMode}
        className="relative h-full min-h-0 shrink-0"
        style={{
          width: collapsed ? 0 : 280,
          minWidth: collapsed ? 0 : 280,
          maxWidth: collapsed ? 0 : 280,
        }}
      >
        <div
          className="relative z-30 h-full min-h-0 overflow-hidden border-r border-[var(--color-border-1)] bg-[var(--color-bg-1)]"
          style={{ width: collapsed ? 0 : 280 }}
        >
          <div id="ops-analysis-sidebar" className="h-full w-full overflow-hidden">
            <Sidebar
              ref={sidebarRef}
              onSelect={handleNavigation}
              onHydrateSelection={hydrateSelection}
              onTreeLoaded={handleDirectoryTreeLoaded}
              onDataUpdate={handleSidebarDataUpdate}
              onCanvasContentReplaced={handleCanvasContentReplaced}
              beforeImportUpdate={confirmBeforeImportUpdate}
              panel={panel}
              carouselId={carouselId}
              carouselRefreshKey={carouselRefreshKey}
              onPanelChange={changePanel}
              onSelectCarousel={openCarousel}
              prepareCarouselLeave={prepareCarouselLeave}
              hasUnsavedCarouselChanges={() => Boolean(carouselEditorRef.current?.hasUnsavedChanges())}
              onAutoSelectCarousel={(id) => {
                router.replace(buildOpsCarouselViewHref(id, searchParams));
              }}
              onCarouselCreated={(id, openEditor) => {
                commitCarouselLeave();
                setCarouselRefreshKey((value) => value + 1);
                if (openEditor) {
                  setEditorRequest((current) => ({
                    id: String(id),
                    nonce: (current?.nonce ?? 0) + 1,
                  }));
                }
                router.replace(buildOpsCarouselViewHref(String(id), searchParams));
              }}
              onCarouselUpdated={() => {
                setCarouselRefreshKey((value) => value + 1);
                setCarouselInfoRevision((value) => value + 1);
              }}
              onCarouselDeleted={(id) => {
                setCarouselRefreshKey((value) => value + 1);
                if (String(id) === carouselId) {
                  commitCarouselLeave();
                  router.push(buildOpsCarouselViewHref(null, searchParams));
                }
              }}
            />
          </div>
        </div>
        {!screenMode && (
          <Tooltip title={directoryToggleLabel} placement="right">
            <button
              type="button"
              onClick={() => setCollapsed(!collapsed)}
              aria-label={directoryToggleLabel}
              aria-controls="ops-analysis-sidebar"
              aria-expanded={!collapsed}
              className="absolute bottom-2 z-50 flex h-6 w-6 cursor-pointer items-center justify-center border border-[var(--color-border-1)] bg-[var(--color-bg-1)] text-[var(--color-text-2)] shadow-sm hover:bg-[var(--color-fill-2)]"
              style={{
                right: collapsed ? -24 : -12,
                borderRadius: collapsed ? '0 50% 50% 0' : '50%',
              }}
            >
              {collapsed ? <RightOutlined aria-hidden /> : <LeftOutlined aria-hidden />}
            </button>
          </Tooltip>
        )}
      </div>
      <div className="flex h-full min-h-0 flex-1" style={{ minWidth: 0 }}>
        {panel === 'carousel' ? (
          <div className="h-full min-h-0 flex-1 overflow-hidden bg-[var(--color-bg-1)]">
            <CarouselEditor
              ref={carouselEditorRef}
              carouselId={carouselId}
              openEditorRequest={editorRequest}
              infoRevision={carouselInfoRevision}
              onSaved={(id) => {
                setCarouselRefreshKey((value) => value + 1);
                router.replace(buildOpsCarouselViewHref(String(id), searchParams));
              }}
            />
          </div>
        ) : selectedType === 'screen' ? (
          <Screen
            ref={screenRef}
            key={`${selectedItem.screen?.data_id ?? 'screen-empty'}:${canvasReloadToken}`}
            selectedScreen={selectedItem.screen}
            onEditingChange={handleScreenEditingChange}
          />
        ) : selectedType === 'report' ? (
          <Report
            ref={reportRef}
            key={`${selectedItem.report?.data_id ?? 'report-empty'}:${canvasReloadToken}`}
            selectedReport={selectedItem.report}
          />
        ) : selectedType === 'architecture' ? (
          <Architecture
            ref={architectureRef}
            key={`${selectedItem.architecture?.data_id ?? 'architecture-empty'}:${canvasReloadToken}`}
            selectedArchitecture={selectedItem.architecture}
          />
        ) : selectedType === 'topology' ? (
          <Topology
            ref={topologyRef}
            key={`${selectedItem.topology?.data_id ?? 'topology-empty'}:${canvasReloadToken}`}
            selectedTopology={selectedItem.topology}
          />
        ) : selectedType === 'dashboard' ? (
          <Dashboard
            ref={dashboardRef}
            key={`${selectedItem.dashboard?.data_id ?? 'dashboard-empty'}:${canvasReloadToken}`}
            selectedDashboard={selectedItem.dashboard}
          />
        ) : selectedType === 'networkTopology' ? (
          <NetworkTopology
            ref={networkTopologyRef}
            key={`${selectedItem.networkTopology?.data_id ?? 'networkTopology-empty'}:${canvasReloadToken}`}
            selectedNetworkTopology={selectedItem.networkTopology}
          />
        ) : (
          <ViewEmptyState
            recents={getDisplayRecentCanvases(recentCanvases)}
            onOpenRecent={handleOpenRecent}
          />
        )}
      </div>
    </div>
  );
};

export default ViewPage;
