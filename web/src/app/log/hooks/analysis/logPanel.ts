import { v4 as uuidv4 } from 'uuid';
import type { LayoutItem } from '@/app/log/types/analysis';

type Translate = (key: string) => string;
type Category = 'middleware' | 'network' | 'container';

export function dashboardInfo(
  t: Translate,
  name: string,
  { id, category, collectTypeName }: { id: string; category: Category; collectTypeName: string }
) {
  return {
    name,
    desc: '',
    id,
    category: category as string,
    categoryName: t(`log.analysis.category.${category}`),
    collectTypeName,
    filters: {},
    other: {}
  };
}

export function middlewareDashboard(
  t: Translate,
  name: string,
  collectTypeName: string,
  { id = `mock-${collectTypeName}`, instance = true } = {}
) {
  return {
    ...dashboardInfo(t, name, { id, category: 'middleware', collectTypeName }),
    filters: { group: true, instance }
  };
}

type Grid = Pick<LayoutItem, 'h' | 'w' | 'x' | 'y'>;
type Caption = Pick<LayoutItem, 'name' | 'description'> & { moved?: boolean; static?: boolean };
type Query =
  | { searchQuery: string; query: string; transformMode?: string; countField?: string }
  | { searchQuery?: string; queries: { key: string; query: string }[]; transformMode: string };

// 布局、标题、图表选项和查询各自独立。由日志内置面板统一分配实例 ID 和数据源。
export function logPanel<T extends { chartType: string; valueFormatter?: (value: number) => string }>(
  grid: Grid,
  caption: Caption,
  widget: T,
  dataSourceParams: Query
) {
  const { chartType, valueFormatter, ...options } = widget;
  return {
    ...grid,
    i: uuidv4(),
    ...caption,
    valueConfig: {
      chartType,
      dataSource: 1,
      ...options,
      dataSourceParams,
      ...(valueFormatter && { valueFormatter })
    }
  };
}

interface KpiCard {
  caption: Caption;
  color?: string;
  metricMode?: string;
  valueFormatter?: (value: number) => string;
  value: string;
  dataSourceParams: Query;
}

export function logKpiRow(chartType: string, width: number, cards: KpiCard[]) {
  return cards.map(({ caption, value, dataSourceParams, ...options }, index) =>
    logPanel(
      { h: 2, w: width, x: index * width, y: 0 },
      caption,
      {
        chartType,
        ...options,
        displayMaps: { type: 'single', key: '_time', value }
      },
      dataSourceParams
    )
  );
}

// 卡片聚合与点击下钻共用一份条件。多个备选条件在搜索时必须整体加括号。
export function countMetric(base: string, value: string, condition?: string | { group: string }) {
  const filter = typeof condition === 'object' ? condition.group : condition;
  const search = typeof condition === 'object' ? `(${filter})` : filter;
  const count = filter ? `count() if (${filter})` : 'count()';
  return {
    value,
    dataSourceParams: {
      searchQuery: search ? `${base} ${search}` : base,
      query: `${base} | stats by (_time:\${_time}) ${count} as ${value}`
    }
  };
}

interface MetricCard {
  name: string;
  description: string;
  metricLabel: string;
  field: string;
  icon?: string;
  color?: string;
  searchQuery: string;
  query: string;
}

export function logMetricCard(chartType: string, x: number, card: MetricCard) {
  const { name, description, field, searchQuery, query, ...options } = card;
  return logPanel(
    { h: 2, w: 3, x, y: 0 },
    { name, moved: false, static: false, description },
    {
      chartType,
      ...options,
      displayMaps: { type: 'single', key: field, value: field, tooltipField: field }
    },
    { searchQuery, query }
  );
}

export function logTable<Column>(
  chartType: string,
  columns: Column[],
  { showIndex = false } = {}
) {
  return { chartType, showIndex, columns };
}

export function logQuery(searchQuery: string, pipeline: string) {
  return { searchQuery, query: `${searchQuery} | ${pipeline}` };
}
