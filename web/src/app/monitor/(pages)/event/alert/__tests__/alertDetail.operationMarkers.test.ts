import { describe, expect, it } from 'vitest';

import {
  buildAlertGapIntervalThreshold,
  buildAlertSnapshotChartModel,
  collectAlertOperationMarkers,
  expandAlertChartXAxisDomain
} from '../alertDetailUtils';

const actionMap = {
  claimed: '认领',
  assigned: '分派',
  reassigned: '转派',
  closed: '关闭',
  triggered: '触发',
  recovered: '恢复'
};

describe('告警曲线操作标记', () => {
  it('只收集认领、分派、转派、关闭，并复用动作文案', () => {
    const markers = collectAlertOperationMarkers(
      [
        { action: 'triggered', event_time: '2026-01-01T12:00:00Z' },
        { action: 'claimed', event_time: '2026-01-01 12:05:00' },
        { action: 'assigned', event_time: '2026-01-01T12:06:00Z' },
        { action: 'reassigned', event_time: '2026-01-01T12:07:00Z' },
        { action: 'recovered', event_time: '2026-01-01T12:08:00Z' },
        { action: 'closed', event_time: '2026-01-01T12:10:00Z' }
      ],
      actionMap
    );

    expect(markers).toEqual([
      { time: Date.parse('2026-01-01T12:05:00') / 1000, label: '认领' },
      { time: Date.parse('2026-01-01T12:06:00Z') / 1000, label: '分派' },
      { time: Date.parse('2026-01-01T12:07:00Z') / 1000, label: '转派' },
      { time: Date.parse('2026-01-01T12:10:00Z') / 1000, label: '关闭' }
    ]);
  });

  it('关闭晚于最后一个点时扩展横轴右边界', () => {
    const model = buildAlertSnapshotChartModel([
      {
        type: 'event',
        event_time: '2026-01-01T12:00:00Z',
        raw_data: { values: [[Date.parse('2026-01-01T12:00:00Z') / 1000, '90']] }
      }
    ]);
    const closedAt = Date.parse('2026-01-01T12:10:00Z') / 1000;
    expect(
      expandAlertChartXAxisDomain(model.xAxisDomain, [{ time: closedAt, label: '关闭' }])
    ).toEqual([model.xAxisDomain?.[0], closedAt]);
  });

  it('告警断档门槛按开始时间和三档规则计算', () => {
    const startedAt = '2026-01-01T00:00:00Z';
    const start = Date.parse(startedAt) / 1000;
    const threshold = buildAlertGapIntervalThreshold(startedAt);
    expect(threshold).toEqual(expect.any(Function));
    expect(threshold?.(start + 10 * 60, start + 20 * 60, 60)).toBe(120);
    expect(threshold?.(start + 40 * 60, start + 50 * 60, 60)).toBe(1200);
    expect(threshold?.(start + 25 * 3600, start + 26 * 3600, 60)).toBe(7200);
  });

  it('没有操作事件时不改横轴', () => {
    const model = buildAlertSnapshotChartModel([
      {
        type: 'info',
        snapshot_time: '2026-01-01T12:00:00Z',
        raw_data: { values: [[100, '71'], [200, '82']] }
      }
    ]);
    expect(collectAlertOperationMarkers([], actionMap)).toEqual([]);
    expect(expandAlertChartXAxisDomain(model.xAxisDomain, [])).toEqual(model.xAxisDomain);
  });
});
