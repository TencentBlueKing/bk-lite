'use client';

import { useEffect, useMemo, useState } from 'react';
import KeywordSearch from '@/components/keyword-search';
import type { TableProps } from 'antd/es/table';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useTranslation } from '@/utils/i18n';
import { StatusToneBadge, type StatusTone } from '@/app/monitor/utils/statusTone';
import type { EntityTableRow } from '../../host/entity-series';
import LayeredEntityTable, { type LayeredColumn } from '../../host/layered/entity-table';
import TableCsvExportButton from '../../host/layered/table-csv-export';
import { DOCKER_COPY } from './copy';
import {
  DOCKER_CONTAINER_STATUSES,
  byteScale,
  compareInventoryRows,
  containerStatusLabel,
  cpuPercentNumber,
  readingClock,
  integerText,
  percentNumber,
  type InventoryRow
} from './view';


const cell = (value: number | null, text: string) => (value == null ? '—' : text);

const statusTone = (status: string): StatusTone => {
  if (status === 'running') return 'success';
  if (status === 'paused' || status === 'restarting') return 'warning';
  if (status === 'dead') return 'fail';
  return 'neutral';
};

const NUMERIC_KEYS = new Set([
  'cpu',
  'memPercent',
  'memBytes',
  'netRx',
  'netTx',
  'diskRead',
  'diskWrite',
  'restarts'
]);

type ColumnSort = { key: string; order: 'ascend' | 'descend' } | null;

const readSort = (sorter: Parameters<NonNullable<TableProps<EntityTableRow>['onChange']>>[2]): ColumnSort => {
  const current = Array.isArray(sorter) ? sorter[0] : sorter;
  if (!current?.order || current.columnKey == null) return null;
  return { key: String(current.columnKey), order: current.order };
};

const numberOf = (row: InventoryRow, key: string): number | null => {
  const value = row[key as keyof InventoryRow];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
};

const compareNullsLast = (left: number | null, right: number | null, order: 'ascend' | 'descend') => {
  if (left == null || right == null) {
    if (left == null && right == null) return 0;
    return left == null ? 1 : -1;
  }
  return order === 'ascend' ? left - right : right - left;
};

const column = (
  key: string,
  title: string,
  align: 'left' | 'right',
  sort: ColumnSort
): LayeredColumn => ({
  key,
  title,
  align,
  minWidth: align === 'left' ? 200 : 96,
  ellipsis: align === 'left',
  sortOrder: sort?.key === key ? sort.order : null,
  sorter: () => 0,
  render: (row) => (
    <span className={align === 'right' ? 'tabular-nums' : undefined}>{row.labels[key] || '—'}</span>
  ),
  csvValue: (row) => row.labels[key] || ''
});

export function DockerInventory({
  rows,
  stoppedCount,
  loading = false,
  emptyText = '暂无数据',
  fitViewport = false
}: {
  rows: readonly InventoryRow[];
  stoppedCount: number | null;
  loading?: boolean;
  emptyText?: string;
  fitViewport?: boolean;
}) {
  const { t } = useTranslation();
  const [viewportBody, setViewportBody] = useState(360);
  useEffect(() => {
    if (!fitViewport) return undefined;
    const fit = () => setViewportBody(Math.max(240, Math.round(window.innerHeight - 280)));
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, [fitViewport]);
  const { convertToLocalizedTime } = useLocalizedTime();
  const clockNowSec = Date.now() / 1000;
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string[] | null>(null);
  const [sort, setSort] = useState<ColumnSort>(null);
  const needle = query.trim().toLowerCase();
  const present = new Set(rows.map((row) => row.status));
  const knownStatus = new Set<string>(DOCKER_CONTAINER_STATUSES);
  const statusFilters = [
    ...DOCKER_CONTAINER_STATUSES
      .filter((status) => present.has(status))
      .map((status) => ({ text: containerStatusLabel(status), value: status })),
    ...[...present]
      .filter((status) => !knownStatus.has(status))
      .map((status) => ({ text: containerStatusLabel(status), value: status }))
  ];
  const allowed = statusFilter == null ? null : new Set(statusFilter);
  const filtered = rows.filter((row) => (
    (!needle || row.name.toLowerCase().includes(needle))
    && (allowed == null || allowed.has(row.status))
  ));
  const ordered = [...filtered].sort((left, right) => {
    if (sort?.key === 'name') {
      const delta = left.name.localeCompare(right.name, 'zh');
      return sort.order === 'ascend' ? delta : -delta;
    }
    if (!sort || !NUMERIC_KEYS.has(sort.key)) return compareInventoryRows(left, right);
    return compareNullsLast(numberOf(left, sort.key), numberOf(right, sort.key), sort.order);
  });
  const mem = byteScale(Math.max(0, ...rows.map((row) => row.memBytes ?? 0)), false);
  const rx = byteScale(Math.max(0, ...rows.map((row) => row.netRx ?? 0)), true);
  const tx = byteScale(Math.max(0, ...rows.map((row) => row.netTx ?? 0)), true);
  const read = byteScale(Math.max(0, ...rows.map((row) => row.diskRead ?? 0)), true);
  const write = byteScale(Math.max(0, ...rows.map((row) => row.diskWrite ?? 0)), true);
  const tableRows: EntityTableRow[] = ordered.map((row) => ({
    key: row.name,
    labels: {
      name: row.name,
      status: containerStatusLabel(row.status),
      cpu: cell(row.cpu, cpuPercentNumber(row.cpu ?? 0)),
      memPercent: cell(row.memPercent, percentNumber(row.memPercent ?? 0)),
      memBytes: cell(row.memBytes, mem.format(row.memBytes ?? 0)),
      netRx: cell(row.netRx, rx.format(row.netRx ?? 0)),
      netTx: cell(row.netTx, tx.format(row.netTx ?? 0)),
      diskRead: cell(row.diskRead, read.format(row.diskRead ?? 0)),
      diskWrite: cell(row.diskWrite, write.format(row.diskWrite ?? 0)),
      restarts: cell(row.restarts, integerText(row.restarts ?? 0))
    },
    values: {
      name: null,
      status: null,
      cpu: row.cpu,
      memPercent: row.memPercent,
      memBytes: row.memBytes,
      netRx: row.netRx,
      netTx: row.netTx,
      diskRead: row.diskRead,
      diskWrite: row.diskWrite,
      restarts: row.restarts
    },
    series: {}
  }));
  const columns = useMemo(() => {
    const statusColumn: LayeredColumn = {
      key: 'status',
      title: '状态',
      minWidth: 96,
      align: 'left',
      filters: statusFilters,
      filterMultiple: true,
      filteredValue: statusFilter ?? statusFilters.map((item) => item.value),
      render: (row) => {
        const status = rows.find((item) => item.name === row.key)?.status ?? '';
        return (
          <span data-docker-status={status}>
            <StatusToneBadge tone={statusTone(status)} label={row.labels.status || '—'} />
          </span>
        );
      },
      csvValue: (row) => row.labels.status || ''
    };
    return [
      column('name', '容器', 'left', sort),
      statusColumn,
      column('cpu', 'CPU (%)', 'right', sort),
      column('memPercent', '内存使用率 (%)', 'right', sort),
      column('memBytes', `内存使用量 (${mem.unit})`, 'right', sort),
      column('netRx', `网络收 (${rx.unit})`, 'right', sort),
      column('netTx', `网络发 (${tx.unit})`, 'right', sort),
      column('diskRead', `磁盘读 (${read.unit})`, 'right', sort),
      column('diskWrite', `磁盘写 (${write.unit})`, 'right', sort),
      column('restarts', '重启次数', 'right', sort)
    ];
  }, [mem.unit, read.unit, rx.unit, sort, statusFilter, statusFilters, tx.unit, write.unit, rows]);
  const listedNonRunning = rows.filter((row) => row.status !== 'running').length;
  const unreportedStopped = stoppedCount != null ? Math.max(0, stoppedCount - listedNonRunning) : 0;
  const [noteId, noteFallback] = DOCKER_COPY.unreportedStopped;
  const note = t(noteId, noteFallback, { count: unreportedStopped });
  const narrowed = statusFilter != null && statusFilter.length !== statusFilters.length;
  const empty = needle || narrowed ? '没有匹配的容器' : emptyText;
  return (
    <div
      className={`${fitViewport ? 'min-h-[360px]' : 'h-[360px]'} [&_.ant-table-thead_th]:!whitespace-nowrap`}
      style={fitViewport ? { height: viewportBody + 140 } : undefined}
      data-docker-inventory=""
      data-docker-inventory-fit={fitViewport ? 'viewport' : 'fixed'}
      data-docker-table="容器清单"
    >
      <LayeredEntityTable
        rows={tableRows}
        columns={columns}
        loading={loading}
        scrollY={fitViewport ? viewportBody : 220}
        selectedKey=""
        onSelect={() => undefined}
        onChange={(_pagination, filters, sorter) => {
          setSort(readSort(sorter));
          const picked = filters?.status;
          setStatusFilter(Array.isArray(picked) ? picked.map(String) : null);
        }}
        emptyText={(
          <div
            className="flex min-h-[160px] w-full items-center justify-center text-center"
            data-docker-inventory-empty=""
            data-docker-inventory-align="center"
          >
            {empty}
          </div>
        )}
        toolbar={(
          <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
            <KeywordSearch
              live
              allowClear
              size="small"
              value={query}
              placeholder="搜索容器"
              aria-label="搜索容器"
              onChange={(event) => setQuery(event.target.value)}
              onSearch={setQuery}
              className="w-60 max-w-full"
              data-docker-table-search=""
            />
            <div className="ml-auto">
              <TableCsvExportButton host="docker" slug="containers" columns={columns} rows={tableRows} />
            </div>
          </div>
        )}
      />
      {!needle && unreportedStopped > 0 ? (
        <p className="mt-2 text-[12px] text-[var(--color-text-3)]" data-docker-unreported-stopped="">
          {note}
        </p>
      ) : null}
      {filtered.some((row) => row.stale && row.sourceSec != null) ? (
        <span className="sr-only">
          {filtered.filter((row) => row.sourceSec != null).map((row) => `最近读数 ${readingClock(row.sourceSec ?? 0, clockNowSec, convertToLocalizedTime)}`).join(' ')}
        </span>
      ) : null}
    </div>
  );
}
