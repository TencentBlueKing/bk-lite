import { useState } from 'react';
import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import { readAlertCreatedRange } from '@/app/monitor/utils/alertCreatedRange';
import { buildMonitorAlertListParams, type AlertListQueryInput } from '../alertListParams';
import {
  AlertCreatedRangeTag,
  formatAlertCreatedStamp,
  stripAlertCreatedRange
} from '../createdRangeTag';

const start = Date.parse('2026-11-30T08:00:00.000Z');
const end = Date.parse('2026-11-30T08:15:00.000Z');
const after = new Date(start).toISOString();
const before = new Date(end).toISOString();

const input = (patch: Partial<AlertListQueryInput> = {}): AlertListQueryInput => ({
  tab: 'activeAlarms',
  filters: { level: [], state: [] },
  mine: false,
  recentTimeRange: [start, end],
  objectId: '7',
  searchText: '',
  page: 1,
  pageSize: 20,
  instanceId: 'nginx-a',
  createdFromUrl: false,
  ...patch
});

const fill = (template: string) => template
  .replace('{start}', formatAlertCreatedStamp(start))
  .replace('{end}', formatAlertCreatedStamp(end));

function Harness({ initial }: { initial: string }) {
  const [params, setParams] = useState(() => new URLSearchParams(initial));
  const window = readAlertCreatedRange(params);
  const request = buildMonitorAlertListParams(input({
    createdFromUrl: Boolean(window),
    recentTimeRange: window ? [window.startMs, window.endMs] : [start, end],
    objectId: params.get('objId') || '7',
    instanceId: params.get('instanceId') || ''
  }));
  return (
    <div>
      <AlertCreatedRangeTag
        window={window}
        text={window ? fill(zh.monitor.events.createdRangeTag) : ''}
        onClear={() => setParams(stripAlertCreatedRange(params))}
      />
      <pre data-request="">{JSON.stringify(request)}</pre>
    </div>
  );
}

describe('alert created range tag', () => {
  it('shows a clearable tag when the link carries a range, then restores status_in=new', () => {
    expect(zh.monitor.events.createdRangeTag).toBe('时间范围：{start} 至 {end}');
    expect(en.monitor.events.createdRangeTag).toBe('Time range: {start} to {end}');
    const linked = `objId=7&instanceId=nginx-a&created_at_after=${encodeURIComponent(after)}&created_at_before=${encodeURIComponent(before)}`;
    const view = render(<Harness initial={linked} />);
    const tag = view.container.querySelector('[data-alert-created-range]');
    expect(tag?.textContent).toBe(fill('时间范围：{start} 至 {end}'));
    expect(tag?.textContent).toMatch(/^时间范围：\d{2}-\d{2} \d{2}:\d{2} 至 \d{2}-\d{2} \d{2}:\d{2}$/);
    expect(view.container.querySelector('.ant-tag-close-icon')).toBeTruthy();
    const openRequest = JSON.parse(view.container.querySelector('[data-request]')?.textContent || '{}');
    expect(openRequest).not.toHaveProperty('status_in');
    expect(openRequest.created_at_after).toBe(after);
    expect(openRequest.monitor_instance_id).toBe('nginx-a');

    fireEvent.click(view.container.querySelector('.ant-tag-close-icon') as Element);
    expect(view.container.querySelector('[data-alert-created-range]')).toBeNull();
    const restored = JSON.parse(view.container.querySelector('[data-request]')?.textContent || '{}');
    const fresh = buildMonitorAlertListParams(input());
    expect(JSON.stringify(restored)).toBe(JSON.stringify(fresh));
    expect(restored.status_in).toBe('new');
    expect(restored.created_at_after).toBe('');
    expect(restored.created_at_before).toBe('');
    expect(fill(en.monitor.events.createdRangeTag)).toMatch(/^Time range: \d{2}-\d{2} \d{2}:\d{2} to \d{2}-\d{2} \d{2}:\d{2}$/);
  });

  it('shows no tag and keeps the old request when the link has no range', () => {
    const view = render(<Harness initial="objId=7&instanceId=nginx-a" />);
    expect(view.container.querySelector('[data-alert-created-range]')).toBeNull();
    const request = JSON.parse(view.container.querySelector('[data-request]')?.textContent || '{}');
    expect(JSON.stringify(request)).toBe(JSON.stringify(buildMonitorAlertListParams(input())));
    expect(request.status_in).toBe('new');
  });
});
