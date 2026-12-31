import { describe, expect, it } from 'vitest';

import type { ChartData } from '@/app/monitor/types';
import {
  deriveFinitePointGapIntervals,
  getChartDataWithGapBreaks,
  getRenderedGapIntervals
} from '../gap-intervals';

const START = 1_767_225_600;

const mixedDownsampledSeries = (): ChartData[] => {
  const points: ChartData[] = [];
  for (let offset = 0; offset <= 30 * 60; offset += 60) {
    points.push({ time: START + offset, value1: 1 });
  }
  for (let offset = 40 * 60; offset <= 24 * 3600; offset += 600) {
    points.push({ time: START + offset, value1: 1 });
  }
  for (let offset = 25 * 3600; offset <= 50 * 3600; offset += 3600) {
    points.push({ time: START + offset, value1: 1 });
  }
  return points;
};

const alertGapThreshold = (
  _previousTime: number,
  nextTime: number,
  medianInterval: number
) => {
  const duration = nextTime - START;
  const medianThreshold = medianInterval * 2;
  if (duration < 30 * 60) {
    return medianThreshold;
  }
  const bucket = duration < 24 * 3600 ? 600 : 3600;
  return Math.max(medianThreshold, bucket * 2);
};

describe('告警降频稀疏点断档', () => {
  it('不传门槛时，三档连续序列仍按中位点距判断断档', () => {
    const data = mixedDownsampledSeries();
    expect(deriveFinitePointGapIntervals(data).length).toBeGreaterThan(0);
    expect(
      getChartDataWithGapBreaks(data, []).some((point) => point.value1 == null)
    ).toBe(true);
  });

  it('传入告警门槛后，1 分钟、10 分钟、1 小时连续序列没有断档', () => {
    const data = mixedDownsampledSeries();
    expect(deriveFinitePointGapIntervals(data, alertGapThreshold)).toEqual([]);
    expect(getRenderedGapIntervals(data, [], undefined, alertGapThreshold)).toEqual([]);
    expect(
      getChartDataWithGapBreaks(data, [], undefined, alertGapThreshold).some(
        (point) => point.value1 == null
      )
    ).toBe(false);
  });

  it('挖掉 3 小时后只有这一段是断档，折线和底色用同一门槛', () => {
    const holeStart = START + 30 * 3600;
    const holeEnd = START + 33 * 3600;
    const data = mixedDownsampledSeries().filter(
      (point) => point.time <= holeStart || point.time >= holeEnd
    );
    const gaps = deriveFinitePointGapIntervals(data, alertGapThreshold);
    expect(gaps).toEqual([
      { start: holeStart, end: holeEnd, duration: holeEnd - holeStart }
    ]);
    expect(getRenderedGapIntervals(data, [], undefined, alertGapThreshold)).toEqual(gaps);
    const broken = getChartDataWithGapBreaks(data, [], undefined, alertGapThreshold);
    const nullTimes = broken
      .filter((point) => point.value1 == null)
      .map((point) => point.time);
    expect(nullTimes).toEqual([(holeStart + holeEnd) / 2]);
  });
});
