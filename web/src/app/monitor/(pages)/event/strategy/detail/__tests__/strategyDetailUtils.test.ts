import { describe, expect, it } from 'vitest';
import {
  policyPeriodToSeconds,
  pruneNoticeUsers,
  scheduleNumberForUnit,
  seedNoticeUsersFromHandlers,
} from '../strategyDetailUtils';

describe('策略处理人候选', () => {
  it('组织变更后剔除越界处理人', () => {
    expect(
      pruneNoticeUsers([1, 2, 'alice'], [
        { id: 1, username: 'bob' },
        { id: 9, username: 'alice' },
      ])
    ).toEqual([1, 'alice']);
  });

  it('通知人为空且处理人非空时带入处理人，已有通知人或空处理人不补', () => {
    expect(seedNoticeUsersFromHandlers([], [7, 8])).toEqual([7, 8]);
    expect(seedNoticeUsersFromHandlers([3], [7, 8])).toBeNull();
    expect(seedNoticeUsersFromHandlers([], [])).toBeNull();
  });
});

describe('策略周期秒', () => {
  it('秒按原值换算，未知单位不算秒', () => {
    expect(policyPeriodToSeconds('sec', 15)).toBe(15);
    expect(policyPeriodToSeconds('min', 5)).toBe(300);
    expect(policyPeriodToSeconds('week', 1)).toBeNull();
  });

  it('换单位后落到该单位范围外就清空，不改成下限', () => {
    expect(scheduleNumberForUnit(5, 'sec')).toBeNull();
    expect(scheduleNumberForUnit(15, 'sec')).toBe(15);
    expect(scheduleNumberForUnit(5, 'hour')).toBe(5);
    expect(scheduleNumberForUnit(2, 'day')).toBeNull();
  });
});
