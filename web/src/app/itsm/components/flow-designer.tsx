'use client';

import {
  Background,
  BaseEdge,
  ConnectionLineType,
  EdgeLabelRenderer,
  getSmoothStepPath,
  Handle,
  MarkerType,
  NodeToolbar,
  Position,
  ReactFlow,
  ReactFlowProvider,
  addEdge,
  useEdgesState,
  useNodeId,
  useNodesState,
  useNodesInitialized,
  useReactFlow,
  type Connection,
  type EdgeProps,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import { Button, Input, Select, Tag, Tooltip } from 'antd';
import { FullscreenOutlined, PartitionOutlined, ZoomInOutlined, ZoomOutOutlined } from '@ant-design/icons';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  DEMO_FLOW,
  canvasFromDesign,
  designFromCanvas,
  type CanvasEdge,
  type CanvasNode,
  type CanvasNodeData,
  type FlowDesign,
} from '../constants/demo-flow';
import { NODE_GROUPS, NODE_PALETTE, nodeLabelId } from '../constants/node-catalog';

const NODE_GROUP_BAR: Record<string, string> = {
  event: 'var(--color-success)',
  basic: 'var(--color-text-3)',
  gateway: 'var(--color-warning)',
  dispatch: 'var(--color-primary)',
  subprocess: 'var(--color-primary)',
  knowledge: 'var(--color-success)',
};
import { NodeSettings, flattenNodeFields } from './node-settings';
import type { ConditionGroup, ConditionItem, FormFieldSchema } from '../types';
import { ConditionBuilder } from './condition-builder';
import { CanvasTools, NodeTools } from './canvas-tools';
import { SplitEdge, useStoredWidth } from './designer-split';
import { UserSelector } from './user-selector';
import { NodeGlyph } from './node-glyph';
import { jobBadge, upstreamJobOutputs } from './job-node-config';
import { JobNodeSettings } from './job-node-settings';
import { IntegrationNodeSettings } from './integration-node-settings';
import { useTranslation } from '@/utils/i18n';

const NODE_WIDTH = 148;
const NODE_HEIGHT = 56;
const GATEWAY_TYPES = new Set(['parallel', 'parallel_condition', 'branch', 'branch_condition', 'exclusive', 'converge']);
const BRANCH_TYPES = new Set(['branch', 'branch_condition', 'parallel_condition', 'exclusive']);

type ItsmFlowNodeType = Node<CanvasNodeData, 'itsm'>;

const flowActions: {
  copyNode: (id: string) => void;
  removeNode: (id: string) => void;
  removeEdge: (id: string) => void;
} = {
  copyNode: () => undefined,
  removeNode: () => undefined,
  removeEdge: () => undefined,
};

function ItsmNode({ data, selected }: NodeProps<ItsmFlowNodeType>) {
  const { t } = useTranslation();
  const nodeId = useNodeId();
  const [hovered, setHovered] = useState(false);
  const hideTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const typeLabel = t(nodeLabelId(data.nodeType));
  const handleClass = '!h-2.5 !w-2.5 !rounded-full !border-2 !border-[var(--color-bg)] !bg-[var(--color-primary)]';
  const showTools = () => {
    clearTimeout(hideTimer.current);
    setHovered(true);
  };
  const hideTools = () => {
    clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => setHovered(false), 200);
  };
  useEffect(() => () => clearTimeout(hideTimer.current), []);

  return (
    <div
      style={{ width: NODE_WIDTH, height: NODE_HEIGHT }}
      className={`relative flex items-center gap-2.5 rounded-lg border-[1px] border-solid px-3 py-2 transition-all ${
        selected
          ? 'border-[var(--color-primary)] bg-[var(--color-primary-bg-active)]'
          : 'border-[var(--color-border)] bg-[var(--color-bg)] hover:border-[var(--color-primary)]'
      }`}
      onMouseEnter={showTools}
      onMouseLeave={hideTools}
    >
      {nodeId ? (
        <NodeToolbar isVisible={selected || hovered} position={Position.Top} align="end" offset={0}>
          <div onMouseEnter={showTools} onMouseLeave={hideTools}>
            <NodeTools onCopy={() => flowActions.copyNode(nodeId)} onDelete={() => flowActions.removeNode(nodeId)} />
          </div>
        </NodeToolbar>
      ) : null}
      {data.nodeType === 'start' ? null : (
        <Handle type="target" position={Position.Left} isConnectableStart={false} className={handleClass} />
      )}
      <NodeGlyph type={data.nodeType} />
      <div className="flex min-w-0 flex-1 flex-col justify-center">
        <span className="truncate text-xs font-semibold text-[var(--color-text-1)]">{data.label}</span>
        {data.auto?.kind === 'job_template' ? (
          <span className="w-fit max-w-full truncate rounded bg-[var(--color-primary-bg-active)] px-1 text-[11px] text-[var(--color-primary)]">
            {jobBadge(data.auto)}
          </span>
        ) : <span className="truncate text-[11px] text-[var(--color-text-3)]">{typeLabel}</span>}
      </div>
      {data.nodeType === 'end' ? null : (
        <Handle type="source" position={Position.Right} isConnectableEnd={false} className={handleClass} />
      )}
    </div>
  );
}

function ItsmEdge({ id, selected, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, style }: EdgeProps) {
  const [path, labelX, labelY] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition });
  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} interactionWidth={16} />
      {selected ? (
        <EdgeLabelRenderer>
          <div className="pointer-events-auto absolute" style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}>
            <CanvasTools onDelete={() => flowActions.removeEdge(id)} />
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </>
  );
}

const NODE_TYPES = { itsm: ItsmNode };
const EDGE_TYPES = { itsm: ItsmEdge };

const INITIAL = canvasFromDesign(DEMO_FLOW);

interface FlowDesignerProps {
  design?: FlowDesign;
  fields?: string[];
  formFields?: FormFieldSchema[];
  invalidNodeIds?: string[];
  onChange?: (design: FlowDesign) => void;
}

const CANVAS_FIT = { padding: 0.2, maxZoom: 1, duration: 0 };

const layoutNodes = (nodes: CanvasNode[], edges: CanvasEdge[]): CanvasNode[] => {
  const graph = new dagre.graphlib.Graph();
  graph.setDefaultEdgeLabel(() => ({}));
  graph.setGraph({ rankdir: 'LR', nodesep: 40, ranksep: 64 });
  nodes.forEach((node) => graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT }));
  edges.forEach((edge) => graph.setEdge(edge.source, edge.target));
  dagre.layout(graph);
  return nodes.map((node) => {
    const position = graph.node(node.id);
    return {
      ...node,
      position: {
        x: position.x - NODE_WIDTH / 2,
        y: position.y - NODE_HEIGHT / 2,
      },
    };
  });
};

function FitCanvasOnce() {
  const { fitView } = useReactFlow();
  const initialized = useNodesInitialized();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const fitted = useRef(false);
  useEffect(() => {
    const root = rootRef.current;
    if (!root || fitted.current) return;
    const tryFit = () => {
      if (fitted.current || !initialized) return;
      const box = root.getBoundingClientRect();
      if (box.width < 40 || box.height < 40) return;
      fitted.current = true;
      void fitView(CANVAS_FIT);
      observer.disconnect();
    };
    const observer = new ResizeObserver(tryFit);
    observer.observe(root);
    tryFit();
    return () => observer.disconnect();
  }, [fitView, initialized]);
  return <div ref={rootRef} className="pointer-events-none absolute inset-0" aria-hidden />;
}

function CanvasToolbar({ onArrange }: { onArrange: () => void }) {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  return (
    <div className="absolute right-2.5 bottom-2.5 z-10 flex items-center gap-1 rounded-lg border-[1px] border-solid border-[rgba(219,232,246,0.92)] bg-[rgba(255,255,255,0.9)] p-1 shadow-[0_10px_24px_rgba(37,72,111,0.09)] backdrop-blur-[8px]">
      <Tooltip title="缩小"><Button size="small" aria-label="缩小" icon={<ZoomOutOutlined />} onClick={() => void zoomOut({ duration: 150 })} /></Tooltip>
      <Tooltip title="放大"><Button size="small" aria-label="放大" icon={<ZoomInOutlined />} onClick={() => void zoomIn({ duration: 150 })} /></Tooltip>
      <Tooltip title="适应画面"><Button size="small" aria-label="适应画面" icon={<FullscreenOutlined />} onClick={() => void fitView({ ...CANVAS_FIT, duration: 200 })} /></Tooltip>
      <Tooltip title="按连线从左到右重新排列"><Button size="small" aria-label="自动排列" icon={<PartitionOutlined />} onClick={onArrange} /></Tooltip>
    </div>
  );
}

export function FlowDesigner(props: FlowDesignerProps) {
  return (
    <ReactFlowProvider>
      <FlowDesignerBody {...props} />
    </ReactFlowProvider>
  );
}

function FlowDesignerBody({ design, fields = [], formFields = [], invalidNodeIds = [], onChange }: FlowDesignerProps) {
  const fieldTypes = useMemo(() => Object.fromEntries(flattenNodeFields(formFields).map(field => [field.key, field.type])), [formFields]);
  const { t } = useTranslation();
  const seeded = design?.nodes?.length ? canvasFromDesign(design) : INITIAL;
  const [nodes, setNodes, onNodesChange] = useNodesState<CanvasNode>(
    layoutNodes(seeded.nodes, seeded.edges).map((node) => ({
      ...node,
      type: node.type || 'itsm',
      style: invalidNodeIds.includes(node.id) ? { border: '1px solid var(--color-primary)' } : undefined,
    }))
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<CanvasEdge>(seeded.edges);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [leftWidth, setLeftWidth] = useStoredWidth('itsm-flow-palette-width-v2', 210, 200, 360);
  const [rightWidth, setRightWidth] = useStoredWidth('itsm-flow-inspector-width-v2', 380, 300, 480);
  const selected = nodes.find((node) => node.id === selectedId);
  const { screenToFlowPosition, fitView } = useReactFlow();
  const nodeSeq = useRef(nodes.length);

  const styledEdges = useMemo(
    () =>
      edges.map((edge) => {
        const strokeColor = edge.id === selectedEdgeId || edge.selected ? 'var(--color-primary)' : 'var(--color-border)';
        return {
          ...edge,
          selected: edge.id === selectedEdgeId,
          interactionWidth: 16,
          type: 'itsm',
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color: strokeColor,
          },
          style: {
            stroke: strokeColor,
            strokeWidth: edge.selected ? 2 : 1.5,
          },
        };
      }),
    [edges, selectedEdgeId]
  );

  useEffect(() => {
    onChange?.(designFromCanvas(nodes, edges));
  }, [edges, nodes, onChange]);

  const removeNode = (id: string) => {
    setNodes((current) => current.filter((node) => node.id !== id));
    setEdges((current) => current.filter((edge) => edge.source !== id && edge.target !== id));
    setSelectedId((current) => (current === id ? null : current));
    setSelectedEdgeId(null);
  };

  const removeEdge = (id: string) => {
    setEdges((current) => current.filter((edge) => edge.id !== id));
    setSelectedEdgeId((current) => (current === id ? null : current));
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Backspace' && event.key !== 'Delete') {
        return;
      }
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
        return;
      }
      if (selectedEdgeId) {
        event.preventDefault();
        removeEdge(selectedEdgeId);
        return;
      }
      if (selectedId) {
        event.preventDefault();
        removeNode(selectedId);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedEdgeId, selectedId]);

  const patchSelected = (patch: Partial<CanvasNode['data']>) => {
    if (!selected) {
      return;
    }
    setNodes((current) => current.map((node) => (
      node.id === selected.id ? { ...node, data: { ...node.data, ...patch } } : node
    )));
  };

  const copyNode = (id: string) => {
    const source = nodes.find((node) => node.id === id);
    if (!source) {
      return;
    }
    const created = makeNode(source.data.nodeType, source.data.label, {
      x: source.position.x + 28,
      y: source.position.y + 28,
    });
    created.data = { ...source.data };
    setNodes((current) => [...current.map((node) => ({ ...node, selected: false })), { ...created, selected: true }]);
    setSelectedId(created.id);
    setSelectedEdgeId(null);
  };

  const makeNode = (type: string, label: string, position: { x: number; y: number }, id?: string): CanvasNode => {
    nodeSeq.current += 1;
    return {
      id: id || `${type}_${nodeSeq.current}`,
      type: 'itsm',
      position,
      data: {
        label,
        nodeType: type,
        assignees: [],
        orSign: type === 'approval',
        actions: NODE_PALETTE.find((item) => item.type === type)?.actions || [],
      },
    };
  };

  const link = (source: string, target: string, isDefault = false): CanvasEdge => ({
    id: `e_${source}_${target}`,
    type: 'itsm',
    source,
    target,
    data: isDefault ? { isDefault: true } : undefined,
  });

  const addNode = (type: string, label: string, position?: { x: number; y: number }, sourceId?: string | null) => {
    const anchor = nodes.find((node) => node.id === selectedId);
    const origin = position || {
      x: anchor ? anchor.position.x + NODE_WIDTH + 72 : 80,
      y: anchor ? anchor.position.y : 80,
    };
    const created = makeNode(type, label, origin);
    const extra: CanvasNode[] = [];
    const createdEdges: CanvasEdge[] = [];
    if (sourceId && sourceId !== created.id) {
      const from = nodes.find((node) => node.id === sourceId);
      const needsDefault = Boolean(from && BRANCH_TYPES.has(from.data.nodeType) && !edges.some((edge) => edge.source === sourceId && edge.data?.isDefault));
      createdEdges.push(link(sourceId, created.id, needsDefault));
    }
    if (GATEWAY_TYPES.has(type) && type !== 'converge') {
      const upper = makeNode('manual', t('itsm.node.manual'), { x: origin.x + 220, y: origin.y - 80 });
      const lower = makeNode('manual', t('itsm.node.manual'), { x: origin.x + 220, y: origin.y + 80 });
      extra.push(upper, lower);
      const branching = BRANCH_TYPES.has(type);
      createdEdges.push(link(created.id, upper.id, false));
      createdEdges.push(link(created.id, lower.id, branching));
      if (type === 'parallel' || type === 'parallel_condition') {
        const join = makeNode('converge', t('itsm.node.converge'), { x: origin.x + 440, y: origin.y });
        extra.push(join);
        createdEdges.push(link(upper.id, join.id));
        createdEdges.push(link(lower.id, join.id));
      }
    }
    setNodes((current) => [...current, created, ...extra]);
    if (createdEdges.length) {
      setEdges((current) => [...current, ...createdEdges]);
    }
    setSelectedId(created.id);
  };

  const onDragOver = (event: React.DragEvent) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  };

  const onDrop = (event: React.DragEvent) => {
    event.preventDefault();
    const raw = event.dataTransfer.getData('application/itsm-node');
    if (!raw) {
      return;
    }
    const payload = JSON.parse(raw) as { type?: string; label?: string };
    if (!payload.type || !payload.label) {
      return;
    }
    addNode(payload.type, payload.label, screenToFlowPosition({ x: event.clientX, y: event.clientY }), null);
  };

  const canConnect = (sourceId?: string | null, targetId?: string | null) => {
    if (!sourceId || !targetId || sourceId === targetId) {
      return false;
    }
    const source = nodes.find((node) => node.id === sourceId);
    const target = nodes.find((node) => node.id === targetId);
    if (!source || !target || source.data.nodeType === 'end' || target.data.nodeType === 'start') {
      return false;
    }
    return !edges.some((edge) => edge.source === sourceId && edge.target === targetId);
  };

  const onConnectEnd = (event: MouseEvent | TouchEvent, state: { isValid: boolean | null; fromNode: { id: string } | null; toNode: { id: string } | null }) => {
    if (!state.fromNode || state.isValid) {
      return;
    }
    const source = nodes.find((node) => node.id === state.fromNode?.id);
    if (!source || source.data.nodeType === 'end') {
      return;
    }
    const element = event.target as HTMLElement | null;
    const hoveredId = state.toNode?.id || element?.closest('.react-flow__node')?.getAttribute('data-id');
    if (hoveredId && canConnect(source.id, hoveredId)) {
      connect({ source: source.id, target: hoveredId, sourceHandle: null, targetHandle: null });
      return;
    }
    if (hoveredId || element?.closest('.react-flow__controls') || element?.closest('.react-flow__minimap')) {
      return;
    }
    const point = 'changedTouches' in event ? event.changedTouches[0] : event;
    if (!point) {
      return;
    }
    const position = screenToFlowPosition({ x: point.clientX, y: point.clientY });
    addNode('manual', t('itsm.node.manual'), { x: position.x, y: position.y - NODE_HEIGHT / 2 }, source.id);
  };

  const connect = (connection: Connection) => {
    if (!canConnect(connection.source, connection.target)) {
      return;
    }
    setEdges((current) => {
      if (current.some((edge) => edge.source === connection.source && edge.target === connection.target)) {
        return current;
      }
      const from = nodes.find((node) => node.id === connection.source);
      const needsDefault = Boolean(from && BRANCH_TYPES.has(from.data.nodeType) && !current.some((edge) => edge.source === connection.source && edge.data?.isDefault));
      return addEdge({
        ...connection,
        type: 'itsm',
        data: needsDefault ? { isDefault: true } : undefined,
      }, current);
    });
  };

  flowActions.copyNode = copyNode;
  flowActions.removeNode = removeNode;
  flowActions.removeEdge = removeEdge;

  return (
    <div className="grid h-full min-h-0 items-stretch overflow-hidden bg-[var(--color-bg)]" style={{ gridTemplateColumns: `${leftOpen ? leftWidth : 28}px minmax(0,1fr) ${rightOpen ? rightWidth : 28}px` }}>
      <div className={`relative z-20 flex h-full min-h-0 flex-col overflow-x-hidden bg-[var(--color-bg)] ${leftOpen ? 'py-3' : 'p-1'}`}>
        <SplitEdge edge="right" open={leftOpen} width={leftWidth} min={200} max={360} label={leftOpen ? t('itsm.admin.collapseNodes') : t('itsm.admin.expandNodes')} pointLeft={leftOpen} onWidth={setLeftWidth} onToggle={() => setLeftOpen((open) => !open)} />
        {leftOpen ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-col gap-3 pr-3">
            {NODE_GROUPS.map((group) => (
              <div key={group.id} className="flex flex-col gap-1.5">
                {group.name ? (
                  <div className="flex items-center gap-1.5 text-xs font-medium text-[var(--color-text-3)]">
                    <span className="h-3 w-0.5 rounded-full" style={{ background: NODE_GROUP_BAR[group.id] || 'var(--color-text-3)' }} />
                    {t(`itsm.nodeGroup.${group.id}`, group.name)}
                  </div>
                ) : null}
                {group.items.map((item) => (
                  <div
                    key={item.type}
                    role="button"
                    tabIndex={0}
                    draggable
                    className="group flex cursor-grab items-center gap-2 rounded-md px-2 py-1 text-left transition-colors hover:bg-[var(--color-fill-1)] focus-visible:outline focus-visible:outline-[var(--color-primary)] active:cursor-grabbing"
                    onDragStart={(event) => {
                      event.dataTransfer.setData('application/itsm-node', JSON.stringify({ type: item.type, label: t(nodeLabelId(item.type)) }));
                      event.dataTransfer.effectAllowed = 'move';
                    }}
                    onClick={() => addNode(item.type, t(nodeLabelId(item.type)), undefined, null)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        addNode(item.type, t(nodeLabelId(item.type)), undefined, null);
                      }
                    }}
                  >
                    <NodeGlyph type={item.type} compact />
                    <span className="truncate text-xs font-medium text-[var(--color-text-1)] group-hover:text-[var(--color-primary)]">
                      {t(nodeLabelId(item.type))}
                    </span>
                  </div>
                ))}
              </div>
            ))}
        </div>
        </div>
        ) : null}
      </div>

      <div className="flex h-full min-h-0 flex-col bg-[var(--color-fill-1)] p-3 pb-0">
        <div className="relative h-full min-h-0 overflow-hidden bg-[var(--color-bg)] shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
          <FitCanvasOnce />
          <ReactFlow
            className="h-full"
            nodes={nodes}
            edges={styledEdges}
            nodeTypes={NODE_TYPES}
            edgeTypes={EDGE_TYPES}
            defaultEdgeOptions={{
              type: 'itsm',
              markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--color-border)' },
              style: { stroke: 'var(--color-border)', strokeWidth: 1.5 },
            }}
            minZoom={0.4}
            maxZoom={2}
            nodesDraggable
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            deleteKeyCode={null}
            onConnect={connect}
            onConnectEnd={onConnectEnd}
            isValidConnection={(connection) => canConnect(connection.source, connection.target)}
            connectionRadius={40}
            onDragOver={onDragOver}
            onDrop={onDrop}
            onNodeClick={(_event, node) => { setSelectedId(node.id); setSelectedEdgeId(null); setRightOpen(true); }}
            onEdgeClick={(_event, edge) => { setSelectedEdgeId(edge.id); setSelectedId(null); setRightOpen(true); }}
            onPaneClick={() => { setSelectedId(null); setSelectedEdgeId(null); }}
            connectionLineType={ConnectionLineType.SmoothStep}
            connectionLineStyle={{ stroke: 'var(--color-primary)', strokeWidth: 1.5 }}
            proOptions={{ hideAttribution: true }}
          >
            <Background />
          </ReactFlow>
          <CanvasToolbar onArrange={() => {
            setNodes((current) => layoutNodes(current, edges));
            requestAnimationFrame(() => {
              requestAnimationFrame(() => { void fitView({ ...CANVAS_FIT, duration: 200 }); });
            });
          }} />
        </div>
      </div>

      <div className="relative z-20 flex h-full min-h-0 flex-col overflow-x-hidden bg-[var(--color-bg)]">
        <SplitEdge edge="left" open={rightOpen} width={rightWidth} min={300} max={480} label={rightOpen ? '收起属性' : '展开属性'} pointLeft={!rightOpen} onWidth={setRightWidth} onToggle={() => setRightOpen((open) => !open)} />
        {rightOpen ? <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto py-4 pr-4 pl-5">
        <div className="flex items-center justify-between gap-3">
          <div className="shrink-0 text-sm font-medium text-[var(--color-text-1)]">节点属性</div>
          {selected && ['approval', 'handle', 'manual', 'manual_trigger', 'submit', 'subprocess_handle'].includes(selected.data.nodeType) ? (
            <NodeSettings key={selected.id} data={selected.data} fields={formFields} onChange={patchSelected} />
          ) : null}
        </div>
        {selected ? (
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <span className="text-xs font-medium text-[var(--color-text-2)]">节点类型</span>
              <Tag className="m-0 w-fit">{t(nodeLabelId(selected.data.nodeType))}</Tag>
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-xs font-medium text-[var(--color-text-2)]">节点名称</span>
              <Input value={selected.data.label} onChange={(event) => patchSelected({ label: event.target.value })} />
            </div>
            {['auto', 'manual_trigger', 'rule_trigger', 'notice', 'cc', 'decision', 'knowledge', 'subprocess', 'subprocess_submit', 'call'].includes(selected.data.nodeType) && (
              <div className="flex flex-col gap-2 rounded border border-[var(--color-border)] p-3">
                {['auto', 'manual_trigger', 'rule_trigger'].includes(selected.data.nodeType) && <>
                  <span className="text-xs">执行动作</span>
                  {selected.data.nodeType === 'manual_trigger' && <span className="text-xs text-[var(--color-text-3)]">处理人提交确认后执行动作；保存不会执行。</span>}
                  {selected.data.nodeType === 'rule_trigger' && <><span className="text-xs">触发条件（不设置则始终执行）</span><ConditionBuilder fields={fields} fieldTypes={fieldTypes} value={selected.data.auto?.when as ConditionGroup | ConditionItem | undefined} onChange={when => patchSelected({ auto: { ...selected.data.auto, when } })} /></>}
                  <Select aria-label="执行动作" value={String(selected.data.auto?.kind || 'table')} options={[
                    { value: 'table', label: '写入数据表' }, { value: 'http', label: 'HTTP 请求' },
                    { value: 'integration', label: '集成 · API / Python' },
                    ...(selected.data.nodeType === 'auto' ? [{ value: 'job_template', label: '作业平台 · 已有作业' }] : []),
                    ...(!['table', 'http', 'integration', 'job_template'].includes(String(selected.data.auto?.kind || 'table')) ? [{ value: String(selected.data.auto?.kind), label: '未支持的旧动作' }] : []),
                  ]} onChange={kind => patchSelected({ auto: { kind, when: selected.data.auto?.when } })} />
                  {selected.data.auto?.kind && !['table', 'http', 'integration', 'job_template'].includes(String(selected.data.auto.kind)) ? (
                    <span className="text-xs text-[var(--color-text-3)]">旧动作已停用，请改选通用作业或集成动作后重新发布。</span>
                  ) : selected.data.auto?.kind === 'job_template' ? (
                    <JobNodeSettings config={selected.data.auto} fields={formFields} outputs={upstreamJobOutputs(selected.id, nodes, edges)} onChange={auto => patchSelected({ auto })} />
                  ) : selected.data.auto?.kind === 'integration' ? (
                    <IntegrationNodeSettings key={selected.id} config={selected.data.auto} onChange={auto => patchSelected({ auto })} />
                  ) : (
                    <Input aria-label="数据表标识或请求地址" placeholder={selected.data.auto?.kind === 'http' ? '请求地址' : '数据表标识'} value={String(selected.data.auto?.[selected.data.auto?.kind === 'http' ? 'url' : 'table_key'] || '')} onChange={(event) => patchSelected({ auto: { kind: 'table', ...selected.data.auto, [selected.data.auto?.kind === 'http' ? 'url' : 'table_key']: event.target.value } })} />
                  )}

                </>}
                {['notice', 'cc'].includes(selected.data.nodeType) && <>
                  <span className="text-xs">通知接收人</span>
                  <UserSelector value={(selected.data.auto?.receivers || []) as string[]} onChange={(receivers) => patchSelected({ auto: { ...selected.data.auto, receivers } })} />
                  <Input.TextArea placeholder="通知内容" value={String(selected.data.auto?.content || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, content: event.target.value } })} />
                </>}
                {selected.data.nodeType === 'decision' && <Input placeholder="决策表编号" value={String(selected.data.auto?.decision_id || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, decision_id: event.target.value } })} />}
                {selected.data.nodeType === 'knowledge' && <Input placeholder="知识正文字段" value={String(selected.data.auto?.content_field || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, content_field: event.target.value } })} />}
                {['subprocess', 'subprocess_submit', 'call'].includes(selected.data.nodeType) && <Input placeholder="子流程标识" value={String(selected.data.auto?.process_key || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, process_key: event.target.value } })} />}
              </div>
            )}
            <div className="flex flex-col gap-2">
              <span className="text-xs font-semibold text-[var(--color-text-2)]">流转条件</span>
              <ConditionBuilder
                fields={fields}
                fieldTypes={fieldTypes}
                onChange={(condition) => {
                  patchSelected({ condition });
                  setEdges((current) => {
                    const outgoing = current.filter((edge) => edge.source === selected.id);
                    if (outgoing.length < 2) {
                      return current;
                    }
                    return current.map((edge) => {
                      if (edge.source !== selected.id) {
                        return edge;
                      }
                      if (edge.id === outgoing[0].id) {
                        return { ...edge, data: { ...(edge.data || {}), isDefault: true } };
                      }
                      return { ...edge, data: { ...(edge.data || {}), condition, isDefault: false } };
                    });
                  });
                }}
              />
            </div>
          </div>
        ) : (
          <div className="flex flex-1 items-center justify-center text-xs text-[var(--color-text-3)]">选择节点</div>
        )}
        </div> : null}
      </div>
    </div>
  );
}
