import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { AlarmTableDataItem } from '@/app/alarm/types/alarms';
import type { LevelItem } from '@/app/alarm/types/index';
import { chartColorsByLevelName, chartValueTicks, processDataForStackedBarChart } from '../alarmChart';

const alarmRows = [
  { created_at: '2026-12-16T02:00:00.000Z', level: '1' },
  { created_at: '2026-12-16T03:00:00.000Z', level: '9' },
] as AlarmTableDataItem[];

const arrivedLevels = [{
  level_id: 1,
  level_display_name: '严重',
}] as LevelItem[];

const keepTime = (iso: string) => iso;

describe('告警分布图', () => {
  it('按级别名称取配置色，不拿级别 id 去对柱子', () => {
    expect(chartColorsByLevelName([
      { level_display_name: '严重', color: '#F43B2C' },
      { level_display_name: '  ', color: '#000' },
      { level_display_name: '警告', color: '' },
    ])).toEqual({ 严重: '#F43B2C' });
  });

  it('横向刻度大约四档，小范围不重复', () => {
    expect(chartValueTicks(0, 60)).toEqual([0, 20, 40, 60]);
    expect(chartValueTicks(0, 52)).toEqual([0, 20, 40, 60]);
    expect(chartValueTicks(0, 26)).toEqual([0, 10, 20, 30]);
    expect(chartValueTicks(0, 1)).toEqual([0, 1]);
    expect(chartValueTicks(0, 0)).toEqual([0]);
  });

  it('空级别不分桶，级别到达后按该级别分桶', () => {
    const beforeLevels = processDataForStackedBarChart(alarmRows, [], keepTime);
    for (const bucket of beforeLevels) {
      expect(Object.keys(bucket).filter((key) => key !== 'time')).toEqual([]);
    }

    const afterLevels = processDataForStackedBarChart(alarmRows, arrivedLevels, keepTime);
    const counted = afterLevels.reduce(
      (sum, bucket) => sum + Number(bucket['严重'] || 0),
      0,
    );
    expect(counted).toBe(1);
    expect(afterLevels.every((bucket) => Object.hasOwn(bucket, '严重'))).toBe(true);

    const pageSource = readFileSync(
      join(dirname(fileURLToPath(import.meta.url)), '../../(pages)/alarms/page.tsx'),
      'utf8',
    );
    const chartFnStart = pageSource.indexOf('const getChartData = async');
    const chartFn = pageSource.slice(chartFnStart, pageSource.indexOf('const onFrequencyChange', chartFnStart));
    const emptyGuard = chartFn.indexOf('if (levelList.length === 0) return;');
    expect(emptyGuard).toBeGreaterThan(-1);
    expect(chartFn.indexOf('getAlarmList(')).toBeGreaterThan(emptyGuard);
    expect(chartFn.indexOf('processDataForStackedBarChart(')).toBeGreaterThan(emptyGuard);
    expect(chartFn).toContain('levelList,');

    const refreshAt = pageSource.indexOf("getChartData('refresh')");
    const refreshEffect = pageSource.slice(pageSource.lastIndexOf('useEffect', refreshAt), pageSource.indexOf(']);', refreshAt));
    expect(refreshEffect).toContain('levelList.length === 0');
    expect(refreshEffect).toContain('levelList,');

    const timerAt = pageSource.indexOf("getChartData('timer')");
    const timerEffect = pageSource.slice(timerAt, pageSource.indexOf(']);', timerAt));
    expect(timerEffect).toContain('levelList,');
  });
});
