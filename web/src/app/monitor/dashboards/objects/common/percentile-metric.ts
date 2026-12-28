import { telegrafHistogramQuantile } from '../../shared/utils/telegrafHistogram';
import type { SimpleMetricConfig } from './simple-dashboard-core';

type Histogram = Pick<SimpleMetricConfig, 'name' | 'display_name' | 'description' | 'unit'> & { source: string };

// 同一分布的标签、说明和实际分位数必须一致，颜色与展示顺序由看板指定。
export function percentileMetric({ name, display_name, description, unit, source }: Histogram) {
  return (percentile: 50 | 90 | 95 | 99, color: string): SimpleMetricConfig => ({
    name: `${name}_p${percentile}`,
    display_name: `${display_name} P${percentile}`,
    description: `${description} P${percentile}。`,
    unit,
    query: telegrafHistogramQuantile(source, `0.${percentile}`),
    color,
  });
}
