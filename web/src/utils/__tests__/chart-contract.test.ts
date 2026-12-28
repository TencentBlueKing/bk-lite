import { renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useFormatTime as useMonitorTime, generateUniqueRandomColor as nextMonitorColor } from '@/app/monitor/utils/common';
import { useFormatTime as useMlopsTime, generateUniqueRandomColor as nextMlopsColor } from '@/app/mlops/utils/common';
import { useFormatTime as useLogTime } from '@/app/log/hooks';
import { getRecentTimeRange, showGroupName, transformTreeData } from '@/app/log/utils/common';

vi.mock('next-auth/react', () => ({
  useSession: () => ({ data: { user: { timezone: 'Asia/Shanghai' } } }),
}));

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('图表时间与颜色', () => {
  it.each([
    [0, '2024-01-01 08:00:00'],
    [86400, '08:00:00'],
    [86401, '01-01 08:00'],
    [30 * 86400, '01-01 08:00'],
    [30 * 86400 + 1, '2024-01-01'],
    [365 * 86400, '2024-01-01'],
    [365 * 86400 + 1, '2024-01'],
  ] as const)('时间跨度 %i 秒按同一时区回显', (span, expected) => {
    const { result } = renderHook(() => [useMonitorTime(), useMlopsTime(), useLogTime()]);
    const start = Date.UTC(2024, 0, 1) / 1000;
    result.current.forEach(({ formatTime }, index) => {
      const scale = index === 2 ? 1000 : 1;
      expect(formatTime(start * scale, start * scale, (start + span) * scale)).toBe(expected);
    });
  });

  it('相同时钟下保留相对时间和固定区间的引用', () => {
    vi.useFakeTimers();
    vi.setSystemTime(1_700_000_000_000);
    const timeRange = [123, 456];
    expect(getRecentTimeRange({ originValue: null, timeRange })).toBe(timeRange);
    expect(getRecentTimeRange({ originValue: 5, timeRange })).toEqual([Date.now() - 300000, Date.now()]);
  });

  it('不同应用的颜色历史互不影响，同一应用遇到重复值时重试', () => {
    let draws = 0;
    vi.spyOn(Math, 'random').mockImplementation(() => {
      if (++draws > 24) throw new Error('颜色重试次数异常');
      return draws <= 18 ? 0 : 0.5;
    });
    expect(nextMonitorColor()).toBe('#000000');
    expect(nextMlopsColor()).toBe('#000000');
    expect(nextMonitorColor()).toBe('#888888');
  });
});

it('组织级联保留叶子节点空数组，分组显示沿用原来的匹配和缺省规则', () => {
  expect(transformTreeData([{ id: '1', name: 'root' }])).toEqual([{ label: 'root', value: '1', children: [] }]);
  expect(showGroupName([], [])).toBe('--');
  expect(showGroupName(['1'], [{ value: '1', label: 'root' }])).toBe('--');
});
