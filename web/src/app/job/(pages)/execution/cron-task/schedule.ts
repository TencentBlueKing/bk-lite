import dayjs, { type Dayjs } from 'dayjs';
import type { ScheduledTaskFormData } from '@/app/job/types';

type SchedulePayload = Pick<ScheduledTaskFormData, 'schedule_type' | 'scheduled_time' | 'cron_expression'>;

export interface Schedule {
  strategy: 'simple' | 'advanced';
  simpleType: 'daily' | 'hourly' | 'once';
  parts: string[];
}

interface Times {
  dailyTime?: Dayjs;
  hourlyInterval?: number;
  hourlyMinute?: number;
  onceDateTime?: Dayjs;
}

export const dailySchedule: Schedule = {
  strategy: 'simple',
  simpleType: 'daily',
  parts: ['*', '*', '*', '*', '*'],
};

// 只回填当前模式的值。切换模式时要保留另一组输入。
export function restoreSchedule(task: SchedulePayload): { schedule: Partial<Schedule>; times?: Times } | undefined {
  if (task.schedule_type === 'once') {
    return {
      schedule: { strategy: 'simple', simpleType: 'once' },
      times: task.scheduled_time ? { onceDateTime: dayjs(task.scheduled_time) } : undefined,
    };
  }

  const parts = task.cron_expression?.split(' ');
  if (parts?.length !== 5) return;
  const [minute, hour, day, month, week] = parts;
  const everyDay = day === '*' && month === '*' && week === '*' && /^\d+$/.test(minute);
  if (everyDay && /^\d+$/.test(hour)) {
    return {
      schedule: { strategy: 'simple', simpleType: 'daily' },
      times: { dailyTime: dayjs().hour(Number(hour)).minute(Number(minute)) },
    };
  }
  if (everyDay && hour.startsWith('*/')) {
    return {
      schedule: { strategy: 'simple', simpleType: 'hourly' },
      times: { hourlyInterval: Number(hour.slice(2)), hourlyMinute: Number(minute) },
    };
  }
  return { schedule: { strategy: 'advanced', parts } };
}

export function buildSchedule(schedule: Schedule, times: Times): SchedulePayload {
  if (schedule.strategy === 'advanced') {
    return { cron_expression: schedule.parts.join(' '), schedule_type: 'cron' };
  }
  switch (schedule.simpleType) {
    case 'daily':
      return {
        cron_expression: `${times.dailyTime?.minute() ?? 0} ${times.dailyTime?.hour() ?? 2} * * *`,
        schedule_type: 'cron',
      };
    case 'hourly':
      return {
        cron_expression: `${times.hourlyMinute || 0} */${times.hourlyInterval || 1} * * *`,
        schedule_type: 'cron',
      };
    case 'once':
      return { scheduled_time: times.onceDateTime ? times.onceDateTime.toISOString() : undefined, schedule_type: 'once' };
  }
}
