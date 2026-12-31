import React from 'react';
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import LineChart from '../lineChart';

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string) => value
  })
}));

vi.mock('@/app/monitor/hooks', () => ({
  useLevelList: () => []
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key
  })
}));

vi.mock('../customTooltips', () => ({
  default: () => null
}));

vi.mock('recharts', async () => {
  const React = await import('react');
  const actual = await vi.importActual<typeof import('recharts')>('recharts');
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
      <div>
        {React.cloneElement(children as React.ReactElement, {
          width: 400,
          height: 250
        })}
      </div>
    )
  };
});

afterEach(cleanup);

const START = 1_767_225_600;

const mixedDownsampledSeries = () => {
  const points = [];
  for (let offset = 0; offset <= 30 * 60; offset += 60) {
    points.push({ time: START + offset, value1: 1 });
  }
  for (let offset = 40 * 60; offset <= 24 * 3600; offset += 600) {
    points.push({ time: START + offset, value1: 1 });
  }
  for (let offset = 25 * 3600; offset <= 50 * 3600; offset += 3600) {
    points.push({ time: START + offset, value1: 1 });
  }
  return points;
};

const alertGapThreshold = (
  _previousTime: number,
  nextTime: number,
  medianInterval: number
) => {
  const duration = nextTime - START;
  const medianThreshold = medianInterval * 2;
  if (duration < 30 * 60) {
    return medianThreshold;
  }
  const bucket = duration < 24 * 3600 ? 600 : 3600;
  return Math.max(medianThreshold, bucket * 2);
};

describe('LineChart gapBreakThreshold', () => {
  it('不传新 prop 时，降频稀疏点仍画成断档', () => {
    const { container } = render(
      <LineChart data={mixedDownsampledSeries()} allowSelect={false} />
    );
    expect(container.querySelectorAll('.recharts-reference-area').length).toBeGreaterThan(0);
  });

  it('传入告警门槛后，三档连续序列不涂空窗底色', () => {
    const { container } = render(
      <LineChart
        data={mixedDownsampledSeries()}
        allowSelect={false}
        gapBreakThreshold={alertGapThreshold}
      />
    );
    expect(container.querySelectorAll('.recharts-reference-area').length).toBe(0);
  });
});
