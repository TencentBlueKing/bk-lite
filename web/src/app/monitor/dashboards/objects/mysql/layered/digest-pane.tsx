'use client';

import { useEffect, useMemo, useState } from 'react';
import { useDashboardText } from '../../../shared/utils/content-i18n';
import type { EntityTableRow } from '../../host/entity-series';
import LayeredEntityTable, { type LayeredColumn } from '../../host/layered/entity-table';
import TableCsvExportButton from '../../host/layered/table-csv-export';
import { ProSection, proChromeClass } from '../../host/layered/pro-chrome';
import host from '../../host/layered/layered.module.scss';
import { HOST_SERIES_COLOR } from '../../host/config';
import { DigestTabFill, DigestToolbar, DigestTrend, columnSortOrder, compareNumber, csvHost, matchesQuery, readColumnSort, sameSort, sortDigestRows, type ColumnSort } from '../../common/database-digest-table';
export { sortDigestRows } from '../../common/database-digest-table';
import {
  formatAverageLatency,
  formatCallCount,
  formatTimeShare,
  primaryWaitForStatement,
  relatedStatementRows,
  statementColumns,
  waitColumns,
  type MysqlStatementRow,
  type MysqlWaitEventRow,
  type StatementColumn,
  type WaitColumn
} from './ia';
import { mysqlCategoryText, type MysqlCategoryCopyKey } from './mysql-copy';
import pro from './pro.module.scss';

const STATEMENT_TITLE_KEYS: Record<StatementColumn, MysqlCategoryCopyKey> = {
  sql: 'columnSql',
  timeShare: 'columnTimeShare',
  calls: 'columnCalls',
  avgSeconds: 'columnAvg',
  rowsExamined: 'columnRows'
};

const WAIT_TITLE_KEYS: Record<WaitColumn, MysqlCategoryCopyKey> = {
  name: 'columnWaitName',
  waits: 'columnWaitCount',
  timeMs: 'columnWaitTime'
};

const emptyCopy = (copy: {
  title: string;
  hint?: string;
  actionLabel?: string;
  onAction?: () => void;
}) => (
  <div className="px-3 py-4 text-center">
    <div className="text-[13px] font-semibold text-[var(--color-text-2)]">{copy.title}</div>
    {copy.hint ? <div className="mt-1 text-[12px] text-[var(--color-text-3)]">{copy.hint}</div> : null}
    {copy.actionLabel && copy.onAction ? (
      <button type="button" className={host.emptyAction} onClick={copy.onAction}>
        {copy.actionLabel}
      </button>
    ) : null}
  </div>
);

const statementLabel = (key: StatementColumn, row: MysqlStatementRow) => {
  if (key === 'sql') return row.sql || '--';
  if (key === 'timeShare') return formatTimeShare(row.timeShare);
  if (key === 'calls') return formatCallCount(row.calls);
  if (key === 'avgSeconds') return formatAverageLatency(row.avgSeconds);
  return formatCallCount(row.rowsExamined);
};

const statementEntities = (rows: readonly MysqlStatementRow[]): EntityTableRow[] => (
  rows.map((row) => {
    const labels: Record<string, string> = {};
    (['sql', 'timeShare', 'calls', 'avgSeconds', 'rowsExamined'] as const).forEach((key) => {
      labels[key] = statementLabel(key, row);
    });
    return {
      key: row.id,
      labels,
      values: {
        timeShare: row.timeShare ?? null,
        calls: row.calls ?? null,
        avgSeconds: row.avgSeconds ?? null,
        rowsExamined: row.rowsExamined ?? null
      },
      series: {}
    };
  })
);

const formatWaitMs = (value: number | null | undefined) => {
  if (value == null || !Number.isFinite(value)) return '--';
  return Number(value.toFixed(1)).toString();
};

const waitLabel = (key: WaitColumn, row: MysqlWaitEventRow) => {
  if (key === 'name') return row.name || '--';
  if (key === 'waits') return formatCallCount(row.waits);
  return formatWaitMs(row.timeMs);
};

const waitEntities = (rows: readonly MysqlWaitEventRow[]): EntityTableRow[] => (
  rows.map((row) => {
    const labels: Record<string, string> = {};
    (['name', 'waits', 'timeMs'] as const).forEach((key) => {
      labels[key] = waitLabel(key, row);
    });
    return {
      key: row.id,
      labels,
      values: {
        waits: row.waits ?? null,
        timeMs: row.timeMs ?? null
      },
      series: {}
    };
  })
);

type DashText = Parameters<typeof mysqlCategoryText>[0];

const statementSortValue = (row: MysqlStatementRow, key: string) => (
  key === 'sql' ? row.sql || '' : row[key as StatementColumn]
);

const waitSortValue = (row: MysqlWaitEventRow, key: string) => (
  key === 'name' ? row.name || '' : row[key as WaitColumn]
);

const statementTableColumns = (
  t: DashText,
  source: readonly MysqlStatementRow[],
  sort: ColumnSort
): LayeredColumn[] => statementColumns(source).map((key) => ({
  key,
  title: mysqlCategoryText(t, STATEMENT_TITLE_KEYS[key]),
  align: key === 'sql' ? 'left' as const : 'right' as const,
  ellipsis: key !== 'sql',
  sortOrder: columnSortOrder(key, sort),
  sorter: key === 'sql'
    ? (left, right) => (left.labels.sql || '').localeCompare(right.labels.sql || '')
    : (left, right) => compareNumber(left.values[key], right.values[key]),
  render: (entity: EntityTableRow) => (
    key === 'sql'
      ? <span className={pro.sqlCell}>{entity.labels.sql || '--'}</span>
      : (entity.labels[key] || '--')
  ),
  csvValue: (entity: EntityTableRow) => entity.labels[key] || '--'
}));

const waitTableColumnsOf = (
  t: DashText,
  source: readonly MysqlWaitEventRow[],
  sort: ColumnSort
): LayeredColumn[] => waitColumns(source).map((key) => ({
  key,
  title: mysqlCategoryText(t, WAIT_TITLE_KEYS[key]),
  align: key === 'name' ? 'left' as const : 'right' as const,
  ellipsis: key !== 'name',
  sortOrder: columnSortOrder(key, sort),
  sorter: key === 'name'
    ? (left, right) => (left.labels.name || '').localeCompare(right.labels.name || '')
    : (left, right) => compareNumber(left.values[key], right.values[key]),
  render: (entity: EntityTableRow) => entity.labels[key] || '--',
  csvValue: (entity: EntityTableRow) => entity.labels[key] || '--'
}));

interface StatementPaneProps {
  rows: readonly MysqlStatementRow[];
  waits?: readonly MysqlWaitEventRow[];
  selectedId: string;
  onSelect: (id: string) => void;
  loading?: boolean;
  queryFailed?: boolean;
  instanceName: string;
  onOpenCollection?: () => void;
}

export function StatementPane({
  rows,
  waits = [],
  selectedId,
  onSelect,
  loading = false,
  queryFailed = false,
  instanceName,
  onOpenCollection
}: StatementPaneProps) {
  const { t } = useDashboardText();
  const [sqlQuery, setSqlQuery] = useState('');
  const [statementSort, setStatementSort] = useState<ColumnSort>({ key: 'timeShare', order: 'descend' });
  const query = sqlQuery.trim().toLowerCase();
  const ordered = useMemo(
    () => sortDigestRows(
      rows.filter((row) => matchesQuery(row.sql || '', query)),
      statementSort,
      statementSortValue
    ),
    [rows, query, statementSort]
  );
  const selected = ordered.find((row) => row.id === selectedId)
    || ordered[0]
    || rows.find((row) => row.id === selectedId)
    || rows[0];
  useEffect(() => {
    if (!ordered.length) return;
    if (selectedId && ordered.some((row) => row.id === selectedId)) return;
    onSelect(ordered[0].id);
  }, [ordered, selectedId, onSelect]);
  const entities = statementEntities(ordered);
  const columns = statementTableColumns(t, rows, statementSort);
  const primaryWait = selected ? primaryWaitForStatement(selected.id, waits) : null;
  const hasRows = rows.length > 0;
  if (!hasRows) {
    return (
      <DigestTabFill
        loadingAttribute="data-digest-state"
        loading={loading}
        title={mysqlCategoryText(t, queryFailed ? 'digestQueryFailedTitle' : 'emptyStatementsTitle')}
        hint={mysqlCategoryText(t, queryFailed ? 'digestQueryFailedHint' : 'emptyStatementsHint')}
        actionLabel={queryFailed || !onOpenCollection
          ? undefined
          : mysqlCategoryText(t, 'enableStatementCollection')}
        onAction={queryFailed ? undefined : onOpenCollection}
      />
    );
  }
  const trendEmpty = selected?.trend?.length
    ? mysqlCategoryText(t, 'statementNoTrend')
    : mysqlCategoryText(t, 'insufficientData');
  return (
    <div className={pro.chartStack}>
      <ProSection title={mysqlCategoryText(t, 'trend')}>
      <DigestTrend
        title={selected?.sql || mysqlCategoryText(t, 'statementTrend')}
        unit={rows.some((row) => row.totalTimeMs != null) ? 'ms' : 'counts'}
        points={selected?.trend}
        legendLabel={mysqlCategoryText(t, 'selectedStatement')}
        color={HOST_SERIES_COLOR.memUsed}
        loading={loading && !hasRows}
        emptyText={trendEmpty}
      />
      {primaryWait ? (
        <div className={proChromeClass.shortcutSub}>
          {mysqlCategoryText(t, 'primaryWait', { name: primaryWait })}
        </div>
      ) : null}
      </ProSection>
      <ProSection title={mysqlCategoryText(t, 'statementList')}>
      <LayeredEntityTable
        rows={entities}
        columns={columns}
        loading={loading}
        scrollY={false}
        selectedKey={ordered.some((row) => row.id === selected?.id) ? selected?.id || '' : ''}
        onSelect={onSelect}
        onChange={(_pagination, _filters, sorter) => {
          setStatementSort((current) => sameSort(current, readColumnSort(sorter)));
        }}
        emptyText={emptyCopy({ title: mysqlCategoryText(t, 'noMatch') })}
        toolbar={(
          <DigestToolbar
            query={sqlQuery}
            onQueryChange={setSqlQuery}
            placeholder={mysqlCategoryText(t, 'searchSql')}
            hostName={csvHost(instanceName, 'mysql')}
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

interface WaitPaneProps {
  rows: readonly MysqlWaitEventRow[];
  statements: readonly MysqlStatementRow[];
  selectedId: string;
  onSelect: (id: string) => void;
  loading?: boolean;
  queryFailed?: boolean;
  instanceName: string;
  statementsCollected: boolean;
  onOpenCollection?: () => void;
}

export function WaitPane({
  rows,
  statements,
  selectedId,
  onSelect,
  loading = false,
  queryFailed = false,
  instanceName,
  statementsCollected,
  onOpenCollection
}: WaitPaneProps) {
  const { t } = useDashboardText();
  const [eventQuery, setEventQuery] = useState('');
  const [waitSort, setWaitSort] = useState<ColumnSort>({ key: 'timeMs', order: 'descend' });
  const [relatedSort, setRelatedSort] = useState<ColumnSort>({ key: 'timeShare', order: 'descend' });
  const query = eventQuery.trim().toLowerCase();
  const ordered = useMemo(
    () => sortDigestRows(
      rows.filter((row) => matchesQuery(row.name || '', query)),
      waitSort,
      waitSortValue
    ),
    [rows, query, waitSort]
  );
  // 原选中还在过滤结果里就保持，否则用当前排序后的第一行。
  const selected = ordered.find((row) => row.id === selectedId)
    || ordered[0]
    || rows.find((row) => row.id === selectedId)
    || rows[0]
    || null;
  useEffect(() => {
    if (!ordered.length) return;
    if (selectedId && ordered.some((row) => row.id === selectedId)) return;
    onSelect(ordered[0].id);
  }, [ordered, selectedId, onSelect]);
  const related = relatedStatementRows(selected, statements);
  const relatedRows = related ?? [];
  const relatedOrdered = useMemo(
    () => sortDigestRows(relatedRows, relatedSort, statementSortValue),
    [relatedRows, relatedSort]
  );
  const waitTableRows = waitEntities(ordered);
  const waitTableColumns = waitTableColumnsOf(t, rows, waitSort);
  const relatedTableRows = statementEntities(relatedOrdered);
  const relatedTableColumns = statementTableColumns(t, relatedRows, relatedSort);
  const exportHost = csvHost(instanceName, 'mysql');
  const hasRows = rows.length > 0;
  if (!hasRows) {
    return (
      <DigestTabFill
        loadingAttribute="data-digest-state"
        loading={loading}
        title={mysqlCategoryText(t, queryFailed ? 'digestQueryFailedTitle' : 'emptyWaitsTitle')}
        hint={mysqlCategoryText(t, queryFailed ? 'digestQueryFailedHint' : 'emptyWaitsHint')}
        actionLabel={queryFailed || !onOpenCollection
          ? undefined
          : mysqlCategoryText(t, 'enableWaitCollection')}
        onAction={queryFailed ? undefined : onOpenCollection}
      />
    );
  }
  const relatedEmpty = selected
    ? emptyCopy({
      title: mysqlCategoryText(t, 'noRelatedStatements'),
      hint: statementsCollected ? undefined : mysqlCategoryText(t, 'needStatementCollection'),
      actionLabel: statementsCollected || !onOpenCollection
        ? undefined
        : mysqlCategoryText(t, 'enableStatementCollection'),
      onAction: onOpenCollection
    })
    : emptyCopy({
      title: mysqlCategoryText(t, 'emptyStatementsTitle'),
      hint: mysqlCategoryText(t, 'emptyStatementsHint')
    });
  const waitTrendEmpty = selected
    ? (selected.trend?.length ? mysqlCategoryText(t, 'waitNoTrend') : mysqlCategoryText(t, 'insufficientData'))
    : mysqlCategoryText(t, 'selectToFollow');
  return (
    <div className={pro.chartStack}>
      <ProSection title={mysqlCategoryText(t, 'trend')}>
      <DigestTrend
        title={selected?.name || ''}
        unit="ms"
        points={selected?.trend}
        legendLabel={mysqlCategoryText(t, 'wait')}
        color={HOST_SERIES_COLOR.load1}
        loading={loading && !hasRows}
        emptyText={waitTrendEmpty}
      />
      </ProSection>
      <ProSection title={mysqlCategoryText(t, 'waitList')}>
      <LayeredEntityTable
        rows={waitTableRows}
        columns={waitTableColumns}
        loading={loading}
        scrollY={false}
        selectedKey={ordered.some((row) => row.id === selected?.id) ? selected?.id || '' : ''}
        onSelect={(key) => {
          if (key) onSelect(key);
        }}
        onChange={(_pagination, _filters, sorter) => {
          setWaitSort((current) => sameSort(current, readColumnSort(sorter)));
        }}
        emptyText={emptyCopy({ title: mysqlCategoryText(t, 'noMatch') })}
        toolbar={(
          <DigestToolbar
            query={eventQuery}
            onQueryChange={setEventQuery}
            placeholder={mysqlCategoryText(t, 'searchWait')}
            hostName={exportHost}
            slug="waits"
            columns={waitTableColumns}
            rows={waitTableRows}
          />
        )}
      />
      </ProSection>
      <ProSection title={mysqlCategoryText(t, 'relatedStatements')}>
      <LayeredEntityTable
        rows={relatedTableRows}
        columns={relatedTableColumns}
        loading={loading && statements.length === 0 && rows.length === 0}
        scrollY={false}
        selectedKey=""
        onSelect={() => undefined}
        onChange={(_pagination, _filters, sorter) => {
          setRelatedSort((current) => sameSort(current, readColumnSort(sorter)));
        }}
        emptyText={relatedEmpty}
        toolbar={(
          <TableCsvExportButton
            host={exportHost}
            slug="wait_statements"
            columns={relatedTableColumns}
            rows={relatedTableRows}
          />
        )}
      />
      </ProSection>
    </div>
  );
}
