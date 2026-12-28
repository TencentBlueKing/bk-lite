import assert from 'node:assert/strict';
import { NODE_DASHBOARD_CONFIG } from '../src/app/monitor/dashboards/objects/k8s-node/config';
import {
  buildSearchParams,
  getLatestChartValue,
  toMetricSeries,
} from '../src/app/monitor/dashboards/shared/utils';

const ids = ['cluster-a', 'node-1'];
const keys = ['cluster', 'node'];
const result = {
  data: {
    result: [{
      metric: { cluster: ids[0], node: ids[1] },
      values: [[1700000000, '0'], [1700000060, '1']],
    }],
  },
};

for (const name of ['node_status_condition', 'node_cpu_utilization', 'node_memory_utilization', 'node_disk_usage_rate']) {
  const metric = NODE_DASHBOARD_CONFIG.metrics.find((item) => item.name === name);
  assert.ok(metric, `${name} config should exist`);
  const params = buildSearchParams(
    metric.query, metric.unit, ids, keys, { timeRange: [], originValue: 15 },
    undefined, false, 60, { monitorObjectId: 1, instanceId: ids[1] },
  );
  assert.deepEqual(params.instance_ids, [ids[1]]);
  const series = toMetricSeries(metric, result, ids[1], ids[1], ids, keys);
  assert.equal(series.viewData.length, 2, name);
  assert.equal(getLatestChartValue(series.viewData), 1, name);
}
