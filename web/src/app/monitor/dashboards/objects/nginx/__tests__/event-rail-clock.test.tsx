import './install-match-media';
import { cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import EventsRail, { type HostAlertRailEvent } from '../../host/layered/events-rail';

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({
    convertToLocalizedTime: (iso: string, pattern = 'YYYY-MM-DD HH:mm:ss') => {
      const date = new Date(iso);
      const pad = (value: number) => String(value).padStart(2, '0');
      const token: Record<string, string> = {
        YYYY: String(date.getUTCFullYear()),
        MM: pad(date.getUTCMonth() + 1),
        DD: pad(date.getUTCDate()),
        HH: pad(date.getUTCHours()),
        mm: pad(date.getUTCMinutes()),
        ss: pad(date.getUTCSeconds())
      };
      return pattern.replace(/YYYY|MM|DD|HH|mm|ss/g, (part) => token[part]);
    }
  })
}));

vi.mock('@/app/monitor/dashboards/shared/utils/content-i18n', () => ({
  useDashboardText: () => ({ t: (_id: string, fallback?: string) => fallback ?? _id })
}));

const events: HostAlertRailEvent[] = [
  {
    id: 'today',
    alertId: 'today',
    at: '2026-11-30T08:05:00.000Z',
    action: 'triggered',
    level: 'warning',
    status: 'new',
    summary: '当天',
    detail: '当天'
  },
  {
    id: 'day',
    alertId: 'day',
    at: '2026-11-29T08:05:00.000Z',
    action: 'triggered',
    level: 'warning',
    status: 'closed',
    summary: '跨天',
    detail: '跨天'
  },
  {
    id: 'year',
    alertId: 'year',
    at: '2025-12-31T23:10:00.000Z',
    action: 'triggered',
    level: 'warning',
    status: 'closed',
    summary: '跨年',
    detail: '跨年'
  }
];

describe('nginx event rail clock', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-30T15:04:00.000Z'));
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('uses the drawer first-seen clock for today, another day, and another year', () => {
    const view = render(<EventsRail events={events} firstSeenClock />);
    const text = view.container.textContent ?? '';
    expect(text).toContain('08:05');
    expect(text).toContain('11-29 08:05');
    expect(text).toContain('2025-12-31 23:10');
  });

  it('keeps the old hour-only clock when the flag is off', () => {
    const view = render(<EventsRail events={events} />);
    const text = view.container.textContent ?? '';
    expect(text).toContain('08:05');
    expect(text).toContain('23:10');
    expect(text).not.toContain('11-29');
    expect(text).not.toContain('2025-12-31');
  });
});
