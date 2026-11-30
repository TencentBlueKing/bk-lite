import { describe, expect, it } from 'vitest';

import { NGINX_HINTS } from '../layered/hints';
import {
  NGINX_ALERT_DRAWER_COPY,
  nginxAlertWindow,
  nginxDrawerAlertParams,
  nginxOverviewAlertParams
} from '../layered/nginx-alert-query';
import { NGINX_CARD_QUERIES } from '../layered/query-phase';

const start = Date.parse('2026-11-30T08:00:00.000Z');
const end = Date.parse('2026-11-30T08:15:00.000Z');

describe('nginx alert window', () => {
  it('uses the drawer copy for the selected range', () => {
    expect(NGINX_ALERT_DRAWER_COPY).toEqual({
      footerHint: '这里列出所选时间范围内的告警。',
      emptyCopy: '所选时间范围内无告警',
      emptyHint: '这条 Nginx 在所选时间范围内没有告警。'
    });
    expect(NGINX_HINTS.alerts.body).toContain('时间范围');
    expect(NGINX_HINTS.alerts.body).not.toContain('仍未恢复');
  });

  it('shares created_at and drops status_in between the KPI and the drawer', () => {
    const window = { startMs: start, endMs: end };
    const overview = nginxOverviewAlertParams('nginx-a', window);
    const drawer = nginxDrawerAlertParams('nginx-a', 2, 50, window);
    expect(overview).not.toHaveProperty('status_in');
    expect(drawer).not.toHaveProperty('status_in');
    expect(overview.created_at_after).toBe(drawer.created_at_after);
    expect(overview.created_at_before).toBe(drawer.created_at_before);
    expect(overview.created_at_after).toBe(new Date(start).toISOString());
    expect(overview.created_at_before).toBe(new Date(end).toISOString());
    expect(drawer.page).toBe(2);
    expect(drawer.page_size).toBe(50);
    expect(NGINX_CARD_QUERIES.sitesTable).toContain('starRequestRate');
  });

  it('follows the selected span, and a frozen query of the same span', () => {
    const quarter = nginxAlertWindow({ timeRange: [], originValue: 15 }, null);
    const week = nginxAlertWindow({ timeRange: [], originValue: 10080 }, null);
    expect(quarter).not.toBeNull();
    expect(week).not.toBeNull();
    const quarterSpan = (quarter!.endMs - quarter!.startMs) / 60_000;
    const weekSpan = (week!.endMs - week!.startMs) / 60_000;
    expect(quarterSpan).toBeGreaterThan(14);
    expect(quarterSpan).toBeLessThan(16);
    expect(weekSpan).toBeGreaterThan(10070);
    expect(weekSpan).toBeLessThan(10090);
    expect(quarter!.startMs).not.toBe(week!.startMs);

    const frozenStart = start - 60_000;
    const frozen = nginxAlertWindow(
      { timeRange: [], originValue: 15 },
      { startMs: frozenStart, endMs: frozenStart + 15 * 60_000 }
    );
    expect(frozen).toEqual({ startMs: frozenStart, endMs: frozenStart + 15 * 60_000 });
  });
});
