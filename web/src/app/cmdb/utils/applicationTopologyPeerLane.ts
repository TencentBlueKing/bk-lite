export const PEER_LANE_STUB = 22;
export const PEER_LANE_GAP = 22;
export const PEER_LANE_LABEL = 16;

export interface PeerLanePoint {
  x: number;
  y: number;
}

export function peerLaneExtra(laneCount: number): number {
  if (laneCount <= 0) return 0;
  return PEER_LANE_STUB + (laneCount - 1) * PEER_LANE_GAP + PEER_LANE_LABEL;
}

export function countSameRowPeerLanes(
  memberIds: string[],
  columns: number,
  links: Array<{ source: string; target: string }>,
): number[] {
  const width = Math.max(columns, 1);
  const rowCount = Math.max(1, Math.ceil(memberIds.length / width));
  const counts = Array.from({ length: memberIds.length ? rowCount : 1 }, () => 0);
  if (!memberIds.length) return counts;
  const rowById = new Map(memberIds.map((id, index) => [id, Math.floor(index / width)]));
  const seen = new Set<string>();
  links.forEach((link) => {
    if (link.source === link.target) return;
    const sourceRow = rowById.get(link.source);
    const targetRow = rowById.get(link.target);
    if (sourceRow == null || sourceRow !== targetRow) return;
    const pair = link.source < link.target
      ? `${link.source}\0${link.target}`
      : `${link.target}\0${link.source}`;
    if (seen.has(pair)) return;
    seen.add(pair);
    counts[sourceRow] += 1;
  });
  return counts;
}

export function peerLaneIndexByPair(
  pairs: Array<{ id: string; y: number; leftX: number; rightX: number }>,
): Map<string, number> {
  const byRow = new Map<number, typeof pairs>();
  pairs.forEach((pair) => {
    const row = byRow.get(pair.y) || [];
    row.push(pair);
    byRow.set(pair.y, row);
  });
  const indexes = new Map<string, number>();
  byRow.forEach((row) => {
    row
      .slice()
      .sort((left, right) => left.leftX - right.leftX || left.rightX - right.rightX || left.id.localeCompare(right.id))
      .forEach((pair, index) => indexes.set(pair.id, index));
  });
  return indexes;
}

export function peerLanePoints(input: {
  sourceCenter: { x: number; y: number };
  targetCenter: { x: number; y: number };
  nodeHeight: number;
  sourceHeight?: number;
  targetHeight?: number;
  laneIndex: number;
}): PeerLanePoint[] {
  const sourceBottom = input.sourceCenter.y + (input.sourceHeight ?? input.nodeHeight) / 2;
  const targetBottom = input.targetCenter.y + (input.targetHeight ?? input.nodeHeight) / 2;
  const laneY = Math.max(sourceBottom, targetBottom)
    + PEER_LANE_STUB
    + Math.max(0, input.laneIndex) * PEER_LANE_GAP;
  return [
    { x: input.sourceCenter.x, y: sourceBottom },
    { x: input.sourceCenter.x, y: laneY },
    { x: input.targetCenter.x, y: laneY },
    { x: input.targetCenter.x, y: targetBottom },
  ];
}
