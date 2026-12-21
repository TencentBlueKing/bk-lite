'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { useSearchParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import { resolveCmdbInstUuid } from '@/app/cmdb/utils/instUuid';
import { useAppWidget, useLazyAppWidget } from '@/context/appCapabilities';
import type { AppWidgetKey } from '@/context/appCapabilities';
import { useInstanceApi } from '@/app/cmdb/api';
import {
  monitorAlertListHref,
  monitorInstanceDetailHref,
} from '@/utils/embeddedModuleHref';

type InstUuidWidget = React.ComponentType<{ instUuid: string }>;
type MonitorIdWidget = React.ComponentType<{
  monitorId: string;
  onHeaderAction?: (action: React.ReactNode) => void;
}>;
type NodeIdWidget = React.ComponentType<{ nodeId: string }>;

function embedFallbackHref(widgetKey: AppWidgetKey, monitorId: string): string {
  if (widgetKey === 'monitor.monitorView') return monitorInstanceDetailHref(monitorId);
  if (widgetKey === 'monitor.alertList') return monitorAlertListHref(monitorId);
  return '';
}

export function CmdbPublicWidgetPage({
  widgetKey,
  identifierProp,
}: {
  widgetKey: AppWidgetKey;
  identifierProp: 'instUuid' | 'monitorId' | 'nodeId';
}) {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const instUuid = resolveCmdbInstUuid(searchParams.get('inst_uuid')) || '';
  const widget = useAppWidget(widgetKey);
  const { getInstanceDetail } = useInstanceApi();
  const getInstanceDetailRef = useRef(getInstanceDetail);
  getInstanceDetailRef.current = getInstanceDetail;
  const [monitorId, setMonitorId] = useState('');
  const [nodeId, setNodeId] = useState('');
  const [resolvingIdentifier, setResolvingIdentifier] = useState(
    identifierProp === 'monitorId' || identifierProp === 'nodeId',
  );
  const headerScopeKey = `${widgetKey}:${identifierProp}:${instUuid}`;
  const [headerScope, setHeaderScope] = useState(headerScopeKey);
  const [headerAction, setHeaderAction] = useState<React.ReactNode>(null);
  if (headerScope !== headerScopeKey) {
    setHeaderScope(headerScopeKey);
    setHeaderAction(null);
  }

  useEffect(() => {
    if (identifierProp === 'instUuid') {
      setResolvingIdentifier(false);
      setMonitorId('');
      setNodeId('');
      return;
    }
    if (!instUuid) {
      setResolvingIdentifier(false);
      setMonitorId('');
      setNodeId('');
      return;
    }
    let cancelled = false;
    setResolvingIdentifier(true);
    getInstanceDetailRef.current(instUuid)
      .then((detail: { monitor_id?: string; node_id?: string }) => {
        if (!cancelled) {
          setMonitorId(String(detail?.monitor_id || '').trim());
          setNodeId(String(detail?.node_id || '').trim());
        }
      })
      .catch(() => {
        if (!cancelled) {
          setMonitorId('');
          setNodeId('');
        }
      })
      .finally(() => {
        if (!cancelled) setResolvingIdentifier(false);
      });
    return () => {
      cancelled = true;
    };
  }, [identifierProp, instUuid]);

  const identifier =
    identifierProp === 'instUuid'
      ? instUuid
      : identifierProp === 'monitorId'
        ? monitorId
        : nodeId;

  // 提供方未购 / 无模块级访问时目录探测不到该键，declared 即为 false。
  const canUsePublic = widget.declared;
  const { Widget, loadFailed } = useLazyAppWidget({
    loadWidget: widget.loadWidget,
    active: canUsePublic && Boolean(identifier),
  });

  if (widget.status === 'loading' || resolvingIdentifier) {
    return (
      <div className="flex h-full min-h-[280px] items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (!canUsePublic) {
    return <CompactEmptyState description={t('common.noData')} />;
  }
  if (!identifier) {
    return <CompactEmptyState description={t('Model.missingStableId')} />;
  }

  const fallbackHref = embedFallbackHref(widgetKey, identifier);
  const monitorLocatePending = widgetKey === 'monitor.monitorView' && !headerAction;
  const openNode = headerAction || (monitorLocatePending ? (
    <Button type="link" disabled>
      {t('monitor.views.openInMonitor')}
    </Button>
  ) : fallbackHref ? (
    <Button type="link" href={fallbackHref} target="_blank" rel="noopener noreferrer">
      {t('monitor.views.openInAlerts')}
    </Button>
  ) : null);
  let body: React.ReactNode;
  if (loadFailed) {
    body = <CompactEmptyState description={t('common.loadFailed')} />;
  } else if (!Widget) {
    body = <Spin />;
  } else if (identifierProp === 'instUuid') {
    body = <InstUuidMount Widget={Widget as InstUuidWidget} instUuid={identifier} />;
  } else if (identifierProp === 'monitorId') {
    body = (
      <MonitorIdMount
        Widget={Widget as MonitorIdWidget}
        monitorId={identifier}
        onHeaderAction={fallbackHref ? setHeaderAction : undefined}
      />
    );
  } else {
    body = <NodeIdMount Widget={Widget as NodeIdWidget} nodeId={identifier} />;
  }

  return (
    <div className="flex h-full min-h-[280px] min-w-0 flex-col">
      {openNode ? <div className="flex shrink-0 justify-end">{openNode}</div> : null}
      <div
        className={
          loadFailed || !Widget
            ? 'flex min-h-0 min-w-0 flex-1 items-center justify-center'
            : 'min-h-0 min-w-0 flex-1'
        }
      >
        {body}
      </div>
    </div>
  );
}

function InstUuidMount({
  Widget,
  instUuid,
}: {
  Widget: InstUuidWidget;
  instUuid: string;
}) {
  return <Widget instUuid={instUuid} />;
}

function MonitorIdMount({
  Widget,
  monitorId,
  onHeaderAction,
}: {
  Widget: MonitorIdWidget;
  monitorId: string;
  onHeaderAction?: (action: React.ReactNode) => void;
}) {
  return <Widget monitorId={monitorId} onHeaderAction={onHeaderAction} />;
}

function NodeIdMount({
  Widget,
  nodeId,
}: {
  Widget: NodeIdWidget;
  nodeId: string;
}) {
  return <Widget nodeId={nodeId} />;
}
