import type {
  RelatedTopologyGraphEdge,
  RelatedTopologyGraphModel,
  RelatedTopologyGraphNode,
  RelatedTopologyResponse,
  RelatedTopologyTreeNode,
} from './types';
import {
  RELATED_TOPOLOGY_DEFAULT_CHROME,
  RELATED_TOPOLOGY_VISUAL,
  type RelatedTopologyGraphChrome,
} from './visual';

const HORIZONTAL_GAP = RELATED_TOPOLOGY_VISUAL.columnGap;
const MIN_VERTICAL_GAP = RELATED_TOPOLOGY_VISUAL.rowGap;
const NODE_VERTICAL_GAP = RELATED_TOPOLOGY_VISUAL.rowGap;
const ASSOCIATION_TYPE_KEY: Record<string, string> = {
  belong: 'dashboard.associationType.belong',
  group: 'dashboard.associationType.group',
  run: 'dashboard.associationType.run',
  install_on: 'dashboard.associationType.install_on',
  contains: 'dashboard.associationType.contains',
  connect: 'dashboard.associationType.connect',
};

const ASSOCIATION_TYPE_FALLBACK: Record<string, string> = {
  belong: 'Belongs to',
  group: 'Composed of',
  run: 'Runs on',
  install_on: 'Installed on',
  contains: 'Contains',
  connect: 'Related',
};

type AssociationLabelTranslate = (id: string, defaultMessage?: string) => string;

export function resolveAssociationLabel(
  asstName?: string | null,
  asstId?: string | null,
  t?: AssociationLabelTranslate,
): string {
  const named = String(asstName || '').trim();
  if (named) {
    return named;
  }
  const id = String(asstId || '').trim();
  const fallback = ASSOCIATION_TYPE_FALLBACK[id];
  if (!fallback) {
    return id;
  }
  const key = ASSOCIATION_TYPE_KEY[id];
  return t && key ? t(key, fallback) : fallback;
}

export function formatAlertBadgeText(
  count: number | null | undefined,
): string | null {
  if (count == null || count <= 0) {
    return null;
  }
  return count > 99 ? '99+' : String(count);
}

export const ALERT_CARD_STROKE_WIDTH = 1;

export function alertBadgeFill(maxLevel: string | null | undefined): string {
  const normalized = String(maxLevel || '').toLowerCase();
  if (
    normalized === 'critical' ||
    normalized === 'error' ||
    normalized === '0' ||
    normalized === '1'
  ) {
    return 'var(--color-fail)';
  }
  return 'var(--color-warning)';
}

export function alertCardStroke(
  alertCount: number | null | undefined,
  maxLevel: string | null | undefined,
): { stroke: string; strokeWidth: number } | null {
  if (!formatAlertBadgeText(alertCount)) {
    return null;
  }
  return {
    stroke: alertBadgeFill(maxLevel),
    strokeWidth: ALERT_CARD_STROKE_WIDTH,
  };
}

export type RelatedNodeMonitorState = 'unmapped' | 'quiet' | 'alerting';


export function resolveRelatedNodeMonitorState(node: {
  monitorId?: string | null;
  alertCount?: number | null;
}): RelatedNodeMonitorState {
  const mapped = Boolean(String(node.monitorId || '').trim());
  if (!mapped || node.alertCount == null) {
    return 'unmapped';
  }
  if (!formatAlertBadgeText(node.alertCount)) {
    return 'quiet';
  }
  return 'alerting';
}

export function relatedNodeCardAppearance(
  node: {
    isCenter: boolean;
    monitorId?: string | null;
    alertCount?: number | null;
    maxLevel?: string | null;
  },
  chrome: RelatedTopologyGraphChrome = RELATED_TOPOLOGY_DEFAULT_CHROME,
): {
  state: RelatedNodeMonitorState;
  badge: string | null;
  body: Record<string, unknown>;
} {
  const state = resolveRelatedNodeMonitorState(node);
  const base = node.isCenter
    ? chrome.cardActiveBody
    : chrome.cardDefaultBody;

  if (state === 'unmapped') {
    return {
      state,
      badge: null,
      body: {
        ...base,
        fill: chrome.unmappedFill,
        stroke: node.isCenter ? base.stroke : chrome.unmappedStroke,
        strokeDasharray: node.isCenter ? 'none' : '4 3',
      },
    };
  }

  return {
    state,
    badge: formatAlertBadgeText(node.alertCount),
    body: {
      ...base,
      ...(alertCardStroke(node.alertCount, node.maxLevel) || {}),
      strokeDasharray: 'none',
    },
  };
}

export function isEmptyRelatedTopology(
  payload: RelatedTopologyResponse | null | undefined,
): boolean {
  if (!payload) {
    return true;
  }
  const srcChildren = asTree(payload.src_result)?.children?.length ?? 0;
  const dstChildren = asTree(payload.dst_result)?.children?.length ?? 0;
  return srcChildren === 0 && dstChildren === 0;
}

export function buildRelatedTopologyGraph(
  payload: RelatedTopologyResponse,
  t?: AssociationLabelTranslate,
): RelatedTopologyGraphModel {
  const centerId = String(payload.center_inst_uuid || '');
  const nodes = new Map<string, RelatedTopologyGraphNode>();
  const edges: RelatedTopologyGraphEdge[] = [];
  const nodeDepths = new Map<string, number>();
  const srcRoot = asTree(payload.src_result);
  const dstRoot = asTree(payload.dst_result);
  if (centerId) {
    nodeDepths.set(centerId, 0);
  }

  const ensureNode = (treeNode: RelatedTopologyTreeNode): string | null => {
    const id = String(treeNode.inst_uuid || '');
    if (!id) {
      return null;
    }
    const existing = nodes.get(id);
    if (existing) {
      return id;
    }
    nodes.set(id, {
      id,
      name: String(treeNode.inst_name || id),
      modelId: String(treeNode.model_id || ''),
      modelName: String(treeNode.model_name || '').trim() || String(treeNode.model_id || ''),
      isCenter: id === centerId,
      monitorId: String(treeNode.monitor_id || ''),
      alertCount:
        treeNode.alert_count === undefined ? null : treeNode.alert_count,
      maxLevel: treeNode.max_level ?? null,
      x: 0,
      y: 0,
    });
    return id;
  };

  const walk = (
    treeNode: RelatedTopologyTreeNode | null,
    depth: number,
    side: 'src' | 'dst',
    parentId: string | null,
  ) => {
    if (!treeNode) {
      return;
    }
    const id = ensureNode(treeNode);
    if (!id) {
      return;
    }
    const direction = side === 'src' ? 1 : -1;
    const node = nodes.get(id);
    if (node && id === centerId) {
      node.x = 0;
      node.y = 0;
    } else if (
      node
      && (!nodeDepths.has(id) || depth < nodeDepths.get(id)!)
    ) {
      node.x = direction * HORIZONTAL_GAP * depth;
      nodeDepths.set(id, depth);
    }
    if (parentId && parentId !== id) {
      const edgeId = `${parentId}->${id}:${side}:${edges.length}`;
      edges.push({
        id: edgeId,
        source: side === 'src' ? parentId : id,
        target: side === 'src' ? id : parentId,
        label: resolveAssociationLabel(treeNode.asst_name, treeNode.asst_id, t),
      });
    }
    (treeNode.children || []).forEach((child) =>
      walk(child, depth + 1, side, id),
    );
  };

  if (srcRoot) {
    walk(srcRoot, 0, 'src', null);
  }
  if (dstRoot) {
    walk(dstRoot, 0, 'dst', null);
  }

  const positioned = layoutColumns(Array.from(nodes.values()), centerId, edges);
  return {
    centerId,
    empty: isEmptyRelatedTopology(payload),
    nodes: positioned,
    edges,
  };
}

function asTree(
  value: RelatedTopologyResponse['src_result'],
): RelatedTopologyTreeNode | null {
  if (!value || typeof value !== 'object' || !('inst_uuid' in value) || !value.inst_uuid) {
    return null;
  }
  return value;
}

function layoutColumns(
  nodes: RelatedTopologyGraphNode[],
  centerId: string,
  edges: RelatedTopologyGraphEdge[],
): RelatedTopologyGraphNode[] {
  const columns = new Map<number, RelatedTopologyGraphNode[]>();
  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const neighbors = new Map<string, string[]>();
  const addNeighbor = (from: string, to: string) => {
    const list = neighbors.get(from) || [];
    list.push(to);
    neighbors.set(from, list);
  };
  edges.forEach((edge) => {
    addNeighbor(edge.source, edge.target);
    addNeighbor(edge.target, edge.source);
  });

  nodes.forEach((node) => {
    const column = node.id === centerId ? 0 : Math.round(node.x / HORIZONTAL_GAP);
    const list = columns.get(column) || [];
    list.push(node);
    columns.set(column, list);
  });

  const gap = Math.max(MIN_VERTICAL_GAP, NODE_VERTICAL_GAP);
  const packColumn = (column: number, columnNodes: RelatedTopologyGraphNode[]) => {
    const preferred = average(
      columnNodes.map((node) => barycenterY(node, nodeById, neighbors)),
    );
    const totalHeight = (columnNodes.length - 1) * gap;
    const startY = preferred - totalHeight / 2;
    columnNodes.forEach((node, index) => {
      node.x = column * HORIZONTAL_GAP;
      node.y = startY + index * gap;
    });
  };

  const orderedColumns = Array.from(columns.keys()).sort((a, b) => a - b);
  orderedColumns.forEach((column) => {
    packColumn(column, columns.get(column) || []);
  });
  pinCenter(nodes, centerId);

  orderedColumns.forEach((column) => {
    const columnNodes = columns.get(column) || [];
    columnNodes.sort(
      (left, right) =>
        barycenterY(left, nodeById, neighbors)
        - barycenterY(right, nodeById, neighbors),
    );
    packColumn(column, columnNodes);
  });
  pinCenter(nodes, centerId);
  return nodes;
}

function barycenterY(
  node: RelatedTopologyGraphNode,
  nodeById: Map<string, RelatedTopologyGraphNode>,
  neighbors: Map<string, string[]>,
): number {
  const linked = (neighbors.get(node.id) || [])
    .map((id) => nodeById.get(id)?.y)
    .filter((value): value is number => typeof value === 'number');
  return linked.length ? average(linked) : node.y;
}

function average(values: number[]): number {
  if (!values.length) {
    return 0;
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function pinCenter(nodes: RelatedTopologyGraphNode[], centerId: string) {
  const center = nodes.find((node) => node.id === centerId);
  if (center) {
    center.x = 0;
    center.y = 0;
  }
}
