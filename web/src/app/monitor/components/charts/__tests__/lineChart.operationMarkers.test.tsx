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

const chartData = [
  { time: 100, value1: 1 },
  { time: 200, value1: 2 }
];

describe('LineChart operationMarkers', () => {
  it('不传 operationMarkers 时不画操作竖线', () => {
    const { container } = render(<LineChart data={chartData} allowSelect={false} />);
    expect(container.querySelector('[data-operation-marker]')).toBeNull();
  });

  it('传入 operationMarkers 时按时间和文案画竖线', () => {
    const { container } = render(
      <LineChart
        data={chartData}
        allowSelect={false}
        operationMarkers={[{ time: 150, label: '认领' }]}
      />
    );
    const marker = container.querySelector('[data-operation-marker="150"]');
    expect(marker).toBeTruthy();
    expect(marker?.textContent).toContain('认领');
  });
});
