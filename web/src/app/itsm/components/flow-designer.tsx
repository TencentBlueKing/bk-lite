'use client';

import {
  Background,
  BaseEdge,
  ConnectionMode,
  ConnectionLineType,
  EdgeLabelRenderer,
  getStraightPath,
  getSmoothStepPath,
  getViewportForBounds,
  Handle,
  MarkerType,
  NodeToolbar,
  Panel,
  Position,
  ReactFlow,
  ReactFlowProvider,
  addEdge,
  useEdgesState,
  useNodesState,
  useReactFlow,
  type Connection,
  type EdgeProps,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import { CopyOutlined, DeleteOutlined, FullscreenOutlined, HolderOutlined, PartitionOutlined, PlusCircleOutlined, PlusOutlined, QuestionCircleOutlined, SelectOutlined, UndoOutlined, ZoomInOutlined, ZoomOutOutlined } from '@ant-design/icons';
import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from '@dnd-kit/core';
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { Button, Input, Popover, Select, Tag, Tooltip } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import {
  createDemoFlow,
  canvasFromDesign,
  designFromCanvas,
  type CanvasEdge,
  type CanvasNode,
  type CanvasNodeData,
  type FlowDesign,
} from '../constants/demo-flow';
import { NODE_GROUPS, NODE_PALETTE, nodeLabelId } from '../constants/node-catalog';
import { FieldTip } from './field-row';
import { NodeSettings, flattenNodeFields } from './node-settings';
import type { ConditionGroup, ConditionItem, FormFieldSchema } from '../types';
import { ConditionBuilder } from './condition-builder';
import { BranchEdgeSettings } from './branch-edge-settings';
import { approvalOutcomeFields } from './branch-condition-fields';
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
const BRANCH_WIDTH = 160;
const BRANCH_HEIGHT = 88;
const ROUTE_WIDTH = 88;
const ROUTE_HEIGHT = 36;
const HANDLE_SIDES = [Position.Top, Position.Right, Position.Bottom, Position.Left] as const;
const GATEWAY_TYPES = new Set(['parallel', 'parallel_condition', 'branch', 'branch_condition', 'exclusive', 'converge']);
const BRANCH_TYPES = new Set(['branch', 'branch_condition', 'exclusive']);
const CONDITIONAL_GATEWAY_TYPES = new Set([...BRANCH_TYPES, 'parallel_condition']);
const TARGET_NODE_TYPES = NODE_PALETTE.filter(item => !GATEWAY_TYPES.has(item.type) && !['start', 'end', 'submit'].includes(item.type));
const NODE_GROUP_BAR: Record<string, string> = {
  event: 'var(--color-success)',
  basic: 'var(--color-text-3)',
  gateway: 'var(--color-warning)',
  dispatch: 'var(--color-primary)',
  subprocess: 'var(--color-primary)',
  knowledge: 'var(--color-success)',
};

function feedbackEdgeIds(nodes: CanvasNode[], edges: CanvasEdge[]): string[] {
  const nodeOrder = new Map(nodes.map((node, index) => [node.id, index]));
  const next = new Map<string, string[]>();
  edges.forEach(edge => next.set(edge.source, [...(next.get(edge.source) || []), edge.target]));
  const reaches = (from: string, target: string): boolean => {
    const queue = [from];
    const seen = new Set(queue);
    for (let index = 0; index < queue.length; index += 1) {
      for (const neighbor of next.get(queue[index]) || []) {
        if (neighbor === target) return true;
        if (!seen.has(neighbor)) { seen.add(neighbor); queue.push(neighbor); }
      }
    }
    return false;
  };
  return edges.filter(edge => (nodeOrder.get(edge.source) ?? -1) > (nodeOrder.get(edge.target) ?? -1)
    && reaches(edge.target, edge.source)).map(edge => edge.id);
}

type ItsmFlowNodeType = Node<CanvasNodeData, 'itsm'>;
type Translate = ReturnType<typeof useTranslation>['t'];

const flowActions: {
  copyNode: (id: string) => void;
  removeNode: (id: string) => void;
  removeEdge: (id: string) => void;
  copyEdge: (id: string) => void;
  addBranch: (id: string) => void;
  setPlaceholderType: (id: string, type: string) => void;
  placeholderTypes: (id: string) => typeof TARGET_NODE_TYPES;
  reorderBranch: (fromId: string, toId: string) => void;
  moveBranchRoute: (id: string, offset: { x: number; y: number }) => void;
  selectEdge: (id: string) => void;
  hoverEdge: (id: string | null) => void;
} = {
  copyNode: () => undefined,
  removeNode: () => undefined,
  removeEdge: () => undefined,
  copyEdge: () => undefined,
  addBranch: () => undefined,
  setPlaceholderType: () => undefined,
  placeholderTypes: () => TARGET_NODE_TYPES,
  reorderBranch: () => undefined,
  moveBranchRoute: () => undefined,
  selectEdge: () => undefined,
  hoverEdge: () => undefined,
};

function ItsmNode({ id: nodeId, data, selected }: NodeProps<ItsmFlowNodeType>) {
  const { t } = useTranslation();
  const [chooserOpen, setChooserOpen] = useState(false);
  const [hovered, setHovered] = useState(false);
  const hideTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const typeLabel = t(nodeLabelId(data.nodeType));
  const handleClass = `!h-2.5 !w-2.5 !rounded-full !border-2 !border-[var(--color-bg)] !bg-[var(--color-primary)] ${selected ? '!opacity-100' : '!opacity-0 group-hover:!opacity-100'}`;
  const handles = HANDLE_SIDES.map(side => <Handle key={side} id={side} type={data.nodeType === 'end' ? 'target' : 'source'}
    position={side} className={handleClass} />);
  const showTools = () => {
    clearTimeout(hideTimer.current);
    setHovered(true);
  };
  const hideTools = () => {
    clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => setHovered(false), 200);
  };
  useEffect(() => () => clearTimeout(hideTimer.current), []);

  if (data.nodeType === 'branch_route') {
    const tagActive = selected || data.branchSelected;
    return <div
      className="group relative flex h-9 w-[88px] items-center"
      onMouseEnter={showTools}
      onMouseLeave={hideTools}
    >
      {handles}
      {(selected || hovered || data.branchSelected) && <NodeToolbar isVisible position={Position.Top} align="end" offset={4}>
        <div className="nodrag nopan flex items-center gap-0.5" onMouseEnter={showTools} onMouseLeave={hideTools}>
          <button type="button" aria-label={t('itsm.design.canvas.copyBranch')} className={quietToolClass} onClick={() => data.branchEdgeId && flowActions.copyEdge(data.branchEdgeId)}><CopyOutlined /></button>
          <button type="button" aria-label={t('itsm.design.canvas.deleteBranch')} className={quietToolClass} onClick={() => flowActions.removeNode(nodeId)}><DeleteOutlined /></button>
        </div>
      </NodeToolbar>}
      <button type="button" aria-label={t('itsm.design.canvas.editBranch', undefined, { name: data.branchName || data.label })} onClick={() => data.branchEdgeId && flowActions.selectEdge(data.branchEdgeId)}
        className={`grid h-6 w-full cursor-move place-items-center rounded-full border px-2 text-center text-[11px] ${data.branchDefault ? 'bg-[var(--color-fill-1)]' : 'bg-[var(--color-bg)]'} ${tagActive ? 'border-[var(--color-primary)] text-[var(--color-primary)]' : 'border-[var(--color-border)] text-[var(--color-text-2)]'}`}>
        <span className="flex max-w-full items-center gap-1">
          <span className="truncate leading-[22px]">{data.branchName || data.label}</span>
          {data.branchDefault ? <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--color-text-3)]" /> : null}
        </span>
      </button>
    </div>;
  }

  if (data.nodeType === 'placeholder') return <div style={{ width: NODE_WIDTH, height: NODE_HEIGHT }}
    className="group relative flex items-center justify-center rounded-lg border border-dashed border-[var(--color-primary)] bg-[var(--color-primary-bg)]"
    onMouseEnter={showTools}
    onMouseLeave={hideTools}
  >
    {handles}
    <Popover trigger="click" placement="bottomLeft" open={chooserOpen} onOpenChange={setChooserOpen}
      content={<div className="w-[288px] max-h-[320px] overflow-y-auto p-1" role="menu" aria-label={t('itsm.design.canvas.selectNodeType')}>
        {NODE_GROUPS.filter(group => group.id !== 'event' && group.id !== 'gateway').map(group => {
          const choices = group.items.filter(item => flowActions.placeholderTypes(nodeId).some(option => option.type === item.type));
          return choices.length ? <div key={group.id} className="mb-2 last:mb-0">
            <div className="mb-1 px-1 text-[11px] font-medium text-[var(--color-text-3)]">{t(`itsm.nodeGroup.${group.id}`)}</div>
            <div className="grid grid-cols-2 gap-1">
              {choices.map(item => <button key={item.type} type="button" role="menuitem" aria-label={t(nodeLabelId(item.type))}
                className="flex min-w-0 cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs text-[var(--color-text-1)] hover:bg-[var(--color-primary-bg)] hover:text-[var(--color-primary)]"
                onClick={() => { flowActions.setPlaceholderType(nodeId, item.type); setChooserOpen(false); }}>
                <NodeGlyph type={item.type} compact /><span className="truncate">{t(nodeLabelId(item.type))}</span>
              </button>)}
            </div>
          </div> : null;
        })}
      </div>}>
      <button type="button" aria-label={t('itsm.design.canvas.selectNodeType')} className="flex w-[132px] cursor-move items-center gap-2 rounded-md px-2 py-1 text-left hover:bg-[var(--color-primary-bg-active)]">
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-[var(--color-primary-bg-active)] text-[var(--color-primary)]"><PlusOutlined /></span>
        <span className="min-w-0"><span className="block text-[11px] font-medium text-[var(--color-primary)]">{t('itsm.design.canvas.selectNode')}</span><span className="block text-[10px] text-[var(--color-text-3)]">{t('itsm.design.canvas.clickOrDropNode')}</span></span>
      </button>
    </Popover>
    {(selected || hovered) && <NodeToolbar isVisible position={Position.Top} align="end" offset={0}>
      <div className="nodrag nopan" onMouseEnter={showTools} onMouseLeave={hideTools}>
        <button type="button" aria-label={t('itsm.design.canvas.deletePlaceholder')} className={quietToolClass} onClick={() => flowActions.removeNode(nodeId)}><DeleteOutlined /></button>
      </div>
    </NodeToolbar>}
  </div>;

  if (BRANCH_TYPES.has(data.nodeType)) return <div style={{ width: BRANCH_WIDTH, height: BRANCH_HEIGHT }} className="group relative flex items-center justify-center" onMouseEnter={showTools} onMouseLeave={hideTools}>
    {(selected || hovered) && nodeId ? <NodeToolbar isVisible position={Position.Top} align="end" offset={4}>
      <div className="nodrag nopan flex translate-x-5 items-center gap-1" onMouseEnter={showTools} onMouseLeave={hideTools}>
        <Tooltip title={t('itsm.design.canvas.addBranch')}><button type="button" aria-label={t('itsm.design.canvas.addBranch')} className={quietToolClass} onClick={() => flowActions.addBranch(nodeId)}><PlusCircleOutlined /></button></Tooltip>
        <button type="button" aria-label={t('itsm.common.copy')} className={quietToolClass} onClick={() => flowActions.copyNode(nodeId)}><CopyOutlined /></button>
        <button type="button" aria-label={t('itsm.common.delete')} className={quietToolClass} onClick={() => flowActions.removeNode(nodeId)}><DeleteOutlined /></button>
      </div>
    </NodeToolbar> : null}
    <div className={`absolute inset-0 [clip-path:polygon(50%_0,100%_50%,50%_100%,0_50%)] ${selected ? 'bg-[var(--color-primary)]' : 'bg-[var(--color-border)]'}`} />
    <div className="absolute inset-[2px] bg-[var(--color-bg)] [clip-path:polygon(50%_0,100%_50%,50%_100%,0_50%)]" />
    {handles}
    <div className="relative z-10 flex max-w-[116px] items-center gap-1.5">
      <NodeGlyph type="branch" compact />
      <span className="min-w-0 truncate text-[11px] font-semibold text-[var(--color-text-1)]" title={data.label}>{data.label}</span>
    </div>
  </div>;

  return (
    <div
      style={{ width: NODE_WIDTH, height: NODE_HEIGHT }}
      className={`group relative flex items-center gap-2.5 rounded-lg border-[1px] border-solid px-3 py-2 transition-all ${
        selected
          ? 'border-[var(--color-primary)] bg-[var(--color-primary-bg-active)]'
          : 'border-[var(--color-border)] bg-[var(--color-bg)] hover:border-[var(--color-primary)]'
      }`}
      onMouseEnter={showTools}
      onMouseLeave={hideTools}
    >
      {nodeId ? (
        <NodeToolbar isVisible={selected || hovered} position={Position.Top} align="end" offset={0}>
          <div className="nodrag nopan" onMouseEnter={showTools} onMouseLeave={hideTools}>
            <NodeTools onCopy={() => flowActions.copyNode(nodeId)} onDelete={() => flowActions.removeNode(nodeId)} />
          </div>
        </NodeToolbar>
      ) : null}
      {handles}
      <NodeGlyph type={data.nodeType} />
      <div className="flex min-w-0 flex-1 flex-col justify-center">
        <span className="truncate text-xs font-semibold text-[var(--color-text-1)]">{data.label}</span>
        {data.auto?.kind === 'job_template' ? (
          <span className="w-fit max-w-full truncate rounded bg-[var(--color-primary-bg-active)] px-1 text-[11px] text-[var(--color-primary)]">
            {jobBadge(data.auto, t)}
          </span>
        ) : <span className="truncate text-[11px] text-[var(--color-text-3)]">{typeLabel}</span>}
      </div>
    </div>
  );
}

export function edgePathGeometry({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, feedbackLaneY, isBranch, routeOffsetX = 0, routeOffsetY = 0 }:
  Pick<EdgeProps, 'sourceX' | 'sourceY' | 'targetX' | 'targetY' | 'sourcePosition' | 'targetPosition'> & { feedbackLaneY?: number; isBranch?: boolean; routeOffsetX?: number; routeOffsetY?: number }): [string, number, number] {
  if (isBranch && routeOffsetX !== 0) {
    const routeX = (sourceX + targetX) / 2 + routeOffsetX;
    const routeY = (feedbackLaneY ?? targetY) + routeOffsetY;
    return [`M ${sourceX} ${sourceY} L ${routeX} ${sourceY} L ${routeX} ${routeY} L ${targetX} ${routeY} L ${targetX} ${targetY}`, routeX, routeY];
  }
  if (feedbackLaneY !== undefined) return [
    `M ${sourceX} ${sourceY} L ${sourceX} ${feedbackLaneY + routeOffsetY} L ${targetX} ${feedbackLaneY + routeOffsetY} L ${targetX} ${targetY}`,
    (sourceX + targetX) / 2, feedbackLaneY + routeOffsetY,
  ];
  if (isBranch && (targetX > sourceX || routeOffsetY !== 0)) return [
    `M ${sourceX} ${sourceY} L ${sourceX} ${targetY + routeOffsetY} L ${targetX} ${targetY + routeOffsetY}${routeOffsetY ? ` L ${targetX} ${targetY}` : ''}`,
    (sourceX + targetX) / 2, targetY + routeOffsetY,
  ];
  const horizontal = sourceY === targetY
    && ((sourcePosition === Position.Right && targetPosition === Position.Left)
      || (sourcePosition === Position.Left && targetPosition === Position.Right));
  const vertical = sourceX === targetX
    && ((sourcePosition === Position.Bottom && targetPosition === Position.Top)
      || (sourcePosition === Position.Top && targetPosition === Position.Bottom));
  if (horizontal || vertical) {
    const [path, x, y] = getStraightPath({ sourceX, sourceY, targetX, targetY });
    return [path, x, y];
  }
  if (sourcePosition === Position.Right && targetPosition === Position.Top && targetX > sourceX && targetY > sourceY) return [
    `M ${sourceX} ${sourceY} L ${targetX} ${sourceY} L ${targetX} ${targetY}`,
    (sourceX + targetX) / 2, sourceY,
  ];
  if (sourcePosition === Position.Right && targetPosition === Position.Bottom && targetX > sourceX && targetY < sourceY) return [
    `M ${sourceX} ${sourceY} L ${targetX} ${sourceY} L ${targetX} ${targetY}`,
    (sourceX + targetX) / 2, sourceY,
  ];
  const [path, x, y] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 0 });
  return [path, x, y];
}

export function branchSourceHandle(sourceCenterY: number, targetCenterY: number, index: number, total: number): Position {
  if (index === 0 && targetCenterY < sourceCenterY - BRANCH_HEIGHT / 2 - 4) return Position.Top;
  if (index === total - 1 && targetCenterY > sourceCenterY + BRANCH_HEIGHT / 2 + 4) return Position.Bottom;
  return Position.Right;
}

export function branchBypassLane(sourceX: number, targetX: number, targetY: number,
  interveningNodes: { x: number; y: number }[], highestNodeTop: number): number | undefined {
  const blocked = interveningNodes.some(node => node.x > sourceX && node.x < targetX && Math.abs(node.y - targetY) < NODE_HEIGHT);
  return blocked ? highestNodeTop - 76 : undefined;
}

function ownedPlaceholders(gatewayIds: Set<string>, nodes: CanvasNode[], edges: CanvasEdge[]): string[] {
  const routes = new Set(edges.filter(edge => gatewayIds.has(edge.source) && nodes.some(node => node.id === edge.target && node.data.nodeType === 'branch_route')).map(edge => edge.target));
  const owners = new Set([...gatewayIds, ...routes]);
  return nodes.filter(node => node.data.nodeType === 'placeholder' && edges.filter(edge => edge.source === node.id || edge.target === node.id)
    .some(edge => owners.has(edge.source === node.id ? edge.target : edge.source))
    && edges.filter(edge => edge.source === node.id || edge.target === node.id).length === 1).map(node => node.id);
}

function normalizeDefaultBranches(nodes: CanvasNode[], edges: CanvasEdge[]): CanvasEdge[] {
  const promoted = new Set(nodes.filter(node => CONDITIONAL_GATEWAY_TYPES.has(node.data.nodeType)).flatMap(node => {
    const outgoing = edges.filter(edge => edge.source === node.id);
    return outgoing.length && !outgoing.some(edge => edge.data?.isDefault) ? [outgoing[outgoing.length - 1].id] : [];
  }));
  return promoted.size ? edges.map(edge => promoted.has(edge.id)
    ? { ...edge, data: { ...edge.data, name: undefined, isDefault: true, condition: undefined } } : edge) : edges;
}

function nodeSize(node: CanvasNode): { width: number; height: number } {
  if (node.data.nodeType === 'branch_route') return { width: ROUTE_WIDTH, height: ROUTE_HEIGHT };
  if (BRANCH_TYPES.has(node.data.nodeType)) return { width: BRANCH_WIDTH, height: BRANCH_HEIGHT };
  return { width: NODE_WIDTH, height: NODE_HEIGHT };
}

function branchDisplayName(edge: CanvasEdge, priority: number, parallel: boolean, t: Translate): string {
  if (edge.data?.isDefault) return edge.data.name && edge.data.name !== '其他情况' ? edge.data.name : t('itsm.design.canvas.defaultBranch');
  return edge.data?.name || t(parallel ? 'itsm.design.canvas.parallelConditionNumber' : 'itsm.design.canvas.branchNumber', undefined, { index: priority });
}

function branchDestinationName(edge: CanvasEdge, nodes: CanvasNode[], edges: CanvasEdge[], t: Translate): string {
  const route = nodes.find(node => node.id === edge.target);
  const targetId = route?.data.nodeType === 'branch_route'
    ? edges.find(candidate => candidate.source === route.id)?.target : edge.target;
  const target = nodes.find(node => node.id === targetId);
  if (!target) return t('itsm.design.canvas.unconnectedNode');
  return target.data.nodeType === 'placeholder' ? t('itsm.design.canvas.selectNode') : target.data.label;
}

function BranchPriorityRow({ id, index, label, destination, isDefault, sortable, onMakeDefault }: {
  id: string; index: number; label: string; destination: string; isDefault: boolean; sortable: boolean; onMakeDefault: () => void;
}) {
  const { t } = useTranslation();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id, disabled: !sortable });
  return <div ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }}
    className={`group/branch flex items-center gap-2 rounded border px-2 py-1 ${isDefault ? 'bg-[var(--color-fill-1)]' : 'bg-[var(--color-bg)]'} ${isDragging ? 'relative z-10 border-[var(--color-primary)] shadow-sm' : 'border-[var(--color-border)]'}`}>
    <button type="button" disabled={!sortable}
      className={`flex h-4 w-4 shrink-0 items-center justify-center border-0 bg-transparent p-0 text-[var(--color-text-3)] ${sortable ? 'cursor-grab touch-none active:cursor-grabbing' : 'invisible'}`}
      {...attributes} {...listeners} aria-label={t('itsm.design.canvas.sortBranch', undefined, { name: label })}><HolderOutlined /></button>
    <span className="min-w-0 flex-1 truncate text-xs"><span className="block truncate">{label}</span><span className="block truncate text-[var(--color-text-3)]">{destination}</span></span>
    <span className="flex shrink-0 justify-end">
      {isDefault
        ? <span className="rounded bg-[var(--color-fill-2)] px-1.5 py-0.5 text-[11px] leading-4 text-[var(--color-text-2)]">{t('itsm.design.canvas.defaultBranch')}</span>
        : <Button type="link" size="small" className="h-auto px-0 opacity-0 group-hover/branch:opacity-100 focus-visible:opacity-100" aria-label={t('itsm.design.canvas.setDefaultBranch', undefined, { index: index + 1 })} onClick={onMakeDefault}>{t('itsm.design.canvas.setDefault')}</Button>}
    </span>
  </div>;
}

function BranchPriorityList({ items, onReorder, onMakeDefault }: {
  items: { id: string; label: string; destination: string; isDefault: boolean }[];
  onReorder: (fromId: string, toId: string) => void;
  onMakeDefault: (id: string) => void;
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const sortable = items.length > 1;
  const onDragEnd = (event: DragEndEvent) => {
    if (!event.over || event.active.id === event.over.id) return;
    onReorder(String(event.active.id), String(event.over.id));
  };
  return <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
    <SortableContext items={items.map(item => item.id)} strategy={verticalListSortingStrategy}>
      <div className="flex flex-col gap-2">
        {items.map((item, index) => <BranchPriorityRow key={item.id} id={item.id} index={index} label={item.label} destination={item.destination} isDefault={item.isDefault} sortable={sortable} onMakeDefault={() => onMakeDefault(item.id)} />)}
      </div>
    </SortableContext>
  </DndContext>;
}

function ItsmEdge({ id, data, selected, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, style }: EdgeProps) {
  const { t } = useTranslation();
  const branch = data as CanvasEdge['data'];
  const { screenToFlowPosition } = useReactFlow();
  const [previewOffset, setPreviewOffset] = useState<{ x: number; y: number } | null>(null);
  const dragRef = useRef<{ start: { x: number; y: number }; offset: { x: number; y: number }; moved: boolean; fromLabel: boolean } | null>(null);
  const suppressClickRef = useRef(false);
  const [labelHovered, setLabelHovered] = useState(false);
  const routeOffsetX = previewOffset?.x ?? branch?.routeOffsetX ?? 0;
  const routeOffsetY = previewOffset?.y ?? branch?.routeOffsetY ?? 0;
  const [path, labelX, labelY] = edgePathGeometry({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition,
    feedbackLaneY: branch?.feedbackLaneY, isBranch: (branch?.isBranch || branch?.isGatewayRoute) && (!branch?.manualHandles || routeOffsetX !== 0 || routeOffsetY !== 0), routeOffsetX, routeOffsetY });
  const startRouteDrag = (event: ReactPointerEvent<SVGPathElement | HTMLButtonElement>) => {
    if (event.button !== 0 || !branch?.isBranch) return;
    event.stopPropagation();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    dragRef.current = { start: screenToFlowPosition({ x: event.clientX, y: event.clientY }),
      offset: { x: branch.routeOffsetX || 0, y: branch.routeOffsetY || 0 }, moved: false, fromLabel: event.currentTarget.tagName === 'BUTTON' };
  };
  const moveRouteDrag = (event: ReactPointerEvent<SVGPathElement | HTMLButtonElement>) => {
    if (!dragRef.current) return;
    const point = screenToFlowPosition({ x: event.clientX, y: event.clientY });
    const offset = { x: dragRef.current.offset.x + point.x - dragRef.current.start.x,
      y: dragRef.current.offset.y + point.y - dragRef.current.start.y };
    if (!dragRef.current.moved && Math.abs(offset.x - dragRef.current.offset.x) + Math.abs(offset.y - dragRef.current.offset.y) < 3) return;
    dragRef.current.moved = true;
    setPreviewOffset(offset);
  };
  const endRouteDrag = (event: ReactPointerEvent<SVGPathElement | HTMLButtonElement>) => {
    if (!dragRef.current) return;
    event.stopPropagation();
    if (dragRef.current.moved) {
      const point = screenToFlowPosition({ x: event.clientX, y: event.clientY });
      flowActions.moveBranchRoute(id, { x: Math.round(dragRef.current.offset.x + point.x - dragRef.current.start.x),
        y: Math.round(dragRef.current.offset.y + point.y - dragRef.current.start.y) });
      suppressClickRef.current = dragRef.current.fromLabel;
    }
    dragRef.current = null;
    setPreviewOffset(null);
  };
  const cancelRouteDrag = () => { dragRef.current = null; setPreviewOffset(null); };
  return (
    <>
      <BaseEdge id={id} path={path} markerEnd={markerEnd} style={style} interactionWidth={16} />
      {branch?.isBranch && <path d={path} fill="none" stroke="transparent" strokeWidth={18}
        className="cursor-move touch-none" style={{ pointerEvents: 'stroke' }}
        onPointerDown={startRouteDrag} onPointerMove={moveRouteDrag} onPointerUp={endRouteDrag} onPointerCancel={cancelRouteDrag} />}
      {branch?.isBranch ? <EdgeLabelRenderer>
        <div className="pointer-events-none absolute" style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
          onMouseEnter={() => setLabelHovered(true)} onMouseLeave={() => setLabelHovered(false)}>
        <button type="button" aria-label={t('itsm.design.canvas.editBranch', undefined, { name: branch.branchName })}
          onPointerDown={startRouteDrag} onPointerMove={moveRouteDrag} onPointerUp={endRouteDrag} onPointerCancel={cancelRouteDrag}
          onClick={() => { if (suppressClickRef.current) { suppressClickRef.current = false; return; } flowActions.selectEdge(id); }}
          onMouseEnter={() => flowActions.hoverEdge(id)} onMouseLeave={() => flowActions.hoverEdge(null)}
          className={`nodrag nopan pointer-events-auto w-[82px] cursor-move touch-none rounded-md border px-1.5 py-0.5 text-left text-[11px] leading-tight shadow-xs ${branch.isDefault ? 'bg-[var(--color-fill-1)]' : 'bg-[var(--color-bg)]'} ${selected ? 'border-[var(--color-primary)]' : 'border-[var(--color-border)]'}`}>
          <span className="block truncate font-medium text-[var(--color-text-1)]">{branch.branchName}</span>
          {branch.isDefault ? <span className="mt-0.5 inline-block max-w-full truncate rounded bg-[var(--color-fill-2)] px-1 text-[10px] leading-4 text-[var(--color-text-2)]">{t('itsm.design.canvas.defaultBranch')}</span> : null}
        </button>
        {selected || labelHovered ? <div className="nodrag nopan pointer-events-auto absolute -right-1 -top-6 flex items-center gap-0.5">
          <button type="button" aria-label={t('itsm.design.canvas.copyBranch')} title={t('itsm.design.canvas.copyBranch')} className={quietToolClass} onClick={() => flowActions.copyEdge(id)}><CopyOutlined /></button>
          <button type="button" aria-label={t('itsm.design.canvas.deleteBranch')} title={t('itsm.design.canvas.deleteBranch')} className={quietToolClass} onClick={() => flowActions.removeEdge(id)}><DeleteOutlined /></button>
        </div> : null}
        </div>
      </EdgeLabelRenderer> : selected && !branch?.routeLeg ? (
        <EdgeLabelRenderer>
          <div className="pointer-events-auto absolute" style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}>
            <CanvasTools onDelete={() => flowActions.removeEdge(id)} />
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </>
  );
}

const quietToolClass = 'nodrag nopan flex h-5 w-5 cursor-pointer items-center justify-center rounded text-sm text-[var(--color-primary)] hover:bg-[var(--color-primary-bg-active)]';

const NODE_TYPES = { itsm: ItsmNode };
const EDGE_TYPES = { itsm: ItsmEdge };
function EdgeHandleSettings({ edge, onChange }: { edge: CanvasEdge; onChange: (patch: Pick<CanvasEdge, 'sourceHandle' | 'targetHandle'>) => void }) {
  const { t } = useTranslation();
  const handleOptions = [
    { value: 'auto', label: t('itsm.design.canvas.automatic') }, { value: Position.Top, label: t('itsm.design.canvas.top') }, { value: Position.Right, label: t('itsm.design.canvas.right') },
    { value: Position.Bottom, label: t('itsm.design.canvas.bottom') }, { value: Position.Left, label: t('itsm.design.canvas.left') },
  ];
  return <div className="flex flex-col gap-2">
    <span className="text-xs font-semibold text-[var(--color-text-2)]">{t('itsm.design.canvas.connectionPoints')}</span>
    <div className="grid grid-cols-2 gap-2">
      <div className="flex flex-col gap-1"><span className="text-xs text-[var(--color-text-3)]">{t('itsm.design.canvas.startPoint')}</span>
        <Select aria-label={t('itsm.design.canvas.startConnectionPoint')} size="small" value={edge.sourceHandle || 'auto'} options={handleOptions}
          onChange={value => onChange({ sourceHandle: value === 'auto' ? undefined : value })} /></div>
      <div className="flex flex-col gap-1"><span className="text-xs text-[var(--color-text-3)]">{t('itsm.design.canvas.endPoint')}</span>
        <Select aria-label={t('itsm.design.canvas.endConnectionPoint')} size="small" value={edge.targetHandle || 'auto'} options={handleOptions}
          onChange={value => onChange({ targetHandle: value === 'auto' ? undefined : value })} /></div>
    </div>
    <span className="text-[11px] text-[var(--color-text-3)]">{t('itsm.design.canvas.connectionPointHint')}</span>
  </div>;
}

interface CanvasSnapshot { nodes: CanvasNode[]; edges: CanvasEdge[]; signature: string }

function canvasSnapshot(nodes: CanvasNode[], edges: CanvasEdge[]): CanvasSnapshot {
  const savedNodes = nodes.map(({ id, type, position, data, style }) => ({ id, type, position, data, style }));
  const savedEdges = edges.map(({ id, type, source, target, sourceHandle, targetHandle, data }) => ({
    id, type, source, target, sourceHandle, targetHandle, data,
  }));
  return { nodes: savedNodes, edges: savedEdges, signature: JSON.stringify([savedNodes, savedEdges]) };
}

interface FlowDesignerProps {
  design?: FlowDesign;
  fields?: string[];
  formFields?: FormFieldSchema[];
  invalidNodeIds?: string[];
  onChange?: (design: FlowDesign) => void;
}

export const balanceGatewayTargets = (nodes: CanvasNode[], edges: CanvasEdge[]): CanvasNode[] => {
  const arranged = nodes.map(node => ({ ...node, position: { ...node.position } }));
  const byId = new Map(arranged.map(node => [node.id, node]));
  for (const gateway of arranged.filter(node => GATEWAY_TYPES.has(node.data.nodeType) && node.data.nodeType !== 'converge')
    .sort((a, b) => a.position.x - b.position.x)) {
    const outgoing = edges.filter(edge => edge.source === gateway.id);
    const targets = outgoing.map(edge => byId.get(edge.target));
    if (targets.length < 2 || targets.some(target => !target) || new Set(targets.map(target => target?.id)).size !== targets.length) continue;
    const gatewayHeight = BRANCH_TYPES.has(gateway.data.nodeType) ? BRANCH_HEIGHT : NODE_HEIGHT;
    const centerY = gateway.position.y + gatewayHeight / 2;
    const spacing = Math.max(120, 200 - (targets.length - 2) * 20);
    targets.forEach((target, index) => {
      const height = nodeSize(target!).height;
      const joinsOtherPaths = edges.some(edge => edge.target === target!.id && edge.source !== gateway.id);
      const previousY = target!.position.y;
      target!.position.y = centerY + (joinsOtherPaths ? 0 : (index - (targets.length - 1) / 2) * spacing) - height / 2;
      if (target!.data.nodeType !== 'branch_route') return;
      const deltaY = target!.position.y - previousY;
      for (const edge of edges.filter(edge => edge.source === target!.id)) {
        const successor = byId.get(edge.target);
        if (successor && successor.data.nodeType !== 'end'
          && edges.filter(candidate => candidate.target === successor.id).length === 1) {
          successor.position.y += deltaY;
        }
      }
    });
  }
  return arranged;
};

export const layoutNodes = (nodes: CanvasNode[], edges: CanvasEdge[], maxWidth = Number.POSITIVE_INFINITY): CanvasNode[] => {
  const routeY = new Map(nodes.filter(node => node.data.nodeType === 'branch_route').map(node => [node.id, node.position.y]));
  const layoutEdges = [...edges];
  for (const gateway of nodes.filter(node => BRANCH_TYPES.has(node.data.nodeType))) {
    const indices = edges.flatMap((edge, index) => edge.source === gateway.id && routeY.has(edge.target) ? [index] : []);
    const visuallyOrdered = indices.map(index => edges[index]).sort((a, b) => routeY.get(a.target)! - routeY.get(b.target)!);
    indices.forEach((index, order) => { layoutEdges[index] = visuallyOrdered[order]; });
  }
  const graph = new dagre.graphlib.Graph();
  graph.setDefaultEdgeLabel(() => ({}));
  graph.setGraph({ rankdir: 'LR', nodesep: 48, ranksep: 100 });
  nodes.forEach((node) => graph.setNode(node.id, nodeSize(node)));
  layoutEdges.forEach((edge) => graph.setEdge(edge.source, edge.target, {
    minlen: BRANCH_TYPES.has(nodes.find(node => node.id === edge.source)?.data.nodeType || '') ? 2 : 1,
  }));
  dagre.layout(graph);
  const centers = new Map(nodes.map(node => [node.id, graph.node(node.id) as { x: number; y: number }]));
  const ranks = [...new Set(nodes.map(node => Math.round(centers.get(node.id)!.x)))].sort((a, b) => a - b);
  const hasGateway = nodes.some(node => GATEWAY_TYPES.has(node.data.nodeType));
  const maxColumns = nodes.length <= 8 || hasGateway || !Number.isFinite(maxWidth)
    ? ranks.length
    : Math.max(2, Math.floor(1 + (maxWidth - 228) / 248));
  const columnGap = hasGateway && Number.isFinite(maxWidth)
    ? Math.min(248, Math.max(180, (maxWidth - 40 - NODE_WIDTH) / Math.max(1, ranks.length - 1)))
    : 248;
  const protectedRanges = ranks.flatMap((rank, index) => nodes.some(node =>
    Math.round(centers.get(node.id)!.x) === rank && BRANCH_TYPES.has(node.data.nodeType))
    ? [{ start: Math.max(0, index - 1), end: Math.min(ranks.length - 1, index + 1) }]
    : []);
  const blocks: number[][] = [];
  for (let index = 0; index < ranks.length;) {
    let end = index;
    for (const range of protectedRanges) {
      if (range.start <= end && range.end >= index) end = Math.max(end, range.end);
    }
    blocks.push(ranks.slice(index, end + 1));
    index = end + 1;
  }
  const placement = new Map<number, { row: number; column: number }>();
  let row = 0;
  let column = 0;
  blocks.forEach(block => {
    if (column > 0 && column + block.length > maxColumns) {
      row += 1;
      column = 0;
    }
    block.forEach(rank => {
      placement.set(rank, { row, column });
      column += 1;
    });
  });
  const minY = Math.min(...nodes.map(node => centers.get(node.id)!.y));
  const maxY = Math.max(...nodes.map(node => centers.get(node.id)!.y));
  const rowHeight = maxY - minY + NODE_HEIGHT + 120;
  const arranged = balanceGatewayTargets(nodes.map((node) => {
    const position = centers.get(node.id)!;
    const slot = placement.get(Math.round(position.x))!;
    const reverse = slot.row % 2 === 1;
    const { width, height } = nodeSize(node);
    return {
      ...node,
      position: {
        x: 40 + (reverse ? maxColumns - 1 - slot.column : slot.column) * columnGap + (NODE_WIDTH - width) / 2,
        y: 40 + slot.row * rowHeight + position.y - minY - height / 2,
      },
    };
  }), layoutEdges);
  const byId = new Map(arranged.map(node => [node.id, node]));
  const incoming = new Map(arranged.map(node => [node.id, layoutEdges.filter(edge => edge.target === node.id)]));
  const outgoing = new Map(arranged.map(node => [node.id, layoutEdges.filter(edge => edge.source === node.id)]));
  const sizeOf = nodeSize;
  const canAlign = (target: CanvasNode, y: number) => !arranged.some(other => other.id !== target.id
    && other.position.x < target.position.x + sizeOf(target).width
    && target.position.x < other.position.x + sizeOf(other).width
    && other.position.y < y + sizeOf(target).height + 24
    && y < other.position.y + sizeOf(other).height + 24);
  // 汇合后的普通处理节点优先保持直线；直接从网关绕来的边可保留转角。
  for (const target of arranged) {
    const candidates = (incoming.get(target.id) || []).map(edge => byId.get(edge.source)).filter((node): node is CanvasNode =>
      Boolean(node && !GATEWAY_TYPES.has(node.data.nodeType)));
    const predecessor = candidates.sort((a, b) => b.position.x - a.position.x)[0];
    if (!predecessor || predecessor.position.x >= target.position.x) continue;
    if ((incoming.get(target.id) || []).length === 1 && (outgoing.get(predecessor.id) || []).length !== 1) continue;
    const y = predecessor.position.y + sizeOf(predecessor).height / 2 - sizeOf(target).height / 2;
    if (canAlign(target, y)) target.position.y = y;
  }
  const balanced = balanceGatewayTargets(arranged, layoutEdges);
  const successors = new Map(balanced.map(node => [node.id, layoutEdges.filter(edge => edge.source === node.id).map(edge => edge.target)]));
  const reaches = (from: string, target: string) => {
    const queue = [from];
    const seen = new Set(queue);
    for (let index = 0; index < queue.length; index += 1) {
      if (queue[index] === target) return true;
      for (const next of successors.get(queue[index]) || []) {
        if (!seen.has(next)) { seen.add(next); queue.push(next); }
      }
    }
    return false;
  };
  for (const end of balanced.filter(node => node.data.nodeType === 'end')) {
    const gateway = balanced.filter(node => BRANCH_TYPES.has(node.data.nodeType) && (successors.get(node.id) || [])
      .filter(branchId => reaches(branchId, end.id)).length >= 2).sort((a, b) => b.position.x - a.position.x)[0];
    if (gateway) end.position.y = gateway.position.y + BRANCH_HEIGHT / 2 - NODE_HEIGHT / 2;
  }
  return balanced;
};

export function FlowDesigner(props: FlowDesignerProps) {
  return (
    <ReactFlowProvider>
      <FlowDesignerBody {...props} />
    </ReactFlowProvider>
  );
}

function FlowDesignerBody({ design, fields = [], formFields = [], invalidNodeIds = [], onChange }: FlowDesignerProps) {
  const canvasRef = useRef<HTMLDivElement>(null);
  const fieldTypes = useMemo(() => Object.fromEntries(flattenNodeFields(formFields).map(field => [field.key, field.type])), [formFields]);
  const { t } = useTranslation();
  const seeded = design?.nodes?.length ? canvasFromDesign(design, t) : canvasFromDesign(createDemoFlow(t), t);
  const savedPositions = design?.settings?.canvas_positions;
  const hasSavedLayout = Boolean(savedPositions && seeded.nodes.every(node =>
    Number.isFinite(savedPositions[node.id]?.x) && Number.isFinite(savedPositions[node.id]?.y)));
  const [nodes, setNodes, onNodesChange] = useNodesState<CanvasNode>(
    (hasSavedLayout ? seeded.nodes : layoutNodes(seeded.nodes, seeded.edges, typeof window === 'undefined' ? 960 : Math.max(480, window.innerWidth - 600))).map((node) => ({
      ...node,
      type: node.type || 'itsm',
      style: invalidNodeIds.includes(node.id) ? { border: '1px solid var(--color-primary)' } : undefined,
    }))
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<CanvasEdge>(seeded.edges);
  const outcomeFields = approvalOutcomeFields(nodes.map(node => ({ id: node.id, name: node.data.label, type: node.data.nodeType })), t);
  const branchFields = [...fields, ...outcomeFields.map(field => field.key)];
  const branchFormFields = [...formFields, ...outcomeFields];
  const branchFieldTypes = { ...fieldTypes, ...Object.fromEntries(outcomeFields.map(field => [field.key, field.type])) };
  const historyRef = useRef<CanvasSnapshot[]>([]);
  const [defaultHandoff, setDefaultHandoff] = useState<{ edgeId: string; name: string; cleared: boolean } | null>(null);
  const [historyCount, setHistoryCount] = useState(0);
  const currentSnapshotRef = useRef(canvasSnapshot(nodes, edges));
  const restoringRef = useRef(false);
  const draggingRef = useRef(false);
  const dragRecordedRef = useRef(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [hoveredEdgeId, setHoveredEdgeId] = useState<string | null>(null);
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [leftWidth, setLeftWidth] = useStoredWidth('itsm-flow-palette-width-v2', 210, 200, 360);
  const [rightWidth, setRightWidth] = useStoredWidth('itsm-flow-inspector-width-v2', 380, 300, 480);
  const selected = nodes.find((node) => node.id === selectedId && node.data.nodeType !== 'branch_route');
  const selectedEdge = edges.find(edge => edge.id === selectedEdgeId);
  const selectedBranch = selectedEdge && nodes.find(node => node.id === selectedEdge.source && CONDITIONAL_GATEWAY_TYPES.has(node.data.nodeType));
  const selectedBranchEdges = selectedBranch ? edges.filter(edge => edge.source === selectedBranch.id) : [];
  const selectedBranchIndex = selectedBranchEdges.findIndex(edge => edge.id === selectedEdgeId);
  const displayNodes = useMemo(() => nodes.map(node => {
    if (node.data.nodeType !== 'branch_route') return node;
    const incoming = edges.find(edge => edge.target === node.id);
    if (!incoming) return node;
    const gateway = nodes.find(candidate => candidate.id === incoming.source);
    const outgoing = edges.filter(edge => edge.source === incoming.source);
    const priority = outgoing.findIndex(edge => edge.id === incoming.id) + 1;
    return { ...node, data: { ...node.data, branchEdgeId: incoming.id,
      branchName: branchDisplayName(incoming, priority, gateway?.data.nodeType === 'parallel_condition', t),
      branchDefault: Boolean(incoming.data?.isDefault),
      branchSelected: selectedEdgeId === incoming.id || selectedId === node.id } };
  }), [nodes, edges, selectedEdgeId, selectedId, t]);
  const { screenToFlowPosition, setViewport, zoomIn, zoomOut } = useReactFlow();
  const nodeSeq = useRef(nodes.length);
  const nodesRef = useRef(nodes);
  const edgesRef = useRef(edges);
  nodesRef.current = nodes;
  edgesRef.current = edges;
  const userMoved = useRef(false);

  const fitReadable = useCallback((viewNodes: CanvasNode[], duration: number) => {
    const root = canvasRef.current;
    const flowEdges = edgesRef.current;
    if (!setViewport || !root || !viewNodes.length) return;
    const width = root.clientWidth;
    const height = root.clientHeight;
    if (width < 40 || height < 40) return;
    const top = Math.min(...viewNodes.map(node => node.position.y));
    const routeTop = flowEdges.some(edge => edge.data?.isDefault) ? top - 76 : top;
    const bottom = Math.max(...viewNodes.map(node => node.position.y + (BRANCH_TYPES.has(node.data.nodeType) ? BRANCH_HEIGHT : NODE_HEIGHT)));
    const feedbackCount = feedbackEdgeIds(viewNodes, flowEdges).length;
    const joinedDefault = flowEdges.some(edge => edge.data?.isDefault && flowEdges.some(other => other.id !== edge.id && other.target === edge.target));
    const routeBottom = bottom + Math.max(joinedDefault ? 76 : 0, feedbackCount ? 44 + (feedbackCount - 1) * 36 : 0);
    const left = Math.min(...viewNodes.map(node => node.position.x));
    const right = Math.max(...viewNodes.map(node => node.position.x + (BRANCH_TYPES.has(node.data.nodeType) ? BRANCH_WIDTH : NODE_WIDTH)));
    const bounds = { x: left, y: routeTop, width: Math.max(1, right - left), height: Math.max(1, routeBottom - routeTop) };
    const fitted = getViewportForBounds(bounds, width, height, 0.65, 1, 0.18);
    const zoom = Math.min(fitted.zoom, (height - 96) / bounds.height);
    const desiredTop = Math.max(48, (height - bounds.height * zoom) / 2);
    void setViewport({
      x: (width - bounds.width * zoom) / 2 - left * zoom,
      y: desiredTop - routeTop * zoom,
      zoom,
    }, { duration });
  }, [setViewport]);

  useEffect(() => {
    const root = canvasRef.current;
    if (!root || typeof ResizeObserver === 'undefined') return;
    let fitted = false;
    const fit = () => {
      if (userMoved.current || fitted) return;
      const box = root.getBoundingClientRect();
      if (box.width < 40 || box.height < 40) return;
      fitted = true;
      fitReadable(nodesRef.current, 0);
      observer.disconnect();
    };
    const observer = new ResizeObserver(fit);
    observer.observe(root);
    fit();
    return () => observer.disconnect();
  }, [fitReadable]);

  const styledEdges = useMemo(
    () => {
      const feedbackOrder = new Map(feedbackEdgeIds(nodes, edges).map((id, index) => [id, index]));
      const lowestNode = Math.max(0, ...nodes.map(node => node.position.y + nodeSize(node).height));
      const highestNode = Math.min(...nodes.map(node => node.position.y));
      const routeOf = (edgeId: string | null) => {
        const edge = edges.find(candidate => candidate.id === edgeId);
        if (!edge) return null;
        const from = nodes.find(node => node.id === edge.source);
        const to = nodes.find(node => node.id === edge.target);
        if (to?.data.nodeType === 'branch_route') return to.id;
        if (from?.data.nodeType === 'branch_route') return from.id;
        return null;
      };
      const selectedRoute = routeOf(selectedEdgeId);
      const hoveredRoute = routeOf(hoveredEdgeId);
      return edges.map((edge) => {
        const source = nodes.find(node => node.id === edge.source);
        const target = nodes.find(node => node.id === edge.target);
        const sourceWidth = source ? nodeSize(source).width : NODE_WIDTH;
        const targetWidth = target ? nodeSize(target).width : NODE_WIDTH;
        const sourceHeight = source ? nodeSize(source).height : NODE_HEIGHT;
        const targetHeight = target ? nodeSize(target).height : NODE_HEIGHT;
        const dx = (target?.position.x || 0) + targetWidth / 2 - ((source?.position.x || 0) + sourceWidth / 2);
        const dy = (target?.position.y || 0) + targetHeight / 2 - ((source?.position.y || 0) + sourceHeight / 2);
        const feedbackIndex = feedbackOrder.get(edge.id);
        const isFeedback = feedbackIndex !== undefined;
        const horizontal = Math.abs(dx) >= Math.abs(dy);
        let sourceHandle = horizontal ? (dx >= 0 ? Position.Right : Position.Left) : (dy >= 0 ? Position.Bottom : Position.Top);
        let targetHandle = horizontal ? (dx >= 0 ? Position.Left : Position.Right) : (dy >= 0 ? Position.Top : Position.Bottom);
        if (isFeedback) { sourceHandle = Position.Bottom; targetHandle = Position.Bottom; }
        const isGatewayRoute = Boolean(source && CONDITIONAL_GATEWAY_TYPES.has(source.data.nodeType) && target?.data.nodeType === 'branch_route');
        const isBranch = Boolean(source && CONDITIONAL_GATEWAY_TYPES.has(source.data.nodeType) && !isGatewayRoute);
        const joinsOtherPaths = Boolean(target && edges.some(candidate => candidate.target === target.id && candidate.id !== edge.id));
        if ((isBranch || isGatewayRoute) && !isFeedback && dx > 0) targetHandle = Position.Left;
        if (!isBranch && !isFeedback && joinsOtherPaths && dy !== 0 && dx > 0) {
          sourceHandle = Position.Right;
          targetHandle = dy > 0 ? Position.Top : Position.Bottom;
        }
        const outgoing = source && BRANCH_TYPES.has(source.data.nodeType) ? edges.filter(candidate => candidate.source === edge.source) : [];
        if (!isFeedback && source && BRANCH_TYPES.has(source.data.nodeType) && outgoing.length > 1) {
          const orderedByHeight = [...outgoing].sort((a, b) =>
            (nodes.find(node => node.id === a.target)?.position.y || 0) - (nodes.find(node => node.id === b.target)?.position.y || 0));
          const heightIndex = orderedByHeight.findIndex(candidate => candidate.id === edge.id);
          sourceHandle = dx >= 0
            ? branchSourceHandle((source.position.y + sourceHeight / 2), (target?.position.y || 0) + targetHeight / 2, heightIndex, orderedByHeight.length)
            : Position.Left;
        }
        const bypassLane = isBranch && target?.data.nodeType !== 'branch_route' && edge.data?.isDefault && !isFeedback && !edge.sourceHandle && !edge.targetHandle && source && target && dx > 0
          ? joinsOtherPaths ? lowestNode + 76 : branchBypassLane(source.position.x + sourceWidth / 2, target.position.x + targetWidth / 2,
            target.position.y + targetHeight / 2, nodes.filter(node => node.id !== source.id && node.id !== target.id).map(node => ({
              x: node.position.x + (BRANCH_TYPES.has(node.data.nodeType) ? BRANCH_WIDTH : NODE_WIDTH) / 2,
              y: node.position.y + (BRANCH_TYPES.has(node.data.nodeType) ? BRANCH_HEIGHT : NODE_HEIGHT) / 2,
            })), highestNode)
          : undefined;
        if (bypassLane !== undefined) {
          sourceHandle = joinsOtherPaths ? Position.Bottom : Position.Top;
          targetHandle = sourceHandle;
        }
        if (edge.sourceHandle) sourceHandle = edge.sourceHandle as Position;
        if (edge.targetHandle) targetHandle = edge.targetHandle as Position;
        const priority = outgoing.findIndex(candidate => candidate.id === edge.id) + 1;
        const routeId = target?.data.nodeType === 'branch_route' ? target.id : source?.data.nodeType === 'branch_route' ? source.id : null;
        const edgeSelected = Boolean(edge.selected) || edge.id === selectedEdgeId || (routeId !== null && routeId === selectedRoute);
        const highlighted = edgeSelected || edge.id === hoveredEdgeId || (routeId !== null && routeId === hoveredRoute);
        const strokeColor = highlighted ? 'var(--color-primary)' : 'var(--color-text-3)';
        return {
          ...edge,
          sourceHandle,
          targetHandle,
          data: { ...edge.data, isBranch, isGatewayRoute, routeLeg: routeId !== null, manualHandles: Boolean(edge.sourceHandle || edge.targetHandle), branchName: branchDisplayName(edge, priority, source?.data.nodeType === 'parallel_condition', t),
            feedbackLaneY: isFeedback && !edge.sourceHandle && !edge.targetHandle ? lowestNode + 44 + feedbackIndex * 36 : bypassLane },
          selected: edgeSelected,
          interactionWidth: 16,
          type: 'itsm',
          markerEnd: target?.data.nodeType === 'branch_route' ? undefined : {
            type: MarkerType.ArrowClosed,
            color: strokeColor,
          },
          style: {
            stroke: strokeColor,
            strokeWidth: highlighted ? 2.5 : isBranch ? 2 : 1.5,
          },
        };
      });
    },
    [edges, nodes, selectedEdgeId, hoveredEdgeId, t]
  );

  useEffect(() => {
    const next = canvasSnapshot(nodes, edges);
    if (next.signature === currentSnapshotRef.current.signature) return;
    if (restoringRef.current) restoringRef.current = false;
    else if (!draggingRef.current || !dragRecordedRef.current) {
      historyRef.current.push(currentSnapshotRef.current);
      if (historyRef.current.length > 50) historyRef.current.shift();
      setHistoryCount(historyRef.current.length);
      if (draggingRef.current) dragRecordedRef.current = true;
    }
    currentSnapshotRef.current = next;
  }, [nodes, edges]);

  const undoCanvas = () => {
    const previous = historyRef.current.pop();
    if (!previous) return;
    setHistoryCount(historyRef.current.length);
    restoringRef.current = true;
    setNodes(previous.nodes);
    setEdges(previous.edges);
    setSelectedId(null);
    setSelectedEdgeId(null);
  };

  useEffect(() => {
    onChange?.(designFromCanvas(nodes, edges, design?.settings, true));
  }, [edges, nodes, onChange]);

  const removeNode = (id: string) => {
    const node = nodes.find(candidate => candidate.id === id);
    if (!node) return;
    const routes = CONDITIONAL_GATEWAY_TYPES.has(node.data.nodeType)
      ? edges.filter(edge => edge.source === id && nodes.some(candidate => candidate.id === edge.target && candidate.data.nodeType === 'branch_route')).map(edge => edge.target)
      : [];
    const removed = new Set([id, ...routes, ...ownedPlaceholders(new Set([id, ...routes]), nodes, edges)]);
    const remainingNodes = nodes.filter(candidate => !removed.has(candidate.id));
    setNodes(remainingNodes);
    setEdges(normalizeDefaultBranches(remainingNodes, edges.filter(edge => !removed.has(edge.source) && !removed.has(edge.target))));
    setSelectedId((current) => (current === id ? null : current));
    setSelectedEdgeId(null);
  };

  const removeEdge = (id: string) => {
    const edge = edges.find(candidate => candidate.id === id);
    if (!edge) return;
    if (nodes.some(node => node.id === edge.target && node.data.nodeType === 'branch_route')) {
      removeNode(edge.target);
      return;
    }
    const orphan = [edge.source, edge.target].filter(nodeId => nodes.some(node => node.id === nodeId && node.data.nodeType === 'placeholder')
      && edges.filter(candidate => candidate.source === nodeId || candidate.target === nodeId).length === 1);
    const remainingNodes = nodes.filter(node => !orphan.includes(node.id));
    setNodes(remainingNodes);
    setEdges(normalizeDefaultBranches(remainingNodes, edges.filter(candidate => candidate.id !== id)));
    setSelectedEdgeId((current) => (current === id ? null : current));
  };

  const removeSelection = () => {
    const selectedNodes = new Set(nodes.filter(node => node.selected).map(node => node.id));
    const selectedEdges = new Set(edges.filter(edge => edge.selected).map(edge => edge.id));
    edges.filter(edge => selectedNodes.has(edge.source) && nodes.some(node => node.id === edge.target && node.data.nodeType === 'branch_route'))
      .forEach(edge => selectedNodes.add(edge.target));
    edges.filter(edge => selectedEdges.has(edge.id) && nodes.some(node => node.id === edge.target && node.data.nodeType === 'branch_route'))
      .forEach(edge => selectedNodes.add(edge.target));
    ownedPlaceholders(selectedNodes, nodes, edges).forEach(id => selectedNodes.add(id));
    const removedEdges = new Set(edges.filter(edge => selectedNodes.has(edge.source) || selectedNodes.has(edge.target) || selectedEdges.has(edge.id)).map(edge => edge.id));
    edges.filter(edge => removedEdges.has(edge.id)).forEach(edge => {
      for (const nodeId of [edge.source, edge.target]) {
        if (nodes.some(node => node.id === nodeId && node.data.nodeType === 'placeholder')
          && edges.filter(candidate => candidate.source === nodeId || candidate.target === nodeId).every(candidate => removedEdges.has(candidate.id))) selectedNodes.add(nodeId);
      }
    });
    const remainingNodes = nodes.filter(node => !selectedNodes.has(node.id));
    setNodes(remainingNodes);
    setEdges(normalizeDefaultBranches(remainingNodes, edges.filter(edge => !removedEdges.has(edge.id))));
    setSelectedId(null);
    setSelectedEdgeId(null);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
        if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) return;
        event.preventDefault();
        undoCanvas();
        return;
      }
      if (event.key !== 'Backspace' && event.key !== 'Delete') {
        return;
      }
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
        return;
      }
      if (nodes.some(node => node.selected) || edges.some(edge => edge.selected)) {
        event.preventDefault();
        removeSelection();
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
  }, [selectedEdgeId, selectedId, edges, nodes]);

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
    if (source.data.nodeType === 'branch_route') {
      const incoming = edges.find(edge => edge.target === id);
      if (incoming) copyBranch(incoming.id);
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
    const defaultOrigin = {
      x: anchor ? anchor.position.x + NODE_WIDTH + 72 : 80,
      y: anchor ? anchor.position.y : 80,
    };
    const rightmost = Math.max(0, ...nodes.map(node => node.position.x + NODE_WIDTH));
    const origin = position || (GATEWAY_TYPES.has(type)
      ? { x: rightmost + (type === 'converge' ? 420 : 120), y: anchor?.position.y ?? Math.min(80, ...nodes.map(node => node.position.y)) }
      : defaultOrigin);
    const created = makeNode(type, label, origin);
    const extra: CanvasNode[] = [];
    const createdEdges: CanvasEdge[] = [];
    if (sourceId && sourceId !== created.id) {
      const from = nodes.find((node) => node.id === sourceId);
      const needsDefault = Boolean(from && CONDITIONAL_GATEWAY_TYPES.has(from.data.nodeType) && !edges.some((edge) => edge.source === sourceId && edge.data?.isDefault));
      if (needsDefault || (from && CONDITIONAL_GATEWAY_TYPES.has(from.data.nodeType))) {
        const route = makeNode('branch_route', needsDefault ? t('itsm.design.canvas.defaultBranch') : t('itsm.design.canvas.branch'), { x: (from?.position.x || 0) + 198, y: origin.y + 10 });
        extra.push(route);
        createdEdges.push(link(sourceId, route.id, needsDefault), link(route.id, created.id));
      } else createdEdges.push(link(sourceId, created.id));
    }
    if (type === 'branch' || type === 'parallel' || type === 'parallel_condition') {
      const centerY = origin.y + (type === 'branch' ? BRANCH_HEIGHT : NODE_HEIGHT) / 2;
      const conditionTarget = makeNode('placeholder', t('itsm.design.canvas.selectNode'), { x: origin.x + 350, y: centerY - 100 - NODE_HEIGHT / 2 });
      const defaultTarget = makeNode('placeholder', t('itsm.design.canvas.selectNode'), { x: origin.x + 350, y: centerY + 100 - NODE_HEIGHT / 2 });
      extra.push(conditionTarget, defaultTarget);
      if (type === 'branch' || type === 'parallel_condition') {
        const firstRoute = makeNode('branch_route', t(type === 'branch' ? 'itsm.design.canvas.branchNumber' : 'itsm.design.canvas.parallelConditionNumber', undefined, { index: 1 }), { x: origin.x + 200, y: conditionTarget.position.y + 10 });
        const defaultRoute = makeNode('branch_route', t('itsm.design.canvas.defaultBranch'), { x: origin.x + 200, y: defaultTarget.position.y + 10 });
        extra.push(firstRoute, defaultRoute);
        createdEdges.push(link(created.id, firstRoute.id), link(firstRoute.id, conditionTarget.id),
          link(created.id, defaultRoute.id, true), link(defaultRoute.id, defaultTarget.id));
      } else createdEdges.push(link(created.id, conditionTarget.id), link(created.id, defaultTarget.id));
    } else if (type === 'converge') {
      const firstSource = makeNode('placeholder', t('itsm.design.canvas.selectNode'), { x: origin.x - 300, y: origin.y - 100 });
      const secondSource = makeNode('placeholder', t('itsm.design.canvas.selectNode'), { x: origin.x - 300, y: origin.y + 100 });
      extra.push(firstSource, secondSource);
      createdEdges.push(link(firstSource.id, created.id), link(secondSource.id, created.id));
    }
    setNodes((current) => [...current, created, ...extra]);
    if (createdEdges.length) {
      setEdges((current) => [...current, ...createdEdges]);
    }
    setSelectedId(created.id);
    if (!position && GATEWAY_TYPES.has(type)) fitReadable([created, ...extra], 250);
  };

  const addBranch = (gateway: CanvasNode) => {
    const outgoing = edges.filter(edge => edge.source === gateway.id);
    const child = makeNode('placeholder', t('itsm.design.canvas.selectNode'), {
      x: gateway.position.x + 350,
      y: gateway.position.y,
    });
    const route = makeNode('branch_route', t('itsm.design.canvas.branchNumber', undefined, { index: outgoing.filter(edge => !edge.data?.isDefault).length + 1 }), {
      x: gateway.position.x + 200, y: gateway.position.y + 10,
    });
    const firstDefault = edges.findIndex(edge => edge.source === gateway.id && edge.data?.isDefault);
    const nextEdges = [...edges];
    nextEdges.splice(firstDefault < 0 ? edges.length : firstDefault, 0, link(gateway.id, route.id, outgoing.length === 0));
    nextEdges.push(link(route.id, child.id));
    setNodes(current => balanceGatewayTargets([...current, route, child], nextEdges));
    setEdges(nextEdges);
  };

  const copyBranch = (id: string) => {
    const source = edges.find(edge => edge.id === id);
    const gateway = source && nodes.find(node => node.id === source.source);
    if (!source || !gateway || !CONDITIONAL_GATEWAY_TYPES.has(gateway.data.nodeType)) return;
    const outgoing = edges.filter(edge => edge.source === gateway.id);
    const name = t(gateway.data.nodeType === 'parallel_condition' ? 'itsm.design.canvas.parallelConditionNumber' : 'itsm.design.canvas.branchNumber', undefined, { index: outgoing.filter(edge => !edge.data?.isDefault).length + 1 });
    const target = nodes.find(node => node.id === source.target);
    const route = makeNode('branch_route', name, {
      x: (target?.position.x ?? gateway.position.x + 200) + 24,
      y: (target?.position.y ?? gateway.position.y) + 100,
    });
    const placeholder = makeNode('placeholder', t('itsm.design.canvas.selectNode'), {
      x: (target?.position.x ?? gateway.position.x + 200) + 160,
      y: (target?.position.y ?? gateway.position.y) + 100,
    });
    const copied: CanvasEdge = {
      ...source, id: `e_${gateway.id}_${route.id}`, target: route.id, targetHandle: undefined, selected: false,
      data: { name, isDefault: false, condition: source.data?.isDefault || !source.data?.condition ? undefined : structuredClone(source.data.condition) },
    };
    const nextEdges = [...edges];
    const sourceIndex = nextEdges.findIndex(edge => edge.id === id);
    nextEdges.splice(source.data?.isDefault ? sourceIndex : sourceIndex + 1, 0, copied);
    nextEdges.push(link(route.id, placeholder.id));
    setNodes(current => balanceGatewayTargets([...current, route, placeholder], nextEdges));
    setEdges(nextEdges);
    setSelectedEdgeId(copied.id);
    setSelectedId(null);
  };

  const updateBranches = (gatewayId: string, ordered: CanvasEdge[]) => {
    const first = edges.findIndex(edge => edge.source === gatewayId);
    if (first < 0) return;
    const names = new Map(edges.filter(edge => edge.source === gatewayId).map((edge, index) => [edge.id, branchDisplayName(edge, index + 1, false, t)]));
    const nextEdges = edges.filter(edge => edge.source !== gatewayId);
    nextEdges.splice(first, 0, ...ordered.map(edge => edge.data?.isDefault ? edge
      : { ...edge, data: { ...edge.data, name: names.get(edge.id) } }));
    setEdges(nextEdges);
  };

  const patchBranch = (edgeId: string, patch: NonNullable<CanvasEdge['data']>) => setEdges(current => current.map(edge => edge.id === edgeId
    ? { ...edge, data: { ...edge.data, ...patch } } : edge));
  const patchEdgeHandle = (edgeId: string, patch: Pick<CanvasEdge, 'sourceHandle' | 'targetHandle'>) => setEdges(current => current.map(edge => edge.id === edgeId
    ? { ...edge, ...patch } : edge));

  const chooseDefault = (gatewayId: string, edgeId: string) => {
    setDefaultHandoff(null);
    setEdges(current => {
      const outgoing = current.filter(edge => edge.source === gatewayId).map(edge => ({
        ...edge, data: { ...edge.data, isDefault: edge.id === edgeId, condition: edge.id === edgeId ? undefined : edge.data?.condition },
      }));
      const first = current.findIndex(edge => edge.source === gatewayId);
      const next = current.filter(edge => edge.source !== gatewayId);
      next.splice(first, 0, ...outgoing);
      return next;
    });
  };

  const clearDefault = (gatewayId: string, edgeId: string) => {
    const outgoing = edges.filter(edge => edge.source === gatewayId);
    const successor = [...outgoing].reverse().find(edge => edge.id !== edgeId);
    if (!successor) return;
    const parallel = nodes.some(node => node.id === gatewayId && node.data.nodeType === 'parallel_condition');
    const name = branchDisplayName(successor, outgoing.findIndex(edge => edge.id === successor.id) + 1, parallel, t);
    setDefaultHandoff({ edgeId, name, cleared: Boolean(successor.data?.condition) });
    setEdges(current => {
      const nextOutgoing = current.filter(edge => edge.source === gatewayId).map(edge => {
        if (edge.id === successor.id) return { ...edge, data: { ...edge.data, isDefault: true, condition: undefined } };
        if (edge.id === edgeId) return { ...edge, data: { ...edge.data, isDefault: false } };
        return edge;
      });
      const first = current.findIndex(edge => edge.source === gatewayId);
      const next = current.filter(edge => edge.source !== gatewayId);
      next.splice(first, 0, ...nextOutgoing);
      return next;
    });
  };

  const reorderBranch = (fromId: string, toId: string) => {
    const from = edges.find(edge => edge.id === fromId);
    const to = edges.find(edge => edge.id === toId);
    if (!from || !to || from.id === to.id || from.source !== to.source) return;
    const outgoing = edges.filter(edge => edge.source === from.source);
    const fromIndex = outgoing.findIndex(edge => edge.id === fromId);
    const toIndex = outgoing.findIndex(edge => edge.id === toId);
    outgoing.splice(fromIndex, 1);
    outgoing.splice(toIndex, 0, from);
    updateBranches(from.source, outgoing);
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
    const dropTargetId = (event.target as HTMLElement).closest('.react-flow__node')?.getAttribute('data-id');
    const placeholder = nodes.find(node => node.id === dropTargetId && node.data.nodeType === 'placeholder');
    if (placeholder) {
      if (flowActions.placeholderTypes(placeholder.id).some(item => item.type === payload.type)) {
        flowActions.setPlaceholderType(placeholder.id, payload.type);
      }
      return;
    }
    const gateway = nodes.find(node => node.id === dropTargetId && GATEWAY_TYPES.has(node.data.nodeType) && node.data.nodeType !== 'converge');
    if (gateway && !TARGET_NODE_TYPES.some(item => item.type === payload.type)) return;
    const outgoingCount = gateway ? edges.filter(edge => edge.source === gateway.id).length : 0;
    addNode(payload.type, payload.label, gateway
      ? { x: gateway.position.x + 300, y: gateway.position.y + (outgoingCount - 1) * 100 }
      : screenToFlowPosition({ x: event.clientX, y: event.clientY }), gateway?.id);
  };

  const canConnect = (sourceId?: string | null, targetId?: string | null, ignoreEdgeId?: string) => {
    if (!sourceId || !targetId || sourceId === targetId) {
      return false;
    }
    const source = nodes.find((node) => node.id === sourceId);
    const target = nodes.find((node) => node.id === targetId);
    if (!source || !target || source.data.nodeType === 'end' || target.data.nodeType === 'start'
      || (target.data.nodeType === 'submit' && (GATEWAY_TYPES.has(source.data.nodeType) || source.data.nodeType === 'branch_route'))
      || target.data.nodeType === 'branch_route' || (source.data.nodeType === 'branch_route' && GATEWAY_TYPES.has(target.data.nodeType))) {
      return false;
    }
    if (source.data.nodeType === 'branch_route' && edges.some(edge => edge.source === sourceId && edge.id !== ignoreEdgeId && nodes.some(node => node.id === edge.target && node.data.nodeType !== 'placeholder'))) return false;
    return !edges.some((edge) => edge.id !== ignoreEdgeId && edge.source === sourceId && edge.target === targetId);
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
    if (GATEWAY_TYPES.has(source.data.nodeType) || source.data.nodeType === 'placeholder') return;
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
    const from = nodes.find((node) => node.id === connection.source);
    if (from?.data.nodeType === 'branch_route') {
      const placeholderIds = new Set(edges.filter(edge => edge.source === from.id && nodes.some(node => node.id === edge.target && node.data.nodeType === 'placeholder')).map(edge => edge.target));
      if (placeholderIds.size) setNodes(current => current.filter(node => !placeholderIds.has(node.id)));
      setEdges(current => [...current.filter(edge => edge.source !== from.id || !placeholderIds.has(edge.target)),
        { id: `e_${from.id}_${connection.target}`, source: from.id, target: connection.target!, sourceHandle: connection.sourceHandle, targetHandle: connection.targetHandle }]);
      return;
    }
    if (from && CONDITIONAL_GATEWAY_TYPES.has(from.data.nodeType)) {
      const route = makeNode('branch_route', t('itsm.design.canvas.branch'), { x: from.position.x + 200,
        y: (nodes.find(node => node.id === connection.target)?.position.y || from.position.y) + 10 });
      const needsDefault = !edges.some(edge => edge.source === from.id && edge.data?.isDefault);
      setNodes(current => [...current, route]);
      setEdges(current => [...current, link(from.id, route.id, needsDefault),
        { id: `e_${route.id}_${connection.target}`, source: route.id, target: connection.target!, targetHandle: connection.targetHandle }]);
      return;
    }
    setEdges((current) => {
      if (current.some((edge) => edge.source === connection.source && edge.target === connection.target)) {
        return current;
      }
      const from = nodes.find((node) => node.id === connection.source);
      const needsDefault = Boolean(from && CONDITIONAL_GATEWAY_TYPES.has(from.data.nodeType) && !current.some((edge) => edge.source === connection.source && edge.data?.isDefault));
      return addEdge({
        ...connection,
        type: 'itsm',
        data: needsDefault ? { isDefault: true } : undefined,
      }, current);
    });
  };

  const reconnect = (oldEdge: CanvasEdge, connection: Connection) => {
    if (!canConnect(connection.source, connection.target, oldEdge.id)) return;
    setEdges(current => current.map(edge => edge.id === oldEdge.id ? {
      ...edge,
      source: connection.source!, target: connection.target!,
      sourceHandle: connection.sourceHandle || undefined,
      targetHandle: connection.targetHandle || undefined,
      data: connection.source === oldEdge.source ? edge.data : undefined,
    } : edge));
    if (oldEdge.target !== connection.target) {
      const previousTarget = nodes.find(node => node.id === oldEdge.target);
      if (previousTarget?.data.nodeType === 'placeholder' && edges.filter(edge => edge.source === previousTarget.id || edge.target === previousTarget.id).length === 1) {
        setNodes(current => current.filter(node => node.id !== previousTarget.id));
      }
    }
  };

  flowActions.copyNode = copyNode;
  flowActions.removeNode = removeNode;
  flowActions.removeEdge = removeEdge;
  flowActions.copyEdge = copyBranch;
  flowActions.addBranch = id => {
    const gateway = nodes.find(node => node.id === id);
    if (gateway) addBranch(gateway);
  };
  flowActions.placeholderTypes = () => TARGET_NODE_TYPES;
  flowActions.setPlaceholderType = (id, type) => {
    if (!flowActions.placeholderTypes(id).some(item => item.type === type)) return;
    setNodes(current => current.map(node => node.id === id ? { ...node, data: {
      ...node.data, nodeType: type, label: t(nodeLabelId(type)),
      actions: NODE_PALETTE.find(item => item.type === type)?.actions || [],
    } } : node));
  };
  flowActions.reorderBranch = reorderBranch;
  flowActions.moveBranchRoute = (id, offset) => setEdges(current => current.map(edge => edge.id === id
    ? { ...edge, data: { ...edge.data, routeOffsetX: offset.x, routeOffsetY: offset.y } } : edge));
  flowActions.selectEdge = id => { setSelectedEdgeId(id); setSelectedId(null); setRightOpen(true); };
  flowActions.hoverEdge = setHoveredEdgeId;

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

      <div ref={canvasRef} className="flex h-full min-h-0 flex-col bg-[var(--color-fill-1)] p-3 pb-0">
        <div className="relative h-full min-h-0 overflow-hidden bg-[var(--color-bg)] shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
          <ReactFlow
            nodes={displayNodes}
            edges={styledEdges}
            nodeTypes={NODE_TYPES}
            edgeTypes={EDGE_TYPES}
            defaultEdgeOptions={{
              type: 'itsm',
              markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--color-border)' },
              style: { stroke: 'var(--color-border)', strokeWidth: 1.5 },
            }}
            defaultViewport={{ x: 48, y: 120, zoom: 1 }}
            onInit={() => { requestAnimationFrame(() => fitReadable(nodesRef.current, 0)); }}
            onMoveStart={() => { userMoved.current = true; }}
            minZoom={0.4}
            maxZoom={2}
            nodesDraggable
            onNodeDragStart={() => { draggingRef.current = true; dragRecordedRef.current = false; }}
            onNodeDragStop={() => { draggingRef.current = false; dragRecordedRef.current = false; }}
            selectionOnDrag={false}
            selectionKeyCode="Shift"
            multiSelectionKeyCode="Shift"
            panOnDrag
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            deleteKeyCode={null}
            onConnect={connect}
            edgesReconnectable
            onReconnect={reconnect}
            connectionMode={ConnectionMode.Loose}
            onConnectEnd={onConnectEnd}
            isValidConnection={(connection) => canConnect(connection.source, connection.target, selectedEdgeId || undefined)}
            connectionRadius={40}
            onDragOver={onDragOver}
            onDrop={onDrop}
            onNodeClick={(_event, node) => {
              setSelectedId(node.id);
              setSelectedEdgeId(node.data.nodeType === 'branch_route' ? edges.find(edge => edge.target === node.id)?.id || null : null);
              if (node.data.nodeType !== 'branch_route') setEdges(current => current.some(edge => edge.selected) ? current.map(edge => ({ ...edge, selected: false })) : current);
              setRightOpen(true);
            }}
            onEdgeClick={(_event, edge) => {
              const fromRoute = nodes.find(node => node.id === edge.source && node.data.nodeType === 'branch_route');
              setSelectedEdgeId(fromRoute ? edges.find(item => item.target === fromRoute.id)?.id || edge.id : edge.id);
              setSelectedId(null);
              setNodes(current => current.some(node => node.selected) ? current.map(node => ({ ...node, selected: false })) : current);
              setRightOpen(true);
            }}
            onEdgeMouseEnter={(_event, edge) => setHoveredEdgeId(edge.id)}
            onEdgeMouseLeave={() => setHoveredEdgeId(null)}
            onPaneClick={() => {
              setSelectedId(null);
              setSelectedEdgeId(null);
              setNodes(current => current.some(node => node.selected) ? current.map(node => ({ ...node, selected: false })) : current);
              setEdges(current => current.some(edge => edge.selected) ? current.map(edge => ({ ...edge, selected: false })) : current);
            }}
            connectionLineType={ConnectionLineType.Straight}
            connectionLineStyle={{ stroke: 'var(--color-primary)', strokeWidth: 1.5 }}
            proOptions={{ hideAttribution: true }}
          >
            <Background />
            <Panel position="top-right">
              <div className="flex items-center gap-0.5 rounded-md border border-[var(--color-border)] bg-[var(--color-bg)] p-0.5 shadow-xs">
                <Tooltip title={t('itsm.design.canvas.shiftBoxSelect')}>
                  <Button type="text" size="small" aria-label={t('itsm.design.canvas.shiftBoxSelect')} icon={<SelectOutlined />} />
                </Tooltip>
                {nodes.filter(node => node.selected).length + edges.filter(edge => edge.selected).length > 1 ? (
                  <Tooltip title={t('itsm.design.canvas.deleteSelected')}>
                    <Button type="text" size="small" danger aria-label={t('itsm.design.canvas.deleteSelected')} icon={<DeleteOutlined />} onClick={removeSelection} />
                  </Tooltip>
                ) : null}
                <Tooltip title={t('itsm.design.canvas.undo')}>
                  <span className="inline-flex"><Button type="text" size="small" aria-label={t('itsm.design.canvas.undo')} icon={<UndoOutlined />} disabled={!historyCount} onClick={undoCanvas} /></span>
                </Tooltip>
                <Tooltip title={t('itsm.design.canvas.fitCanvas')}>
                  <Button type="text" size="small" aria-label={t('itsm.design.canvas.fitCanvas')} icon={<FullscreenOutlined />} onClick={() => fitReadable(nodes, 200)} />
                </Tooltip>
                <Tooltip title={t('itsm.design.canvas.autoArrangeHint')}>
                  <Button type="text" size="small" aria-label={t('itsm.design.canvas.autoArrange')} icon={<PartitionOutlined />} onClick={() => {
                    const arranged = layoutNodes(nodes, edges, canvasRef.current?.clientWidth || 960);
                    setNodes(arranged);
                    fitReadable(arranged, 250);
                  }} />
                </Tooltip>
                <Tooltip title={t('itsm.design.canvas.zoomIn')}>
                  <Button type="text" size="small" aria-label={t('itsm.design.canvas.zoomIn')} icon={<ZoomInOutlined />} onClick={() => void zoomIn?.({ duration: 150 })} />
                </Tooltip>
                <Tooltip title={t('itsm.design.canvas.zoomOut')}>
                  <Button type="text" size="small" aria-label={t('itsm.design.canvas.zoomOut')} icon={<ZoomOutOutlined />} onClick={() => void zoomOut?.({ duration: 150 })} />
                </Tooltip>
              </div>
            </Panel>
          </ReactFlow>
        </div>
      </div>

      <div className="relative z-20 flex h-full min-h-0 flex-col overflow-x-hidden bg-[var(--color-bg)]">
        <SplitEdge edge="left" open={rightOpen} width={rightWidth} min={300} max={480} label={rightOpen ? t('itsm.design.canvas.collapseProperties') : t('itsm.design.canvas.expandProperties')} pointLeft={!rightOpen} onWidth={setRightWidth} onToggle={() => setRightOpen((open) => !open)} />
        {rightOpen ? <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto py-4 pr-4 pl-5">
        <div className="flex items-center justify-between gap-3">
          <div className="shrink-0 text-sm font-medium text-[var(--color-text-1)]">{selectedBranch ? t('itsm.design.canvas.branchProperties') : t('itsm.design.canvas.nodeProperties')}</div>
          {selected && ['approval', 'handle', 'manual', 'manual_trigger', 'submit', 'subprocess_handle'].includes(selected.data.nodeType) ? (
            <NodeSettings key={selected.id} data={selected.data} fields={formFields} onChange={patchSelected} />
          ) : null}
        </div>
        {selected ? (
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <span className="inline-flex items-center text-xs font-medium text-[var(--color-text-2)]">
                {t('itsm.design.canvas.nodeType')}
                {selected.data.nodeType === 'parallel_condition' ? <FieldTip tip={t('itsm.design.canvas.parallelConditionHint')} /> : null}
              </span>
              <Tag className="m-0 w-fit">{selected.data.nodeType === 'placeholder' ? t('itsm.design.canvas.selectNode') : t(nodeLabelId(selected.data.nodeType))}</Tag>
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-xs font-medium text-[var(--color-text-2)]">{t('itsm.design.canvas.nodeName')}</span>
              <Input value={selected.data.label} onChange={(event) => patchSelected({ label: event.target.value })} />
            </div>
            {['auto', 'manual_trigger', 'rule_trigger', 'notice', 'cc', 'decision', 'knowledge', 'subprocess', 'subprocess_submit', 'call'].includes(selected.data.nodeType) && (
              <div className="flex flex-col gap-2 rounded-lg bg-[var(--color-fill-1)] p-3">
                {['auto', 'manual_trigger', 'rule_trigger'].includes(selected.data.nodeType) && <>
                  <span className="inline-flex items-center text-xs">
                    {t('itsm.design.canvas.executeAction')}
                    {selected.data.nodeType === 'manual_trigger' ? <FieldTip tip={t('itsm.design.canvas.manualTriggerHint')} /> : null}
                  </span>
                  {selected.data.nodeType === 'rule_trigger' && <><span className="text-xs">{t('itsm.design.canvas.triggerCondition')}</span><ConditionBuilder fields={fields} fieldTypes={fieldTypes} value={selected.data.auto?.when as ConditionGroup | ConditionItem | undefined} onChange={when => patchSelected({ auto: { ...selected.data.auto, when } })} /></>}
                  <Select aria-label={t('itsm.design.canvas.executeAction')} value={String(selected.data.auto?.kind || 'table')} options={[
                    { value: 'table', label: t('itsm.design.canvas.writeDataTable') }, { value: 'http', label: t('itsm.design.canvas.httpRequest') },
                    { value: 'integration', label: t('itsm.design.canvas.apiPythonIntegration') },
                    ...(selected.data.nodeType === 'auto' ? [{ value: 'job_template', label: t('itsm.design.canvas.existingJob') }] : []),
                    ...(!['table', 'http', 'integration', 'job_template'].includes(String(selected.data.auto?.kind || 'table')) ? [{ value: String(selected.data.auto?.kind), label: t('itsm.design.canvas.unsupportedLegacyAction') }] : []),
                  ]} onChange={kind => patchSelected({ auto: { kind, when: selected.data.auto?.when } })} />
                  {selected.data.auto?.kind && !['table', 'http', 'integration', 'job_template'].includes(String(selected.data.auto.kind)) ? (
                    <span className="text-xs text-[var(--color-text-3)]">{t('itsm.design.canvas.unsupportedLegacyActionHint')}</span>
                  ) : selected.data.auto?.kind === 'job_template' ? (
                    <JobNodeSettings config={selected.data.auto} fields={formFields} outputs={upstreamJobOutputs(selected.id, nodes, edges)} onChange={auto => patchSelected({ auto })} />
                  ) : selected.data.auto?.kind === 'integration' ? (
                    <IntegrationNodeSettings key={selected.id} config={selected.data.auto} onChange={auto => patchSelected({ auto })} />
                  ) : (
                    <Input aria-label={t('itsm.design.canvas.tableKeyOrRequestUrl')} placeholder={selected.data.auto?.kind === 'http' ? t('itsm.design.canvas.requestUrl') : t('itsm.design.canvas.tableKey')} value={String(selected.data.auto?.[selected.data.auto?.kind === 'http' ? 'url' : 'table_key'] || '')} onChange={(event) => patchSelected({ auto: { kind: 'table', ...selected.data.auto, [selected.data.auto?.kind === 'http' ? 'url' : 'table_key']: event.target.value } })} />
                  )}

                </>}
                {['notice', 'cc'].includes(selected.data.nodeType) && <>
                  <span className="text-xs">{t('itsm.design.canvas.notificationRecipients')}</span>
                  <UserSelector value={(selected.data.auto?.receivers || []) as string[]} onChange={(receivers) => patchSelected({ auto: { ...selected.data.auto, receivers } })} />
                  <Input.TextArea placeholder={t('itsm.design.canvas.notificationContent')} value={String(selected.data.auto?.content || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, content: event.target.value } })} />
                </>}
                {selected.data.nodeType === 'decision' && <Input placeholder={t('itsm.design.canvas.decisionTableId')} value={String(selected.data.auto?.decision_id || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, decision_id: event.target.value } })} />}
                {selected.data.nodeType === 'knowledge' && <Input placeholder={t('itsm.design.canvas.knowledgeContentField')} value={String(selected.data.auto?.content_field || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, content_field: event.target.value } })} />}
                {['subprocess', 'subprocess_submit', 'call'].includes(selected.data.nodeType) && <Input placeholder={t('itsm.design.canvas.subprocessKey')} value={String(selected.data.auto?.process_key || '')} onChange={(event) => patchSelected({ auto: { ...selected.data.auto, process_key: event.target.value } })} />}
              </div>
            )}
            {BRANCH_TYPES.has(selected.data.nodeType) ? <div className="flex flex-col gap-2">
              <div className="flex items-center">
                <span className="text-xs font-semibold text-[var(--color-text-2)]">{t('itsm.design.canvas.branchPriority')}</span>
                <Tooltip title={t('itsm.design.canvas.branchPriorityHint')}>
                  <button type="button" aria-label={t('itsm.design.canvas.branchPriorityHint')} className="ms-1 inline-flex cursor-help border-0 bg-transparent p-0 text-sm leading-none text-[var(--color-text-3)]">
                    <QuestionCircleOutlined />
                  </button>
                </Tooltip>
              </div>
              <BranchPriorityList
                items={edges.filter(edge => edge.source === selected.id).map((edge, index) => ({
                  id: edge.id,
                  label: branchDisplayName(edge, index + 1, selected.data.nodeType === 'parallel_condition', t),
                  destination: branchDestinationName(edge, nodes, edges, t),
                  isDefault: Boolean(edge.data?.isDefault),
                }))}
                onReorder={reorderBranch}
                onMakeDefault={edgeId => chooseDefault(selected.id, edgeId)} />
            </div> : null}
          </div>
        ) : selectedEdge && selectedBranch ? (
          <BranchEdgeSettings edge={selectedEdge}
            parallel={selectedBranch.data.nodeType === 'parallel_condition'}
            index={selectedBranchIndex}
            total={selectedBranchEdges.length}
            fields={branchFields} formFields={branchFormFields} fieldTypes={branchFieldTypes}
            onChange={patch => patchBranch(selectedEdge.id, patch)}
            onDefault={() => chooseDefault(selectedBranch.id, selectedEdge.id)}
            onClearDefault={() => clearDefault(selectedBranch.id, selectedEdge.id)}
            handoff={defaultHandoff?.edgeId === selectedEdge.id ? t(defaultHandoff.cleared ? 'itsm.design.canvas.defaultBranchChangedCleared' : 'itsm.design.canvas.defaultBranchChanged', undefined, { name: defaultHandoff.name }) : undefined} />
        ) : selectedEdge ? (
          <EdgeHandleSettings edge={selectedEdge} onChange={patch => patchEdgeHandle(selectedEdge.id, patch)} />
        ) : (
          <div className="flex flex-1 items-center justify-center text-xs text-[var(--color-text-3)]">{t('itsm.design.canvas.selectNodeToInspect')}</div>
        )}
        </div> : null}
      </div>
    </div>
  );
}
