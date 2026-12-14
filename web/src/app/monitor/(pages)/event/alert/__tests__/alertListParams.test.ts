import { describe, expect, it } from 'vitest';

import { activeHostAlertParams } from '@/app/monitor/dashboards/objects/host/layered/host-alert-list';
import { buildMonitorAlertListParams, type AlertListQueryInput } from '../alertListParams';

const start = Date.parse('2026-11-30T08:00:00.000Z');
const end = Date.parse('2026-11-30T08:15:00.000Z');

const input = (patch: Partial<AlertListQueryInput> = {}): AlertListQueryInput => ({
  tab: 'activeAlarms',
  filters: { level: [], state: [] },
  mine: false,
  recentTimeRange: [start, end],
  objectId: '7',
  searchText: '',
  page: 1,
  pageSize: 20,
  instanceId: '',
  createdFromUrl: false,
  ...patch
});

describe('alert center list params', () => {
  it('matches the old request byte for byte when the url has no created range', () => {
    const active = buildMonitorAlertListParams(input());
    expect(JSON.stringify(active)).toBe(JSON.stringify({
      status_in: 'new',
      level_in: '',
      monitor_object_id: '7',
      content: '',
      page: 1,
      page_size: 20,
      created_at_after: '',
      created_at_before: ''
    }));

    const scoped = buildMonitorAlertListParams(input({
      mine: true,
      instanceId: 'nginx-a',
      searchText: 'disk',
      filters: { level: ['critical'], state: ['new'] },
      objectId: 'all',
      page: 2,
      pageSize: 50
    }));
    expect(JSON.stringify(scoped)).toBe(JSON.stringify({
      status_in: 'new',
      level_in: 'critical',
      monitor_object_id: '',
      content: 'disk',
      page: 2,
      page_size: 50,
      created_at_after: '',
      created_at_before: '',
      my_alert: 1,
      monitor_instance_id: 'nginx-a'
    }));

    const history = buildMonitorAlertListParams(input({ tab: 'historicalAlarms' }));
    expect(JSON.stringify(history)).toBe(JSON.stringify({
      status_in: 'recovered,closed',
      level_in: '',
      monitor_object_id: '7',
      content: '',
      page: 1,
      page_size: 20,
      created_at_after: new Date(start).toISOString(),
      created_at_before: new Date(end).toISOString()
    }));
  });

  it('drops status_in on the active tab when the url window is valid, and keeps the nginx instance and range', () => {
    const nginx = activeHostAlertParams('nginx-a', 1, 20, {
      window: { startMs: start, endMs: end },
      allStatuses: true
    });
    const center = buildMonitorAlertListParams(input({
      createdFromUrl: true,
      instanceId: 'nginx-a'
    }));
    expect(center).not.toHaveProperty('status_in');
    expect(center.created_at_after).toBe(nginx.created_at_after);
    expect(center.created_at_before).toBe(nginx.created_at_before);
    expect(center.monitor_instance_id).toBe(nginx.monitor_instance_id);
    expect(center.monitor_object_id).toBe('7');
    expect(JSON.stringify(center)).toBe(JSON.stringify({
      level_in: '',
      monitor_object_id: '7',
      content: '',
      page: 1,
      page_size: 20,
      created_at_after: nginx.created_at_after,
      created_at_before: nginx.created_at_before,
      monitor_instance_id: 'nginx-a'
    }));

    const history = buildMonitorAlertListParams(input({
      tab: 'historicalAlarms',
      createdFromUrl: true,
      instanceId: 'nginx-a'
    }));
    expect(history.status_in).toBe('recovered,closed');
    expect(history.created_at_after).toBe(nginx.created_at_after);
  });
});
