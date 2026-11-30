import { describe, expect, it } from 'vitest';

import {
  axisTickValues,
  flatDomainBounds,
  focusPaddedAxisBounds,
  formatAxisTick,
  formatPlainTick,
  layoutValueAxis,
  nonNegativeCountBounds,
  plainTickLabels,
  readableAxisBounds
} from '../thin-time-series';

const fractionLength = (text: string) => {
  const match = text.match(/\.(\d+)/);
  return match ? match[1].length : 0;
};

describe('formatPlainTick', () => {
  it('keeps non-count ticks to one decimal and drops irregular floats', () => {
    expect(formatPlainTick(208.815)).not.toBe('208.815');
    expect(formatPlainTick(208.18708333333334)).not.toContain('208.18708333333334');
    [208.815, 208.18708333333334, 12.25, 30080.4, 0, 10].forEach((value) => {
      expect(fractionLength(formatPlainTick(value))).toBeLessThanOrEqual(1);
    });
    expect(formatAxisTick(208.815, 'byteps')).not.toMatch(/208\.815/);
    expect(formatAxisTick(208.18708333333334, 'ms')).not.toMatch(/208\.18708333333334/);
    expect(fractionLength(formatAxisTick(208.815, 'byteps').replace(/[^\d.]/g, ''))).toBeLessThanOrEqual(1);
  });

  it('nice-steps a traffic-like series instead of printing 208.815', () => {
    const bounds = readableAxisBounds([0, 120.4, 208.18708333333334], 'byteps');
    expect(bounds).toBeTruthy();
    const steps = Math.round((bounds!.max - bounds!.min) / bounds!.interval);
    for (let index = 0; index <= steps; index += 1) {
      const label = formatAxisTick(bounds!.min + bounds!.interval * index, 'byteps', bounds!.max);
      expect(label).not.toMatch(/208\.815/);
      expect(label).not.toMatch(/\d+\.\d{2,}/);
    }
  });
});

const labelsAreDistinct = (labels: string[]) => {
  expect(labels.length).toBeGreaterThan(1);
  labels.slice(1).forEach((label, index) => {
    expect(label).not.toBe(labels[index]);
  });
};

const noNegativeLabel = (labels: string[]) => {
  labels.forEach((label) => {
    expect(label.startsWith('-')).toBe(false);
  });
};

describe('focusPaddedAxisBounds', () => {
  it('lifts an all-zero focus series off the floor without a negative tick', () => {
    const bounds = focusPaddedAxisBounds([0, 0, 0]);
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBeLessThan(0);
    expect(bounds!.max).toBeGreaterThan(0);
    expect(bounds!.min === 0 && bounds!.max === 1).toBe(false);
    const labels = plainTickLabels(bounds!);
    noNegativeLabel(labels);
    expect(labels).toContain('0');
    const placed = (0 - bounds!.min) / (bounds!.max - bounds!.min);
    expect(placed).toBeGreaterThan(0.2);
    expect(placed).toBeLessThan(0.8);
  });

  it('does not pin a near-zero series to a 0-1 axis', () => {
    const bounds = focusPaddedAxisBounds([0, 0.002, 0.001]);
    expect(bounds).toBeTruthy();
    expect(bounds!.max).toBeLessThan(1);
    expect(bounds!.min === 0 && bounds!.max === 1).toBe(false);
    const span = bounds!.max - bounds!.min;
    const used = 0.002 - bounds!.min;
    expect(used / span).toBeGreaterThan(0.2);
    expect(used / span).toBeLessThan(0.95);
    const labels = plainTickLabels(bounds!);
    noNegativeLabel(labels);
    expect(labels).toContain('0');
    labelsAreDistinct(labels);
  });

  it('pads a moving series instead of forcing the baseline to 0', () => {
    const bounds = focusPaddedAxisBounds([10, 12, 11]);
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBeGreaterThan(0);
    expect(bounds!.min).toBeLessThan(10);
    expect(bounds!.max).toBeGreaterThan(12);
    labelsAreDistinct(plainTickLabels(bounds!));
  });

  it('keeps small rate ticks readable instead of repeating one label', () => {
    [[0.1, 0.13, 0.12, 0.14], [0.09, 0.13, 0.11], [0.03, 0.04, 0.035, 0.042]].forEach((samples) => {
      const bounds = focusPaddedAxisBounds(samples, 'cps');
      expect(bounds).toBeTruthy();
      const labels = plainTickLabels(bounds!);
      noNegativeLabel(labels);
      labelsAreDistinct(labels);
      expect(new Set(labels).size).toBe(labels.length);
    });
  });
});

describe('count and percent axes', () => {
  it('draws integer ticks for a small session count and keeps zero', () => {
    const bounds = nonNegativeCountBounds([2, 2, 2]);
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBe(0);
    const labels = plainTickLabels(bounds!);
    expect(labels.every((label) => /^-?\d+$/.test(label))).toBe(true);
    expect(labels).toContain('0');
    expect(labels).toContain('2');
    expect(labels.join(' ')).not.toContain('.');
  });

  it('lifts an all-zero count without a negative tick', () => {
    const bounds = focusPaddedAxisBounds([0, 0, 0], 'counts');
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBeLessThan(0);
    const labels = plainTickLabels(bounds!);
    noNegativeLabel(labels);
    expect(labels).toContain('0');
    expect(labels.every((label) => /^-?\d+$/.test(label))).toBe(true);
    const placed = (0 - bounds!.min) / (bounds!.max - bounds!.min);
    expect(placed).toBeGreaterThan(0.2);
  });

  it('does not pull a far count series down to 0', () => {
    const bounds = nonNegativeCountBounds([1000, 1002, 1005]);
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBeGreaterThan(0);
    expect(bounds!.max).toBeGreaterThanOrEqual(1005);
    expect(axisTickValues(bounds!).every((value) => Number.isInteger(value))).toBe(true);
    const labels = plainTickLabels(bounds!);
    expect(labels.every((label) => /^-?[\d,]+$/.test(label))).toBe(true);
    labelsAreDistinct(labels);
  });

  it('caps a full hit-rate axis at 100', () => {
    const bounds = readableAxisBounds([100, 100, 100], 'percent');
    expect(bounds).toBeTruthy();
    expect(bounds!.max).toBeLessThanOrEqual(100);
    expect(bounds!.min).toBeGreaterThanOrEqual(0);
    expect(plainTickLabels(bounds!).some((label) => label.startsWith('12'))).toBe(false);
  });

  it('leaves a percent series above 100 uncapped', () => {
    const bounds = readableAxisBounds([0, 80, 150], 'percent');
    expect(bounds).toBeTruthy();
    expect(bounds!.max).toBeGreaterThanOrEqual(150);
  });
});

describe('layoutValueAxis', () => {
  it('lifts a zero diagnostic series to the 10ms floor without negative labels', () => {
    const bounds = layoutValueAxis({
      samples: [0, 0, 0],
      unit: 'none',
      pinAxisZero: true,
      axisFloor: 10
    });
    expect(bounds).toBeTruthy();
    expect(bounds!.max).toBeGreaterThanOrEqual(10);
    expect(bounds!.min).toBeLessThan(0);
    const labels = plainTickLabels(bounds!);
    noNegativeLabel(labels);
    expect(labels).toContain('0');
    labelsAreDistinct(labels);
  });

  it('lifts a zero drop-rate series off the 0-1 floor', () => {
    const bounds = layoutValueAxis({
      samples: [0, 0, 0],
      unit: 'none',
      pinAxisZero: true,
      axisFloor: 1
    });
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBeLessThan(0);
    const labels = plainTickLabels(bounds!);
    noNegativeLabel(labels);
    expect(labels).toContain('0');
    const placed = (0 - bounds!.min) / (bounds!.max - bounds!.min);
    expect(placed).toBeGreaterThan(0.2);
  });

  it('keeps a traffic series on a 0-based axis when the samples already have range', () => {
    const samples = [0, 120.4, 208.18708333333334];
    const bounds = layoutValueAxis({
      samples,
      unit: 'none',
      pinAxisZero: true,
      axisFloor: 1
    });
    expect(bounds).toBeTruthy();
    expect(bounds!.min).toBe(0);
    expect(bounds!.max).toBeGreaterThanOrEqual(208);
    expect(plainTickLabels(bounds!)).toEqual(['0', '100', '200', '300']);
    const labels = plainTickLabels(bounds!);
    labels.forEach((label) => {
      expect(label).not.toMatch(/208\.815/);
      expect(label).not.toMatch(/\d+\.\d{2,}/);
    });
    labelsAreDistinct(labels);
  });

  it('keeps a busy rate trend starting at 0', () => {
    const bounds = layoutValueAxis({
      samples: [129, 180, 217],
      unit: 'cps',
      numericAxis: true,
      useSparse: true
    });
    expect(bounds?.min).toBe(0);
    expect(bounds!.max).toBeGreaterThanOrEqual(217);
  });

  it('lifts an all-zero focus rate and keeps a hit rate inside 0-100', () => {
    const dropped = layoutValueAxis({
      samples: [0, 0, 0],
      unit: 'cps',
      numericAxis: true,
      useSparse: true
    });
    expect(dropped!.min).toBeLessThan(0);
    noNegativeLabel(plainTickLabels(dropped!));
    expect(plainTickLabels(dropped!)).toContain('0');

    const hit = layoutValueAxis({
      samples: [100, 100, 100],
      unit: 'percent',
      numericAxis: true,
      useSparse: false
    });
    expect(hit!.max).toBeLessThanOrEqual(100);
    expect(hit!.min).toBe(0);
  });
});

describe('flatDomainBounds', () => {
  it('gives a zero millisecond series at least 10 and keeps the zero line inset', () => {
    const bounds = flatDomainBounds(10, 'none');
    expect(bounds.max).toBeGreaterThanOrEqual(10);
    expect(bounds.min).toBeLessThan(0);
    const labels = plainTickLabels(bounds);
    noNegativeLabel(labels);
    expect(labels).toContain('0');
    labelsAreDistinct(labels);
    const placed = (0 - bounds.min) / (bounds.max - bounds.min);
    expect(placed).toBeGreaterThan(0.2);
    expect(placed).toBeLessThan(0.8);
  });
});
