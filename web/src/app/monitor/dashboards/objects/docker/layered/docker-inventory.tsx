'use client';

import { useEffect, useMemo, useState } from 'react';
import { Input } from 'antd';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import type { EntityTableRow } from '../../host/entity-series';
import LayeredEntityTable, { type LayeredColumn } from '../../host/layered/entity-table';
import TableCsvExportButton from '../../host/layered/table-csv-export';
import {
  byteScale,
  cpuPercentNumber,
  readingClock,
  integerText,
  percentNumber,
  type InventoryRow
} from './view';

const { Search } = Input;

const cell = (value: number | null, text: string) => (value == null ? '—' : text);

const column = (
  key: string,
  title: string,
  align: 'left' | 'right',
  options: { defaultSort?: boolean } = {}
): LayeredColumn => ({
  key,
  title,
  align,
  minWidth: align === 'left' ? 200 : 96,
  ellipsis: align === 'left',
  defaultSortOrder: options.defaultSort ? 'descend' : undefined,
  sorter: key === 'name'
    ? (left, right) => (left.labels.name || '').localeCompare(right.labels.name || '', 'zh')
    : (left, right) => (
      (left.values[key] ?? Number.NEGATIVE_INFINITY) - (right.values[key] ?? Number.NEGATIVE_INFINITY)
    ),
  render: (row) => {
    if (row.key === '__stopped__' && key !== 'name') return '';
    return (
      <span className={align === 'right' ? 'tabular-nums' : undefined}>{row.labels[key] || '—'}</span>
    );
  },
  csvValue: (row) => (row.key === '__stopped__' && key !== 'name' ? '' : (row.labels[key] || ''))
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
  const needle = query.trim().toLowerCase();
  const filtered = rows.filter((row) => !needle || row.name.toLowerCase().includes(needle));
  const mem = byteScale(Math.max(0, ...rows.map((row) => row.memBytes ?? 0)), false);
  const rx = byteScale(Math.max(0, ...rows.map((row) => row.netRx ?? 0)), true);
  const tx = byteScale(Math.max(0, ...rows.map((row) => row.netTx ?? 0)), true);
  const read = byteScale(Math.max(0, ...rows.map((row) => row.diskRead ?? 0)), true);
  const write = byteScale(Math.max(0, ...rows.map((row) => row.diskWrite ?? 0)), true);
  const tableRows: EntityTableRow[] = filtered.map((row) => ({
    key: row.name,
    labels: {
      name: row.name,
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
  const columns = useMemo(() => [
    column('name', '容器', 'left'),
    column('cpu', 'CPU (%)', 'right', { defaultSort: true }),
    column('memPercent', '内存使用率 (%)', 'right'),
    column('memBytes', `内存使用量 (${mem.unit})`, 'right'),
    column('netRx', `网络收 (${rx.unit})`, 'right'),
    column('netTx', `网络发 (${tx.unit})`, 'right'),
    column('diskRead', `磁盘读 (${read.unit})`, 'right'),
    column('diskWrite', `磁盘写 (${write.unit})`, 'right'),
    column('restarts', '重启次数', 'right')
  ], [mem.unit, read.unit, rx.unit, tx.unit, write.unit]);
  const summary = !needle && stoppedCount != null && stoppedCount > 0
    ? {
      key: '__stopped__',
      labels: { name: `另有 ${integerText(stoppedCount)} 个已停止的容器，停止后不再上报资源数据` },
      values: {},
      series: {}
    } satisfies EntityTableRow
    : undefined;
  const empty = needle ? '没有匹配的容器' : emptyText;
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
        emptyText={(
          <div
            className="flex min-h-[160px] w-full items-center justify-center text-center"
            data-docker-inventory-empty=""
            data-docker-inventory-align="center"
          >
            {empty}
          </div>
        )}
        summaryRow={summary}
        summaryFullWidth
        toolbar={(
          <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
            <Search
              allowClear
              size="small"
              enterButton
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
      {filtered.some((row) => row.stale && row.sourceSec != null) ? (
        <span className="sr-only">
          {filtered.filter((row) => row.sourceSec != null).map((row) => `最近读数 ${readingClock(row.sourceSec ?? 0, clockNowSec, convertToLocalizedTime)}`).join(' ')}
        </span>
      ) : null}
    </div>
  );
}
