import { describe, expect, it } from 'vitest';
import type { ChartData } from '@/app/monitor/types';
import { composeMemorySegments } from '../memory-composition';

const at = (time: number, value: number): ChartData => ({ time, value1: value });

const valuesOf = (
  segments: ReturnType<typeof composeMemorySegments>,
  label: 'used' | 'cached' | 'buffered' | 'shared'
) => {
  const segment = segments.find((item) => item.label === label);
  if (!segment) return null;
  return segment.data.map((point) => [Number(point.time), point.value1]);
};

describe('composeMemorySegments', () => {
  it('按同一时间点算出 used、cached、buffered、shared 四段', () => {
    const segments = composeMemorySegments({
      memTotal: [at(1, 1000)],
      memFree: [at(1, 200)],
      memCached: [at(1, 300)],
      memBuffered: [at(1, 100)],
      memShared: [at(1, 80)],
      memUsed: [at(1, 800)],
      memAvailable: [at(1, 200)]
    });

    expect(segments.map((item) => item.label)).toEqual(['used', 'cached', 'buffered', 'shared']);
    expect(valuesOf(segments, 'used')).toEqual([[1, 400]]);
    expect(valuesOf(segments, 'cached')).toEqual([[1, 220]]);
    expect(valuesOf(segments, 'buffered')).toEqual([[1, 100]]);
    expect(valuesOf(segments, 'shared')).toEqual([[1, 80]]);
  });

  it('有分解时不用采集 mem_used，也不用总量减可用', () => {
    const segments = composeMemorySegments({
      memTotal: [at(1, 1000), at(2, 1000)],
      memFree: [at(1, 100)],
      memCached: [at(1, 250), at(2, 250)],
      memBuffered: [at(1, 50), at(2, 50)],
      memShared: [at(1, 40)],
      memUsed: [at(1, 900), at(2, 900)],
      memAvailable: [at(1, 100), at(2, 100)]
    });

    expect(valuesOf(segments, 'used')).toEqual([[1, 600]]);
    expect(valuesOf(segments, 'used')).not.toEqual([[1, 900], [2, 900]]);
    expect(valuesOf(segments, 'cached')).toEqual([[1, 210], [2, 250]]);
  });

  it('cached 不小于 shared 时从页缓存中扣除共享，小于时两边都保留原值', () => {
    const deducted = composeMemorySegments({
      memTotal: [at(1, 1000)],
      memFree: [at(1, 400)],
      memCached: [at(1, 300)],
      memBuffered: [at(1, 50)],
      memShared: [at(1, 120)]
    });
    expect(valuesOf(deducted, 'cached')).toEqual([[1, 180]]);
    expect(valuesOf(deducted, 'shared')).toEqual([[1, 120]]);

    const kept = composeMemorySegments({
      memTotal: [at(1, 1000)],
      memFree: [at(1, 400)],
      memCached: [at(1, 100)],
      memBuffered: [at(1, 50)],
      memShared: [at(1, 180)]
    });
    expect(valuesOf(kept, 'cached')).toEqual([[1, 100]]);
    expect(valuesOf(kept, 'shared')).toEqual([[1, 180]]);
    expect(valuesOf(kept, 'used')).toEqual([[1, 450]]);
  });

  it('缺 mem_free 时 used 为空，不回退到可用或采集已用', () => {
    const segments = composeMemorySegments({
      memTotal: [at(1, 1000)],
      memCached: [at(1, 300)],
      memBuffered: [at(1, 80)],
      memShared: [at(1, 20)],
      memUsed: [at(1, 600)],
      memAvailable: [at(1, 400)]
    });

    expect(valuesOf(segments, 'used')).toBeNull();
    expect(valuesOf(segments, 'cached')).toEqual([[1, 280]]);
    expect(valuesOf(segments, 'buffered')).toEqual([[1, 80]]);
    expect(valuesOf(segments, 'shared')).toEqual([[1, 20]]);
    expect(segments.some((item) => item.data.some((point) => point.value1 === 600))).toBe(false);
  });

  it('没有缓存分解时用 mem_used 作 used，不补假四段，也不改成总量减可用', () => {
    const windows = composeMemorySegments({
      memTotal: [at(1, 1000)],
      memFree: [at(1, 300)],
      memUsed: [at(1, 500)],
      memAvailable: [at(1, 400)]
    });
    expect(windows.map((item) => item.label)).toEqual(['used']);
    expect(valuesOf(windows, 'used')).toEqual([[1, 500]]);

    const empty = composeMemorySegments({
      memTotal: [at(1, 1000)],
      memAvailable: [at(1, 400)]
    });
    expect(empty).toEqual([]);
  });

  it('结果不为负，全 0 的段不画', () => {
    const segments = composeMemorySegments({
      memTotal: [at(1, 100)],
      memFree: [at(1, 80)],
      memCached: [at(1, 50)],
      memBuffered: [at(1, 0)],
      memShared: [at(1, 50)]
    });

    expect(valuesOf(segments, 'used')).toBeNull();
    expect(valuesOf(segments, 'buffered')).toBeNull();
    expect(valuesOf(segments, 'cached')).toBeNull();
    expect(valuesOf(segments, 'shared')).toEqual([[1, 50]]);
  });
});
