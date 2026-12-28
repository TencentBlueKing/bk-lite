import { describe, expect, it } from 'vitest';

import { formatMetricValue, formatSamplingRate } from '../format';
import { formatMetricValue as formatWidgetMetricValue } from '@/app/monitor/components/monitor-dashboard-widgets/runtime';

describe('object dashboard metric formatting', () => {
  it('keeps legacy aliases on the object dashboard', () => {
    expect(formatMetricValue(2048, 'Bps')).toEqual({ value: '2', unit: 'KiB/s' });
    expect(formatMetricValue(0.5, 'pps')).toEqual(formatWidgetMetricValue(0.5, 'cps'));
    expect(formatMetricValue(25, 'tpm')).toEqual({ value: '25', unit: 'tpm' });
  });

  it('scales small durations down before shared formatting', () => {
    expect(formatMetricValue(0.5, 's')).toEqual({ value: '500', unit: 'ms' });
    expect(formatMetricValue(0.5, 'h')).toEqual({ value: '30', unit: 'min' });
    expect(formatMetricValue(-0.5, 'us')).toEqual({ value: '-500', unit: 'ns' });
    expect(formatWidgetMetricValue(0.5, 's')).toEqual({ value: '0.5', unit: 's' });
  });

  it('changes only base byte labels', () => {
    expect(formatMetricValue(1, 'bytes')).toEqual({ value: '1', unit: 'Bytes' });
    expect(formatMetricValue(1, 'byteps')).toEqual({ value: '1', unit: 'Bytes/s' });
    expect(formatMetricValue(2048, 'byteps')).toEqual({ value: '2', unit: 'KiB/s' });
    expect(formatMetricValue(1, 'kibyteps')).toEqual({ value: '1', unit: 'KiB/s' });
    expect(formatWidgetMetricValue(1, 'bytes')).toEqual({ value: '1', unit: 'B' });
  });

  it('keeps non-finite and unknown-unit behavior and sampling rates', () => {
    expect(formatMetricValue(Number.NaN, 'Bps')).toEqual({ value: '--', unit: '' });
    expect(formatMetricValue(2, 'unknown' as 'none')).toEqual({ value: '2', unit: 'unknown' });
    expect(formatSamplingRate(1000)).toEqual({ value: '1:1,000', unit: '' });
  });
});
