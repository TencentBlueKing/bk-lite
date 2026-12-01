import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { axisTickValues, type AxisBounds } from '../../host/layered/thin-time-series';
import { NginxChartCard, NginxFocusTile } from '../layered/nginx-card';
import { formatPerSecond } from '../layered/format';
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

const peaked = (id: string, label: string, value: number): NginxSeriesItem => ({
  id,
  label,
  color: '#ff4d4f',
  reading: '',
  points: [
    { time: 1_700_000_000, value: 0 },
    { time: 1_700_000_060, value }
  ]
});

const yAxisOf = () => {
  const option = seen.options.at(-1);
  expect(option).toBeTruthy();
  const axis = option?.yAxis;
  expect(Array.isArray(axis)).toBe(false);
  return axis as AxisBounds & {
    minInterval?: number;
    axisLabel?: { formatter?: (value: number) => string };
  };
};

const formattedLabels = (axis: AxisBounds & { axisLabel?: { formatter?: (value: number) => string } }) => {
  const format = axis.axisLabel?.formatter;
  expect(typeof format).toBe('function');
  return axisTickValues(axis)
    .map((tick) => format!(tick))
    .filter((label) => label !== '');
};

describe('dropped rate and anomaly focus axes', () => {
  it('draws 0, 0.5 and 1 on an all-zero rate card, and 0 and 1 on an all-zero count card', () => {
    render(
      <NginxFocusTile
        label="丢弃连接速率"
        figure="0"
        baselineEvenAxis
        series={[zeros('dropped', '丢弃连接速率')]}
        formatReading={(value) => String(value)}
      />
    );
    const rate = yAxisOf();
    expect(rate).toMatchObject({ min: 0, max: 1, interval: 0.5 });
    expect(rate.minInterval).toBeUndefined();
    expect(axisTickValues(rate)).toEqual([0, 0.5, 1]);
    const rateSeries = seen.options.at(-1)?.series?.[0];
    expect(rateSeries.data.every((point: [number, number | null]) => point[1] === 0)).toBe(true);
    expect(rateSeries.lineStyle?.shadowOffsetY).toBeUndefined();

    seen.options.length = 0;
    render(
      <NginxFocusTile
        label="站点与上游异常"
        figure="0"
        baselineEvenAxis
        countAxis
        series={[zeros('anomaly', '站点与上游异常')]}
        formatReading={(value) => String(value)}
      />
    );
    const count = yAxisOf();
    expect(count).toMatchObject({ min: 0, max: 1, interval: 1, minInterval: 1 });
    expect(axisTickValues(count)).toEqual([0, 1]);
    expect(axisTickValues(count).every((tick) => Number.isInteger(tick))).toBe(true);
  });

  it('falls back to the padded axis for a small non-zero peak', () => {
    [0.13, 0.14, 0.3].forEach((value) => {
      seen.options.length = 0;
      render(
        <NginxChartCard
          title="丢弃连接速率"
          hideSingleLegend
          baselineEvenAxis
          floor={1}
          items={[peaked('dropped', '丢弃连接速率', value)]}
          formatReading={(sample) => formatPerSecond(sample, '次')}
        />
      );
      const axis = yAxisOf();
      const labels = formattedLabels(axis);
      expect(labels.length).toBeGreaterThan(0);
      expect(new Set(labels).size).toBe(labels.length);
      expect(labels.filter((label) => label.startsWith('0.1'))).toHaveLength(
        labels.some((label) => label.startsWith('0.1')) ? 1 : 0
      );
      expect(axis.max).toBeGreaterThan(value);
      if (value === 0.3) expect(axis.max).toBeGreaterThan(0.3);
      cleanup();
    });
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
