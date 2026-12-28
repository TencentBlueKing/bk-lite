/**
 * 图形历史记录管理 Hook
 * 负责撤销/重做功能、操作记录和样式管理
 */
import { useCallback, useState, useRef } from 'react';
import type { Graph as X6Graph, Node, Edge, Cell } from '@antv/x6';
import { COLORS } from '../constants/nodeDefaults';
import { addEdgeTools } from '../utils/topologyUtils';
import {
  highlightTopologyNode,
  resetTopologyNodeChrome,
} from '../utils/topologySelectionChrome';
import {
  applyHistoryEntry,
  type CellOperation,
  type HistoryDirection,
  type HistoryEntry,
} from './graphOperationHistory';

const OPERATION_HISTORY_LIMIT = 50; // 操作历史记录最大数量
const UNDO_REDO_DEBOUNCE = 50; // 撤销/重做防抖时间（ms）

export type { CellOperation as OperationRecord, HistoryEntry };

export const useGraphHistory = (graphInstance: X6Graph | null) => {
  const isPerformingUndoRedo = useRef(false);
  const isInitializing = useRef(true);
  const batchDepthRef = useRef(0);
  const pendingBatchRef = useRef<CellOperation[]>([]);

  const [{ entries, index }, setHistory] = useState<{ entries: HistoryEntry[]; index: number }>({
    entries: [],
    index: -1,
  });

  const resetAllStyles = useCallback((graph: X6Graph) => {
    graph.getNodes().forEach((node: Node) => {
      resetTopologyNodeChrome(node);
    });

    graph.getEdges().forEach((edge: Edge) => {
      const edgeData = edge.getData();
      const customColor = edgeData?.styleConfig?.lineColor;

      edge.setAttrs({
        line: {
          ...edge.getAttrs().line,
          stroke: customColor || COLORS.EDGE.DEFAULT,
        },
      });
    });
  }, []);

  const highlightCell = useCallback((cell: Cell) => {
    if (cell.isNode()) {
      highlightTopologyNode(cell);
    } else if (cell.isEdge()) {
      cell.setAttrs({
        line: {
          ...cell.getAttrs().line,
          stroke: COLORS.EDGE.SELECTED,
          strokeWidth: 1,
        },
      });
      addEdgeTools(cell);
    }
  }, []);

  const highlightNode = useCallback((node: Node) => {
    highlightTopologyNode(node);
  }, []);

  const resetNodeStyle = useCallback((node: Node) => {
    resetTopologyNodeChrome(node);
  }, []);

  const commitEntry = useCallback((operations: CellOperation[]) => {
    if (operations.length === 0) return;

    setHistory(({ entries, index }) => {
      const next = [...entries.slice(0, index + 1), { operations }].slice(-OPERATION_HISTORY_LIMIT);
      return { entries: next, index: next.length - 1 };
    });
  }, []);

  const startBatch = useCallback(() => {
    batchDepthRef.current += 1;
  }, []);

  const stopBatch = useCallback(() => {
    if (batchDepthRef.current === 0) return;
    batchDepthRef.current -= 1;
    if (batchDepthRef.current === 0) {
      const operations = pendingBatchRef.current;
      pendingBatchRef.current = [];
      commitEntry(operations);
    }
  }, [commitEntry]);

  const recordOperation = useCallback((operation: CellOperation) => {
    if (isPerformingUndoRedo.current || isInitializing.current) return;

    if (batchDepthRef.current > 0) {
      pendingBatchRef.current.push(operation);
      return;
    }

    commitEntry([operation]);
  }, [commitEntry]);

  const moveHistory = useCallback((direction: HistoryDirection) => {
    if (!graphInstance || isPerformingUndoRedo.current) return;
    const undoing = direction === 'undo';
    const entry = entries[undoing ? index : index + 1];
    if (!entry) return;

    try {
      isPerformingUndoRedo.current = true;
      applyHistoryEntry(graphInstance, entry, direction);
      setHistory((current) => ({ ...current, index: undoing ? index - 1 : index + 1 }));
      setTimeout(() => {
        isPerformingUndoRedo.current = false;
      }, UNDO_REDO_DEBOUNCE);
    } catch (error) {
      console.error(undoing ? '撤销失败:' : '重做失败:', error);
      isPerformingUndoRedo.current = false;
    }
  }, [graphInstance, entries, index]);

  const undo = useCallback(() => moveHistory('undo'), [moveHistory]);
  const redo = useCallback(() => moveHistory('redo'), [moveHistory]);

  const clearOperationHistory = useCallback(() => {
    pendingBatchRef.current = [];
    batchDepthRef.current = 0;
    setHistory({ entries: [], index: -1 });
  }, []);

  const startInitialization = useCallback(() => {
    isInitializing.current = true;
  }, []);

  const finishInitialization = useCallback(() => {
    isInitializing.current = false;
  }, []);

  const canUndo = index >= 0 && index < entries.length;
  const canRedo = index >= -1 && index < entries.length - 1;

  return {
    // 样式管理
    resetAllStyles,
    highlightCell,
    highlightNode,
    resetNodeStyle,

    // 操作记录
    recordOperation,
    startBatch,
    stopBatch,

    // 撤销/重做
    undo,
    redo,
    canUndo,
    canRedo,

    // 历史管理
    clearOperationHistory,
    startInitialization,
    finishInitialization,

    // 内部状态（供外部监听事件使用）
    isPerformingUndoRedo,
  };
};
