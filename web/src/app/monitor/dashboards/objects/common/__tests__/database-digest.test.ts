import { describe, expect, it } from 'vitest';

import type { ChartData } from '@/app/monitor/types';
import { formatAverageLatency as mysqlAverage, formatTimeShare as mysqlShare, mysqlCollectionConfigPath, readMysqlDigestLoad, readMysqlStatementRows, readMysqlWaitRows } from '../../mysql/layered/ia';
import type { MetricSeries as MysqlSeries } from '../../mysql/types';
import { formatAverageLatency as postgresAverage, formatTimeShare as postgresShare, postgresCollectionConfigPath, readPostgresDigestLoad, readPostgresStatementRows, readPostgresWaitRows } from '../../postgresql/layered/digest';
import type { MetricSeries as PostgresSeries } from '../simple-dashboard-core';

const series = (labels: Record<string, Record<string, string>>, values: Array<Record<string, number>>) => ({
  loadState: 'success' as const,
  viewData: values.map((value) => ({ ...value, seriesMetrics: labels })) as ChartData[]
});

describe('database digest behavior', () => {
  it('keeps MySQL multi-series wait totals and digest links', () => {
    const labels = {
      value1: { event_name: 'lock', schema: 'db', digest: 'a' },
      value2: { event_name: 'lock', schema: 'db', digest: 'b' }
    };
    const counts = series(labels, [{ time: 2, value1: 4, value2: 5 }, { time: 1, value1: 1, value2: 2 }]) as MysqlSeries;
    const times = series(labels, [{ time: 1, value1: 0.1, value2: 0.2 }, { time: 2, value1: 0.4, value2: 0.5 }]) as MysqlSeries;
    const rates = series(labels, [{ time: 1, value1: 0.1, value2: 0.2 }, { time: 2, value1: 0.4, value2: 0.5 }]) as MysqlSeries;
    expect(readMysqlWaitRows(counts, times, rates)).toEqual([{
      id: 'lock', name: 'lock', waits: 9, timeMs: 900,
      statementId: undefined, statementIds: ['db|a', 'db|b'],
      trend: [{ time: 1, value: 300 }, { time: 2, value: 900 }]
    }]);
    expect(readMysqlDigestLoad(0, [{ loadState: 'error' }])).toBe('query_failed');
  });

  it('keeps PostgreSQL first-series statement and wait values', () => {
    const labels = {
      value1: { datname: 'db', queryid: 'a', query_text: 'select 1' },
      value2: { datname: 'db', queryid: 'a', query_text: 'select 2' }
    };
    const times = series(labels, [{ time: 1, value1: 1, value2: 5 }, { time: 2, value1: 2, value2: 6 }]) as PostgresSeries;
    const calls = series(labels, [{ time: 1, value1: 2, value2: 8 }, { time: 2, value1: 3, value2: 9 }]) as PostgresSeries;
    const rows = readPostgresStatementRows(times, calls, undefined);
    expect(rows).toEqual([{
      id: 'db|a', sql: 'select 1', datname: 'db', totalTimeMs: 2000,
      calls: 3, rowsReturned: null, timeShare: 1, avgSeconds: 2 / 3, trend: []
    }]);
    const waits = series({ value1: { wait_event: 'Lock', wait_event_type: 'LW' } }, [
      { time: 1, value1: 1 }, { time: 2, value1: 2 }
    ]) as PostgresSeries;
    expect(readPostgresWaitRows(waits)).toEqual([{
      id: 'LW|Lock', name: 'LW · Lock', sessions: 2,
      trend: [{ time: 1, value: 1 }, { time: 2, value: 2 }]
    }]);
    expect(readPostgresDigestLoad(0, [{ loadState: 'error' }])).toBe('query_failed');
  });

  it('keeps nulls, missing labels, and collection paths', () => {
    const unlabeled = series({ value1: { digest: '' } }, [{ time: 1, value1: 1 }]) as MysqlSeries;
    expect(readMysqlStatementRows(unlabeled, undefined, undefined)).toEqual([]);
    expect(readMysqlStatementRows(undefined, undefined, undefined)).toEqual([]);
    expect(readPostgresStatementRows(undefined, undefined, undefined)).toEqual([]);
    expect(mysqlCollectionConfigPath({ monitorObjectId: 12, instanceId: 'x', instanceName: 'a b' }))
      .toBe('/monitor/integration/asset?objId=12&instance_id=x&instance_name=a+b');
    expect(postgresCollectionConfigPath({ monitorObjectId: 12, instanceId: 'x', instanceName: 'a b' }))
      .toBe('/monitor/integration/asset?objId=12&instance_id=x&instance_name=a+b');
    expect(mysqlCollectionConfigPath('--')).toBe('/monitor/integration/asset');
  });

  it('keeps single-point window totals, time shares, and insufficient trends', () => {
    const labels = { value1: { digest: 'a', digest_text: 'select 1' } };
    const time = series(labels, [{ time: 3, value1: 2 }]) as MysqlSeries;
    const calls = series(labels, [{ time: 3, value1: 4.6 }]) as MysqlSeries;
    expect(readMysqlStatementRows(time, calls, undefined, time)).toEqual([{
      id: 'a', sql: 'select 1', totalTimeMs: 2000, calls: 5,
      rowsExamined: null, timeShare: 1, avgSeconds: 0.4, trend: []
    }]);
    const failed = { loadState: 'error', viewData: time.viewData } as MysqlSeries;
    expect(readMysqlStatementRows(failed, undefined, undefined)).toEqual([]);
    expect(readMysqlDigestLoad(1, [{ loadState: 'error' }])).toBe('collected');
  });

  it('keeps exported formatting behavior for both databases', () => {
    for (const format of [mysqlShare, postgresShare]) {
      expect(format(null)).toBe('--');
      expect(format(0)).toBe('0%');
      expect(format(0.123)).toBe('12.3%');
    }
    for (const format of [mysqlAverage, postgresAverage]) {
      expect(format(null)).toBe('--');
      expect(format(-1)).toBe('--');
      expect(format(0)).toBe('0 µs');
      expect(format(0.0001)).toBe('100 µs');
      expect(format(0.01)).toBe('10 ms');
      expect(format(2)).toBe('2 s');
    }
  });
});
