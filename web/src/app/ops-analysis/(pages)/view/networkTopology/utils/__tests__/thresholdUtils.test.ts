import { describe, expect, it } from 'vitest';

import { pickDeepestThresholdHit, pickThresholdLevel } from '../thresholdUtils';

describe('network topology threshold selection', () => {
  const thresholds = [
    { value: 20, color: 'red' },
    { value: 10, color: 'green' },
    { value: 20, color: 'purple' },
    { value: Number.NaN, color: 'ignored' },
  ];

  it.each([
    [0, 0, 'green'],
    [10, 0, 'green'],
    [19, 0, 'green'],
    [20, 2, 'purple'],
    [30, 2, 'purple'],
  ])('selects the deepest ordered threshold for %s', (value, level, color) => {
    expect(pickThresholdLevel(thresholds, value)).toBe(level);
    expect(pickDeepestThresholdHit(thresholds, value)).toEqual({ level, color });
  });

  it('keeps empty and invalid thresholds absent', () => {
    expect(pickThresholdLevel([], 10)).toBe(-1);
    expect(pickDeepestThresholdHit([], 10)).toBeNull();
    expect(pickDeepestThresholdHit([{ value: Number.NaN, color: 'red' }], 10)).toBeNull();
  });
});
