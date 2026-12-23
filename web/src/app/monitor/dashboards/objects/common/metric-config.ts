import type { BaseMetricConfig, MetricUnit } from '../../shared/types';
import type { ChartConfig, SimpleMetricConfig } from './simple-dashboard-core';

type MetricDisplay<Unit extends MetricUnit> = Pick<BaseMetricConfig, 'description' | 'color'> & {
  unit: Unit;
};

// 只用于指标 ID 和采集字段同名的直接查询。
export function rawMetric<Unit extends MetricUnit>(
  name: string,
  display_name: string,
  { description, unit, color }: MetricDisplay<Unit>
) {
  const query = `${name}{__$labels__}`;
  return { name, display_name, description, unit, query, color };
}

// 仅处理 <采集字段>_rate 的直接速率。不同名的计数器和复合公式在对象配置中显式声明。
export function rateMetric<Unit extends MetricUnit>(
  name: `${string}_rate`,
  display_name: string,
  { description, unit, color }: MetricDisplay<Unit>
) {
  const counter = name.slice(0, -'_rate'.length);
  const query = `rate(${counter}{__$labels__}[__$window__])`;
  return { name, display_name, description, unit, query, color };
}

export function metricChartSeries(
  metrics: readonly SimpleMetricConfig[],
  metricName: string,
  label: string
): ChartConfig['series'][number] {
  const metric = metrics.find(({ name }) => name === metricName);
  if (!metric) throw new Error(`Unknown chart metric: ${metricName}`);
  return { metric: metricName, label, color: metric.color, unit: metric.unit };
}
