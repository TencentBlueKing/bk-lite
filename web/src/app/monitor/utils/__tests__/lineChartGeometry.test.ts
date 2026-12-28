import { describe, expect, it } from 'vitest';
import {
  buildNiceAxis,
  formatAxisNumber,
  getThresholdLabelOffsets,
  getYAxisDomain
} from '../lineChartGeometry';

describe('line chart geometry', () => {
  it('rounds axis steps and labels the same way for both charts', () => {
    expect(buildNiceAxis([-13.5, 18.1], 4)).toEqual({
      domain: [-20, 20],
      ticks: [-20, 0, 20]
    });
    expect(buildNiceAxis([0, 'auto'], 4)).toEqual({
      domain: [0, 1],
      ticks: [0, 0.5, 1]
    });
    expect(formatAxisNumber(3.129)).toBe('3.13');
    expect(formatAxisNumber(Infinity)).toBe('');
  });

  it('keeps zero data visible and expands the range for upper thresholds', () => {
    expect(getYAxisDomain([{ value1: 0 }], ['value1'], [])).toEqual([0, 1]);
    expect(getYAxisDomain(
      [{ value1: 2 }, { value1: 8 }],
      ['value1'],
      [{ value: 15, method: '>' }]
    )).toEqual([1.28, 17]);
  });

  it('includes lower thresholds without adding upper shading space', () => {
    expect(getYAxisDomain(
      [{ value1: 2 }, { value1: 8 }],
      ['value1'],
      [{ value: -3, method: '<=' }]
    )).toEqual([-3, 8.72]);
  });

  it('separates adjacent threshold labels near the top and bottom', () => {
    const upper = getThresholdLabelOffsets(
      [9, 8.8, 8.6].map((numValue) => ({ numValue, uniqueKey: String(numValue) })),
      180,
      [0, 10]
    );
    expect(upper['9']).toBe(-9);
    expect(upper['8.8']).toBeCloseTo(8.2);
    expect(upper['8.6']).toBeCloseTo(25.4);

    const lower = getThresholdLabelOffsets(
      [0.3, 0.2, 0.1].map((numValue) => ({ numValue, uniqueKey: String(numValue) })),
      100,
      [0, 10]
    );
    expect(lower['0.3']).toBeCloseTo(-48.2);
    expect(lower['0.2']).toBeCloseTo(-28.8);
    expect(lower['0.1']).toBeCloseTo(-9.4);
  });
});
