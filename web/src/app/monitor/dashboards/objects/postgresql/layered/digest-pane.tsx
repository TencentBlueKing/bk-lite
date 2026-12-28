'use client';

import { useEffect, useMemo, useState } from 'react';
import type { EntityTableRow } from '../../host/entity-series';
import LayeredEntityTable, { type LayeredColumn } from '../../host/layered/entity-table';
import { ProSection } from '../../host/layered/pro-chrome';
import { HOST_SERIES_COLOR } from '../../host/config';
import { DigestTabFill, DigestToolbar, DigestTrend, compareNumber, csvHost, readColumnSort, sortDigestRows, type ColumnSort } from '../../common/database-digest-table';
import {
  formatAverageLatency,
  formatCount,
  formatTimeShare,
  statementDatabaseFilters,
  statementMatchesDatabases,
  type PostgresStatementRow,
  type PostgresWaitRow
} from './digest';

const statementValue = (row: PostgresStatementRow, key: string) => {
  if (key === 'sql') return row.sql;
  if (key === 'datname') return row.datname;
  if (key === 'timeShare') return row.timeShare;
  if (key === 'calls') return row.calls;
  if (key === 'avgSeconds') return row.avgSeconds;
  return row.rowsReturned;
};

export function StatementPane({
  rows,
  selectedId,
  onSelect,
  loading = false,
  queryFailed = false,
  instanceName,
  onOpenCollection
}: {
  rows: readonly PostgresStatementRow[];
  selectedId: string;
  onSelect: (id: string) => void;
  loading?: boolean;
  queryFailed?: boolean;
  instanceName: string;
  onOpenCollection?: () => void;
}) {
  const [queryText, setQueryText] = useState('');
  const [databases, setDatabases] = useState<string[]>([]);
  const [sort, setSort] = useState<ColumnSort>({ key: 'timeShare', order: 'descend' });
  const query = queryText.trim().toLowerCase();
  const databaseFilters = useMemo(() => statementDatabaseFilters(rows), [rows]);
  const ordered = useMemo(
    () => sortDigestRows(
      rows.filter((row) => (
        statementMatchesDatabases(row.datname, databases)
        && (!query || `${row.sql} ${row.datname}`.toLowerCase().includes(query))
      )),
      sort,
      statementValue
    ),
    [databases, query, rows, sort]
  );
  const selected = ordered.find((row) => row.id === selectedId) || ordered[0];
  useEffect(() => {
    if (!ordered.length) return;
    if (selectedId && ordered.some((row) => row.id === selectedId)) return;
    onSelect(ordered[0].id);
  }, [onSelect, ordered, selectedId]);
  useEffect(() => {
    setDatabases((current) => {
      if (!current.length) return current;
      const allowed = new Set(databaseFilters.map((item) => item.value));
      const next = current.filter((name) => allowed.has(name));
      return next.length === current.length ? current : next;
    });
  }, [databaseFilters]);
  if (!rows.length) {
    return (
      <DigestTabFill
        loadingAttribute="data-postgres-digest"
        loading={loading}
        title={queryFailed ? '暂时无法显示' : '暂无 Top SQL 数据'}
        hint={queryFailed
          ? '当前窗口没有返回可用结果。请稍后重试，无需为此重新开启采集。'
          : '请在采集配置中开启「Top SQL 采集」，并确认目标库已安装 pg_stat_statements，监控账号可以读取它。若已开启，保存配置后请稍候，下一次采集完成即可显示。'}
        actionLabel={queryFailed || !onOpenCollection ? undefined : '去开启 Top SQL 采集'}
        onAction={queryFailed ? undefined : onOpenCollection}
      />
    );
  }
  const columns: LayeredColumn[] = [
    {
      key: 'sql',
      title: '语句',
      render: (entity) => <span className="break-words font-mono text-[12px] whitespace-normal">{entity.labels.sql || '--'}</span>,
      csvValue: (entity) => entity.labels.sql || '--',
      sorter: (left, right) => (left.labels.sql || '').localeCompare(right.labels.sql || ''),
      sortOrder: sort?.key === 'sql' ? sort.order : null
    },
    {
      key: 'datname',
      title: '数据库',
      render: (entity) => entity.labels.datname || '--',
      csvValue: (entity) => entity.labels.datname || '--',
      sorter: (left, right) => (left.labels.datname || '').localeCompare(right.labels.datname || ''),
      sortOrder: sort?.key === 'datname' ? sort.order : null,
      filters: databaseFilters,
      filterMultiple: true,
      filteredValue: databases.length ? databases : null
    },
    {
      key: 'timeShare',
      title: '耗时占比',
      align: 'right',
      render: (entity) => entity.labels.timeShare || '--',
      csvValue: (entity) => entity.labels.timeShare || '--',
      sorter: (left, right) => compareNumber(left.values.timeShare, right.values.timeShare),
      sortOrder: sort?.key === 'timeShare' ? sort.order : null
    },
    {
      key: 'calls',
      title: '执行次数',
      align: 'right',
      width: 132,
      minWidth: 132,
      ellipsis: false,
      render: (entity) => <span className="whitespace-nowrap tabular-nums">{entity.labels.calls || '--'}</span>,
      csvValue: (entity) => entity.labels.calls || '--',
      sorter: (left, right) => compareNumber(left.values.calls, right.values.calls),
      sortOrder: sort?.key === 'calls' ? sort.order : null
    },
    {
      key: 'avgSeconds',
      title: '平均耗时',
      align: 'right',
      render: (entity) => entity.labels.avgSeconds || '--',
      csvValue: (entity) => entity.labels.avgSeconds || '--',
      sorter: (left, right) => compareNumber(left.values.avgSeconds, right.values.avgSeconds),
      sortOrder: sort?.key === 'avgSeconds' ? sort.order : null
    },
    {
      key: 'rowsReturned',
      title: '返回行',
      align: 'right',
      render: (entity) => entity.labels.rowsReturned || '--',
      csvValue: (entity) => entity.labels.rowsReturned || '--',
      sorter: (left, right) => compareNumber(left.values.rowsReturned, right.values.rowsReturned),
      sortOrder: sort?.key === 'rowsReturned' ? sort.order : null
    }
  ];
  const entities: EntityTableRow[] = ordered.map((row) => ({
    key: row.id,
    labels: {
      sql: row.sql || '--',
      datname: row.datname || '--',
      timeShare: formatTimeShare(row.timeShare),
      calls: formatCount(row.calls),
      avgSeconds: formatAverageLatency(row.avgSeconds),
      rowsReturned: formatCount(row.rowsReturned)
    },
    values: {
      timeShare: row.timeShare ?? null,
      calls: row.calls ?? null,
      avgSeconds: row.avgSeconds ?? null,
      rowsReturned: row.rowsReturned ?? null
    },
    series: {}
  }));
  return (
    <div className="flex flex-col gap-3">
      <ProSection title="趋势">
        <DigestTrend
          title={selected?.sql || '语句趋势'}
          unit="ms"
          points={selected?.trend}
          legendLabel="选中语句"
          color={HOST_SERIES_COLOR.memUsed}
          emptyText={ordered.length ? '数据不足' : '无匹配项'}
        />
      </ProSection>
      <ProSection title="Top SQL 列表">
        <LayeredEntityTable
          rows={entities}
          columns={columns}
          loading={loading}
          scrollY={false}
          selectedKey={selected?.id || ''}
          onSelect={onSelect}
          onChange={(_pagination, filters, sorter) => {
            setSort(readColumnSort(sorter));
            const picked = filters?.datname;
            setDatabases(Array.isArray(picked) ? picked.map(String) : []);
          }}
          emptyText="无匹配项"
          toolbar={(
            <DigestToolbar
              query={queryText}
              onQueryChange={setQueryText}
              placeholder="搜索语句"
              hostName={csvHost(instanceName, 'postgres')}
              slug="statements"
              columns={columns}
              rows={entities}
            />
          )}
        />
      </ProSection>
    </div>
  );
}

export function WaitPane({
  rows,
  selectedId,
  onSelect,
  loading = false,
  queryFailed = false,
  instanceName,
  onOpenCollection
}: {
  rows: readonly PostgresWaitRow[];
  selectedId: string;
  onSelect: (id: string) => void;
  loading?: boolean;
  queryFailed?: boolean;
  instanceName: string;
  onOpenCollection?: () => void;
}) {
  const [queryText, setQueryText] = useState('');
  const [sort, setSort] = useState<ColumnSort>({ key: 'sessions', order: 'descend' });
  const query = queryText.trim().toLowerCase();
  const ordered = useMemo(
    () => sortDigestRows(
      rows.filter((row) => !query || row.name.toLowerCase().includes(query)),
      sort,
      (row, key) => (key === 'name' ? row.name : row.sessions)
    ),
    [query, rows, sort]
  );
  const selected = ordered.find((row) => row.id === selectedId) || ordered[0] || rows[0];
  useEffect(() => {
    if (!ordered.length) return;
    if (selectedId && ordered.some((row) => row.id === selectedId)) return;
    onSelect(ordered[0].id);
  }, [onSelect, ordered, selectedId]);
  if (!rows.length) {
    return (
      <DigestTabFill
        loadingAttribute="data-postgres-digest"
        loading={loading}
        title={queryFailed ? '暂时无法显示' : '暂无等待数据'}
        hint={queryFailed
          ? '当前窗口没有返回可用结果。请稍后重试，无需为此重新开启采集。'
          : '请在采集配置中开启「等待事件采集」。开启后这里显示当前正在等待的会话；当时没有会话处于等待时，这里也会是空的。若已开启，保存配置后请稍候，下一次采集完成即可显示。'}
        actionLabel={queryFailed || !onOpenCollection ? undefined : '去开启等待事件采集'}
        onAction={queryFailed ? undefined : onOpenCollection}
      />
    );
  }
  const columns: LayeredColumn[] = [
    {
      key: 'name',
      title: '等待事件',
      render: (entity) => entity.labels.name || '--',
      csvValue: (entity) => entity.labels.name || '--',
      sorter: (left, right) => (left.labels.name || '').localeCompare(right.labels.name || ''),
      sortOrder: sort?.key === 'name' ? sort.order : null
    },
    {
      key: 'sessions',
      title: '当前会话',
      align: 'right',
      render: (entity) => entity.labels.sessions || '--',
      csvValue: (entity) => entity.labels.sessions || '--',
      sorter: (left, right) => compareNumber(left.values.sessions, right.values.sessions),
      sortOrder: sort?.key === 'sessions' ? sort.order : null
    }
  ];
  const entities: EntityTableRow[] = ordered.map((row) => ({
    key: row.id,
    labels: {
      name: row.name || '--',
      sessions: formatCount(row.sessions)
    },
    values: { sessions: row.sessions ?? null },
    series: {}
  }));
  return (
    <div className="flex flex-col gap-3">
      <ProSection title="趋势">
        <DigestTrend
          title={selected?.name || '等待会话'}
          unit="counts"
          points={selected?.trend}
          legendLabel="当前会话"
          color={HOST_SERIES_COLOR.load1}
          emptyText="数据不足"
        />
      </ProSection>
      <ProSection title="等待列表">
        <LayeredEntityTable
          rows={entities}
          columns={columns}
          loading={loading}
          scrollY={false}
          selectedKey={selected?.id || ''}
          onSelect={(key) => {
            if (key) onSelect(key);
          }}
          onChange={(_pagination, _filters, sorter) => setSort(readColumnSort(sorter))}
          emptyText="无匹配项"
          toolbar={(
            <DigestToolbar
              query={queryText}
              onQueryChange={setQueryText}
              placeholder="搜索等待事件"
              hostName={csvHost(instanceName, 'postgres')}
              slug="waits"
              columns={columns}
              rows={entities}
            />
          )}
        />
      </ProSection>
    </div>
  );
}
