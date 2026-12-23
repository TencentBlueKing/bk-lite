import type { GroupedMetricConfig, GroupedMetricSeries } from '../../shared/types';

export type { MetricUnit, TrendLegendItem } from '../../shared/types';

export type MysqlMetricConfig = GroupedMetricConfig;

export interface MetricOriginMeta {
  kind: 'raw' | 'derived';
  sources: string[];
  queryHint: string;
}

export type MetricSeries = GroupedMetricSeries;

export interface MetricSection {
  key: string;
  title: string;
  metrics: MetricSeries[];
}
