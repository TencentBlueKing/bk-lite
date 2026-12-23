'use client';

import React, { useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { Button, Spin } from 'antd';
import { useTranslation } from '@/utils/i18n';
import CompactEmptyState from '@/components/compact-empty-state';
import useMonitorApi from '@/app/monitor/api';
import MonitorPolicy from '@/app/monitor/(pages)/view/monitorPolicy';
import { resolveMonitorPublicContext } from './resolveMonitorPublicContext';
import type { MonitorPublicContext } from './resolveMonitorPublicContext';
import { publicWidgetErrorMessage } from './publicWidgetError';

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
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);

  useCurrentEffect(({ guard }) => {
    setLoading(true);
    setError(null);
    setContext(null);
    resolveMonitorPublicContext(monitorId, apisRef.current, {
      refresh: reloadKey > 0,
    })
      .then(guard((next) => { setContext(next); }))
      .catch(guard((requestError) => {
        setError(
          publicWidgetErrorMessage(
            requestError,
            t,
            'monitor.views.publicWidgetNotFound',
          ),
        );
      }))
      .finally(guard(() => { setLoading(false); }));
  }, [monitorId, reloadKey, t]);

  if (loading) {
    return (
      <div className="flex min-h-[280px] items-center justify-center">
        <Spin />
      </div>
    );
  }
  if (error || !context) {
    return (
      <div className="flex min-h-[280px] flex-col items-center justify-center gap-3">
        <CompactEmptyState description={error || t('common.loadFailed')} />
        <Button onClick={() => setReloadKey((current) => current + 1)}>
          {t('common.retry')}
        </Button>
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
