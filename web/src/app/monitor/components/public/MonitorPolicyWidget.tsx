'use client';

import React, { useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import useMonitorApi from '@/app/monitor/api';
import MonitorPolicy from '@/app/monitor/(pages)/view/monitorPolicy';
import { resolveMonitorPublicContext } from './resolveMonitorPublicContext';
import type { MonitorPublicContext } from './resolveMonitorPublicContext';
import { usePublicWidgetState } from '@/components/public-widget-state';

export interface MonitorPolicyWidgetProps {
  monitorId: string;
}

const MonitorPolicyWidget = ({ monitorId }: MonitorPolicyWidgetProps) => {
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
  }, [monitorId, reloadKey, t]);

  if (loading || error || !context) {
    return widget.renderStatus();
  }
  if (!context.form.instance_id) {
    return (
      <div className="flex min-h-[280px] items-center justify-center">
        <CompactEmptyState description={t('common.noData')} />
      </div>
    );
  }

  return (
    <div className="h-full min-h-[280px] min-w-0">
      <MonitorPolicy
        monitorObject={context.monitorObject}
        monitorName={context.monitorName}
        plugins={context.plugins}
        form={context.form}
        objects={context.objects}
        readOnly
        fillContainer
      />
    </div>
  );
};

export default MonitorPolicyWidget;
