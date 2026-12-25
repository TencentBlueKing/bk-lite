import type { MetricSeries } from '../../common/simple-dashboard-core';
import { collectionConfigPath, digestLoad, labeledSeries, rateTrend, roundedCount, statementStatistics, windowTotal } from '../../common/database-digest';
export { formatAverageLatency, formatTimeShare } from '../../common/database-digest';

export type PostgresDigestLoad = 'collected' | 'not_collected' | 'query_failed';

export interface PostgresStatementRow {
  id: string;
  sql: string;
  datname: string;
  totalTimeMs: number | null;
  calls: number | null;
  rowsReturned: number | null;
  timeShare: number | null;
  avgSeconds: number | null;
  trend: Array<{ time: number; value: number }>;
}

export interface StatementDatabaseFilterOption {
  text: string;
  value: string;
}

/** 列头漏斗选项：当前结果里的库名去重排序。空名和「--」不进选项，避免造库名。 */
export const statementDatabaseFilters = (
  rows: readonly { datname: string }[]
): StatementDatabaseFilterOption[] => {
  const names = new Set<string>();
  rows.forEach((row) => {
    const name = row.datname.trim();
    if (!name || name === '--') return;
    names.add(name);
  });
  return [...names]
    .sort((left, right) => left.localeCompare(right, 'zh'))
    .map((name) => ({ text: name, value: name }));
};

/** 未选等于全部。多选是 OR。空库名只在未筛时保留。 */
export const statementMatchesDatabases = (datname: string, selected: readonly string[]) => {
  if (!selected.length) return true;
  const name = datname.trim();
  if (!name || name === '--') return false;
  return selected.includes(name);
};

export interface PostgresWaitRow {
  id: string;
  name: string;
  sessions: number | null;
  trend: Array<{ time: number; value: number }>;
}

/** 有行才是已采集。查询失败不是未采集，空成功才是未开或无点。 */
export const readPostgresDigestLoad = digestLoad;

const ROW_LIMIT = 20;

const statementId = (labels: Record<string, string>) => {
  const queryid = String(labels.queryid || '').trim();
  const datname = String(labels.datname || '').trim();
  if (queryid) return datname ? `${datname}|${queryid}` : queryid;
  return String(labels.query_text || '').trim();
};

/** 按库名和语句标识对齐耗时、次数、返回行。无序列时返回空数组。 */
export const readPostgresStatementRows = (
  timeSeries: MetricSeries | undefined,
  callSeries: MetricSeries | undefined,
  rowSeries: MetricSeries | undefined,
  rateSeries?: MetricSeries
): PostgresStatementRow[] => {
  const times = labeledSeries(timeSeries, statementId);
  const calls = labeledSeries(callSeries, statementId);
  const rows = labeledSeries(rowSeries, statementId);
  const rates = new Map(labeledSeries(rateSeries, statementId).map((item) => [item.id, item]));
  const ids = new Set([...times, ...calls, ...rows].map((item) => item.id));
  const built = Array.from(ids).flatMap((id) => {
    const time = times.find((item) => item.id === id);
    const call = calls.find((item) => item.id === id);
    const returned = rows.find((item) => item.id === id);
    const labels = time?.labels || call?.labels || returned?.labels;
    if (!labels) return [];
    const sql = String(labels.query_text || labels.queryid || id).trim();
    if (!sql) return [];
    const seconds = time ? windowTotal(time.points) : null;
    return [{
      id,
      sql,
      datname: String(labels.datname || '').trim(),
      totalTimeMs: seconds == null ? null : seconds * 1000,
      calls: call ? roundedCount(call.points) : null,
      rowsReturned: returned ? roundedCount(returned.points) : null,
      timeShare: null,
      avgSeconds: null,
      trend: rateTrend(rates.get(id)?.points || [], 1000)
    }];
  });
  return statementStatistics(built);
};

const waitId = (labels: Record<string, string>) => {
  const event = String(labels.wait_event || '').trim();
  const type = String(labels.wait_event_type || '').trim();
  if (!event) return '';
  return type ? `${type}|${event}` : event;
};

/** 按等待类型和事件名对齐当前会话数。无序列时返回空数组。 */
export const readPostgresWaitRows = (
  sessionSeries: MetricSeries | undefined
): PostgresWaitRow[] => (
  labeledSeries(sessionSeries, waitId).flatMap((item) => {
    const event = String(item.labels.wait_event || '').trim();
    if (!event) return [];
    const type = String(item.labels.wait_event_type || '').trim();
    return [{
      id: item.id,
      name: type ? `${type} · ${event}` : event,
      sessions: roundedCount(item.points),
      trend: rateTrend(item.points, 1)
    }];
  }).sort((left, right) => (
    (right.sessions || 0) - (left.sessions || 0)
    || left.id.localeCompare(right.id)
  )).slice(0, ROW_LIMIT)
);

export const formatCount = (value: number | null | undefined) => {
  if (value == null || !Number.isFinite(value)) return '--';
  return Math.round(value).toLocaleString('zh-CN');
};

export interface PostgresCollectionTarget {
  monitorObjectId?: string | number | null;
  instanceId?: string | null;
  instanceName?: string | null;
}

/** 打开当前实例的采集配置，而不是停在对象列表。 */
export const postgresCollectionConfigPath = (target?: PostgresCollectionTarget | null) => {
  return collectionConfigPath(target);
};
