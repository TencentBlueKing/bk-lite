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

  it('相邻标记横向放不下时后一个向下错行，竖线位置不变', () => {
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
      configurable: true,
      get: () => 400
    });
    const start = 1_000_000;
    const hour = 3600;
    const { container } = render(
      <LineChart
        data={[
          { time: start, value1: 1 },
          { time: start + 50 * hour, value1: 2 }
        ]}
        allowSelect={false}
        xAxisDomain={[start, start + 50 * hour]}
        operationMarkers={[
          { time: start + 10 * hour, label: '认领' },
          { time: start + 10 * hour + 1800, label: '转派' },
          { time: start + 10 * hour + 2400, label: '关闭' }
        ]}
      />
    );
    const claimed = container.querySelector('[data-operation-marker="' + (start + 10 * hour) + '"]');
    const reassigned = container.querySelector(
      '[data-operation-marker="' + (start + 10 * hour + 1800) + '"]'
    );
    const closed = container.querySelector(
      '[data-operation-marker="' + (start + 10 * hour + 2400) + '"]'
    );
    expect(claimed?.getAttribute('data-operation-marker-row')).toBe('0');
    expect(reassigned?.getAttribute('data-operation-marker-row')).toBe('1');
    expect(closed?.getAttribute('data-operation-marker-row')).toBe('2');
    expect(Number(claimed?.getAttribute('y'))).toBeLessThan(Number(reassigned?.getAttribute('y')));
    expect(Number(reassigned?.getAttribute('y'))).toBeLessThan(Number(closed?.getAttribute('y')));
  });
});

