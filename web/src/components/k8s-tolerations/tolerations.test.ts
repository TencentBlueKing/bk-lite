import { describe, expect, it } from 'vitest';
import {
  DEFAULT_K8S_DAEMONSET_TOLERATIONS,
  toRequestTolerations,
  validateK8sDaemonSetTolerations,
  type K8sDaemonSetToleration,
} from './tolerations';

describe('DaemonSet tolerations', () => {
  it('keeps webhook defaults distinct from an explicitly empty list', () => {
    expect(toRequestTolerations(undefined)).toBeNull();
    expect(toRequestTolerations(null)).toBeNull();
    expect(toRequestTolerations([])).toEqual([]);
    expect(toRequestTolerations(DEFAULT_K8S_DAEMONSET_TOLERATIONS)).toEqual([
      { key: 'node-role.kubernetes.io/control-plane', effect: 'NoSchedule' },
      { key: 'node-role.kubernetes.io/master', effect: 'NoSchedule' },
    ]);
  });

  it('preserves order and duplicate keys, omitting only empty values', () => {
    const row: K8sDaemonSetToleration = { key: 'tier', effect: 'NoExecute' };
    expect(toRequestTolerations([{ ...row, value: '' }, { ...row, value: '0' }])).toEqual([
      row, { ...row, value: '0' },
    ]);
    expect(validateK8sDaemonSetTolerations(Array(16).fill(row))).toBeNull();
    expect(validateK8sDaemonSetTolerations(Array(17).fill(row))).toBe('tooMany');
  });

  it.each([
    ['', 'keyRequired'],
    ['example.com/app/extra', 'keyInvalid'],
    ['Example.com/app', 'keyInvalid'],
    ['env__name', 'placeholderReserved'],
    ['example.com/Workload_1', null],
  ])('validates the key %s', (key, result) => {
    expect(validateK8sDaemonSetTolerations([{ key: key!, effect: 'NoSchedule' }])).toBe(result);
  });
});
