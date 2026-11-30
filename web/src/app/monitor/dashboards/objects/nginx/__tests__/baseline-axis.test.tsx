import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { axisTickValues, type AxisBounds } from '../../host/layered/thin-time-series';
import { NginxFocusTile } from '../layered/nginx-card';
import type { NginxSeriesItem } from '../layered/model';

const seen = vi.hoisted(() => ({ options: [] as Array<Record<string, any>> }));

vi.mock('../../../shared/widgets/useECharts', () => ({
  useECharts: (option: Record<string, any> | null) => {
    if (option) seen.options.push(option);
    return { containerRef: () => undefined, getInstance: () => null };
  }
}));

vi.mock('../layered/nginx-hint', () => ({
  NginxHint: () => null
}));

afterEach(() => {
  cleanup();
  seen.options.length = 0;
});

const zeros = (id: string, label: string): NginxSeriesItem => ({
  id,
  label,
  color: '#ff4d4f',
  reading: '',
  points: [
    { time: 1_700_000_000, value: 0 },
    { time: 1_700_000_060, value: 0 }
  ]
});

const uneven = (id: string, label: string): NginxSeriesItem => ({
  id,
  label,
  color: '#ff4d4f',
  reading: '',
  points: [
    { time: 1_700_000_000, value: 0 },
    { time: 1_700_000_060, value: 0.5 },
    { time: 1_700_000_120, value: 1.2 }
  ]
});

const yAxisOf = () => {
  const option = seen.options.at(-1);
  expect(option).toBeTruthy();
  const axis = option?.yAxis;
  expect(Array.isArray(axis)).toBe(false);
  return axis as { min: number; max: number; interval: number };
};

const expectEvenFromZero = (bounds: AxisBounds) => {
  expect(bounds.min).toBe(0);
  expect(bounds.interval).toBeGreaterThan(0);
  expect(Math.abs((bounds.max - bounds.min) % bounds.interval)).toBeLessThan(1e-8);
  const ticks = axisTickValues(bounds);
  expect(ticks[0]).toBe(0);
  expect(ticks.at(-1)).toBeCloseTo(bounds.max);
  ticks.slice(1).forEach((tick, index) => {
    expect(tick - ticks[index]).toBeCloseTo(bounds.interval);
  });
  return ticks;
};

describe('dropped rate and anomaly focus axes', () => {
  it('pins an all-zero line on 0 with an even 0–1 scale', () => {
    ['丢弃连接速率', '站点与上游异常'].forEach((label) => {
      seen.options.length = 0;
      render(
        <NginxFocusTile
          label={label}
          figure="0"
          baselineEvenAxis
          countAxis={label === '站点与上游异常'}
          series={[zeros('line', label)]}
          formatReading={(value) => String(value)}
        />
      );
      const axis = yAxisOf();
      expect(axis).toMatchObject({ min: 0, max: 1, interval: 1 });
      expectEvenFromZero(axis);
      const series = seen.options.at(-1)?.series?.[0];
      expect(series.data.every((point: [number, number | null]) => point[1] === 0)).toBe(true);
      expect(series.lineStyle?.shadowOffsetY).toBeUndefined();
    });
  });

  it('keeps ticks evenly spaced when the series peaks at 1.2', () => {
    render(
      <NginxFocusTile
        label="丢弃连接速率"
        figure="1.2"
        baselineEvenAxis
        series={[uneven('dropped', '丢弃连接速率')]}
        formatReading={(value) => String(value)}
      />
    );
    const ticks = expectEvenFromZero(yAxisOf());
    expect(ticks).not.toEqual([0, 0.5, 1.2]);
    expect(ticks.includes(1.2)).toBe(false);
  });

  it('leaves other focus cards on the padded axis', () => {
    render(
      <NginxFocusTile
        label="请求速率"
        figure="0"
        series={[zeros('requests', '请求速率')]}
        formatReading={(value) => String(value)}
      />
    );
    expect(yAxisOf().min).toBeLessThan(0);
  });
});
