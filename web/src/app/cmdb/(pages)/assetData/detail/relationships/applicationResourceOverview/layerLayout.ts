import {
  LAYER_KEYS,
  type LayerKey,
} from '@/app/cmdb/utils/applicationResourceLayer';
import { peerLaneExtra } from '@/app/cmdb/utils/applicationTopologyPeerLane';

export { LAYER_KEYS, type LayerKey };

export const LAYER_TITLE_KEYS: Record<LayerKey, string> = {
  root: 'ApplicationResourceOverview.layerSystem',
  service: 'ApplicationResourceOverview.layerServiceTier',
  host: 'ApplicationResourceOverview.layerHost',
  appService: 'ApplicationResourceOverview.layerAppService',
  infrastructure: 'ApplicationResourceOverview.layerInfrastructure',
};

export const LAYOUT_NODE = {
  width: 248,
  height: 68,
} as const;

export const COL_STRIDE = 272;
export const ROW_STRIDE = 88;
export const BAND_PAD_Y = 28;
export const LAYER_GAP = 32;
export const CANVAS_PAD_X = 24;
export const LAYER_LABEL_RAIL_PX = 132;
export const ORIGIN_X = LAYOUT_NODE.width / 2 + CANVAS_PAD_X;
export const START_Y = 24;
export const DEFAULT_LANE_WIDTH = 1100;

export interface LayerBand {
  key: LayerKey;
  top: number;
  bottom: number;
  labelY: number;
}

export interface PackedNodePosition {
  id: string;
  x: number;
  y: number;
  layer: LayerKey;
}

// 单带纵向最大行数：超过则增加列数（内容变宽、可横向平移），避免整张图过高。
export const MAX_ROWS_PER_BAND = 16;

export function columnsForLaneWidth(laneWidth: number): number {
  const usable = Math.max(laneWidth - 32, COL_STRIDE);
  return Math.max(1, Math.floor(usable / COL_STRIDE));
}

/** 根据最大带节点数计算列数，保证单带行数不超过 MAX_ROWS_PER_BAND。 */
export function columnsForMaxBand(baseColumns: number, maxBandSize: number): number {
  const needed = Math.ceil(Math.max(maxBandSize, 1) / MAX_ROWS_PER_BAND);
  return Math.max(1, baseColumns, needed);
}

export function packLayeredNodes(params: {
  layers: Record<LayerKey, Array<{ id: string }>>;
  laneWidth: number;
  peerLaneCounts?: Partial<Record<LayerKey, number[]>>;
  bandKeys?: LayerKey[];
  columns?: number;
}): { positions: PackedNodePosition[]; bands: LayerBand[] } {
  const bandKeys = params.bandKeys && params.bandKeys.length ? params.bandKeys : [...LAYER_KEYS];
  const columns = params.columns && params.columns > 0 ? params.columns : columnsForLaneWidth(params.laneWidth);
  const gridWidth = Math.max(0, columns - 1) * COL_STRIDE;
  const positions: PackedNodePosition[] = [];
  const bands: LayerBand[] = [];
  let yCursor = START_Y;
  const rowGap = ROW_STRIDE - LAYOUT_NODE.height;

  for (const key of bandKeys) {
    const nodes = params.layers[key] || [];
    const centeredRoot = key === 'root' && nodes.length <= 1;
    const layerColumns = centeredRoot ? 1 : columns;
    const rows = Math.max(1, Math.ceil(nodes.length / layerColumns));
    const laneCounts = params.peerLaneCounts?.[key] ?? [];
    const top = yCursor;
    const rowCenterY: number[] = [];
    let cursor = top + BAND_PAD_Y;
    for (let row = 0; row < rows; row += 1) {
      rowCenterY[row] = cursor + LAYOUT_NODE.height / 2;
      const extra = peerLaneExtra(laneCounts[row] ?? 0);
      cursor += LAYOUT_NODE.height + extra + (row < rows - 1 ? rowGap : 0);
    }
    const bottom = cursor + BAND_PAD_Y;

    nodes.forEach((node, index) => {
      const row = Math.floor(index / layerColumns);
      const col = index % layerColumns;
      const x = centeredRoot
        ? ORIGIN_X + gridWidth / 2
        : ORIGIN_X + col * COL_STRIDE;
      positions.push({
        id: node.id,
        x,
        y: rowCenterY[row],
        layer: key,
      });
    });

    bands.push({
      key,
      top,
      bottom,
      labelY: (rowCenterY[0] + rowCenterY[rows - 1]) / 2,
    });
    yCursor = bottom + LAYER_GAP;
  }

  return { positions, bands };
}

export function resolveBandIndex(centerY: number, bands: LayerBand[]): number {
  if (!bands.length) return 0;
  const containing = bands.findIndex((band) => centerY >= band.top && centerY <= band.bottom);
  if (containing >= 0) return containing;
  return bands.reduce((nearest, band, index) => {
    const nearestMid = (bands[nearest].top + bands[nearest].bottom) / 2;
    const mid = (band.top + band.bottom) / 2;
    return Math.abs(centerY - mid) < Math.abs(centerY - nearestMid) ? index : nearest;
  }, 0);
}
