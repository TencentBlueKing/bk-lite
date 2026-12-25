'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import useMonitorApi from '@/app/monitor/api';
import MonitorView from '@/app/monitor/(pages)/view/monitorView';
import { buildMonitorHrefFromContext } from '@/app/monitor/utils/embeddedObjectLink';
import { resolveMonitorPublicContext } from './resolveMonitorPublicContext';
import type { MonitorPublicContext } from './resolveMonitorPublicContext';
import { publicWidgetFailure } from './publicWidgetError';
import type { PublicWidgetFailure } from './publicWidgetError';
import { useEmbeddedOpenAction } from './useEmbeddedOpenLink';

export interface MonitorViewWidgetProps {
  monitorId: string;
  metricKey?: string;
  processName?: string;
  onHeaderAction?: (action: React.ReactNode) => void;
  hideOpenLink?: boolean;
}

const MonitorViewWidget = ({
  monitorId,
  metricKey,
  processName,
  onHeaderAction,
  hideOpenLink,
}: MonitorViewWidgetProps) => {
  const { t } = useTranslation();
  const { lookupInstance, getEffectivePlugins } = useMonitorApi();
  const apisRef = useRef({
    lookupInstance,
    getEffectivePlugins,
  });
  apisRef.current = {
    lookupInstance,
    getEffectivePlugins,
  };
  const [context, setContext] = useState<MonitorPublicContext | null>(null);
  const [failure, setFailure] = useState<PublicWidgetFailure | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailure(null);
    setContext(null);
    resolveMonitorPublicContext(monitorId, apisRef.current, {
      refresh: reloadKey > 0,
    })
      .then((next) => {
        if (!cancelled) setContext(next);
      })
      .catch((requestError) => {
        if (!cancelled) {
          setFailure(
            publicWidgetFailure(
              requestError,
              t,
              'monitor.views.publicWidgetNotFound',
            ),
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [monitorId, reloadKey]);

  const locateHref = hideOpenLink ? '' : buildMonitorHrefFromContext(context);
  const openLink = useEmbeddedOpenAction({
    href: locateHref,
    label: t('monitor.views.openInMonitor'),
    hide: hideOpenLink || !monitorId.trim(),
    disabled: Boolean(monitorId.trim()) && !locateHref,
    onHeaderAction,
  });
  const frame = (body: React.ReactNode) => (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      {openLink}
      {body}
    </div>
  );

  if (loading) {
    return frame(
      <div className="flex min-h-[280px] flex-1 items-center justify-center">
        <Spin />
      </div>,
    );
  }
  if (failure || !context) {
    return frame(
      <div className="flex min-h-[280px] flex-1 flex-col items-center justify-center gap-3">
        <CompactEmptyState description={failure?.message || t('common.loadFailed')} />
        {failure == null || failure.retryable ? (
          <Button onClick={() => setReloadKey((current) => current + 1)}>
            {t('common.retry')}
          </Button>
        ) : null}
      </div>,
    );
  }
  if (!context.form.instance_id) {
    return frame(
      <div className="flex min-h-[280px] flex-1 items-center justify-center">
        <CompactEmptyState description={t('common.noData')} />
      </div>,
    );
  }

  return frame(
    <div className="h-full min-h-0 min-w-0 flex-1">
      <MonitorView
        monitorObject={context.monitorObject}
        monitorName={context.monitorName}
        plugins={context.plugins}
        form={context.form}
        preferredMetricKey={metricKey}
        preferredProcessName={processName}
      />
    </div>,
  );
};

export default MonitorViewWidget;
