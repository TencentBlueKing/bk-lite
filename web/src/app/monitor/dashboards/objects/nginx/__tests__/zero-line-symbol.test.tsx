import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { NginxChartCard } from '../layered/nginx-card';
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

const points = (value: number): NginxSeriesItem['points'] => [
  { time: 1_700_000_000, value },
  { time: 1_700_000_060, value },
  { time: 1_700_000_120, value }
];

const series = (id: string, label: string, color: string, value: number): NginxSeriesItem => ({
  id,
  label,
  color,
  reading: '',
  points: points(value)
});

const readingSeries = () => {
  const option = seen.options.at(-1);
  const rows = option?.series as Array<Record<string, any>> | undefined;
  return rows?.find((item) => item.name === '读取');
};

describe('读取、写入与等待全 0 折线', () => {
  it('全 0 的读取线不画常显圆点，悬浮才用圆点', () => {
    render(
      <NginxChartCard
        title="读取、写入与等待"
        unit="个"
        countAxis
        floor={1}
        formatReading={(value) => String(value)}
        items={[
          series('reading', '读取', '#52c41a', 0),
          series('writing', '写入', '#fa8c16', 4),
          series('waiting', '等待', '#722ed1', 2)
        ]}
      />
    );
    const reading = readingSeries();
    expect(reading).toBeTruthy();
    expect(reading?.type).toBe('line');
    expect(reading?.showSymbol).toBe(false);
    expect(reading?.showAllSymbol).not.toBe(true);
    expect(reading?.symbol).toBe('circle');
    expect(reading?.lineStyle?.width).toBe(2);
    expect(reading?.lineStyle?.shadowOffsetY).toBeUndefined();
    expect(reading?.lineStyle?.shadowColor).toBeUndefined();
    expect(reading?.lineStyle?.shadowBlur).toBeUndefined();
  });
});
