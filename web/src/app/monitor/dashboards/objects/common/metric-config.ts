import type { BaseMetricConfig, MetricUnit } from '../../shared/types';
import type { ChartConfig, SimpleMetricConfig, SummaryCardConfig, SummaryFieldConfig } from './simple-dashboard-core';

type MetricDisplay<Unit extends MetricUnit> = Pick<BaseMetricConfig, 'description' | 'color'> & {
  unit: Unit;
};

// 经典看板的指标序列色。对象已指定独立色板时沿用对象配色。
export const palette = {
  blue: '#2f6bff',
  green: '#27c274',
  orange: '#ff8a1f',
  teal: '#13c2c2',
  violet: '#8a5cff',
  red: '#ff4d4f',
  indigo: '#597ef7',
  gold: '#faad14',
  gray: '#9aa9bf',
  coral: '#ff7875',
  purple: '#722ed1',
  apricot: '#ff9f43',
  lime: '#52c41a',
  amber: '#fa8c16',
  lavender: '#9254de',
  cornflower: '#5b8ff9',
  slate: '#6f7f95',
  darkTeal: '#08979c'
} as const;

// 高对比度看板共用序列色。指标与颜色的对应关系由各对象配置。
export const vividPalette = {
  emerald: '#10B981',
  blue: '#2563EB',
  cyan: '#06B6D4',
  indigo: '#6366F1',
  amber: '#F59E0B',
  orange: '#F97316',
  rose: '#EF4444'
} as const;

export function display<Unit extends MetricUnit>(
  unit: Unit,
  color: `#${string}`,
  description: string
): MetricDisplay<Unit> {
  return { description, unit, color };
}

export function formulaMetric<Unit extends MetricUnit>(
  name: string,
  display_name: string,
  { description, unit, color }: MetricDisplay<Unit>,
  query: string
) {
  return { name, display_name, description, unit, query, color };
}

// 只用于指标 ID 和采集字段同名的直接查询。
export function rawMetric<Unit extends MetricUnit>(
  name: string,
  display_name: string,
  presentation: MetricDisplay<Unit>
) {
  const query = `${name}{__$labels__}`;
  return formulaMetric(name, display_name, presentation, query);
}

// 仅处理 <采集字段>_rate 的直接速率。不同名的计数器和复合公式在对象配置中显式声明。
export function rateMetric<Unit extends MetricUnit>(
  name: `${string}_rate`,
  display_name: string,
  presentation: MetricDisplay<Unit>
) {
  const counter = name.slice(0, -'_rate'.length);
  const query = `rate(${counter}{__$labels__}[__$window__])`;
  return formulaMetric(name, display_name, presentation, query);
}

function byInstance(aggregation: 'max' | 'sum') {
  return function <Unit extends MetricUnit>(
    name: string,
    display_name: string,
    presentation: MetricDisplay<Unit>,
    source = name
  ) {
    const query = `${aggregation} by (instance_id) (${source}{__$labels__})`;
    return formulaMetric(name, display_name, presentation, query);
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
  return formulaMetric(name, display_name, { description, unit: 'cps', color }, query);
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

export const higherIsBetter = { compare: true, compareFavorableDirection: 'up' } as const;
export const lowerIsBetter = { compare: true, compareFavorableDirection: 'down' } as const;

export function metricGuide(label: string, detail: string): ChartConfig['guide'] {
  return [{ label, detail }];
}

const panelGuide = (title: string, guide: Guide) =>
  typeof guide === 'string' ? metricGuide(title, guide) : guide;

interface MetricLine {
  metric: string;
  label?: string;
  detail: string;
}
// 标准 Telegraf 看板的路由、实例类型和状态查询使用同一个对象标识。
export function telegrafDashboard(instanceType: string, name: string, collectType: string, ...tags: string[]) {
  return {
    routeKey: instanceType,
    pageTitle: `${name} 监控仪表盘`,
    objectFallbackName: name,
    instanceType,
    collectionStatusQuery: `count({instance_type='${instanceType}', collect_type='${collectType}', __$labels__}) by (instance_id)`,
    metaItems: ['Telegraf', collectType, ...tags]
  };
}

// 每个对象仅引用自己的指标。颜色和单位默认跟随指标，别名和展示差异留在面板定义。
export function dashboardMetrics(metrics: SimpleMetricConfig[]) {
  const byName = new Map(metrics.map(metric => [metric.name, metric]));

  function lookup(name: string) {
    const metric = byName.get(name);
    if (!metric) throw new Error(`Unknown dashboard metric: ${name}`);
    return metric;
  }

  function field(metric: string, label?: string): SummaryFieldConfig {
    const { display_name, unit } = lookup(metric);
    return { label: label ?? display_name, metric, unit };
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

  function comparisonCard(
    metric: string,
    icon: SummaryCardConfig['icon'],
    direction: typeof higherIsBetter | typeof lowerIsBetter,
    guide: Guide,
    ...footer: SummaryFieldConfig[]
  ): SummaryCardConfig {
    return card(metric, { icon, ...direction, guide, ...(footer.length ? { footer } : {}) });
  }

  // 常规图以首条序列为主指标，整张图共用一份说明。
  function chart(title: string, subtitle: string, guide: Guide, ...entries: [Series, ...Series[]]): ChartConfig {
    return { title, subtitle, metric: entries[0].metric, guide: panelGuide(title, guide), series: entries };
  }

  // 逐线说明跟随最终图例，避免别名和说明错位。
  function chartWithLineGuides(title: string, subtitle: string, ...lines: [MetricLine, ...MetricLine[]]): ChartConfig {
    const entries = lines.map(line => series(line.metric, line.label));
    const guide = lines.map(({ detail }, i) => ({ label: entries[i].label, detail }));
    return { title, subtitle, metric: entries[0].metric, guide, series: entries };
  }

  return { metrics, lookup, field, series, card, comparisonCard, chart, chartWithLineGuides };
}
