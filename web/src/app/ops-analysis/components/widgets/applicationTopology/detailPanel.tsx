'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Button, ConfigProvider, Select, Spin, Tabs } from 'antd';
import CompactEmptyState from '@/components/compact-empty-state';
import OperateDrawer from '@/components/operate-drawer';
import { type OpsChartThemeMode } from '@/app/ops-analysis/utils/chartTheme';
import { useAppWidget, useLazyAppWidget } from '@/context/appCapabilities';
import {
  useOptionalThemeMode,
  useOptionalThemeTokens,
} from '@/theme';
import { useTranslation } from '@/utils/i18n';
import { monitorAlertListHref as buildEmbeddedAlarmHref } from '@/utils/embeddedModuleHref';
import { fullscreenPopupContainer } from '@/utils/fullscreenPopupContainer';
import {
  APP_VIEW_FULLSCREEN_EVENT,
  readScreenDetailPresentation,
  resolveTopologyDetailChrome,
  screenDetailFollowsScreenTheme,
} from '../topologyDetailChrome';
import type { ApplicationTopologyBandNode, ApplicationTopologyProcess } from './bandModel';
import styles from './detailPanel.module.scss';

export {
  readScreenDetailPresentation,
  screenDetailFollowsScreenTheme,
};

export const resolveApplicationTopologyDetailChrome = resolveTopologyDetailChrome;

export type ApplicationTopologyDetailTabKey = 'cmdb' | 'monitor' | 'alerts' | 'processAlerts';

export function resolveApplicationTopologyDetailTabs(input: {
  shareMode: boolean;
  baseInfoDeclared: boolean;
  monitorViewDeclared: boolean;
  alertListDeclared: boolean;
  processAlertsAvailable: boolean;
}): ApplicationTopologyDetailTabKey[] {
  if (input.shareMode) return [];
  const tabs: ApplicationTopologyDetailTabKey[] = [];
  if (input.baseInfoDeclared) tabs.push('cmdb');
  if (input.monitorViewDeclared) tabs.push('monitor');
  if (input.alertListDeclared) tabs.push('alerts');
  if (input.alertListDeclared && input.processAlertsAvailable) tabs.push('processAlerts');
  return tabs;
}

export function hostHasProcessAlerts(node: {
  layer: string;
  monitorId: string;
  processes: ReadonlyArray<unknown>;
  processOverflow: number;
}): boolean {
  return node.layer === 'host'
    && Boolean(node.monitorId)
    && (node.processes.length > 0 || node.processOverflow > 0);
}

export function resolveProcessAlertTarget(input: {
  hostMonitorId: string;
  processId: string;
}): { monitorId: string; processHostId: string } {
  const processId = input.processId.trim();
  if (processId) return { monitorId: processId, processHostId: '' };
  return { monitorId: input.hostMonitorId, processHostId: input.hostMonitorId };
}

export function resolveApplicationTopologyDetailTab(input: {
  tabs: ApplicationTopologyDetailTabKey[];
  processSelected: boolean;
}): ApplicationTopologyDetailTabKey | undefined {
  if (input.processSelected && input.tabs.includes('monitor')) return 'monitor';
  return input.tabs[0];
}

const TAB_LABEL_KEY: Record<ApplicationTopologyDetailTabKey, string> = {
  cmdb: 'dashboard.applicationTopologyCmdbTab',
  monitor: 'dashboard.applicationTopologyMonitorTab',
  alerts: 'dashboard.applicationTopologyAlertTab',
  processAlerts: 'dashboard.applicationTopologyProcessAlertTab',
};

export function resolveApplicationTopologyDetailTabLabelKey(
  tab: ApplicationTopologyDetailTabKey,
  tabs: ApplicationTopologyDetailTabKey[],
): string {
  if (tab === 'alerts' && tabs.includes('processAlerts')) {
    return 'dashboard.applicationTopologyHostAlertTab';
  }
  return TAB_LABEL_KEY[tab];
}

interface ApplicationTopologyDetailPanelProps {
  node: ApplicationTopologyBandNode;
  process?: ApplicationTopologyProcess | null;
  statusLabel: string;
  shareMode: boolean;
  chartThemeMode?: OpsChartThemeMode;
  onClose: () => void;
}

const ApplicationTopologyDetailPanel = ({
  node,
  process = null,
  statusLabel,
  shareMode,
  chartThemeMode,
  onClose,
}: ApplicationTopologyDetailPanelProps) => {
  const { t } = useTranslation();
  const systemTokens = useOptionalThemeTokens();
  const systemMode = useOptionalThemeMode();
  const [presentedAlone, setPresentedAlone] = useState(() => (
    readScreenDetailPresentation(shareMode)
  ));
  useEffect(() => {
    const sync = () => setPresentedAlone(readScreenDetailPresentation(shareMode));
    sync();
    window.addEventListener(APP_VIEW_FULLSCREEN_EVENT, sync);
    document.addEventListener('fullscreenchange', sync);
    return () => {
      window.removeEventListener(APP_VIEW_FULLSCREEN_EVENT, sync);
      document.removeEventListener('fullscreenchange', sync);
    };
  }, [shareMode]);
  const chrome = useMemo(
    () => resolveApplicationTopologyDetailChrome({
      chartThemeMode,
      presentedAlone,
      systemMode,
      systemTokens,
    }),
    [chartThemeMode, presentedAlone, systemMode, systemTokens],
  );
  const [tab, setTab] = useState<ApplicationTopologyDetailTabKey>(
    process ? 'monitor' : 'cmdb',
  );
  const [headerAction, setHeaderAction] = useState<React.ReactNode>(null);
  const baseInfo = useAppWidget('cmdb.baseInfo');
  const monitorView = useAppWidget('monitor.monitorView');
  const alertList = useAppWidget('monitor.alertList');
  const [processAlertId, setProcessAlertId] = useState(process?.id || '');
  const tabs = resolveApplicationTopologyDetailTabs({
    shareMode,
    baseInfoDeclared: baseInfo.declared,
    monitorViewDeclared: monitorView.declared,
    alertListDeclared: alertList.declared,
    processAlertsAvailable: hostHasProcessAlerts(node),
  });
  const waiting = tabs.length === 0 && [baseInfo, monitorView, alertList].some(
    (widget) => widget.status === 'loading',
  );
  const preferredTab = resolveApplicationTopologyDetailTab({
    tabs,
    processSelected: Boolean(process),
  });
  const activeTab = tabs.includes(tab) ? tab : preferredTab;
  const monitorReady = Boolean(node.monitorId) && !shareMode;
  const baseWidget = useLazyAppWidget({
    loadWidget: shareMode ? null : baseInfo.loadWidget,
    active: !shareMode && activeTab === 'cmdb',
  });
  const monitorWidget = useLazyAppWidget({
    loadWidget: monitorReady ? monitorView.loadWidget : null,
    active: monitorReady && activeTab === 'monitor',
  });
  const alertWidget = useLazyAppWidget({
    loadWidget: monitorReady ? alertList.loadWidget : null,
    active: monitorReady && (activeTab === 'alerts' || activeTab === 'processAlerts'),
  });

  const [nodeScope, setNodeScope] = useState(node.id);
  const [processScope, setProcessScope] = useState(process?.id || '');
  if (nodeScope !== node.id) {
    setNodeScope(node.id);
    setHeaderAction(null);
    setTab(process ? 'monitor' : 'cmdb');
    setProcessScope(process?.id || '');
    setProcessAlertId(process?.id || '');
  } else if ((process?.id || '') !== processScope) {
    setProcessScope(process?.id || '');
    if (process) {
      setTab('monitor');
      setProcessAlertId(process.id);
    }
  }

  const BaseInfo = baseWidget.Widget as React.ComponentType<{
    instUuid: string;
    onHeaderAction?: (action: React.ReactNode) => void;
  }> | null;
  const MonitorView = monitorWidget.Widget as React.ComponentType<{
    monitorId: string;
    processName?: string;
    onHeaderAction?: (action: React.ReactNode) => void;
  }> | null;
  const AlertList = alertWidget.Widget as React.ComponentType<{
    monitorId: string;
    processHostId?: string;
    onHeaderAction?: (action: React.ReactNode) => void;
  }> | null;
  const processAlertTarget = resolveProcessAlertTarget({
    hostMonitorId: node.monitorId,
    processId: processAlertId,
  });
  const alertFallbackHref = !headerAction && activeTab === 'alerts'
    ? buildEmbeddedAlarmHref(node.monitorId)
    : '';
  const monitorFallback = headerAction
    ? null
    : activeTab === 'monitor' && node.monitorId
      ? (
        <Button type="link" disabled>
          {t('opsAnalysis.architecture.linkOpenMonitor')}
        </Button>
      )
      : alertFallbackHref
        ? (
          <Button type="link" href={alertFallbackHref} target="_blank" rel="noopener noreferrer">
            {t('opsAnalysis.architecture.linkOpenAlarm')}
          </Button>
        )
        : null;

  const screenSurface = chrome.surface
    ? {
      '--ops-topology-drawer-surface': chrome.surface,
      ...chrome.contentStyle,
    } as React.CSSProperties
    : undefined;
  const drawer = (
    <OperateDrawer
      open
      width={800}
      getContainer={fullscreenPopupContainer}
      title={node.name}
      subTitle={`${node.modelId} · ${statusLabel}`}
      destroyOnHidden
      onClose={onClose}
      rootClassName={screenSurface ? styles.shell : undefined}
      style={screenSurface}
      classNames={{ body: 'flex min-h-0 flex-col overflow-hidden' }}
      styles={{
        header: screenSurface ? { boxShadow: 'none' } : undefined,
        body: {
          overflow: 'hidden',
          padding: 0,
          ...(screenSurface ? { background: 'transparent' } : {}),
        },
      }}
      footer={(
        <div>
          <Button onClick={onClose}>{t('dashboard.applicationTopologyCloseDetail')}</Button>
        </div>
      )}
    >
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden" style={chrome.contentStyle}>
      {shareMode ? (
        <div className="flex min-h-[280px] flex-1 items-center justify-center">
          <CompactEmptyState description={t('dashboard.applicationTopologyShareDetail')} />
        </div>
      ) : waiting ? (
        <div className="flex min-h-[280px] flex-1 items-center justify-center">
          <Spin />
        </div>
      ) : tabs.length === 0 ? (
        <div className="flex min-h-[280px] flex-1 items-center justify-center">
          <CompactEmptyState description={t('dashboard.applicationTopologyWidgetUnavailable')} />
        </div>
      ) : (
        <>
          <Tabs
            className="shrink-0 px-4 [&_.ant-tabs-nav]:mb-0 [&_.ant-tabs-nav]:before:shadow-none"
            activeKey={activeTab}
            items={tabs.map((key) => ({
              key,
              label: t(resolveApplicationTopologyDetailTabLabelKey(key, tabs)),
            }))}
            onChange={(value) => {
              setHeaderAction(null);
              setTab(value as ApplicationTopologyDetailTabKey);
            }}
            tabBarExtraContent={
              activeTab === 'cmdb' || activeTab === 'monitor' || activeTab === 'alerts' || activeTab === 'processAlerts'
                ? (headerAction || monitorFallback)
                : null
            }
          />
          <div className="min-h-0 flex-1 overflow-auto px-4 pt-3 pb-4">
            {activeTab === 'cmdb' ? (
              <WidgetSlot
                declared={baseInfo.declared}
                loading={
                  baseInfo.status === 'loading'
                  || (baseInfo.declared && !BaseInfo && !baseWidget.loadFailed)
                }
                failed={baseWidget.loadFailed}
                unavailableText={t('dashboard.applicationTopologyWidgetUnavailable')}
              >
                {BaseInfo ? (
                  <BaseInfo instUuid={node.id} onHeaderAction={setHeaderAction} />
                ) : null}
              </WidgetSlot>
            ) : null}
            {activeTab === 'monitor' || activeTab === 'alerts' || activeTab === 'processAlerts' ? (
              node.monitorId ? (
                <WidgetSlot
                  declared={activeTab === 'monitor' ? monitorView.declared : alertList.declared}
                  loading={
                    (activeTab === 'monitor' ? monitorView.status : alertList.status) === 'loading'
                    || (activeTab === 'monitor'
                      ? monitorView.declared && !MonitorView && !monitorWidget.loadFailed
                      : alertList.declared && !AlertList && !alertWidget.loadFailed)
                  }
                  failed={activeTab === 'monitor' ? monitorWidget.loadFailed : alertWidget.loadFailed}
                  unavailableText={t('dashboard.applicationTopologyWidgetUnavailable')}
                >
                  {activeTab === 'monitor' && MonitorView ? (
                    <MonitorView
                      monitorId={node.monitorId}
                      processName={process?.name}
                      onHeaderAction={setHeaderAction}
                    />
                  ) : null}
                  {activeTab === 'alerts' && AlertList ? (
                    <AlertList monitorId={node.monitorId} onHeaderAction={setHeaderAction} />
                  ) : null}
                  {activeTab === 'processAlerts' && AlertList ? (
                    <div className="flex h-full min-h-[280px] flex-col">
                      <Select
                        className="mb-3 w-56"
                        value={processAlertId || 'all'}
                        options={[
                          { value: 'all', label: t('dashboard.applicationTopologyAllProcesses') },
                          ...node.processes.map((item) => ({ value: item.id, label: item.name })),
                        ]}
                        onChange={(value) => {
                          setHeaderAction(null);
                          setProcessAlertId(value === 'all' ? '' : value);
                        }}
                      />
                      <div className="min-h-0 flex-1">
                        <AlertList
                          key={processAlertTarget.processHostId || processAlertTarget.monitorId}
                          monitorId={processAlertTarget.monitorId}
                          processHostId={processAlertTarget.processHostId || undefined}
                          onHeaderAction={setHeaderAction}
                        />
                      </div>
                    </div>
                  ) : null}
                </WidgetSlot>
              ) : (
                <div className="flex h-40 items-center justify-center">
                  <CompactEmptyState description={t('dashboard.applicationTopologyUnmonitored')} />
                </div>
              )
            ) : null}
          </div>
        </>
      )}
      </div>
    </OperateDrawer>
  );

  if (!chrome.theme) return drawer;
  return <ConfigProvider theme={chrome.theme}>{drawer}</ConfigProvider>;
};

const WidgetSlot = ({
  declared,
  loading,
  failed,
  unavailableText,
  children,
}: {
  declared: boolean;
  loading: boolean;
  failed: boolean;
  unavailableText: string;
  children: React.ReactNode;
}) => {
  if (loading) {
    return (
      <div className="flex h-40 items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (!declared || failed) {
    return (
      <div className="flex h-40 items-center justify-center">
        <CompactEmptyState description={unavailableText} />
      </div>
    );
  }
  return <>{children}</>;
};

export default ApplicationTopologyDetailPanel;
