import { describe, expect, it } from 'vitest';
import { resolveTopoEdgeEndpoints } from '../topoLevelIndex';
import {
  TOPO_HORIZONTAL_GAP,
  resolveTopoChildPosition,
  resolveTopoExpandButtons,
  resolveTopoExpandEdge,
  resolveTopoLevelX,
  topoExpandButtonMatchesSide,
} from '../topoLayout';

describe('CMDB fallback related topology layout', () => {
  it('places dst/upstream on the left and src/downstream on the right', () => {
    expect(resolveTopoLevelX(true, 2)).toBe(TOPO_HORIZONTAL_GAP);
    expect(resolveTopoLevelX(true, 3)).toBe(TOPO_HORIZONTAL_GAP * 2);
    expect(resolveTopoLevelX(false, 2)).toBe(-TOPO_HORIZONTAL_GAP);
    expect(resolveTopoLevelX(false, 3)).toBe(-TOPO_HORIZONTAL_GAP * 2);
    expect(resolveTopoLevelX(true, 1)).toBe(0);
    expect(resolveTopoLevelX(false, 1)).toBe(0);
  });

  it('expands children further along the same side as the parent', () => {
    expect(resolveTopoChildPosition(true, 400, 10)).toEqual({
      x: 400 + TOPO_HORIZONTAL_GAP,
      y: 10,
    });
    expect(resolveTopoChildPosition(false, -400, -20)).toEqual({
      x: -400 - TOPO_HORIZONTAL_GAP,
      y: -20,
    });
  });

  it('puts expand buttons on the outer side of each tree', () => {
    expect(
      resolveTopoExpandButtons({
        currentLevel: 1,
        isSrc: false,
        hasSrc: true,
        hasDst: true,
        hasChildren: true,
        hasMore: false,
      }),
    ).toEqual({ hasLeftBtn: true, hasRightBtn: true });

    expect(
      resolveTopoExpandButtons({
        currentLevel: 2,
        isSrc: true,
        hasSrc: true,
        hasDst: false,
        hasChildren: true,
        hasMore: false,
      }),
    ).toEqual({ hasLeftBtn: false, hasRightBtn: true });

    expect(
      resolveTopoExpandButtons({
        currentLevel: 2,
        isSrc: false,
        hasSrc: false,
        hasDst: true,
        hasChildren: true,
        hasMore: true,
      }),
    ).toEqual({ hasLeftBtn: true, hasRightBtn: false });
  });

  it('matches the left button to upstream nodes and the right button to downstream nodes', () => {
    expect(topoExpandButtonMatchesSide('expandBtnL', false)).toBe(true);
    expect(topoExpandButtonMatchesSide('expandBtnL', true)).toBe(false);
    expect(topoExpandButtonMatchesSide('expandBtnR', true)).toBe(true);
    expect(topoExpandButtonMatchesSide('expandBtnR', false)).toBe(false);
  });

  it('keeps expand-edge arrows on the real association direction', () => {
    expect(resolveTopoEdgeEndpoints('src', 'host-01', 'app')).toEqual({
      source: 'app',
      target: 'host-01',
    });
    expect(resolveTopoEdgeEndpoints('dst', 'system', 'app')).toEqual({
      source: 'system',
      target: 'app',
    });
  });

  it('connects downstream expand edges on the facing inner sides', () => {
    expect(
      resolveTopoExpandEdge({
        isSrc: true,
        isBidirectional: false,
        parentId: 'app',
        childId: 'host-01',
      }),
    ).toEqual({
      source: { cell: 'app', anchor: { name: 'right', args: { dx: 7 } } },
      target: { cell: 'host-01', anchor: { name: 'left' } },
    });

    expect(
      resolveTopoExpandEdge({
        isSrc: true,
        isBidirectional: true,
        parentId: 'app',
        childId: 'host-01',
      }),
    ).toEqual({
      source: { cell: 'app', anchor: { name: 'right', args: { dx: 7 } } },
      target: { cell: 'host-01', anchor: { name: 'left', args: { dy: -10 } } },
    });
  });

  it('connects upstream expand edges on the facing inner sides', () => {
    expect(
      resolveTopoExpandEdge({
        isSrc: false,
        isBidirectional: false,
        parentId: 'app',
        childId: 'system',
      }),
    ).toEqual({
      source: { cell: 'system', anchor: { name: 'right' } },
      target: { cell: 'app', anchor: { name: 'left', args: { dy: 7 } } },
    });

    expect(
      resolveTopoExpandEdge({
        isSrc: false,
        isBidirectional: true,
        parentId: 'app',
        childId: 'system',
      }),
    ).toEqual({
      source: { cell: 'system', anchor: { name: 'right' } },
      target: { cell: 'app', anchor: { name: 'left', args: { dy: -10 } } },
    });
  });
});
