import { describe, expect, it } from 'vitest';
import { buildSchedule, dailySchedule, restoreSchedule } from '../schedule';

describe('定时任务回填和保存', () => {
  it.each([
    ['0 0 * * *', 'simple', 'daily'],
    ['59 23 * * *', 'simple', 'daily'],
    ['3 */2 * * *', 'simple', 'hourly'],
    ['0 2 * * 1', 'advanced', undefined],
    ['*/5 9-18 * * 1,3,5', 'advanced', undefined],
  ])('原样保存 %s', (expression, strategy, simpleType) => {
    const payload = { schedule_type: 'cron', cron_expression: expression } as const;
    const { schedule, times } = restoreSchedule(payload)!;
    expect(schedule.strategy).toBe(strategy);
    expect(schedule.simpleType).toBe(simpleType);
    expect(buildSchedule({ ...dailySchedule, ...schedule }, times ?? {})).toEqual(payload);
  });

  it('一次性执行保留绝对时间，不携带 cron 表达式', () => {
    const { schedule, times } = restoreSchedule({
      schedule_type: 'once',
      scheduled_time: '2030-03-04T19:22:10+08:00',
      cron_expression: '0 2 * * *',
    })!;
    expect(buildSchedule({ ...dailySchedule, ...schedule }, times ?? {})).toEqual({
      schedule_type: 'once',
      scheduled_time: '2030-03-04T11:22:10.000Z',
    });
  });

  it('无效字段数量不覆盖输入，默认每天两点执行', () => {
    expect(restoreSchedule({ schedule_type: 'cron', cron_expression: '0 1 *' })).toBeUndefined();
    expect(buildSchedule(dailySchedule, {})).toEqual({ schedule_type: 'cron', cron_expression: '0 2 * * *' });
  });
});
