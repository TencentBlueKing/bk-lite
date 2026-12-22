import { describe, expect, it } from 'vitest';
import {
  acquireMetricRequestSlot,
  elevateSiteMetricSlotLimitToHardCap,
  getActiveSiteMetricSlotLimit,
  getSiteMetricInFlightCount,
  SITE_METRIC_REQUEST_SLOT_LIMIT,
  waitForSiteMetricSlot,
} from '@/utils/metricRequestSlot';

describe('waitForSiteMetricSlot', () => {
  it('follows the active slot limit instead of the base constant', async () => {
    const releases: Array<() => void> = [];
    const dropElevation = elevateSiteMetricSlotLimitToHardCap();
    try {
      for (let index = 0; index < SITE_METRIC_REQUEST_SLOT_LIMIT; index += 1) {
        releases.push(await acquireMetricRequestSlot());
      }
      expect(getSiteMetricInFlightCount()).toBe(SITE_METRIC_REQUEST_SLOT_LIMIT);
      expect(getActiveSiteMetricSlotLimit()).toBeGreaterThan(SITE_METRIC_REQUEST_SLOT_LIMIT);
      const slept: number[] = [];
      const admitted = await waitForSiteMetricSlot(() => true, {
        intervalMs: 25,
        sleep: async (ms) => {
          slept.push(ms);
        },
      });
      expect(admitted).toBe(true);
      expect(slept).toEqual([]);
    } finally {
      dropElevation();
      releases.forEach((release) => release());
    }
  });

  it('waits while in-flight requests already fill the active limit', async () => {
    const releases: Array<() => void> = [];
    try {
      for (let index = 0; index < getActiveSiteMetricSlotLimit(); index += 1) {
        releases.push(await acquireMetricRequestSlot());
      }
      let admitted = false;
      const pending = waitForSiteMetricSlot(() => true, {
        intervalMs: 5,
        sleep: (ms) => new Promise((resolve) => {
          setTimeout(resolve, ms);
        }),
      }).then((value) => {
        admitted = value;
        return value;
      });
      await new Promise((resolve) => {
        setTimeout(resolve, 15);
      });
      expect(admitted).toBe(false);
      releases.pop()?.();
      await expect(pending).resolves.toBe(true);
      expect(admitted).toBe(true);
    } finally {
      releases.forEach((release) => release());
    }
  });
});
