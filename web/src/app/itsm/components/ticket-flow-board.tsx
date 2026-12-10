'use client';

import { Background, MiniMap, useReactFlow, Handle, Position, ReactFlow, ReactFlowProvider, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import dagre from 'dagre';
import { Button, Modal, Popover, Select, Tag, Tooltip } from 'antd';
import { AimOutlined, CompressOutlined, DownOutlined, ExpandOutlined, FullscreenOutlined, UpOutlined, UserOutlined, ZoomInOutlined, ZoomOutOutlined } from '@ant-design/icons';
import { NodeGlyph } from './node-glyph';
import { jobProgressLabel, TicketJobRecords } from './ticket-job-progress';
import { nodeLabelId, runningNodeLabel } from '../constants/node-catalog';
import { formatTicketTime } from './ticket-collaboration';
import { useMemo, useState } from 'react';
import type { TicketProgressEdge, TicketProgressNode } from '../types';
import { useTranslation } from '@/utils/i18n';

const NODE_WIDTH = 148;
const NODE_HEIGHT = 56;
const OVERVIEW = { minZoom: 0.01, maxZoom: 1, padding: 0.15 };
const GATEWAY_TYPES = new Set(['parallel', 'parallel_condition', 'branch', 'branch_condition', 'exclusive', 'converge']);

interface FlowNodeData extends Record<string, unknown> {
  label: string;
  job_progress?: TicketProgressNode['job_progress'];
  job_records?: TicketProgressNode['job_records'];
  executing?: boolean;
  nodeType: string;
  state: TicketProgressNode['state'];
  outcome?: TicketProgressNode['outcome'];
  assignees: string[];
  started_at?: string;
  finished_at?: string;
}

const NODE_STATE_CLASS: Record<string, string> = {
  passed: 'border-[1px] border-[var(--color-primary)] bg-[color-mix(in_srgb,var(--color-primary)_6%,var(--color-bg))]',
  accepted: 'border-[1px] border-[var(--color-success)] bg-[color-mix(in_srgb,var(--color-success)_6%,var(--color-bg))]',
  rejected: 'border-[1px] border-[var(--color-fail)] bg-[color-mix(in_srgb,var(--color-fail)_6%,var(--color-bg))]',
  failed: 'border-[1px] border-[var(--color-fail)] bg-[color-mix(in_srgb,var(--color-fail)_6%,var(--color-bg))]',
  current: 'border-[1px] border-[var(--color-warning)] bg-[color-mix(in_srgb,var(--color-warning)_6%,var(--color-bg))]',
  waiting: 'border-[1px] border-[var(--color-border)] bg-[var(--color-bg)]',
};
const STATE_LABEL_KEYS: Record<string, string> = {
  passed: 'itsm.ticketFlow.passed', accepted: 'itsm.ticketFlow.accepted', rejected: 'itsm.ticketFlow.rejected',
  failed: 'itsm.ticketFlow.failed', current: 'itsm.ticketFlow.current', waiting: 'itsm.ticketFlow.waiting',
};

export function ProgressNode({ data }: NodeProps<Node<FlowNodeData, 'progress'>>) {
  const { t, locale } = useTranslation();
  const outcome = data.state === 'done' ? data.outcome || 'passed' : data.state;
  const statusLabel = data.executing ? runningNodeLabel(data.nodeType, t) : t(STATE_LABEL_KEYS[outcome] || STATE_LABEL_KEYS.waiting);
  const marker = data.executing ? statusLabel : data.state === 'failed' ? t('itsm.ticketFlow.failed') : '';
  const currentMark = data.state === 'current' && !data.executing;
  const progress = data.job_progress && jobProgressLabel(data.job_progress, data.job_records || [], t);
  const type = data.nodeType === 'handle' ? 'manual' : data.nodeType;
  const typeLabel = t(nodeLabelId(type), t('itsm.ticketFlow.nodeType'));
  return (
    <Popover trigger={data.job_progress ? ['click', 'focus'] : ['hover', 'focus']} title={data.label} content={
      <div className="flex max-w-xs flex-col gap-2 text-xs">
        <div className="flex flex-wrap gap-1"><Tag>{typeLabel}</Tag><Tag>{statusLabel}</Tag></div>
        {data.assignees.length ? <div className="flex flex-wrap gap-1">{data.assignees.map((name) => <Tag key={name} icon={<UserOutlined />}>{name}</Tag>)}</div> : null}
        {progress && <span>{progress}</span>}
        {data.job_progress && !!data.job_progress.total && <TicketJobRecords progress={data.job_progress} records={data.job_records || []} />}
        {data.started_at ? <span>{t('itsm.ticketFlow.arrivalTime', undefined, { time: formatTicketTime(data.started_at, locale) })}</span> : null}
        {data.finished_at ? <span>{t('itsm.ticketFlow.processedAt', undefined, { time: formatTicketTime(data.finished_at, locale) })}</span> : null}
      </div>
    }>
      <div tabIndex={0} aria-current={data.state === 'current' || data.state === 'failed' ? 'step' : undefined} aria-label={t('itsm.ticketFlow.nodeStatus', undefined, { name: data.label, status: statusLabel })} style={{ width: NODE_WIDTH, height: NODE_HEIGHT }} className={`relative flex items-center gap-2.5 rounded-lg border-solid px-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)] ${NODE_STATE_CLASS[outcome] || NODE_STATE_CLASS.waiting}`}>
        <Handle type="target" position={Position.Left} className="!h-2.5 !w-2.5 !rounded-full !border-2 !border-[var(--color-bg)] !bg-[var(--color-primary)]" />
        <NodeGlyph type={data.nodeType} />
        <div className="flex min-w-0 flex-1 flex-col justify-center">
          <span className="flex min-w-0 items-center gap-1">
            <span className="truncate text-xs font-semibold text-[var(--color-text-1)]">{data.label}</span>
            {currentMark ? <span className="shrink-0 text-[11px] font-normal text-[var(--color-warning)]">{t('itsm.ticketFlow.currentNode')}</span> : null}
          </span>
          <span className="flex min-w-0 items-center gap-1 truncate text-[11px] text-[var(--color-text-3)]">
            {marker ? <span className={`shrink-0 ${data.state === 'failed' ? 'text-[var(--color-fail)]' : 'text-[var(--color-warning)]'}`}>{marker}</span> : null}
            {progress ? <span className="truncate">{progress}</span> : data.assignees.length ? <>
              <span className="truncate">{data.assignees[0]}</span>
              {data.assignees.length > 1 ? <span className="shrink-0">+{data.assignees.length - 1}</span> : null}
            </> : marker ? null : <span className="truncate">{typeLabel}</span>}
          </span>
        </div>
        <Handle type="source" position={Position.Right} className="!h-2.5 !w-2.5 !rounded-full !border-2 !border-[var(--color-bg)] !bg-[var(--color-primary)]" />
      </div>
    </Popover>
  );
}

const NODE_TYPES = { progress: ProgressNode };

const layout = (nodes: TicketProgressNode[], edges: TicketProgressEdge[]) => {
  const graph = new dagre.graphlib.Graph();
  graph.setDefaultEdgeLabel(() => ({}));
  graph.setGraph({ rankdir: 'LR', nodesep: 36, ranksep: 72 });
  nodes.forEach((node) => graph.setNode(node.id, { width: NODE_WIDTH, height: NODE_HEIGHT }));
  edges.forEach((edge) => {
    if (edge.from && edge.to) {
      graph.setEdge(edge.from, edge.to);
    }
  });
  dagre.layout(graph);
  return nodes.map((node) => {
    const position = graph.node(node.id);
    return {
      id: node.id,
      type: 'progress',
      style: { pointerEvents: 'auto' as const },
      initialWidth: NODE_WIDTH,
      initialHeight: NODE_HEIGHT,
      position: { x: (position?.x || 0) - NODE_WIDTH / 2, y: (position?.y || 0) - NODE_HEIGHT / 2 },
      data: { label: node.name, job_progress: node.job_progress, job_records: node.job_records, nodeType: node.type, state: node.state, executing: node.executing, outcome: node.outcome, assignees: node.assignees || [], started_at: node.started_at, finished_at: node.finished_at },
    };
  });
};

export const withPassedGateways = (nodes: TicketProgressNode[], edges: TicketProgressEdge[]): TicketProgressNode[] => {
  const state = new Map(nodes.map((node) => [node.id, node.state]));
  let changed = true;
  while (changed) {
    changed = false;
    nodes.forEach((node) => {
      if (!GATEWAY_TYPES.has(node.type) || state.get(node.id) !== 'waiting') {
        return;
      }
      const incoming = edges.filter((edge) => edge.to === node.id);
      if (incoming.length && (node.type === 'parallel'
        ? incoming.some((edge) => state.get(edge.from) === 'waiting')
        : incoming.every((edge) => state.get(edge.from) === 'waiting'))) {
        return;
      }
      const reached = edges.some((edge) => edge.from === node.id && state.get(edge.to) !== 'waiting');
      if (reached) {
        state.set(node.id, 'done');
        changed = true;
      }
    });
  }
  return nodes.map((node) => ({ ...node, state: state.get(node.id) || node.state, outcome: state.get(node.id) !== node.state ? 'passed' : node.outcome }));
};

export function traversedEdgeIds(nodes: TicketProgressNode[], edges: TicketProgressEdge[]): Set<string> {
  const states = new Map(nodes.map(node => [node.id, node.state]));
  const exits = new Map<string, number>();
  const entrances = new Map<string, number>();
  edges.forEach(edge => {
    exits.set(edge.from, (exits.get(edge.from) || 0) + 1);
    entrances.set(edge.to, (entrances.get(edge.to) || 0) + 1);
  });
  return new Set(edges.filter(edge => {
    if (!states.has(edge.from) || !states.has(edge.to) || states.get(edge.from) === 'waiting' || states.get(edge.to) === 'waiting') return false;
    // 两端都有其他路径时，仅凭节点到达状态无法确认这条线被引擎选中。
    return exits.get(edge.from) === 1 || entrances.get(edge.to) === 1;
  }).map(edge => `${edge.from}->${edge.to}`));
}

const focusOptions = (ids: string[]) => ({
  nodes: ids.map(id => ({ id })),
  minZoom: 0.75,
  maxZoom: 1,
  padding: 0.3,
});

function FlowCanvasTools({ fullscreen, onToggle }: { fullscreen: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  return (
    <div className="absolute top-2.5 right-2.5 z-10 flex items-center gap-1 rounded-lg border-[1px] border-solid border-[var(--color-border)] bg-[color-mix(in_srgb,var(--color-bg)_90%,transparent)] p-1 shadow-[0_1px_2px_rgba(0,0,0,0.04)] backdrop-blur-[8px]">
      <Tooltip title={t('itsm.ticketFlow.zoomOut')}><Button size="small" aria-label={t('itsm.ticketFlow.zoomOut')} icon={<ZoomOutOutlined />} onClick={() => void zoomOut({ duration: 150 })} /></Tooltip>
      <Tooltip title={t('itsm.ticketFlow.zoomIn')}><Button size="small" aria-label={t('itsm.ticketFlow.zoomIn')} icon={<ZoomInOutlined />} onClick={() => void zoomIn({ duration: 150 })} /></Tooltip>
      <Tooltip title={t('itsm.ticketFlow.fitView')}><Button size="small" aria-label={t('itsm.ticketFlow.fitView')} icon={<FullscreenOutlined />} onClick={() => void fitView({ padding: 0.2, maxZoom: 1, duration: 200 })} /></Tooltip>
      <Tooltip title={t(fullscreen ? 'itsm.ticketFlow.exitFullscreen' : 'itsm.ticketFlow.viewFullscreen')}><Button size="small" aria-label={t(fullscreen ? 'itsm.ticketFlow.exitFullscreen' : 'itsm.ticketFlow.viewFullscreen')} icon={fullscreen ? <CompressOutlined /> : <ExpandOutlined />} onClick={onToggle} /></Tooltip>
    </div>
  );
}

function FlowNavigation({ nodes, focusIds }: { nodes: TicketProgressNode[]; focusIds: string[] }) {
  const { t } = useTranslation();
  const { fitView } = useReactFlow();
  const focus = (ids: string[]) => { void fitView({ ...focusOptions(ids), duration: 250 }); };
  return <div className="flex w-full shrink-0 flex-wrap items-center gap-x-3 gap-y-1">
    <Select aria-label={t('itsm.ticketFlow.locateNode')} placeholder={t('itsm.ticketFlow.searchNode')} className="w-64 shrink-0" showSearch optionFilterProp="label" value={null}
      options={nodes.map(node => ({ value: node.id, label: node.name }))} onChange={id => focus([id])} />
    <Button size="small" className="shrink-0 !text-[var(--color-text-2)] disabled:!text-[var(--color-text-3)]" aria-label={t('itsm.ticketFlow.locateCurrent')} disabled={!focusIds.length} onClick={() => focus(focusIds)} icon={<AimOutlined />}>{t('itsm.ticketFlow.locateCurrent')}</Button>
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--color-text-3)]" aria-label={t('itsm.ticketFlow.stateLegend')}>
      {(['waiting', 'passed', 'accepted', 'rejected', 'current', 'failed'] as const).map((state) => <span key={state} className="flex items-center gap-1"><span className={`h-3 w-4 rounded-sm border-solid ${NODE_STATE_CLASS[state]}`} />{t(STATE_LABEL_KEYS[state])}</span>)}
    </div>
  </div>;
}

export function TicketFlowBoard({ nodes, edges, open: openProp, onOpenChange }: { nodes: TicketProgressNode[]; edges: TicketProgressEdge[]; open?: boolean; onOpenChange?: (open: boolean) => void }) {
  const { t } = useTranslation();
  const [innerOpen, setInnerOpen] = useState(false);
  const open = openProp ?? innerOpen;
  const setOpen = (next: boolean) => { onOpenChange?.(next); if (openProp === undefined) setInnerOpen(next); };
  const [fullscreen, setFullscreen] = useState(false);
  const prepared = useMemo(() => withPassedGateways(nodes, edges), [nodes, edges]);
  const current = prepared.filter((node) => node.state === 'current' || node.state === 'failed');
  const focusIds = current.map(node => node.id);
  const flowNodes = useMemo(() => layout(prepared, edges), [prepared, edges]);
  const traversed = traversedEdgeIds(prepared, edges);
  const flowEdges = edges.filter((edge) => edge.from && edge.to).map((edge) => {
    const taken = traversed.has(`${edge.from}->${edge.to}`);
    return {
      id: `${edge.from}-${edge.to}`,
      source: edge.from,
      target: edge.to,
      style: { stroke: taken ? 'var(--color-primary)' : 'var(--color-border)' },
    };
  });
  const canvas = <ReactFlowProvider><div className="flex h-full min-h-0 flex-col"><div className="flex h-12 shrink-0 items-center border-b border-[var(--color-border)] px-4"><FlowNavigation nodes={prepared} focusIds={focusIds} /></div><div className="min-h-0 flex-1"><ReactFlow key={focusIds.join(',')}
    nodes={flowNodes} edges={flowEdges} nodeTypes={NODE_TYPES}
    minZoom={OVERVIEW.minZoom} fitView fitViewOptions={focusIds.length ? focusOptions(focusIds) : OVERVIEW}
    nodesDraggable={false} nodesConnectable={false} elementsSelectable={false} proOptions={{ hideAttribution: true }}
  ><Background /><FlowCanvasTools fullscreen={fullscreen} onToggle={() => setFullscreen(value => !value)} /><MiniMap pannable zoomable style={{ width: 112, height: 72 }} nodeColor="var(--color-primary)" maskColor="var(--color-fill-2)" bgColor="var(--color-bg)" className="!right-2.5 !bottom-2.5 !m-0 overflow-hidden rounded-md !border-[1px] !border-solid !border-[var(--color-border)]" /></ReactFlow></div></div></ReactFlowProvider>;
  return (
    <div className={openProp === undefined ? undefined : 'h-full'}>
      {openProp === undefined ? <div className="mb-3 flex justify-center">
        <Button type="text" className="cursor-pointer" onClick={() => setOpen(!open)} aria-label={t(open ? 'itsm.ticketFlow.collapse' : 'itsm.ticketFlow.expand')} aria-expanded={open}>
          {t(open ? 'itsm.ticketFlow.collapse' : 'itsm.ticketFlow.expand')} {open ? <UpOutlined /> : <DownOutlined />}
        </Button>
      </div> : null}
      {open ? <section aria-label={t('itsm.ticketFlow.diagram')} className={`flex min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] ${openProp === undefined ? 'h-96 max-h-[42vh]' : 'h-full'}`}>
        <div className="min-h-0 flex-1">{!fullscreen ? canvas : null}</div>
      </section> : null}
      <Modal
        title={t('itsm.ticketFlow.title')}
        open={fullscreen}
        onCancel={() => setFullscreen(false)}
        footer={null}
        width="100%"
        className="[&_.ant-modal-close]:!top-1 [&_.ant-modal-close]:!end-2"
        style={{ top: 0, margin: 0, paddingBottom: 0, maxWidth: '100vw' }}
        styles={{
          content: { height: '100dvh', borderRadius: 0, display: 'flex', flexDirection: 'column', padding: 0 },
          header: { flex: 'none', margin: 0, padding: '8px 40px 8px 16px' },
          body: { flex: '1 1 auto', minHeight: 0, padding: 0 },
        }}
        destroyOnHidden
      >
        <div className="h-full">{fullscreen ? canvas : null}</div>
      </Modal>
    </div>
  );
}
