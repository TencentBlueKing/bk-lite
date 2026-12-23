import { v4 as uuidv4 } from 'uuid';
import type { LayoutItem } from '@/app/log/types/analysis';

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
