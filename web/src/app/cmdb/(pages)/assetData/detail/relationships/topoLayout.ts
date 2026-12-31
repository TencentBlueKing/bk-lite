export const TOPO_HORIZONTAL_GAP = 400;

export function resolveTopoLevelX(
  isSrc: boolean,
  level: number,
  gap: number = TOPO_HORIZONTAL_GAP,
): number {
  if (level <= 1) {
    return 0;
  }
  const sign = isSrc ? 1 : -1;
  return sign * gap * (level - 1);
}

export function resolveTopoChildPosition(
  isSrc: boolean,
  parentX: number,
  y: number,
  gap: number = TOPO_HORIZONTAL_GAP,
): { x: number; y: number } {
  return {
    x: parentX + (isSrc ? gap : -gap),
    y,
  };
}

export function resolveTopoExpandButtons(input: {
  currentLevel: number;
  isSrc: boolean;
  hasSrc: boolean;
  hasDst: boolean;
  hasChildren: boolean;
  hasMore: boolean;
}): { hasLeftBtn: boolean; hasRightBtn: boolean } {
  const { currentLevel, isSrc, hasSrc, hasDst, hasChildren, hasMore } = input;
  if (currentLevel === 1) {
    return {
      hasLeftBtn: hasDst || hasMore,
      hasRightBtn: hasSrc,
    };
  }
  if (isSrc) {
    return {
      hasLeftBtn: false,
      hasRightBtn: hasChildren || hasMore,
    };
  }
  return {
    hasLeftBtn: hasChildren || hasMore,
    hasRightBtn: false,
  };
}

export function topoExpandButtonMatchesSide(
  buttonName: string | null,
  isSrc: boolean,
): boolean {
  if (buttonName === 'expandBtnL') {
    return !isSrc;
  }
  if (buttonName === 'expandBtnR') {
    return isSrc;
  }
  return false;
}

export interface TopoExpandAnchor {
  name: 'left' | 'right';
  args?: { dx?: number; dy?: number };
}

export interface TopoExpandEdgeEnd {
  cell: string;
  anchor: TopoExpandAnchor;
}

export function resolveTopoExpandEdge(input: {
  isSrc: boolean;
  isBidirectional: boolean;
  parentId: string;
  childId: string;
}): { source: TopoExpandEdgeEnd; target: TopoExpandEdgeEnd } {
  const { isSrc, isBidirectional, parentId, childId } = input;
  if (isSrc) {
    return {
      source: { cell: parentId, anchor: { name: 'right', args: { dx: 7 } } },
      target: {
        cell: childId,
        anchor: isBidirectional
          ? { name: 'left', args: { dy: -10 } }
          : { name: 'left' },
      },
    };
  }
  return {
    source: { cell: childId, anchor: { name: 'right' } },
    target: {
      cell: parentId,
      anchor: {
        name: 'left',
        args: { dy: isBidirectional ? -10 : 7 },
      },
    },
  };
}
