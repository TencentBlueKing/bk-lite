'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import useMonitorApi from '@/app/monitor/api';
import MonitorAlarm from '@/app/monitor/(pages)/view/monitorAlarm';
import { buildEmbeddedAlarmHref } from '@/app/monitor/utils/embeddedObjectLink';
import { resolveMonitorPublicContext } from './resolveMonitorPublicContext';
import type { MonitorPublicContext } from './resolveMonitorPublicContext';
import type { MetricItem } from '@/app/monitor/types';
import { publicWidgetFailure } from './publicWidgetError';
import type { PublicWidgetFailure } from './publicWidgetError';
import { useEmbeddedOpenAction } from './useEmbeddedOpenLink';

export interface AlertListWidgetProps {
  monitorId: string;
  /** 列出这台主机上全部可见进程的告警，不再按单个实例查询。 */
  processHostId?: string;
  onHeaderAction?: (action: React.ReactNode) => void;
  hideOpenLink?: boolean;
}

const AlertListWidget = ({
  monitorId,
  processHostId,
  onHeaderAction,
  hideOpenLink,
}: AlertListWidgetProps) => {
  const { t } = useTranslation();
  const {
    lookupInstance,
    getEffectivePlugins,
    getMonitorMetrics,
  } = useMonitorApi();
  const apisRef = useRef({
    lookupInstance,
    getEffectivePlugins,
    getMonitorMetrics,
  });
  apisRef.current = {
    lookupInstance,
    getEffectivePlugins,
    getMonitorMetrics,
  };
  const [context, setContext] = useState<MonitorPublicContext | null>(null);
  const [metrics, setMetrics] = useState<MetricItem[]>([]);
  const [failure, setFailure] = useState<PublicWidgetFailure | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  const hostProcessScope = String(processHostId || '').trim();

  useEffect(() => {
    if (hostProcessScope) {
      setLoading(false);
      setFailure(null);
      setContext(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setFailure(null);
    setContext(null);
    const { getMonitorMetrics: fetchMetrics } = apisRef.current;
    resolveMonitorPublicContext(monitorId, apisRef.current, {
      refresh: reloadKey > 0,
    })
      .then(async (next) => {
        const metricPage = await fetchMetrics({
          monitor_object_id: next.monitorObject,
          page_size: 1000,
        });
        if (cancelled) return;
        setContext(next);
        setMetrics(metricPage.items || []);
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
  }, [hostProcessScope, monitorId, reloadKey]);

  const objectId = context ? String(context.monitorObject ?? '').trim() : '';
  const openHref = hostProcessScope || hideOpenLink
    ? ''
    : buildEmbeddedAlarmHref(monitorId, objectId || undefined);
  const openLink = useEmbeddedOpenAction({
    href: openHref,
    label: t('monitor.views.openInAlerts'),
    hide: hideOpenLink || Boolean(hostProcessScope),
    onHeaderAction,
  });
  const frame = (body: React.ReactNode) => (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      {openLink}
      {body}
    </div>
  );

  if (hostProcessScope) {
    return frame(
      <div className="h-full min-h-[280px] min-w-0 flex-1">
        <MonitorAlarm
          monitorObject=""
          monitorName=""
          plugins={[]}
          metrics={[]}
          objects={[]}
          readOnly
          fillContainer
          processHostId={hostProcessScope}
        />
      </div>,
    );
  }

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

  return frame(
    <div className="h-full min-h-[280px] min-w-0 flex-1">
      <MonitorAlarm
        monitorObject={context.monitorObject}
        monitorName={context.monitorName}
        plugins={context.plugins}
        form={context.form}
        metrics={metrics}
        objects={context.objects}
        readOnly
        fillContainer
      />
    </div>,
  );
};

export default AlertListWidget;
