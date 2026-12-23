import type { BaseMetricConfig, MetricUnit } from '../../shared/types';
import type { ChartConfig, SimpleMetricConfig, SummaryCardConfig } from './simple-dashboard-core';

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

function byInstance(aggregation: 'max' | 'sum') {
  return function <Unit extends MetricUnit>(
    name: string,
    display_name: string,
    { description, unit, color }: MetricDisplay<Unit>,
    source = name
  ) {
    const query = `${aggregation} by (instance_id) (${source}{__$labels__})`;
    return { name, display_name, description, unit, query, color };
  };
}

export const instanceMax = byInstance('max');
export const instanceSum = byInstance('sum');

export function instanceCountRate(
  name: string,
  display_name: string,
  { source, description, color }: Pick<BaseMetricConfig, 'description' | 'color'> & { source: string }
) {
  const query = `sum by (instance_id) (rate(${source}{__$labels__}[__$window__]))`;
  return { name, display_name, description, unit: 'cps' as const, query, color };
}

type Guide = ChartConfig['guide'] | string;
type Series = ChartConfig['series'][number];
type MetricCard = Omit<SummaryCardConfig, 'metric' | 'title' | 'unit' | 'color' | 'guide'> & {
  title?: string;
  color?: string;
  /** false 保持卡片不携带单位，例如枚举状态。 */
  unit?: MetricUnit | false;
  guide: Guide;
};

const panelGuide = (title: string, guide: Guide) =>
  typeof guide === 'string' ? [{ label: title, detail: guide }] : guide;

// 只有以第一条序列为主指标的普通趋势图走这里。其他图的主指标仍在对象侧显式声明。
export function chart({ title, subtitle, guide, series }: {
  title: string;
  subtitle: string;
  guide: Guide;
  series: [Series, ...Series[]];
}): ChartConfig {
  return { title, subtitle, metric: series[0].metric, guide: panelGuide(title, guide), series };
}

// 每个对象仅引用自己的指标。颜色和单位默认跟随指标，别名和展示差异留在面板定义。
export function dashboardMetrics(metrics: SimpleMetricConfig[]) {
  const byName = new Map(metrics.map(metric => [metric.name, metric]));

  function lookup(name: string) {
    const metric = byName.get(name);
    if (!metric) throw new Error(`Unknown dashboard metric: ${name}`);
    return metric;
  }

  function series(metric: string, label?: string): Series {
    const { display_name, color, unit } = lookup(metric);
    return { metric, label: label ?? display_name, color, unit };
  }

  function card(metric: string, options: MetricCard): SummaryCardConfig {
    const defaults = lookup(metric);
    const { title = defaults.display_name, unit = defaults.unit, color = defaults.color, ...rest } = options;
    return {
      title,
      metric,
      ...(unit === false ? {} : { unit }),
      color,
      ...rest,
      guide: panelGuide(title, rest.guide)
    };
  }

  return { metrics, series, card };
}
