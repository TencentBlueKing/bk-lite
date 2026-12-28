import type React from 'react';
import type { TimeValuesProps } from '@/app/monitor/types';
import type useViewApi from '@/app/monitor/api/view';
import type { BaseMetricConfig } from '../types';
import { buildSearchParams } from './search-params';
import { toMetricSeries } from './metric-series';

export const METRIC_QUERY_CONCURRENCY = 4;

interface DashboardQueryContext {
  getInstanceQuery: ReturnType<typeof useViewApi>['getInstanceQuery'];
  idValues: string[];
  instanceIdKeys: string[];
  currentInstanceInterval: unknown;
  monitorObjectId: React.Key;
  instanceId: React.Key;
  resolvedInstanceName: string;
}

type CollectionStatusQuery = Pick<BaseMetricConfig, 'name' | 'description' | 'query'>;

export function collectionStatusConfig({ name, description, query }: CollectionStatusQuery) {
  return { name, display_name: '采集状态', description, unit: 'counts' as const, query, color: '#27c274' };
}

export const createDashboardQueries = ({
  getInstanceQuery,
  idValues,
  instanceIdKeys,
  currentInstanceInterval,
  monitorObjectId,
  instanceId,
  resolvedInstanceName
}: DashboardQueryContext) => {
  const params = (metric: BaseMetricConfig, timeValues: TimeValuesProps) =>
    buildSearchParams(
      metric.query, metric.unit, idValues, instanceIdKeys, timeValues, undefined, false,
      currentInstanceInterval, { monitorObjectId, instanceId }
    );
  const toSeries = <T extends BaseMetricConfig>(metric: T, result: unknown) =>
    toMetricSeries(metric, result, instanceId, resolvedInstanceName, idValues, instanceIdKeys);

  // 分类页需在响应转换前检查取消和请求版本，普通看板直接取完整序列。
  return {
    params,
    toSeries,
    loadMetric: <T extends BaseMetricConfig>(metric: T, timeValues: TimeValuesProps) =>
      getInstanceQuery(params(metric, timeValues))
        .then((result) => [metric.name, toSeries(metric, result)] as const)
        .catch(() => [metric.name, { ...metric, viewData: [], loadState: 'error' as const }] as const),
    loadStatus: (status: CollectionStatusQuery, timeValues: TimeValuesProps) => {
      const metric = collectionStatusConfig(status);
      return getInstanceQuery(params(metric, timeValues))
        .then((result) => toSeries(metric, result))
        .catch(() => ({ ...metric, viewData: [], loadState: 'error' as const }));
    }
  };
};
