import type { DashboardDisplayItem } from './configContracts';

export interface MetricTile {
  indexId: string;
  displayType: 'single' | 'lineChart' | 'dashboard' | 'table' | 'multipleIndexsTable';
  width: `${number}%`;
  height?: `${number}px`;
  sortIndex?: number;
  displayDimension?: string[];
  segments?: { value: number; color: string }[];
}

// 默认按声明顺序排列，允许保留历史排序值。不同面板可以使用同一指标。
export function metricDisplay(tiles: MetricTile[]): DashboardDisplayItem[] {
  return tiles.map(({ indexId, displayType, width, height = '200px', sortIndex, displayDimension = [], segments }, index) => ({
    indexId,
    displayType,
    sortIndex: sortIndex ?? index,
    displayDimension,
    ...(segments && { segments }),
    style: { height, width }
  }));
}

const interfaceDimensions = {
  detailed: ['ifOperStatus', 'ifHighSpeed', 'ifInErrors', 'ifOutErrors', 'ifInUcastPkts', 'ifOutUcastPkts', 'ifInOctets', 'ifOutOctets'],
  traffic: ['ifOperStatus', 'ifHighSpeed', 'ifInOctets', 'ifOutOctets'],
  highCapacity: ['ifOperStatus', 'ifHighSpeed', 'ifHCInOctets', 'ifHCOutOctets']
};

export function interfaceTable(metrics: keyof typeof interfaceDimensions): MetricTile {
  return {
    indexId: 'interfaces',
    displayType: 'multipleIndexsTable',
    displayDimension: [...interfaceDimensions[metrics]],
    height: '400px',
    width: '100%'
  };
}

export function loadGauge(indexId: string, period: '1m' | '5m'): MetricTile {
  const [normal, elevated, high] = period === '1m' ? [1, 2, 4] : [1.5, 3, 5];
  return {
    indexId,
    displayType: 'dashboard',
    segments: [
      { value: normal, color: '#27C274' },
      { value: elevated, color: '#FF9214' },
      { value: high, color: '#D97007' },
      { value: 20, color: '#F43B2C' }
    ],
    width: '15%'
  };
}

export function metricObject<T extends Record<string, string>, G extends { list?: string[]; default?: string[] }>(
  instance_type: string,
  groupIds: G,
  tiles: MetricTile[],
  collectTypes: T
) {
  return { instance_type, dashboardDisplay: metricDisplay(tiles), groupIds, collectTypes };
}

export function groupByFields(...list: string[]) {
  return { list, default: [...list] };
}

export function metricTiles(
  style: Pick<MetricTile, 'displayType' | 'width' | 'height' | 'displayDimension'>,
  ...ids: string[]
): MetricTile[] {
  return ids.map(indexId => ({
    indexId,
    ...style,
    displayDimension: style.displayDimension?.slice()
  }));
}
