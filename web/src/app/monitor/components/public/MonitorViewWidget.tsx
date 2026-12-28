'use client';

import React, { useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import useMonitorApi from '@/app/monitor/api';
import MonitorView from '@/app/monitor/(pages)/view/monitorView';
import { buildMonitorHrefFromContext } from '@/app/module-link/monitorLinks';
import { resolveMonitorPublicContext } from './resolveMonitorPublicContext';
import type { MonitorPublicContext } from './resolveMonitorPublicContext';
import { usePublicWidgetState } from '@/components/public-widget-state';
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
  const widget = usePublicWidgetState(t, 'monitor.views.publicWidgetNotFound');
  const { loading, error, reloadKey } = widget;

  useCurrentEffect(({ guard }) => {
    widget.begin();
    setContext(null);
    resolveMonitorPublicContext(monitorId, apisRef.current, {
      refresh: reloadKey > 0,
    })
      .then(guard((next) => { setContext(next); }))
      .catch(guard(widget.fail))
      .finally(guard(widget.finish));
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

  if (loading || error || !context) {
    return frame(widget.renderStatus({ size: 'min-h-[280px] flex-1' }));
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
