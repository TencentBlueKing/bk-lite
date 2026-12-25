import React from 'react';
import { render, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Component from '../eventBar';

vi.mock('antd', () => ({
  Tooltip: ({ title, children }: { title: string; children: React.ReactNode }) => (
    <span data-title={title}>{children}</span>
  ),
}));
vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (value: string, pattern: string) =>
      pattern + ':' + Date.parse(value) / 1000,
  }),
}));

afterEach(cleanup);

const events = [
  { created_at: '2024-01-01T00:00:00Z', value: 1, level: 'critical' },
  { created_at: '2024-01-01T00:01:00Z', value: 2, level: 'warning' },
  { created_at: '2024-01-01T00:02:00Z', value: 3, level: 'error' },
];

describe('monitor event bar', () => {
  it('keeps reverse order, the time format, and severity colors', () => {
    const minTime = Date.parse(events[0].created_at) / 1000;
    const { container } = render(
      <Component eventData={events.map((event) => ({ ...event }))} minTime={minTime} maxTime={minTime} />
    );
    const bars = [...container.querySelectorAll('[data-title]')];
    expect(bars.map((bar) => bar.getAttribute('data-title'))).toEqual([
      `YYYY-MM-DD HH:mm:ss:${minTime + 120} 3.00`,
      `YYYY-MM-DD HH:mm:ss:${minTime + 60} 2.00`,
      `YYYY-MM-DD HH:mm:ss:${minTime} 1.00`,
    ]);
    expect(bars.map((bar) => (bar.firstElementChild as HTMLElement).style.backgroundColor)).toEqual([
      'rgb(217, 112, 7)',
      'rgb(255, 173, 66)',
      'rgb(244, 59, 44)',
    ]);
  });

  it('filters events outside the selected range', () => {
    const minTime = Date.parse(events[1].created_at) / 1000;
    const { container } = render(
      <Component eventData={events.map((event) => ({ ...event }))} minTime={minTime} maxTime={minTime + 30} />
    );
    expect([...container.querySelectorAll('[data-title]')].map((bar) => bar.getAttribute('data-title'))).toEqual([
      `HH:mm:ss:${minTime} 2.00`,
    ]);
  });

  it('groups from the end and resolves equal values by the latest timestamp', () => {
    const minTime = Date.parse(events[0].created_at) / 1000;
    const data = events.map((event, index) => ({ ...event, value: index === 0 ? 1 : 5 }));
    const { container } = render(<Component eventData={data} minTime={minTime} maxTime={minTime + 300} />);
    expect([...container.querySelectorAll('[data-title]')].map((bar) => bar.getAttribute('data-title'))).toEqual([
      `HH:mm:ss:${minTime + 120} 5.00`,
    ]);
  });
});
