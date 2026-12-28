/**
 * 拓扑画布操作历史：单步记录、remove 批次合并，以及撤销/重做应用。
 * X6 `removeCells` / `cell.remove()` 会打 `remove` batch，连接边作为副作用一并移除；
 * 这些移除必须合成一个撤销步。
 */
import type { Edge, Graph as X6Graph, Node } from '@antv/x6';
import type { Attr } from '@antv/x6/es/registry/attr';

export const REMOVE_BATCH_NAME = 'remove';

export interface OperationSnapshot extends Record<string, unknown> {
  attrs?: Attr.CellAttrs;
  data?: unknown;
  size?: { width: number; height: number };
  position?: { x: number; y: number };
  vertices?: Array<{ x: number; y: number }>;
}

export interface CellOperation {
  action: 'add' | 'delete' | 'update' | 'move';
  data: {
    before?: OperationSnapshot;
    after?: OperationSnapshot;
  };
  cellType: 'node' | 'edge';
  cellId: string;
}

export interface HistoryEntry {
  operations: CellOperation[];
}

type NodePositionSnapshot = ReturnType<Node['getPosition']>;
type EdgeVerticesSnapshot = ReturnType<Edge['getVertices']>;

export interface GraphOperationHistoryBinding {
  recordOperation: (operation: CellOperation) => void;
  startBatch: () => void;
  stopBatch: () => void;
  onNodeRemoved?: () => void;
}

const addCellFromSnapshot = (
  graph: X6Graph,
  operation: CellOperation,
  snapshot?: OperationSnapshot,
) => {
  if (!snapshot || graph.getCellById(operation.cellId)) return;
  if (operation.cellType === 'node') {
    graph.addNode(snapshot);
    return;
  }
  graph.addEdge(snapshot);
};

const removeCellIfPresent = (graph: X6Graph, cellId: string) => {
  const cell = graph.getCellById(cellId);
  if (cell) {
    graph.removeCell(cell);
  }
};

export type HistoryDirection = 'undo' | 'redo';

const applyCellOperation = (
  graph: X6Graph,
  operation: CellOperation,
  direction: HistoryDirection,
) => {
  const { action, cellId, cellType, data } = operation;
  const snapshot = direction === 'undo' ? data.before : data.after;
  if (action === 'add' || action === 'delete') {
    const restore = direction === 'undo' ? action === 'delete' : action === 'add';
    if (restore) addCellFromSnapshot(graph, operation, snapshot);
    else removeCellIfPresent(graph, cellId);
    return;
  }

  const cell = graph.getCellById(cellId);
  if (!cell || !snapshot) return;
  if (action === 'move') {
    if (cellType === 'node' && cell.isNode()) {
      cell.setPosition(snapshot.position as NodePositionSnapshot);
    } else if (cellType === 'edge' && cell.isEdge() && snapshot.vertices) {
      cell.setVertices(snapshot.vertices);
    }
    return;
  }

  if (snapshot.attrs) cell.setAttrs(snapshot.attrs);
  if (snapshot.data) cell.setData(snapshot.data);
  if (snapshot.size && cellType === 'node' && cell.isNode()) {
    cell.setSize(snapshot.size);
  }
};

export const applyHistoryEntry = (
  graph: X6Graph,
  entry: HistoryEntry,
  direction: HistoryDirection,
) => {
  const changes: CellOperation[] = [];
  const deletedNodes: CellOperation[] = [];
  const deletedEdges: CellOperation[] = [];
  for (const operation of entry.operations) {
    if (operation.action !== 'delete') changes.push(operation);
    else if (operation.cellType === 'node') deletedNodes.push(operation);
    else deletedEdges.push(operation);
  }

  // 撤销时倒序回放修改。删除批次始终先处理节点，保证恢复边时端点已存在，
  // 重做时让 X6 先随节点删除关联边，再清理独立选中的边。
  const apply = (operation: CellOperation) => applyCellOperation(graph, operation, direction);
  if (direction === 'undo') changes.reverse();
  changes.forEach(apply);
  deletedNodes.forEach(apply);
  deletedEdges.forEach(apply);
};

export const bindGraphOperationHistory = (
  graph: X6Graph,
  {
    recordOperation,
    startBatch,
    stopBatch,
    onNodeRemoved,
  }: GraphOperationHistoryBinding,
) => {
  const handleBatchStart = ({ name }: { name: string }) => {
    if (name === REMOVE_BATCH_NAME) {
      startBatch();
    }
  };

  const handleBatchStop = ({ name }: { name: string }) => {
    if (name === REMOVE_BATCH_NAME) {
      stopBatch();
    }
  };

  const recordCell = (cell: Node | Edge, action: 'add' | 'delete') => {
    recordOperation({
      action,
      cellType: cell.isNode() ? 'node' : 'edge',
      cellId: cell.id,
      data: action === 'add' ? { after: cell.toJSON() } : { before: cell.toJSON() },
    });
  };

  const handleNodeAdded = ({ node }: { node: Node }) => recordCell(node, 'add');
  const handleNodeRemoved = ({ node }: { node: Node }) => {
    recordCell(node, 'delete');
    onNodeRemoved?.();
  };
  const handleEdgeAdded = ({ edge }: { edge: Edge }) => recordCell(edge, 'add');
  const handleEdgeRemoved = ({ edge }: { edge: Edge }) => recordCell(edge, 'delete');

  const nodePositions = new Map<string, NodePositionSnapshot>();
  const edgeVertices = new Map<string, EdgeVerticesSnapshot>();

  const handleNodeMoveStart = ({ node }: { node: Node }) => {
    nodePositions.set(node.id, node.getPosition());
  };

  const handleNodeMoved = ({ node }: { node: Node }) => {
    const oldPosition = nodePositions.get(node.id);
    if (oldPosition) {
      const newPosition = node.getPosition();
      if (oldPosition.x !== newPosition.x || oldPosition.y !== newPosition.y) {
        recordOperation({
          action: 'move',
          cellType: 'node',
          cellId: node.id,
          data: {
            before: { position: oldPosition },
            after: { position: newPosition },
          },
        });
      }
      nodePositions.delete(node.id);
    }
  };

  const handleEdgeVerticesStart = ({ edge }: { edge: Edge }) => {
    edgeVertices.set(edge.id, edge.getVertices());
  };

  const handleEdgeVerticesChanged = ({ edge }: { edge: Edge }) => {
    const oldVertices = edgeVertices.get(edge.id);
    if (oldVertices) {
      const newVertices = edge.getVertices();
      recordOperation({
        action: 'move',
        cellType: 'edge',
        cellId: edge.id,
        data: {
          before: { vertices: oldVertices },
          after: { vertices: newVertices },
        },
      });
      edgeVertices.delete(edge.id);
    }
  };

  graph.on('batch:start', handleBatchStart);
  graph.on('batch:stop', handleBatchStop);
  graph.on('node:added', handleNodeAdded);
  graph.on('node:removed', handleNodeRemoved);
  graph.on('edge:added', handleEdgeAdded);
  graph.on('edge:removed', handleEdgeRemoved);
  graph.on('node:move', handleNodeMoveStart);
  graph.on('node:moved', handleNodeMoved);
  graph.on('edge:change:vertices', handleEdgeVerticesStart);
  graph.on('edge:change:vertices', handleEdgeVerticesChanged);

  return () => {
    graph.off('batch:start', handleBatchStart);
    graph.off('batch:stop', handleBatchStop);
    graph.off('node:added', handleNodeAdded);
    graph.off('node:removed', handleNodeRemoved);
    graph.off('edge:added', handleEdgeAdded);
    graph.off('edge:removed', handleEdgeRemoved);
    graph.off('node:move', handleNodeMoveStart);
    graph.off('node:moved', handleNodeMoved);
    graph.off('edge:change:vertices', handleEdgeVerticesStart);
    graph.off('edge:change:vertices', handleEdgeVerticesChanged);
    nodePositions.clear();
    edgeVertices.clear();
  };
};
