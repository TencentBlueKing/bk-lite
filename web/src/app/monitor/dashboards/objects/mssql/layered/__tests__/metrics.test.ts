import { expect, it } from 'vitest';
import { MSSQL_DASHBOARD_CONFIG } from '../../config';
import { MSSQL_PRO_METRICS, MSSQL_PRO_NAMES, mssqlTrendSeries } from '../queries';

it('keeps shared query identities and independent presentation across layouts', () => {
  const classic = new Map(MSSQL_DASHBOARD_CONFIG.metrics.map(item => [item.name, item]));
  const common = MSSQL_PRO_METRICS.filter(item => classic.has(item.name));
  expect(common).toHaveLength(18);
  for (const metric of common) {
    const original = classic.get(metric.name);
    expect(metric).not.toBe(original);
    expect(original).toMatchObject({ query: metric.query, unit: metric.unit, color: metric.color });
  }
  expect(mssqlTrendSeries('batch').label).toBe('批处理请求速率');
  expect(classic.get(MSSQL_PRO_NAMES.batch)?.display_name).toBe('批量请求速率');
  expect(MSSQL_PRO_METRICS.find(item => item.name === MSSQL_PRO_NAMES.processCpu)?.query).toContain('[5m]');
  expect(classic.get('sqlserver_cpu_sqlserver_process_cpu_avg')?.query).toContain('[__$window__]');
});
