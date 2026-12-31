'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Button, ConfigProvider, Spin, Tabs } from 'antd';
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
import { formatAlertBadgeText } from './graphModel';
import type { RelatedTopologyGraphNode } from './types';
import styles from './detailPanel.module.scss';

export {
  readScreenDetailPresentation,
  screenDetailFollowsScreenTheme,
};

export const resolveRelatedTopologyDetailChrome = resolveTopologyDetailChrome;

export type RelatedTopologyDetailTabKey = 'cmdb' | 'monitor' | 'alerts';

export type RelatedTopologyDetailStatusKind = 'unmonitored' | 'quiet' | 'alerting';

export function resolveRelatedTopologyDetailTabs(input: {
  shareMode: boolean;
  baseInfoDeclared: boolean;
  monitorViewDeclared: boolean;
  alertListDeclared: boolean;
  monitorId: string;
  instUuid: string;
}): RelatedTopologyDetailTabKey[] {
  if (input.shareMode) return [];
  const tabs: RelatedTopologyDetailTabKey[] = [];
  const monitored = Boolean(String(input.monitorId || '').trim());
  if (input.baseInfoDeclared && Boolean(String(input.instUuid || '').trim())) {
    tabs.push('cmdb');
  }
  if (input.monitorViewDeclared && monitored) tabs.push('monitor');
  if (input.alertListDeclared && monitored) tabs.push('alerts');
  return tabs;
}

export function resolveRelatedTopologyDetailTab(input: {
  tabs: RelatedTopologyDetailTabKey[];
  alertCount: number | null | undefined;
}): RelatedTopologyDetailTabKey | undefined {
  if ((input.alertCount ?? 0) > 0 && input.tabs.includes('alerts')) {
    return 'alerts';
  }
  if (input.tabs.includes('cmdb')) return 'cmdb';
  return input.tabs[0];
}

export function resolveRelatedTopologyDetailStatus(node: {
  monitorId?: string | null;
  alertCount?: number | null;
  maxLevel?: string | null;
}): {
  kind: RelatedTopologyDetailStatusKind;
  count: number | null;
  level: string | null;
} {
  if (!String(node.monitorId || '').trim()) {
    return { kind: 'unmonitored', count: null, level: null };
  }
  const count = node.alertCount ?? 0;
  if (count > 0) {
    return {
      kind: 'alerting',
      count,
      level: node.maxLevel || null,
    };
  }
  return { kind: 'quiet', count: 0, level: null };
}

const TAB_LABEL_KEY: Record<RelatedTopologyDetailTabKey, string> = {
  cmdb: 'dashboard.applicationTopologyCmdbTab',
  monitor: 'dashboard.applicationTopologyMonitorTab',
  alerts: 'dashboard.applicationTopologyAlertTab',
};

const severityLabelKey = (level: string | null) => {
  const normalized = String(level || '').toLowerCase();
  if (normalized === 'critical' || normalized === '0') {
    return 'dashboard.applicationTopologyCritical';
  }
  if (normalized === 'error' || normalized === '1') {
    return 'dashboard.applicationTopologyError';
  }
  return 'dashboard.applicationTopologyWarning';
};

export function relatedTopologyDetailStatusLabel(
  node: {
    monitorId?: string | null;
    alertCount?: number | null;
    maxLevel?: string | null;
  },
  t: (id: string, defaultMessage?: string) => string,
): string {
  const status = resolveRelatedTopologyDetailStatus(node);
  if (status.kind === 'unmonitored') {
    return t('dashboard.applicationTopologyUnmonitored');
  }
  if (status.kind === 'quiet') {
    return `${t('dashboard.applicationTopologyNormal')} · 0`;
  }
  const count = formatAlertBadgeText(status.count) || String(status.count);
  return `${t(severityLabelKey(status.level))} · ${count}`;
}

interface RelatedTopologyDetailPanelProps {
  node: RelatedTopologyGraphNode;
  shareMode: boolean;
  chartThemeMode?: OpsChartThemeMode;
  onClose: () => void;
}

const RelatedTopologyDetailPanel = ({
  node,
  shareMode,
  chartThemeMode,
  onClose,
}: RelatedTopologyDetailPanelProps) => {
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
    () => resolveRelatedTopologyDetailChrome({
      chartThemeMode,
      presentedAlone,
      systemMode,
      systemTokens,
    }),
    [chartThemeMode, presentedAlone, systemMode, systemTokens],
  );
  const preferredFor = (next: RelatedTopologyGraphNode, nextTabs: RelatedTopologyDetailTabKey[]) => (
    resolveRelatedTopologyDetailTab({
      tabs: nextTabs,
      alertCount: next.alertCount,
    })
  );
  const [tab, setTab] = useState<RelatedTopologyDetailTabKey | undefined>(undefined);
  const [headerAction, setHeaderAction] = useState<React.ReactNode>(null);
  const baseInfo = useAppWidget('cmdb.baseInfo');
  const monitorView = useAppWidget('monitor.monitorView');
  const alertList = useAppWidget('monitor.alertList');
  const tabs = resolveRelatedTopologyDetailTabs({
    shareMode,
    baseInfoDeclared: baseInfo.declared,
    monitorViewDeclared: monitorView.declared,
    alertListDeclared: alertList.declared,
    monitorId: node.monitorId,
    instUuid: node.id,
  });
  const waiting = tabs.length === 0 && [baseInfo, monitorView, alertList].some(
    (widget) => widget.status === 'loading',
  );
  const preferredTab = preferredFor(node, tabs);
  const [nodeScope, setNodeScope] = useState(node.id);
  if (nodeScope !== node.id) {
    setNodeScope(node.id);
    setHeaderAction(null);
    setTab(preferredFor(node, tabs));
  }
  const activeTab = nodeScope !== node.id
    ? preferredTab
    : (tab && tabs.includes(tab) ? tab : preferredTab);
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
    active: monitorReady && activeTab === 'alerts',
  });

  const BaseInfo = baseWidget.Widget as React.ComponentType<{
    instUuid: string;
    onHeaderAction?: (action: React.ReactNode) => void;
  }> | null;
  const MonitorView = monitorWidget.Widget as React.ComponentType<{
    monitorId: string;
    onHeaderAction?: (action: React.ReactNode) => void;
  }> | null;
  const AlertList = alertWidget.Widget as React.ComponentType<{
    monitorId: string;
    onHeaderAction?: (action: React.ReactNode) => void;
  }> | null;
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

  const statusLabel = relatedTopologyDetailStatusLabel(node, t);
  const modelLabel = node.modelName || node.modelId;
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
      subTitle={`${modelLabel} · ${statusLabel}`}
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
            items={tabs.map((key) => ({ key, label: t(TAB_LABEL_KEY[key]) }))}
            onChange={(value) => {
              setHeaderAction(null);
              setTab(value as RelatedTopologyDetailTabKey);
            }}
            tabBarExtraContent={
              activeTab === 'cmdb' || activeTab === 'monitor' || activeTab === 'alerts'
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
            {activeTab === 'monitor' || activeTab === 'alerts' ? (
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
                      onHeaderAction={setHeaderAction}
                    />
                  ) : null}
                  {activeTab === 'alerts' && AlertList ? (
                    <AlertList monitorId={node.monitorId} onHeaderAction={setHeaderAction} />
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

export default RelatedTopologyDetailPanel;
