'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Button, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import useMonitorApi from '@/app/monitor/api';
import MonitorPolicy from '@/app/monitor/(pages)/view/monitorPolicy';
import { resolveMonitorPublicContext } from './resolveMonitorPublicContext';
import type { MonitorPublicContext } from './resolveMonitorPublicContext';
import { publicWidgetFailure } from './publicWidgetError';
import type { PublicWidgetFailure } from './publicWidgetError';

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
  }, [monitorId, reloadKey, t]);

  if (loading) {
    return (
      <div className="flex min-h-[280px] items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (failure || !context) {
    return (
      <div className="flex min-h-[280px] flex-col items-center justify-center gap-3">
        <CompactEmptyState description={failure?.message || t('common.loadFailed')} />
        {failure == null || failure.retryable ? (
          <Button onClick={() => setReloadKey((current) => current + 1)}>
            {t('common.retry')}
          </Button>
        ) : null}
      </div>
    );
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
