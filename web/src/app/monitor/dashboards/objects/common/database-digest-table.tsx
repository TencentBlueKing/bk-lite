'use client';

import React from 'react';
import KeywordSearch from '@/components/keyword-search';
import { mergeChartSeries } from '../../shared/utils/chart-data';
import type { EntityTableRow } from '../host/entity-series';
import type { LayeredColumn } from '../host/layered/entity-table';
import TableCsvExportButton from '../host/layered/table-csv-export';
import { GrayTabEmptyState, ProDashLoading, ThinTimeSeries, proChromeClass } from '../host/layered/pro-chrome';
import host from '../host/layered/layered.module.scss';

export type ColumnSort = { key: string; order: 'ascend' | 'descend' } | null;

export const compareNumber = (left: number | null | undefined, right: number | null | undefined) => {
  const a = left == null || !Number.isFinite(left) ? Number.NEGATIVE_INFINITY : left;
  const b = right == null || !Number.isFinite(right) ? Number.NEGATIVE_INFINITY : right;
  return a - b;
};

export const sortDigestRows = <T,>(
  rows: readonly T[],
  sort: ColumnSort,
  read: (row: T, key: string) => number | string | null | undefined
): T[] => {
  if (!sort) return [...rows];
  const factor = sort.order === 'ascend' ? 1 : -1;
  return [...rows].sort((left, right) => {
    const a = read(left, sort.key);
    const b = read(right, sort.key);
    if (typeof a === 'string' || typeof b === 'string') {
      return factor * String(a ?? '').localeCompare(String(b ?? ''));
    }
    return factor * compareNumber(typeof a === 'number' ? a : null, typeof b === 'number' ? b : null);
  });
};

export const readColumnSort = (
  sorter: { columnKey?: React.Key; order?: 'ascend' | 'descend' | null }
    | readonly { columnKey?: React.Key; order?: 'ascend' | 'descend' | null }[]
): ColumnSort => {
  const current = Array.isArray(sorter) ? sorter[0] : sorter;
  if (!current?.order || current.columnKey == null) return null;
  return { key: String(current.columnKey), order: current.order };
};

export const sameSort = (current: ColumnSort, next: ColumnSort): ColumnSort => (
  current?.key === next?.key && current?.order === next?.order ? current : next
);

export const columnSortOrder = (key: string, sort: ColumnSort) => (
  sort?.key === key ? sort.order : null
);

export const matchesQuery = (value: string, query: string) => (
  !query || value.toLowerCase().includes(query)
);

export const csvHost = (instanceName: string, fallback: string) => instanceName.trim() || fallback;

export function DigestSearch({ value, onChange, placeholder }: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}) {
  return (
    <KeywordSearch
      live
      allowClear
      size="small"
      value={value}
      placeholder={placeholder}
      aria-label={placeholder}
      onChange={(event) => onChange(event.target.value)}
      onSearch={onChange}
      className="w-60 max-w-full"
    />
  );
}

export function DigestToolbar({ query, onQueryChange, placeholder, hostName, slug, columns, rows }: {
  query: string;
  onQueryChange: (value: string) => void;
  placeholder: string;
  hostName: string;
  slug: string;
  columns: LayeredColumn[];
  rows: EntityTableRow[];
}) {
  return (
    <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
      <DigestSearch value={query} onChange={onQueryChange} placeholder={placeholder} />
      <div className="ml-auto">
        <TableCsvExportButton host={hostName} slug={slug} columns={columns} rows={rows} />
      </div>
    </div>
  );
}

export function DigestTabFill({ loading, title, hint, actionLabel, onAction, loadingAttribute }: {
  loading: boolean;
  title: string;
  hint?: string;
  actionLabel?: string;
  onAction?: () => void;
  loadingAttribute: 'data-digest-state' | 'data-postgres-digest';
}) {
  if (loading) {
    return (
      <div
        className={`${proChromeClass.kpiCard} ${proChromeClass.kpiCardLoading}`}
        {...{ [loadingAttribute]: 'loading' }}
      >
        <ProDashLoading />
      </div>
    );
  }
  return <GrayTabEmptyState title={title} hint={hint} actionLabel={actionLabel} onAction={onAction} />;
}

export function DigestTrend({ title, unit, points, legendLabel, color, loading, emptyText }: {
  title: string;
  unit: 'ms' | 'counts';
  points?: Array<{ time: number; value: number }>;
  legendLabel: string;
  color: string;
  loading?: boolean;
  emptyText: string;
}) {
  const data = mergeChartSeries([{
    key: 'value',
    label: legendLabel,
    data: (points || [])
      .filter((point) => Number.isFinite(point.time) && Number.isFinite(point.value))
      .map((point) => ({ time: point.time, value1: point.value }))
  }]);
  return (
    <div className={host.diskMountChart}>
      <ThinTimeSeries
        title={title}
        unit={unit}
        loading={loading}
        data={data}
        legends={[{ label: legendLabel, color }]}
        emptyText={emptyText}
      />
    </div>
  );
}
