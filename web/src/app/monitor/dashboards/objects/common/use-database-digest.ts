'use client';

import { useState, type Key } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import useViewApi from '@/app/monitor/api/view';
import type { TimeValuesProps } from '@/app/monitor/types';
import type { BaseMetricConfig, MetricSeriesBase } from '../../shared/types';
import { createDashboardQueries } from '../../shared/utils/dashboard-queries';
import { asRangeQueryResult } from '../../shared/utils/metric-series';

interface DigestQuery {
  monitorObjectId?: Key;
  instanceId: Key;
  instanceName: string;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  reloadKey: number;
  minStepSeconds?: number;
}

export function useDatabaseDigest(
  metrics: readonly (BaseMetricConfig & { range?: boolean })[],
  { monitorObjectId, instanceId, instanceName, idValues, instanceIdKeys, timeValues, reloadKey, minStepSeconds }: DigestQuery
) {
  const { getInstanceQuery, getInstanceInstantQuery } = useViewApi();
  const [series, setSeries] = useState<Record<string, MetricSeriesBase> | null>(null);
  const identity = `${idValues.join('\u0001')}::${instanceIdKeys.join('\u0001')}`;

  useCurrentEffect(({ guard }) => {
    const [valueKey, keyKey = ''] = identity.split('::');
    if (!monitorObjectId || !instanceId || !valueKey) {
      setSeries({});
      return;
    }
    setSeries(null);
    const { params, toSeries } = createDashboardQueries({
      getInstanceQuery,
      idValues: valueKey.split('\u0001'),
      instanceIdKeys: keyKey ? keyKey.split('\u0001') : [],
      currentInstanceInterval: minStepSeconds,
      monitorObjectId: String(monitorObjectId),
      instanceId: String(instanceId),
      resolvedInstanceName: instanceName
    });

    // 语句和等待并行加载。单指标失败时，仍展示其他指标的结果。
    const requests = metrics.map((metric) => {
      const range = metric.range || metric.query.includes('__$window__');
      const query = range ? getInstanceQuery : getInstanceInstantQuery;
      return query(params(metric, timeValues))
        .then((result) => toSeries(metric, range ? result : asRangeQueryResult(result)))
        .catch(() => ({ ...metric, viewData: [], loadState: 'error' as const }));
    });
    Promise.all(requests).then(guard((results) => {
      setSeries(Object.fromEntries(results.map((item) => [item.name, item])));
    }));
  }, [
    metrics, identity, getInstanceInstantQuery, getInstanceQuery, instanceId,
    instanceName, minStepSeconds, monitorObjectId, reloadKey, timeValues
  ]);

  return series;
}
