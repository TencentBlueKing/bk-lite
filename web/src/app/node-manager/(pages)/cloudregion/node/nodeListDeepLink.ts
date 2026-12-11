'use client';

import { useEffect, useRef } from 'react';
import type { SearchFilters } from '@/components/search-combination/types';

export function nodeLocateFilters(nodeIp: string): SearchFilters {
  const ip = nodeIp.trim();
  if (!ip) return {};
  return { ip: [{ lookup_expr: 'icontains', value: ip }] };
}

export function nodeSearchFields<T extends { name: string }>(fields: T[], nodeIp: string): T[] {
  const ip = nodeIp.trim();
  if (!ip) return fields;
  return fields.map((field) => (field.name === 'ip' ? { ...field, value: ip } : field));
}

export function nodeDetailPanel(panel: string | null | undefined): 'log' | 'config' | null {
  if (panel === 'log') return 'log';
  if (panel === 'status') return 'config';
  return null;
}

export function locatedCollectorDetail(panel: 'log' | 'config') {
  if (panel === 'log') {
    return { detailTab: 'log' as const, focusCollectorName: 'Telegraf' };
  }
  return { detailTab: 'config' as const, focusCollectorName: undefined };
}

export function telegrafFocusName(collectors: Array<{ collector_name?: unknown; name?: unknown }>) {
  const match = collectors.find((item) => (
    String(item.collector_name || item.name || '').trim().toLowerCase() === 'telegraf'
  ));
  return String(match?.collector_name || match?.name || 'Telegraf');
}

export function nodeRowForDetail<T extends { id?: unknown }>(rows: T[], nodeId: string): T | null {
  const id = nodeId.trim();
  if (!id) return null;
  return rows.find((row) => String(row.id ?? '') === id) ?? null;
}

export function useNodeListDeepLink<T extends { id?: unknown }>({
  nodeId,
  panel,
  rows,
  openDetail,
}: {
  nodeId: string;
  panel: string | null | undefined;
  rows: T[] | undefined;
  openDetail: (row: T, panel: 'log' | 'config') => void;
}) {
  const openRef = useRef(openDetail);
  openRef.current = openDetail;
  const openedRef = useRef('');

  useEffect(() => {
    const detail = nodeDetailPanel(panel);
    if (!detail || !rows) return;
    const row = nodeRowForDetail(rows, nodeId);
    if (!row) return;
    const key = `${nodeId}:${detail}`;
    if (openedRef.current === key) return;
    openedRef.current = key;
    openRef.current(row, detail);
  }, [nodeId, panel, rows]);
}
