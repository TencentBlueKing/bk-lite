import { describe, expect, it } from 'vitest';

import type { NetworkMetricRuntime, NetworkTopologyMetric } from '@/app/ops-analysis/types/networkTopology';
import { resolveNodeOuterColor } from '../nodeStatus';

const metric = (field: string, order: number): NetworkTopologyMetric => ({
  metric_field: field,
  result_table_id: 'table',
  display_name: field,
  unit: '',
  sort_order: order,
  thresholds: [{ value: 10, color: 'green' }, { value: 20, color: 'red' }],
});

const runtime = (field: string, order: number, value: number): NetworkMetricRuntime => ({
  metric_field: field,
  result_table_id: 'table',
  sort_order: order,
  value,
});

describe('network topology node color', () => {
  it('matches both fields and prefers the exact metric order', () => {
    expect(resolveNodeOuterColor(
      [metric('cpu', 1), metric('mem', 0)],
      [runtime('cpu', 0, 30), runtime('cpu', 1, 11), runtime('mem', 0, 19)],
    )).toBe('green');
    expect(resolveNodeOuterColor(
      [metric('cpu', 1)],
      [{ ...runtime('cpu', 1, 30), result_table_id: 'other' }],
    )).toBeNull();
  });

  it('falls back only when exactly one runtime matches the fields', () => {
    expect(resolveNodeOuterColor([metric('cpu', 1)], [runtime('cpu', 0, 30)])).toBe('red');
    expect(resolveNodeOuterColor(
      [metric('cpu', 1)],
      [runtime('cpu', 0, 30), runtime('cpu', 2, 30)],
    )).toBeNull();
  });

  it('compares numeric order values from saved dashboards even when serialized as strings', () => {
    const earlier = { ...metric('mem', 2), thresholds: [{ value: 10, color: 'blue' }] };
    const metrics = JSON.parse(JSON.stringify([metric('cpu', 10), earlier], (key, value) =>
      key === 'sort_order' ? String(value) : value
    ));
    expect(resolveNodeOuterColor(metrics, [runtime('cpu', 10, 12), runtime('mem', 2, 12)])).toBe('blue');
  });

  it('ignores errored values and resolves level ties by metric order', () => {
    expect(resolveNodeOuterColor(
      [metric('cpu', 1), { ...metric('mem', 0), thresholds: [{ value: 10, color: 'blue' }, { value: 20, color: 'purple' }] }],
      [runtime('cpu', 1, 30), runtime('mem', 0, 30)],
    )).toBe('purple');
    expect(resolveNodeOuterColor([metric('cpu', 0)], [{ ...runtime('cpu', 0, 30), status: 'error' }])).toBeNull();
  });
});
