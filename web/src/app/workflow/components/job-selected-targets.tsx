'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';

import useApiClient from '@/utils/request';

import type { NodeTarget, TargetListResponse, TargetSource } from '../lib/types';

const API = '/workflow/api';

export function targetSourceOf(id: string): TargetSource | null {
  if (id.startsWith('manual:')) return 'job_mgmt';
  if (id.startsWith('node:')) return 'node_mgmt';
  return null;
}

export function fallbackTargetLabel(id: string, t: (key: string, defaultMessage?: string, values?: Record<string, unknown>) => string) {
  if (id.startsWith('manual:')) {
    return t('workflowOrchestration.editor.jobTargetFallback', '作业目标 #{id}', { id: id.slice('manual:'.length) });
  }
  if (id.startsWith('node:')) {
    return t('workflowOrchestration.editor.nodeTargetFallback', '节点 #{id}', { id: id.slice('node:'.length) });
  }
  return id;
}

export async function loadTargetPages(
  get: <T>(url: string, config?: { signal?: AbortSignal }) => Promise<T>,
  source: TargetSource,
  signal?: AbortSignal,
) {
  const response = await get<TargetListResponse>(
    `${API}/workflows/targets/?${new URLSearchParams({ source, page: '1', page_size: '100' }).toString()}`,
    signal ? { signal } : undefined,
  );
  return response.items || [];
}

export function useResolvedTargets(ids: string[]) {
  const { get } = useApiClient();
  const [records, setRecords] = useState<Record<string, NodeTarget>>({});
  const [loading, setLoading] = useState(false);
  const idsKey = ids.join('\0');

  const mergeRecords = useCallback((items: NodeTarget[]) => {
    if (!items.length) return;
    setRecords((current) => {
      const next = { ...current };
      let changed = false;
      for (const item of items) {
        if (next[item.id] === item) continue;
        next[item.id] = item;
        changed = true;
      }
      return changed ? next : current;
    });
  }, []);

  useEffect(() => {
    const needed = ids.filter((id) => targetSourceOf(id) && !records[id]);
    if (!needed.length) return undefined;
    const sources = [...new Set(needed.map((id) => targetSourceOf(id)).filter(Boolean))] as TargetSource[];
    const controller = new AbortController();
    setLoading(true);
    void Promise.all(sources.map((source) => loadTargetPages(get, source, controller.signal)))
      .then((pages) => {
        if (controller.signal.aborted) return;
        mergeRecords(pages.flat());
      })
      .catch(() => undefined)
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
    // records intentionally omitted: only refetch for newly missing ids
  }, [get, idsKey, mergeRecords]);

  const items = useMemo(
    () => ids.map((id) => records[id] || null),
    [ids, records],
  );

  return { items, records, loading, mergeRecords };
}
