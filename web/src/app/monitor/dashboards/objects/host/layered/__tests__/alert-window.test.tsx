import './nginx-match-media';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { ReactNode } from 'react';
import { cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { readAlertCreatedRange } from '@/app/monitor/utils/alertCreatedRange';
import HostAlertDrawer from '../host-alert-drawer';
import {
  activeHostAlertParams,
  buildHostAlertCenterHref,
  alertFirstSeenClock,
  hostAlertRecoveryLabel,
  overviewHostAlertParams
} from '../host-alert-list';

const getMonitorAlert = vi.fn();

vi.mock('@/app/monitor/api', () => ({
  default: () => ({ getMonitorAlert })
}));

vi.mock('@/app/monitor/hooks', () => ({
  useLevelList: () => [{ value: 'warning', label: '警告' }],
  useStateMap: () => ({ new: '新', recovered: '自动恢复', closed: '手动关闭' })
}));

vi.mock('@/hooks/useLocalizedTime', () => ({
  useLocalizedTime: () => ({ convertToLocalizedTime: (value: string) => value })
}));

vi.mock('next/link', () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>
}));

afterEach(() => {
  cleanup();
  getMonitorAlert.mockReset();
});

const start = Date.parse('2026-11-30T08:00:00.000Z');
const end = Date.parse('2026-11-30T08:15:00.000Z');

describe('host alert query window', () => {
  it('keeps the old fields when no window is passed', () => {
    expect(activeHostAlertParams('host-1', 1, 20)).toEqual({
      monitor_instance_id: 'host-1',
      status_in: 'new',
      page: 1,
      page_size: 20
    });
    expect(overviewHostAlertParams('host-1')).toEqual({
      monitor_instance_id: 'host-1',
      status_in: 'new',
      page: 1,
      page_size: 20
    });
    expect(buildHostAlertCenterHref('7', 'host-1')).toBe('/monitor/event/alert?objId=7&instanceId=host-1');
  });

  it('adds the created range and can drop status_in', () => {
    const window = { startMs: start, endMs: end };
    const params = activeHostAlertParams('host-1', 1, 20, { window });
    expect(params).toHaveProperty('status_in', 'new');
    expect(params.created_at_after).toBe(new Date(start).toISOString());
    expect(params.created_at_before).toBe(new Date(end).toISOString());
    const open = activeHostAlertParams('host-1', 1, 20, { window, allStatuses: true });
    expect(open).not.toHaveProperty('status_in');
    expect(open.created_at_after).toBe(params.created_at_after);
    expect(buildHostAlertCenterHref('7', 'host-1', window)).toContain('created_at_after=');
    expect(buildHostAlertCenterHref('7', 'host-1', window)).toContain('created_at_before=');
    expect(readAlertCreatedRange(new URLSearchParams(buildHostAlertCenterHref('7', 'host-1', window).split('?')[1]))).toEqual(window);
    expect(readAlertCreatedRange(new URLSearchParams('created_at_after=nope'))).toBeNull();
  });

  it('keeps host, mysql, redis, postgresql, mongodb and mssql on status_in=new', () => {
    const objects = resolve(process.cwd(), 'src/app/monitor/dashboards/objects');
    const overview = [
      ['host', 'host/category-layout.tsx'],
      ['redis', 'redis/layered/category-layout.tsx'],
      ['postgresql', 'postgresql/layered/category-layout.tsx'],
      ['mongodb', 'mongodb/layered/category-layout.tsx'],
      ['mssql', 'mssql/layered/category-layout.tsx']
    ] as const;
    const sharedAlerts = readFileSync(resolve(objects, 'common/use-database-alerts.ts'), 'utf8');
    overview.forEach(([name, file]) => {
      const layout = readFileSync(resolve(objects, file), 'utf8');
      if (name !== 'host') expect(layout, name).toContain('useDatabaseAlerts(');
      const text = name === 'host' ? layout : layout + sharedAlerts;
      const calls = [...text.matchAll(/overviewHostAlertParams\(([^)]*)\)/g)].map((match) => match[1]);
      expect(calls.length, name).toBeGreaterThan(0);
      calls.forEach((args) => {
        expect(args, name).not.toContain(',');
      });
      expect(text, name).not.toContain('allStatuses');
      expect(text, name).not.toContain('timeRange=');
    });
    const mysql = readFileSync(resolve(objects, 'mysql/layered/mysql-pro-layout.tsx'), 'utf8');
    expect(mysql).toContain('activeHostAlertParams(instanceId, page, pageSize)');
    expect(mysql).not.toMatch(/activeHostAlertParams\([^)]*allStatuses/);
    expect(mysql).not.toContain('allStatuses');
    expect(mysql).not.toContain('timeRange=');
    expect(overviewHostAlertParams('redis-1')).toHaveProperty('status_in', 'new');
    expect(activeHostAlertParams('mysql-1', 3, 50)).toHaveProperty('status_in', 'new');
  });

  it('formats the first-seen clock by calendar distance', () => {
    const now = new Date('2026-11-30T15:04:00.000Z');
    const format = (iso: string, pattern: string) => {
      const date = new Date(iso);
      const pad = (value: number) => String(value).padStart(2, '0');
      const token: Record<string, string> = {
        YYYY: String(date.getUTCFullYear()),
        MM: pad(date.getUTCMonth() + 1),
        DD: pad(date.getUTCDate()),
        HH: pad(date.getUTCHours()),
        mm: pad(date.getUTCMinutes())
      };
      return pattern.replace(/YYYY|MM|DD|HH|mm/g, (part) => token[part]);
    };
    expect(alertFirstSeenClock('2026-11-30T08:05:00.000Z', now, format)).toBe('08:05');
    expect(alertFirstSeenClock('2026-11-29T08:05:00.000Z', now, format)).toBe('11-29 08:05');
    expect(alertFirstSeenClock('2025-12-31T23:10:00.000Z', now, format)).toBe('2025-12-31 23:10');
    expect(alertFirstSeenClock('', now, format)).toBe('');
  });

  it('labels recovery only on the all-status path', () => {
    expect(hostAlertRecoveryLabel('new')).toBe('未恢复');
    expect(hostAlertRecoveryLabel('recovered')).toBe('已恢复');
    expect(hostAlertRecoveryLabel('closed')).toBe('已关闭');
    expect(hostAlertRecoveryLabel('other')).toBe('已恢复');
  });

  it('shows 未恢复 and 已恢复, and puts the range on the alert-center link', async () => {
    getMonitorAlert.mockResolvedValue({
      count: 2,
      results: [
        { id: 1, level: 'warning', content: 'still open', status: 'new', created_at: '2026-11-30T08:01:00Z' },
        { id: 2, level: 'warning', content: 'gone', status: 'recovered', created_at: '2026-11-30T08:02:00Z' },
        { id: 4, level: 'warning', content: 'shut', status: 'closed', created_at: '2026-11-30T08:03:00Z' }
      ]
    });
    render(
      <HostAlertDrawer
        open
        refreshKey={1}
        instanceId="nginx-a"
        monitorObjectId="7"
        timeRange={{ startMs: start, endMs: end }}
        allStatuses
        onClose={() => undefined}
        onCount={() => undefined}
      />
    );
    await waitFor(() => {
      expect(document.querySelector('[data-host-alert-status="未恢复"]')).toBeTruthy();
    });
    expect(document.querySelector('[data-host-alert-status="已恢复"]')).toBeTruthy();
    expect(document.querySelector('[data-host-alert-status="已关闭"]')).toBeTruthy();
    expect(document.body.textContent).not.toContain('自动恢复');
    const href = document.querySelector('a')?.getAttribute('href') || '';
    expect(href).toContain('created_at_after=');
    expect(href).toContain('created_at_before=');
    expect(getMonitorAlert.mock.calls[0][0]).not.toHaveProperty('status_in');
    cleanup();

    getMonitorAlert.mockResolvedValue({
      count: 1,
      results: [
        { id: 3, level: 'warning', content: 'fresh', status: 'new', created_at: '2026-11-30T08:01:00Z' }
      ]
    });
    render(
      <HostAlertDrawer
        open
        refreshKey={2}
        instanceId="host-1"
        onClose={() => undefined}
        onCount={() => undefined}
      />
    );
    await waitFor(() => {
      expect(document.querySelector('[data-host-alert-status="新"]')).toBeTruthy();
    });
    expect(document.body.textContent).not.toContain('未恢复');
    expect(getMonitorAlert.mock.calls.at(-1)?.[0].status_in).toBe('new');
    expect(getMonitorAlert.mock.calls.at(-1)?.[0]).not.toHaveProperty('created_at_after');
  });
});
