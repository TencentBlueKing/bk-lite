'use client';

import type { ReactNode } from 'react';
import KeywordSearch from '@/components/keyword-search';
import type { TableProps } from 'antd/es/table';
import type { EntityTableRow } from '../../host/entity-series';
import LayeredEntityTable, { type LayeredColumn } from '../../host/layered/entity-table';
import TableCsvExportButton from '../../host/layered/table-csv-export';


export interface NginxColumnSort {
  key: string;
  order: 'ascend' | 'descend';
}

interface Sorter {
  columnKey?: React.Key;
  order?: 'ascend' | 'descend' | null;
}

/** 表头点击交给调用方排序。比较函数恒等，避免合计行和分组行被打散。 */
export const readNginxColumnSort = (
  sorter: Sorter | readonly Sorter[]
): NginxColumnSort | null => {
  const current = Array.isArray(sorter) ? sorter[0] : sorter;
  if (!current?.order || current.columnKey == null) return null;
  return { key: String(current.columnKey), order: current.order };
};

const asNumber = (value: number | string | null | undefined) => (
  typeof value === 'number' && Number.isFinite(value) ? value : null
);

/** 表头按字宽留出最小列宽，窄容器改横向滚动，不把表头裁成省略号。 */
export const nginxHeaderMinWidth = (title: string) => {
  let width = 48;
  for (const char of title) {
    width += char.charCodeAt(0) > 255 ? 14 : 8;
  }
  return width;
};

/** 缺数当最小，降序时沉底。相等保持原顺序。 */
export const sortNginxRows = <T,>(
  rows: readonly T[],
  sort: NginxColumnSort | null,
  read: (row: T) => number | string | null | undefined
): T[] => {
  if (!sort) return [...rows];
  const factor = sort.order === 'ascend' ? 1 : -1;
  return [...rows].sort((left, right) => {
    const a = read(left);
    const b = read(right);
    if (typeof a === 'string' || typeof b === 'string') {
      return factor * String(a ?? '').localeCompare(String(b ?? ''), 'zh');
    }
    const leftNumber = asNumber(a);
    const rightNumber = asNumber(b);
    const leftRank = leftNumber == null ? Number.NEGATIVE_INFINITY : leftNumber;
    const rightRank = rightNumber == null ? Number.NEGATIVE_INFINITY : rightNumber;
    return factor * (leftRank - rightRank);
  });
};

export const nginxTableRow = (
  key: string,
  labels: Record<string, string>,
  values: Record<string, number | null> = {}
): EntityTableRow => ({ key, labels, values, series: {} });

/** 合计行 key 避开真实站点名，例如名为 total 的 zone。 */
export const NGINX_SITE_TOTAL_KEY = '__total__';

const emphasized = (key: string) => key === NGINX_SITE_TOTAL_KEY || key.startsWith('group:');

export const nginxTableColumn = ({
  key,
  title,
  align,
  sort,
  minWidth,
  render
}: {
  key: string;
  title: string;
  align: 'left' | 'right';
  sort: NginxColumnSort | null;
  minWidth?: number;
  render?: (row: EntityTableRow) => ReactNode;
}): LayeredColumn => ({
  key,
  title,
  align,
  minWidth: Math.max(minWidth ?? 0, nginxHeaderMinWidth(title)),
  ellipsis: align === 'left',
  sortOrder: sort?.key === key ? sort.order : null,
  sorter: () => 0,
  render: render ?? ((row) => {
    const text = row.labels[key] ?? '';
    if (!text && emphasized(row.key)) return '';
    return (
      <span className={align === 'right' ? 'tabular-nums' : undefined}>
        <span className={emphasized(row.key) ? 'font-semibold' : undefined}>{text || '--'}</span>
      </span>
    );
  }),
  csvValue: (row) => {
    const text = row.labels[key] ?? '';
    if (!text && emphasized(row.key)) return '';
    return text || '--';
  }
});

export function NginxMetricTable({
  name,
  searchPlaceholder,
  query,
  onQuery,
  columns,
  rows,
  loading = false,
  empty,
  extra,
  exportSlug,
  onSort,
  summaryRow
}: {
  name: string;
  searchPlaceholder: string;
  query: string;
  onQuery: (value: string) => void;
  columns: LayeredColumn[];
  rows: EntityTableRow[];
  loading?: boolean;
  empty?: ReactNode;
  extra?: ReactNode;
  exportSlug: string;
  onSort: TableProps<EntityTableRow>['onChange'];
  summaryRow?: EntityTableRow;
}) {
  return (
    <div
      className="[&_.ant-table-thead_th]:!whitespace-nowrap [&_tr.nginx-total-row>td]:!border-t [&_tr.nginx-total-row>td]:!border-t-[var(--color-border)] [&_tr.nginx-total-row>td]:!bg-[var(--color-fill-2)] [&_tr.nginx-total-row>td]:!font-semibold [&_tr.nginx-group-row]:!cursor-default [&_tr.nginx-group-row>td]:!bg-[var(--color-fill-2)]"
      data-nginx-table={name}
      data-nginx-header="nowrap"
      data-export-slug={exportSlug}
    >
      <LayeredEntityTable
        rows={rows}
        columns={columns}
        loading={loading}
        scrollY={280}
        selectedKey=""
        onSelect={() => undefined}
        onChange={onSort}
        emptyText={empty}
        summaryRow={summaryRow}
        rowMark={(row) => (
          row.key === NGINX_SITE_TOTAL_KEY ? 'nginx-total-row' : row.key.startsWith('group:') ? 'nginx-group-row' : ''
        )}
        toolbar={(
          <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
            <KeywordSearch
              live
              allowClear
              size="small"
              value={query}
              placeholder={searchPlaceholder}
              aria-label={searchPlaceholder}
              onChange={(event) => onQuery(event.target.value)}
              onSearch={onQuery}
              className="w-60 max-w-full"
              data-nginx-table-search=""
            />
            {extra}
            <div className="ml-auto">
              <TableCsvExportButton
                host="nginx"
                slug={exportSlug}
                columns={columns}
                rows={summaryRow ? [...rows, summaryRow] : rows}
              />
            </div>
          </div>
        )}
      />
    </div>
  );
}
