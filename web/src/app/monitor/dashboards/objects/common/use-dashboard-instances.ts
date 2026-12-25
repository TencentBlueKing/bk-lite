'use client';

import { useEffect, useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import type { InstanceItem } from '@/app/monitor/types/search';
import {
  buildInstanceDisplayName,
  buildInstanceSearchTokens,
  encodeInstanceIdValuesParam,
  fetchDashboardInstancePages,
  resolveDashboardInstanceIdValues,
  type DashboardInstanceOption
} from '../../shared/utils';

export type DashboardInstanceRow = Partial<InstanceItem> & {
  [key: string]: unknown;
  summary_facts?: Record<string, unknown> | null;
};

type Option<T> = DashboardInstanceOption & { searchTokens: string[] } & Partial<T>;

function buildOptions<T extends object>(
  rows: unknown[],
  readFacts?: (row: DashboardInstanceRow) => T
) {
  const options = new Map<string, Option<T>>();
  for (const row of rows) {
    const item = row as DashboardInstanceRow;
    const value = String(item.instance_id || '');
    if (!value || options.has(value)) continue;

    const label = buildInstanceDisplayName(item);
    options.set(value, {
      value,
      label,
      instanceIdValues: resolveDashboardInstanceIdValues(item),
      searchTokens: buildInstanceSearchTokens(item, label),
      interval: Number(item.interval) || undefined,
      ...readFacts?.(item)
    });
  }
  return Array.from(options.values());
}

export function useDashboardInstances<T extends object>(
  monitorObjectId: string,
  getInstanceList: Parameters<typeof fetchDashboardInstancePages>[0],
  readFacts?: (row: DashboardInstanceRow) => T
) {
  const [instanceOptions, setOptions] = useState<Option<T>[]>([]);
  const [instanceLoading, setLoading] = useState(false);
  const [instanceListSettled, setSettled] = useState(false);
  // API 客户端的引用会更新，实例列表只随监控对象切换。
  const list = useRef(getInstanceList);
  useEffect(() => {
    list.current = getInstanceList;
  }, [getInstanceList]);

  useCurrentEffect(({ isCurrent }) => {
    if (!monitorObjectId) {
      setOptions([]);
      setSettled(true);
      return;
    }

    const load = async () => {
      setSettled(false);
      setLoading(true);
      try {
        const data = await fetchDashboardInstancePages(list.current, monitorObjectId);
        if (isCurrent()) setOptions(buildOptions(data.results, readFacts));
      } catch {
        if (isCurrent()) setOptions([]);
      } finally {
        if (isCurrent()) {
          setLoading(false);
          setSettled(true);
        }
      }
    };
    load();
  }, [monitorObjectId, readFacts]);

  return { instanceOptions, instanceLoading, instanceListSettled };
}

export function dashboardInstanceHref(
  routeKey: string,
  query: string,
  options: DashboardInstanceOption[],
  value: string,
  fallbackName = value
) {
  const target = options.find((item) => item.value === value);
  const params = new URLSearchParams(query);
  params.set('instance_id', value);
  params.set('instance_name', target?.label || fallbackName);
  params.set('instance_id_values', encodeInstanceIdValuesParam(
    target?.instanceIdValues?.length
      ? target.instanceIdValues
      : resolveDashboardInstanceIdValues({ instance_id: value })
  ));
  return `/monitor/view/dashboard/${routeKey}?${params.toString()}`;
}
