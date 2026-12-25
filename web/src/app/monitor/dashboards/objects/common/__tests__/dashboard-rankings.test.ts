import { expect, it, vi } from 'vitest';

import { DOCKER_TOP_QUERIES } from '../../docker/queries';
import { ES_TOP_NODE_QUERIES } from '../../elasticsearch/queries';
import { MSSQL_TOP_DB_QUERIES } from '../../mssql/queries';
import { PG_TOP_DB_QUERIES } from '../../postgresql/queries';
import { dashboardQueryCapabilityId } from '../../../shared/utils/query-capability';
import { loadRankings } from '../dashboard-rankings';

const context = {
  idValues: ['db1'],
  instanceIdKeys: ['instance_id'],
  monitorObjectId: 12,
  instanceId: 'db1',
  timeValues: { timeRange: [1000000, 1900000], originValue: 0 },
  minStepSeconds: 30
};

it.each([
  { queries: PG_TOP_DB_QUERIES, label: 'pg' },
  { queries: MSSQL_TOP_DB_QUERIES, label: 'ms' },
  { queries: ES_TOP_NODE_QUERIES, label: 'es' },
  { queries: DOCKER_TOP_QUERIES, label: 'container' }
])('preserves $label labels, units and missing data while isolating failed panels', async ({ queries, label }) => {
  const metric = { datname: 'pg', database_name: 'ms', node_name: 'es', container_name: 'container' };
  const query = vi.fn()
    .mockRejectedValueOnce(new Error('unavailable'))
    .mockResolvedValue({ data: { result: [
      { metric, values: [[1, '8'], [2, null]] },
      { metric: {}, values: [[1, 50]] }
    ] } });
  const results = await loadRankings(query, queries, context);
  expect(results[0]).toEqual([queries[0].key, []]);
  expect(results[1][1]).toMatchObject([{ label, value: 8, max: 8 }]);
  queries.forEach((item, index) => {
    expect(query.mock.calls[index][0]).toMatchObject({
      capability_id: dashboardQueryCapabilityId(item.query),
      monitor_object_id: 12,
      instance_ids: ['db1'],
      source_unit: item.unit,
      auto_convert_unit: false
    });
  });
});

it('limits in-flight work and preserves the configured order', async () => {
  let active = 0;
  let peak = 0;
  const get = vi.fn(async () => {
    active += 1;
    peak = Math.max(peak, active);
    await Promise.resolve();
    active -= 1;
    return { data: { result: [] } };
  });
  const entries = await loadRankings(get, PG_TOP_DB_QUERIES, context, 2);
  expect(peak).toBe(2);
  expect(entries.map(([key]) => key)).toEqual(PG_TOP_DB_QUERIES.map(({ key }) => key));
});
