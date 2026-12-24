import type { ConditionGroup, NodeActionDisplay } from '../types';
import { readNodeActionDisplay } from './node-catalog';

export type TransferScope =
  | { type: 'users'; users: string[] }
  | { type: 'handler_groups'; group_ids: number[] };

export interface DesignNode {
  id: string;
  type: string;
  name: string;
  assignee?: { source: string; value: string[] | string | number };
  multi?: { mode: string };
  fallback?: string;
  actions?: string[];
  action_display?: NodeActionDisplay[];
  required_opinion_actions?: string[];
  transfer_scope?: TransferScope | null;
  field_perm?: Record<string, string>;
  auto?: Record<string, unknown>;
}

export interface DesignEdge {
  from: string;
  to: string;
  source_handle?: string;
  target_handle?: string;
  route_offset_x?: number;
  route_offset_y?: number;
  name?: string;
  condition?: ConditionGroup;
  default?: boolean;
  branch_id?: string;
  branch_x?: number;
  branch_y?: number;
}

export interface FlowDesign {
  settings?: Record<string, unknown> & { pending_branches?: PendingBranch[]; canvas_positions?: Record<string, { x: number; y: number }> };
  nodes: DesignNode[];
  edges: DesignEdge[];
}

export interface PendingBranch {
  id: string;
  gateway_id: string;
  x: number;
  y: number;
  name?: string;
  condition?: ConditionGroup;
  default?: boolean;
}

export interface CanvasNodeData extends Record<string, unknown> {
  label: string;
  nodeType: string;
  branchEdgeId?: string;
  branchName?: string;
  branchDefault?: boolean;
  branchSelected?: boolean;
  assignees: string[];
  assigneeSource?: string;
  assigneeValue?: string | number;
  orSign: boolean;
  multiMode?: string;
  actions?: string[];
  actionDisplay?: NodeActionDisplay[];
  requiredOpinionActions?: string[];
  transferScope?: TransferScope | null;
  notify?: boolean;
  fieldPerm?: Record<string, string>;
  auto?: Record<string, unknown>;
  original?: DesignNode;
  condition?: ConditionGroup;
}

export interface CanvasNode {
  id: string;
  type?: string;
  selected?: boolean;
  position: { x: number; y: number };
  data: CanvasNodeData;
  style?: Record<string, string>;
}

export interface CanvasEdge {
  id: string;
  type?: string;
  source: string;
  target: string;
  sourceHandle?: string | null;
  targetHandle?: string | null;
  selected?: boolean;
  data?: { name?: string; condition?: ConditionGroup; isDefault?: boolean; routeOffsetX?: number; routeOffsetY?: number; branchName?: string; isBranch?: boolean; isGatewayRoute?: boolean; routeLeg?: boolean; manualHandles?: boolean; feedbackLaneY?: number };
}

export const DEMO_FLOW: FlowDesign = {
  nodes: [
    { id: 'start', type: 'start', name: '开始' },
    { id: 'submit', type: 'submit', name: '提单' },
    {
      id: 'approve',
      type: 'approval',
      name: '部门审批',
      assignee: { source: 'users', value: ['alice', 'bob'] },
      multi: { mode: 'any' },
      fallback: 'admin',
    },
    {
      id: 'handle',
      type: 'handle',
      name: '处理',
      assignee: { source: 'users', value: ['handler'] },
      fallback: 'admin',
    },
    { id: 'end', type: 'end', name: '结束' },
  ],
  edges: [
    { from: 'start', to: 'submit' },
    { from: 'submit', to: 'approve' },
    { from: 'approve', to: 'handle' },
    { from: 'handle', to: 'end' },
  ],
};

export function createDemoFlow(t: (id: string, defaultMessage?: string) => string): FlowDesign {
  const names: Record<string, [string, string]> = {
    start: ['itsm.node.start', '开始'],
    submit: ['itsm.demoFlow.submit', '提单'],
    approve: ['itsm.demoFlow.approval', '部门审批'],
    handle: ['itsm.demoFlow.handle', '处理'],
    end: ['itsm.node.end', '结束'],
  };
  return {
    nodes: DEMO_FLOW.nodes.map(node => ({ ...node, name: t(...names[node.id]) })),
    edges: DEMO_FLOW.edges.map(edge => ({ ...edge })),
  };
}

const branchGateway = (type?: string) => ['branch', 'branch_condition', 'exclusive', 'parallel_condition'].includes(type || '');

export const canvasFromDesign = (design: FlowDesign, t?: (key: string, fallback?: string) => string): { nodes: CanvasNode[]; edges: CanvasEdge[] } => {
  const label = (key: string, fallback: string) => t?.(key, fallback) || fallback;
  const nodes: CanvasNode[] = design.nodes.map((node, index) => ({
    id: node.id,
    type: 'itsm',
    position: { x: index * 212, y: 0 },
    data: {
      label: node.name || node.id,
      nodeType: node.type,
      assignees: Array.isArray(node.assignee?.value) ? node.assignee.value : [],
      assigneeSource: node.assignee?.source || 'users',
      assigneeValue: Array.isArray(node.assignee?.value) ? undefined : node.assignee?.value,
      orSign: node.multi?.mode === 'any',
      multiMode: node.multi?.mode,
      fieldPerm: node.field_perm,
      actions: node.actions,
      actionDisplay: node.action_display === undefined ? undefined : readNodeActionDisplay(node.action_display),
      requiredOpinionActions: node.required_opinion_actions,
      transferScope: node.transfer_scope,
      auto: node.auto,
      original: node,
    },
  }));
  const nodeById = new Map(nodes.map(node => [node.id, node]));
  const edges: CanvasEdge[] = [];
  design.edges.forEach((edge, index) => {
    const source = nodeById.get(edge.from);
    if (source && branchGateway(source.data.nodeType)) {
      const id = edge.branch_id || `branch_route_${index}_${edge.from}`;
      const target = nodeById.get(edge.to);
      const position = { x: edge.branch_x ?? (source.position.x + (target ? target.position.x - source.position.x : 300) / 2),
        y: edge.branch_y ?? (target?.position.y ?? source.position.y) };
      nodes.push({ id, type: 'itsm', position, data: { label: edge.name || (edge.default ? label('itsm.branch.other', '其他情况') : `${label('itsm.branch.branch', '分支')}${index + 1}`),
        nodeType: 'branch_route', assignees: [], orSign: false } });
      edges.push({ id: `e${index}_route`, source: edge.from, target: id, data: { name: edge.name, condition: edge.condition,
        isDefault: edge.default, routeOffsetX: edge.route_offset_x, routeOffsetY: edge.route_offset_y } });
      edges.push({ id: `e${index}`, source: id, target: edge.to, sourceHandle: edge.source_handle, targetHandle: edge.target_handle });
      return;
    }
    edges.push({
      id: `e${index}`,
      type: 'smoothstep',
      source: edge.from,
      target: edge.to,
      sourceHandle: edge.source_handle,
      targetHandle: edge.target_handle,
      data: { name: edge.name, condition: edge.condition, isDefault: edge.default, routeOffsetX: edge.route_offset_x, routeOffsetY: edge.route_offset_y },
    });
  });
  (design.settings?.pending_branches || []).forEach(branch => {
    if (!nodeById.has(branch.gateway_id)) return;
    nodes.push({ id: branch.id, type: 'itsm', position: { x: branch.x, y: branch.y },
      data: { label: branch.name || (branch.default ? label('itsm.branch.other', '其他情况') : label('itsm.branch.branch', '分支')), nodeType: 'branch_route', assignees: [], orSign: false } });
    edges.push({ id: `e_${branch.gateway_id}_${branch.id}`, source: branch.gateway_id, target: branch.id,
      data: { name: branch.name, condition: branch.condition, isDefault: branch.default } });
  });
  const positions = design.settings?.canvas_positions;
  if (positions && nodes.every(node => Number.isFinite(positions[node.id]?.x) && Number.isFinite(positions[node.id]?.y))) {
    nodes.forEach(node => { node.position = { ...positions[node.id] }; });
  }
  return { nodes, edges };
};

export const designFromCanvas = (nodes: CanvasNode[], edges: CanvasEdge[], settings?: FlowDesign['settings'], savePositions = false): FlowDesign => {
  const branchNodes = new Map(nodes.filter(node => node.data.nodeType === 'branch_route').map(node => [node.id, node]));
  const pending: PendingBranch[] = [];
  const canonicalEdges: DesignEdge[] = [];
  edges.forEach(edge => {
    if (branchNodes.has(edge.source)) return;
    const route = branchNodes.get(edge.target);
    const targetEdge = route && edges.find(candidate => candidate.source === route.id);
    if (route && !targetEdge) {
      pending.push({ id: route.id, gateway_id: edge.source, x: route.position.x, y: route.position.y,
        name: edge.data?.name, condition: edge.data?.condition, default: edge.data?.isDefault });
      return;
    }
    canonicalEdges.push({
      from: edge.source,
      to: targetEdge?.target || edge.target,
      ...(targetEdge?.sourceHandle || edge.sourceHandle ? { source_handle: targetEdge?.sourceHandle || edge.sourceHandle! } : {}),
      ...(targetEdge?.targetHandle || edge.targetHandle ? { target_handle: targetEdge?.targetHandle || edge.targetHandle! } : {}),
      ...(edge.data?.routeOffsetX ? { route_offset_x: edge.data.routeOffsetX } : {}),
      ...(edge.data?.routeOffsetY ? { route_offset_y: edge.data.routeOffsetY } : {}),
      ...(edge.data?.name ? { name: edge.data.name } : {}),
      ...(edge.data?.condition ? { condition: edge.data.condition } : {}),
      ...(edge.data?.isDefault ? { default: true } : {}),
      ...(route ? { branch_id: route.id, branch_x: route.position.x, branch_y: route.position.y } : {}),
    });
  });
  return {
    ...(settings || pending.length || savePositions ? { settings: { ...settings, pending_branches: pending,
      ...(savePositions ? { canvas_positions: Object.fromEntries(nodes.map(node => [node.id, { ...node.position }])) } : {}) } } : {}),
    nodes: nodes.filter(node => node.data.nodeType !== 'branch_route').map((node) => {
      const designNode: DesignNode = {
        ...node.data.original,
        id: node.id,
        type: node.data.nodeType,
        name: node.data.label,
      };
      if (['approval', 'handle', 'manual', 'manual_trigger', 'submit', 'subprocess_handle'].includes(node.data.nodeType) && (node.data.original?.assignee || node.data.assignees.length || node.data.assigneeValue || node.data.assigneeSource === 'service_group')) {
        const source = node.data.assigneeSource || 'users';
        const value = source === 'users' ? node.data.assignees : node.data.assigneeValue ?? '';
        designNode.assignee = { source, value: source === 'service_group' ? [] : value };
        designNode.fallback = source === 'service_group' ? 'block' : node.data.original?.fallback || 'block';
      }
      if (node.data.auto) designNode.auto = node.data.auto;
      if (node.data.multiMode) {
        if (node.data.multiMode === 'single') delete designNode.multi;
        else designNode.multi = { ...designNode.multi, mode: node.data.multiMode };
      } else if (node.data.orSign) {
        designNode.multi = { mode: 'any' };
      }
      if (node.data.actions !== undefined) {
        designNode.actions = node.data.actions;
      }
      if (node.data.actionDisplay !== undefined) {
        designNode.action_display = node.data.actionDisplay;
      }
      if (node.data.requiredOpinionActions !== undefined) {
        designNode.required_opinion_actions = node.data.requiredOpinionActions;
      }
      if (node.data.transferScope === null) {
        delete designNode.transfer_scope;
      } else if (node.data.transferScope) {
        designNode.transfer_scope = node.data.transferScope;
      }
      if (node.data.fieldPerm) {
        designNode.field_perm = node.data.fieldPerm;
      }
      return designNode;
    }),
    edges: canonicalEdges,
  };
};
