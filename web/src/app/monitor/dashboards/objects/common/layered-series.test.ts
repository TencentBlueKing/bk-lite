import type { MetricSeriesBase } from '../../shared/types';
import { describe, expect, it, vi } from 'vitest';
vi.mock('./simple-dashboard-core', () => ({ formatDuration: () => '' }));
import { mongoPoints, mongoLatest, mongoMerged, mongoCountMerged } from '../mongodb/layered/series';
import { postgresPoints, postgresLatest, postgresMerged, postgresCountMerged, postgresWindowCount } from '../postgresql/layered/series';
import { mssqlPoints, mssqlLatest, mssqlMerged, mssqlCountMerged, mssqlWindowCount } from '../mssql/layered/series';
import { redisPoints, redisLatest, redisMerged } from '../redis/layered/series';

const data = [
  { time: 1_700_000_000_000, value2: 9, value1: -2 },
  { time: 1_700_000_060_000, value2: 7, value1: 0 },
  { time: 'bad', value1: 3 },
  { time: 1_700_000_120_000, value2: 4, value1: Number.NaN }
];
const metric = (viewData: unknown[]) => ({ viewData, loadState: 'success' } as MetricSeriesBase);
const items = [{ name: 'a', label: 'A' }, { name: 'empty', label: 'Empty' }];

describe('分层时序现有输出', () => {
  it('MongoDB 和 PostgreSQL 共享点、最新值、合并和次数归零', () => {
    const map = { a: metric(data), empty: metric([]) };
    const points = [{ time: 1_700_000_000, value1: -2 }, { time: 1_700_000_060, value1: 0 }, { time: 1_700_000_120, value1: 4 }];
    expect(mongoPoints(map, 'a')).toEqual(points);
    expect(postgresPoints(map, 'a')).toEqual(points);
    expect(mongoLatest(map, 'a')).toBe(4);
    expect(postgresLatest(map, 'a')).toBe(4);
    expect(mongoMerged(map, items)).toEqual(postgresMerged(map, items));
    expect(mongoCountMerged(map, items)).toEqual(postgresCountMerged(map, items));
    expect(postgresWindowCount(map, 'a')).toBe(4);
    expect(postgresWindowCount(map, 'empty')).toBeNull();
    expect(mongoMerged(map, [{ name: 'empty', label: 'Empty' }])).toEqual([]);
  });

  it('MSSQL 和 Redis 留下数字字符串及最小序号，空序列边界各自保持', () => {
    const map = { a: metric([
      { time: 1_700_000_000_000, value2: '8', value1: '0' },
      { time: 1_700_000_060_000, value2: '-3', value1: '' },
      { time: 'bad', value1: '5' }
    ]), empty: metric([]) };
    const points = [{ time: 1_700_000_000, value1: 0 }, { time: 1_700_000_060, value1: -3 }];
    expect(mssqlPoints(map, 'a')).toEqual(points);
    expect(redisPoints(map, 'a')).toEqual(points);
    expect(mssqlLatest(map, 'a')).toBe(5);
    expect(redisLatest(map, 'a')).toBe(-3);
    expect(mssqlWindowCount(map, 'a')).toBe(0);
    expect(mssqlWindowCount(map, 'empty')).toBeNull();
    expect(mssqlMerged(map, items)).toHaveLength(2);
    expect(redisMerged(map, [{ name: 'empty', label: 'Empty' }])).toEqual([]);
    expect(mssqlCountMerged(map, items).map((point) => point.value1)).toContain(0);
  });
});
