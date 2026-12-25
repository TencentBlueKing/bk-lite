import { describe, expect, it } from 'vitest';
import * as k3s from '../../../k3s-cluster/queries';
import * as k8s from '../../../k8s-cluster/queries';
import { NODE_DASHBOARD_CONFIG as k3sNode } from '../../../k3s-node/config';
import { NODE_DASHBOARD_CONFIG as k8sNode } from '../../../k8s-node/config';
import { POD_DASHBOARD_CONFIG as k3sPod } from '../../../k3s-pod/config';
import { POD_DASHBOARD_CONFIG as k8sPod } from '../../../k8s-pod/config';
import { buildTrendMetrics, QUERY_GROUPS } from '../clusterMetrics';
import { buildTopBars, coresDisplay, latestScalar, latestScalarOrNull } from '../parse';

describe('Kubernetes cluster dashboards', () => {
  it.each([k3sNode, k8sNode, k3sPod, k8sPod])('uses only its own collector in $routeKey', (config) => {
    const names = config.metrics.map(({ name }) => name);
    for (const { query } of config.metrics) {
      expect(query).toContain(`instance_type="${config.instanceType}"`);
    }
    for (const card of config.summaryCards) {
      expect(names).toContain(card.metric);
    }
  });

  it.each([
    { plugin: 'k3s', metrics: k3s, count: 5 },
    { plugin: 'k8s', metrics: k8s, count: 10 }
  ])('keeps $plugin queries and ranking limits together', ({ plugin, metrics, count }) => {
    const queries = metrics.QUERIES;
    expect(Object.values(QUERY_GROUPS).flat().sort()).toEqual(Object.keys(queries).sort());
    for (const { query } of Object.values(queries)) {
      expect(query).toContain(`instance_type="${plugin}"`);
    }
    expect(buildTrendMetrics(queries).map((metric) => metric.query)).toEqual([
      queries.memPct.query, queries.cpuPct.query, queries.diskPct.query
    ]);
    const result = Array.from({ length: 12 }, (_, i) => ({
      metric: { pod: `pod-${i}`, namespace: `ns-${i}` },
      values: [[1, i], [2, null]] as [number, number | null][]
    }));
    const raw = { data: { result } };
    const pods = buildTopBars(raw, 'pod', 'blue', coresDisplay, metrics.TOP_N);
    expect(pods).toHaveLength(count);
    expect(pods[0]).toMatchObject({ label: 'pod-11', display: '11.00', rank: 1, max: 11 });
    expect(buildTopBars(raw, metrics.NS_LABEL, 'blue', String, metrics.NS_TOP_N)).toHaveLength(5);
  });

  it('uses the long namespace label only for the compatible collector', () => {
    const metric = { container_label_io_kubernetes_pod_namespace: 'legacy' };
    const values: [number, number][] = [[1, 0.25]];
    const raw = { data: { result: [{ metric, values }] } };
    expect(buildTopBars(raw, k3s.NS_LABEL, 'blue', String, k3s.NS_TOP_N)).toEqual([]);
    expect(buildTopBars(raw, k8s.NS_LABEL, 'blue', String, k8s.NS_TOP_N)[0])
      .toMatchObject({ label: 'legacy', value: 0.25, max: 0.25 });
  });

  it('distinguishes missing percentages from zero counts', () => {
    expect(latestScalar(null)).toBe(0);
    expect(latestScalarOrNull(null)).toBeNull();
    expect(latestScalarOrNull({ data: { result: [{ values: [[1, '0'], [2, null]] }] } })).toBe(0);
  });
});
